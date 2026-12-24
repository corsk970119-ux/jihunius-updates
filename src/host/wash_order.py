"""세척동기화. wash_order_windows.py 뒤에 하나의 독립 모듈로 묶어 본체에 내장합니다."""
from types import SimpleNamespace


def configure_storage(storage, lock):
    """본체와 같은 저장 위치와 파일 잠금을 사용한다. 지후니우스 일보는 읽기만 한다."""
    global _source_storage
    _source_storage = SimpleNamespace(folder=lambda:storage.folder('wash'),
                                      release_other_readers=storage.release_other_readers, FileLock=lock)


def source_folder():
    return _source_storage.folder()


def source_key(name):
    """양끝 공백과 유니코드 조합 표기만 통일한다. 이름 내부의 공백·지역·기호는 보존한다."""
    import unicodedata
    return unicodedata.normalize('NFC', name.strip())


class SplitCompanyError(RuntimeError):
    """같은 업체가 다른 업체를 사이에 두고 다시 등장한 경우."""


def source_order(cells,label='지후니우스 세척일보'):
    """빈칸을 제외한 업체 순서에서 연속된 같은 이름만 한 줄로 처리한다."""
    positions={}
    previous=None
    for i,cell in enumerate(cells,1):
        name=source_key(cell)
        if not name or name==previous:
            continue
        if name in positions:
            raise SplitCompanyError(
                '{}\n업체 중복 · ‘{}’ 업체가 {}번 칸과 {}번 칸에 떨어져 있어요.\n'
                '지후니우스에서 같은 업체를 연달아 배치한 뒤 다시 실행해 주세요.'.format(
                    label,name,positions[name],i))
        positions[name]=i
        previous=name
    return tuple(positions)


def _source_label(n):
    return '완료판(O)' if n==0 else str(n)+'번판'


def _source_available(entries):
    """일반판과 CNT판은 번호로만 표시하고 완료판은 따로 둔다."""
    unique = set(entries)
    numbers = sorted(n for n in unique if n>0)
    labels = []
    for i,n in enumerate(numbers):
        if not i or numbers[i-1]+1!=n:
            start=n
        if i+1==len(numbers) or numbers[i+1]!=n+1:
            labels.append(('{}~{}'.format(start,n) if n>start else str(start))+'번판')
    if 0 in unique:
        labels.append('완료판(O)')
    return ', '.join(labels) or '없음'


def read_source(day, number):
    """해당 날짜의 지후니우스 판 ID와 저장된 비어 있지 않은 업체 순서만 반환한다."""
    import json
    import re
    from datetime import date
    from pathlib import Path
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError()
    except (ValueError, TypeError):
        raise RuntimeError('지후니우스 날짜를 YYYY-MM-DD 형식으로 확인해 주세요.') from None
    if number == 'O':
        wanted = 0
    elif isinstance(number,str) and re.fullmatch(r'(?:[1-9]|[12][0-9]|30)',number):
        wanted = int(number)
    else:
        raise RuntimeError('판 번호는 1~30 또는 영문 O로 지정해 주세요.')
    label = '지후니우스 날짜 {} · {}'.format(day,_source_label(wanted))
    base = Path(source_folder())
    path = base/'세척일보'/(day[:4]+'년')/(day[5:7]+'월')/(day+'.json')
    try:
        if not base.is_dir():
            raise RuntimeError(label+'\n세척일보 공유폴더에 연결할 수 없습니다. 지후니우스의 연결 상태를 확인해 주세요.')
        if not path.is_file():
            raise RuntimeError(label+'\n해당 날짜의 세척일보가 없습니다. 날짜와 저장 여부를 확인해 주세요.')
        lock = _source_storage.FileLock(base/'wash_log_data.lock')
        if not lock.acquire():
            raise RuntimeError(label+'\n세척일보 저장 중입니다. 잠시 후 다시 눌러 주세요.')
        try:
            _source_storage.release_other_readers(str(path))
            raw = path.read_text(encoding='utf-8-sig')
        finally:
            lock.release()
    except OSError:
        raise RuntimeError(label+'\n세척일보를 열 수 없습니다. 공유폴더 연결과 읽기 권한을 확인해 주세요.') from None
    except UnicodeError:
        raise RuntimeError(label+'\n세척일보 파일의 문자 형식을 읽을 수 없습니다.') from None
    try:
        plates = json.loads(raw)['plates']
        if not isinstance(plates,list):
            raise ValueError()
        entries = []
        for p in plates:
            kind,n = p.get('type') or 'normal',p['number']
            if (kind not in ('normal','cnt','complete') or type(n) is not int
                    or (n != 0 if kind=='complete' else n < 1)):
                raise ValueError()
            # 일반판과 CNT판은 같은 번호로 찾지만 ID가 다른 두 판의 업체를 합치지 않는다.
            entries.append(n)
        matches = [p for p,k in zip(plates,entries) if k==wanted]
        if not matches:
            raise RuntimeError(label+' · 해당 판이 없습니다.\n저장된 판 · '+_source_available(entries))
        if len(matches)>1:
            raise RuntimeError(label+' · 같은 번호의 판이 {}개입니다. 지후니우스에서 판 번호를 확인해 주세요.'.format(len(matches)))
        plate = matches[0]
        pid,cells = plate['id'],plate['cells']
        if (not isinstance(pid,str) or not pid.strip() or not isinstance(cells,list)
                or not all(isinstance(cell,str) for cell in cells)):
            raise ValueError()
    except (ValueError,TypeError,AttributeError,KeyError):
        raise RuntimeError(label+'\n세척일보의 저장 형식을 확인할 수 없습니다. 지후니우스에서 판을 확인해 주세요.') from None
    names = source_order(cells,label)
    if not names:
        raise RuntimeError(label+'\n저장된 업체가 없습니다.')
    return pid,names

LEFT = ('세척','거래처수','설비수','건수')
RIGHT = ('거래처','설비수','건수')
Line = namedtuple('Line','data rect row_mark cell_mark other_mark')
Grid = namedtuple('Grid','handle rows columns bounds')


def plate_id(value):
    value = str(value).strip().upper()
    if value in ('O','완료','완료판'):
        return 'O'
    match = re.fullmatch(r'(?:CNT\s*)?([0-9]{1,2})(?:번판|번|판)?',value)
    if match:
        n = int(match.group(1))
        if 1 <= n <= 30:
            return str(n)
    raise RuntimeError('판 번호는 1~30 또는 완료판 O를 입력해 주세요.')


def plate_title(n):
    return '완료판(O)' if n=='O' else n+'번판'


def one(items,desc):
    if len(items)!=1:
        raise RuntimeError(desc+'을 확인할 수 없습니다. ROOT MES의 세척일보 화면을 확인해 주세요.')
    return items[0]


def box(n):
    bounds=n.get('bounds') or ()
    return tuple(bounds) if len(bounds)==4 else (0,0,0,0)


def shown(n):
    x,y,w,h=box(n)
    return w>0 and h>0 and n.get('state_known') and n.get('enabled') and not (n.get('offscreen') or n.get('password'))


def flags(node):
    return (int(node.get('state') or 0)&6) | (2 if node.get('selected') else 0)


def count(value):
    t=value.strip().replace(',','')
    if not re.fullmatch('[0-9]+',t):
        raise RuntimeError('MES 세척일보에서 거래처 수와 건수를 확인해 주세요.')
    return int(t)


def get_tab(report):
    return one([n for n in report['records'] if n.get('kind')=='element' and n.get('role')==37
                and n.get('name','').strip()=='세척일보' and shown(n)],'세척일보 탭')


def wash_tables(report):
    """조회 전, 조회 후, 재판독 모두 같은 머리글로 판 목록과 업체 목록을 구분한다."""
    parts=defaultdict(list)
    grids=[]
    for e in report['records']:
        if e.get('kind')!='element':
            continue
        parts[e.get('parent')].append(e)
        if e.get('role')==24 and shown(e):
            grids.append(e)
    tables=[]
    for table in grids:
        hs=[h for g in parts[table['id']] for h in parts[g['id']] if h.get('role')==25]
        tables.append((table,hs,{h.get('name','').strip() for h in hs}))
    return parts,tables


def production_anchor(report,tab):
    """왼쪽 판의 표를 우선한다. 조회 전 빈 화면의 다른 표를 생산일 경계로 쓰지 않는다."""
    _,tables=wash_tables(report)
    plates=[t for t,_,names in tables if set(LEFT)<=names]
    if plates:
        return one(plates,'세척일보 판 목록')
    tx,ty,tw,th=box(tab)
    bottom=ty+th
    elements=[e for e in report['records'] if e.get('kind')=='element']
    labels=[box(n) for n in elements if is_production_label(n) and
            bottom-2<=box(n)[1]<bottom+2*th and box(n)[0]<tx+tw]
    if len(labels)==1:
        x,y,w,h=labels[0]
        return {'bounds':(x-4,max(y+h+th//2,bottom+th*2),w+th*8,1)}
    # 표가 아직 없고 라벨도 노출되지 않으면 같은 줄의 탭들 바로 아래 첫 날짜만 허용한다.
    x0=min(box(n)[0] for n in elements if n.get('role')==37 and shown(n) and abs(box(n)[1]-ty)<=3)
    if x0==tx:x0=tx-12*th
    return {'bounds':(x0,bottom+th*2,max(tx+tw-x0,th*8),1)}


class Page:
    def __init__(self,report):
        tab=get_tab(report)
        if not tab.get('selected'):
            raise RuntimeError('MES 세척일보 탭이 닫혔습니다.')
        self.parts,self.tables=wash_tables(report)
        self.left,self.right=[one([(t,h) for t,h,names in self.tables if set(keys)<=names],desc)
                              for keys,desc in ((LEFT,'왼쪽 판 목록'),(RIGHT,'오른쪽 업체 목록'))]
        a,b=box(self.left[0]),box(self.right[0])
        self.handles=(self.left[0]['handle'],self.right[0]['handle'])
        if self.handles[0]==self.handles[1] or a[0]+a[2]>b[0]+2 or abs(a[1]-b[1])>8:
            raise RuntimeError('왼쪽 판 목록과 오른쪽 업체 목록의 위치를 확인해 주세요.')
        self.day,self.date_stamp=production_field(report,self.left[0],tab)

    def grid(self,keys):
        t,headers=self.left if keys==LEFT else self.right
        handle=t['handle']
        tx,ty,tw,th=box(t)
        columns=[box(one([h for h in headers if h.get('name','').strip()==key and shown(h)],key+' 열')) for key in keys]
        top=max(y+h for x,y,w,h in columns)
        panel=one([g for g in self.parts[t['id']] if g.get('name')=='데이터 패널'],'데이터 영역')
        rows=[e for e in self.parts[panel['id']] if e.get('role')==28]
        if not rows or len(rows)!=panel.get('child_count'):
            raise RuntimeError(('판' if keys==LEFT else '업체')+' 목록이 비었거나 일부 행이 누락됐습니다.')
        mapped=None
        indices={}
        raw=[]
        previous=top-1
        for i,row in enumerate(rows):
            cells=[c for c in self.parts[row['id']] if c.get('role')==29]
            raw.append((row,cells))
            _,y,_,h=box(row)
            if not shown(row) or y<top-1 or y+h>ty+th+1:
                continue
            if not cells or len(cells)!=row.get('child_count'):
                raise RuntimeError('보이는 행에서 칸을 읽지 못했습니다. 조회가 끝난 뒤 다시 실행해 주세요.')
            if y<previous:
                raise RuntimeError('화면에 표시된 행 순서가 불안정합니다.')
            previous=y+h-1
            found=[]
            for hx,hy,hw,hh in columns:
                matches=[]
                for j,c in enumerate(cells):
                    x1,y1,w1,h1=box(c)
                    if (c.get('handle')==handle and shown(c) and abs(x1-hx)<=3 and abs(w1-hw)<=3 and
                            y1>=y-2 and y1+h1<=y+h+2 and tx<=x1+w1//2<tx+tw):
                        matches.append(j)
                found.append(one(matches,keys[len(found)]+' 칸'))
            if mapped is not None and mapped!=found:
                raise RuntimeError('표의 칸 순서가 바뀌었습니다.')
            mapped=found
            indices[i]=box(cells[mapped[0]])
        if mapped is None:
            raise RuntimeError('판 번호와 업체 이름이 보이도록 MES 창을 넓혀 주세요.')
        output=[]
        ncols=len(raw[next(iter(indices))][1])
        for i,(row,cells) in enumerate(raw):
            if keys==LEFT and i not in indices and (len(cells)!=ncols or
                    any(not c.get('state_known') or c.get('password') or
                        not str(c.get('value') or '').strip() for c in cells)):
                # 화면 밖 가상 행은 실제로 스크롤하여 그 칸을 읽은 뒤에만 번호를 사용한다.
                output.append(Line(None,None,flags(row),0,0))
                continue
            if len(cells)!=ncols or max(mapped)>=len(cells):
                raise RuntimeError('화면 밖 행의 구조가 다릅니다.')
            cols=[cells[k] for k in mapped]
            values=tuple(str(c.get('value') or '').strip() for c in cols)
            if any('[truncated]' in v for v in values):
                raise RuntimeError('MES에 잘린 값이 있어 이동을 중단했습니다.')
            if any(c.get('password') or not c.get('state_known') for c in cols):
                raise RuntimeError('표의 칸 상태가 불확실합니다.')
            other=0
            for c in cols[1:]:
                other|=flags(c)
            output.append(Line(values,indices.get(i),flags(row),flags(cols[0]),other))
        return Grid(handle,tuple(output),tuple(columns),box(t))


def index_of_plate(grid,number):
    numbers=[plate_id(r.data[0]) for r in grid.rows]
    if numbers.count(number)!=1:
        if number not in numbers:
            raise RuntimeError('MES 세척일보에 {}이 없습니다. 생산일과 조회 결과를 확인해 주세요.'.format(plate_title(number)))
        raise RuntimeError('MES에 같은 판 번호가 여러 개 있어 중지했습니다.')
    return numbers.index(number)


def marks(grid,mask):
    return {i for i,r in enumerate(grid.rows) if (r.row_mark|r.cell_mark|r.other_mark)&mask}


def plate_evidence(grid,idx,visible):
    """클릭한 번호의 실제 표시와 표의 고유 집계로 판을 구별한다. 선택 비트는 보조 자료다."""
    if visible is not None:
        if visible!=idx:
            raise RuntimeError('MES에서 선택 표시가 {}번판에 있습니다. 판이 바뀌어 중단했습니다.'.format(grid.rows[visible].data[0]))
        return '화면'
    focus,selected=marks(grid,4),marks(grid,2)
    if len(focus)==1 and idx not in focus:
        raise RuntimeError('왼쪽 표에서 다른 판에 입력 초점이 있습니다. 잘못된 이동을 막기 위해 멈췄습니다.')
    if focus=={idx} or (selected=={idx} and not focus):
        return '선택'
    def totals(r):
        return count(r.data[1]),count(r.data[3])
    key=totals(grid.rows[idx])
    if sum(totals(r)==key for r in grid.rows)==1:
        return '고유 집계'
    raise RuntimeError('같은 거래처 수와 건수를 가진 판이 여럿이고 선택 표시도 구별되지 않습니다. 추가 이동을 멈췄습니다.')


class RunReport:
    """실행 한 번의 수치와 상태만 보관한다. 화면 캡처, 업체명, 파일 경로는 기록하지 않는다."""
    def __init__(self):
        self.started=time.monotonic()
        self.lines=[]
        self.reads=self.recoveries=self.drags=self.accepted=0
        self.day=None
        self.phase='시작'
        self.last=''
        self.ms=0

    def add(self,text):
        if self.last==text:return
        self.last=text
        self.lines.append('{:.2f}초  {}'.format(time.monotonic()-self.started,text))

    def set_phase(self,phase):
        self.phase=phase

    def view(self,snap):
        self.reads+=1
        self.ms+=round(1000*snap.get('capture_seconds',0))
        if self.reads==1:
            items=snap.get('records',())
            tabs=[n for n in items if n.get('role')==37 and n.get('name')=='세척일보']
            self.add('세척일보 탭 {}개 · 선택 {} · 보이는 표 {}개'.format(
                len(tabs),sum(bool(t.get('selected')) for t in tabs),
                sum(n.get('role')==24 and shown(n) for n in items)))

    def finish(self,exc=None):
        detail='완료'
        if exc is not None:
            if isinstance(exc,ProductionDateError):self.add(exc.context)
            err=exc
            while err.__cause__ is not None:err=err.__cause__
            tb=err.__traceback__
            while tb and tb.tb_next:tb=tb.tb_next
            where='{} {}'.format(tb.tb_frame.f_code.co_name,tb.tb_lineno) if tb else ''
            detail='중단 · {} · {} {}'.format(self.phase,type(err).__name__,where)
        title='세척동기화 · '+detail
        summary='판독 {}회({:.2f}초) · 창 복귀 {}회 · 드래그 확인 {}/{}회 · 전체 {:.2f}초'.format(
            self.reads,self.ms/1000,self.recoveries,self.accepted,self.drags,time.monotonic()-self.started)
        return '\n'.join([title]+self.lines+[summary])


def checked_names(grid, expected):
    names=tuple(source_key(r.data[0]) for r in grid.rows)
    if any(not v for v in names) or len(set(names))!=len(names):
        raise RuntimeError('MES에 비었거나 중복된 업체명이 있습니다. 한 업체당 한 행인지 확인해 주세요.')
    if set(names)!=set(expected):
        details=['두 세척일보의 업체가 달라서 멈췄습니다. 지후니우스 날짜와 판 번호를 확인해 주세요.']
        for label,a,b in [('MES에만 있음',names,expected),('지후니우스에만 있음',expected,names)]:
            diff=[n for n in a if n not in b]
            if diff:details.append(label+' · '+', '.join(diff))
        raise RuntimeError('\n'.join(details))
    return names


def moves_for(current,goal):
    """이미 맞는 가장 긴 부분 수열은 남기고 나머지 업체만 이동한다."""
    if current==goal:return []
    rank={name:i for i,name in enumerate(goal)}
    chains=[]
    for i,a in enumerate(current):
        prefix=max((chains[j] for j in range(i) if rank[current[j]]<rank[a]),key=len,default=())
        chains.append(prefix+(a,))
    keep=set(max(chains,key=len))
    order=list(current)
    result=[]
    for i in range(len(goal)-1,-1,-1):
        a=goal[i]
        if a in keep:continue
        j=order.index(a)
        order.pop(j)
        dest=order.index(goal[i+1]) if i+1<len(goal) else len(order)
        order.insert(dest,a)
        if j!=dest:result.append((j,dest))
    if tuple(order)!=goal:
        raise RuntimeError('이동할 순서를 계산할 수 없습니다.')
    return result



def mes_query_button(report, tab):
    """리본의 조회만 찾는다. 이름을 숨긴 DevExpress 단추는 검증된 File/Export 배치를 대조한다."""
    records=report['records']
    parents={n['handle']:n['native_parent'] for n in records if n.get('kind')=='native_window'}
    top=box(tab)[1]
    buttons=[]
    for n in records:
        if (n.get('kind')!='element' or n.get('role')!=43 or n.get('parent')!=-1
                or n.get('offscreen') or not n.get('state_known') or n.get('password')):
            continue
        x,y,w,h=box(n)
        if min(w,h)>0 and y+h<=top:
            buttons.append(n)
    def caption(n):
        return re.sub(r'[&\s]','',n.get('name') or '').upper()
    named=[n for n in buttons if caption(n) in ('조회','조회(F)')]
    if named:
        query=one(named,'MES 상단 조회 버튼')
    else:
        # 좌상단 조회, 우상단 저장, 좌하단 추가, 우하단 삭제 및 옆 Export 묶음.
        # 저장/추가/삭제가 비활성 상태여도 위치를 전부 비교한다.
        groups=defaultdict(list)
        for n in buttons:
            parent=parents.get(n['handle'])
            if parent and parents.get(parent)==report['target']['handle']:
                groups[parent].append(n)
        candidates=[]
        for group in groups.values():
            if len(group)<7:continue
            q=min(group,key=lambda n:(box(n)[0],box(n)[1]))
            if caption(q) not in ('','SIMPLEBUTTON1'):continue
            x,y,w,h=box(q)
            sx,sy=w/64,h/28
            if not .85<=sx/sy<=1.15:continue
            def near(n,dx,dy,width):
                u,v,a,b=box(n)
                return (abs(u-x-dx*sx)<=max(4,6*sx) and abs(v-y-dy*sy)<=max(3,4*sy)
                        and abs(a-width*sx)<=max(3,4*sx) and abs(b-h)<=max(3,3*sy))
            layout=((80,-2,64),(0,34,64),(80,34,64),(181,32,76),(262,-2,76),(262,32,76))
            if all(sum(near(n,*desc) for n in group)==1 for desc in layout):
                candidates.append(q)
        query=one(candidates,'MES 상단 조회 버튼')
    if not shown(query):
        raise RuntimeError('MES 세척일보 조회 버튼이 비활성화되어 있습니다.')
    return query


def mes_production_controls(report):
    """조회 전에는 빈 표에 열 제목조차 없을 수 있다. 세척일보 탭 바로 밑의 생산일을 읽는다."""
    tab=get_tab(report)
    if not tab.get('selected'):
        raise RuntimeError('MES 세척일보 탭이 닫혔습니다.')
    left=production_anchor(report,tab)
    day,_=production_field(report,left,tab)
    return tab,left,day


def mes_day_editor(report, tab, left, day):
    candidates=[n for n in date_fields(report['records'],left,tab)
                if n.get('role')==47 and n.get('parent')==-1 and node_day(n)==day]
    fields=[n for n in candidates if shown(n)]
    if not candidates:
        fields=[n for n in native_day_nodes(report,left,tab) if shown(n) and node_day(n)==day]
    return one(fields,'세척일보 생산일 입력칸')


def query_wash_day(report, requested, api, snap, guard, pause, stop, emit, diag):
    """세척일보를 연 뒤 날짜가 같아도 조회는 정확히 한 번. 지연 시에는 재판독만 한다."""
    diag.set_phase('MES 생산일 설정')
    for attempt in range(3):
        try:
            tab,left,old=mes_production_controls(report)
            break
        except RuntimeError:
            if attempt==2:raise
            pause(.12)
            report=snap()

    if old!=requested:
        emit('MES 세척일보 생산일 {} → {}'.format(old,requested))
        field=mes_day_editor(report,tab,left,old)
        guard()
        enter_mes_day(api,field,requested,stop)
        for delay in (.08,.14,.22,.32,.4):
            pause(delay)
            report=snap()
            try:tab,left,current=mes_production_controls(report)
            except ProductionDateError:
                if delay==.4:raise
                continue
            if current==requested:break
        else:
            raise RuntimeError('MES 생산일이 {}로 바뀌지 않아 조회하지 않았습니다. 현재 {}'.format(requested,current))

    diag.set_phase('세척일보 조회')
    for delay in (.1,.16,.25,.4,None):
        try:
            query=mes_query_button(report,tab)
            break
        except RuntimeError:
            if delay is None:raise
            pause(delay)
            report=snap()
            tab,left,current=mes_production_controls(report)
            if current!=requested:
                raise RuntimeError('조회 전 MES 생산일이 바뀌었습니다.')
    guard()
    api.click_handle(query['handle'],selection=box(query))
    diag.add('세척일보 생산일 {} → {} · 조회 1회'.format(old,requested))
    emit('MES 세척일보 {} 조회 1회 · 결과 확인 중'.format(requested))
    # 조회 직전 행은 쓰지 않는다. 날짜·표·판 번호와 건수까지 연속해서 같은 결과를 기다린다.
    pause(1.25 if old!=requested else .65)
    previous=None
    for attempt in range(14):
        fresh=snap()
        try:
            page=Page(fresh)
            mes_query_button(fresh,get_tab(fresh))
            left_grid=page.grid(LEFT)
            signature=(page.handles,tuple(row.data for row in left_grid.rows))
        except RuntimeError as exc:
            if attempt==13 or (isinstance(exc,ProductionDateError) and attempt>=2):raise
            previous=None
        else:
            if page.day!=requested:
                raise RuntimeError('조회 후 MES 생산일이 다릅니다. 지정 {} · 화면 {}'.format(requested,page.day))
            if signature==previous:return page
            previous=signature
        pause(min(.45,.16+attempt*.04))
    raise RuntimeError('세척일보 조회 결과가 아직 바뀌고 있습니다. 판을 선택하지 않았습니다.')


def synchronize(number,source_day,api,pointer,capture,source,stop,emit,diag=None,inspect_only=False):
    """지정한 판 한 개를 MES의 실제 표에서 찾아, 저장된 업체 순서대로 맞춘다."""
    number=plate_id(number)
    source_day=extract_day(source_day)
    if not source_day:
        raise RuntimeError('지후니우스에서 MES 생산일을 지정해 주세요.')
    label=plate_title(number)
    diag=diag or RunReport()
    diag.add('{} · 요청 {} · 지후니우스 {}'.format('확인' if inspect_only else '동기화',label,source_day))
    diag.set_phase('MES 창과 세척일보 탭')
    recoveries=0
    def pause(wait=0):
        if stop.wait(wait):raise RuntimeError('F9 중지')

    def guard():
        pause()
        pointer.check()

    def recover():
        nonlocal recoveries
        pause()
        if getattr(pointer,'holding',False):
            raise RuntimeError('마우스를 누른 동안 창이 바뀌었습니다. 현재 판을 확인해 주세요.')
        recoveries+=1
        diag.recoveries=recoveries
        if recoveries>8:raise RuntimeError('다른 창이 계속 열려 MES 조작을 멈췄습니다.')
        emit('ROOT MES를 앞으로 가져오고 같은 판인지 확인하고 있어요.')
        api.activate()
        pause()

    def snap():
        while True:
            try:
                guard()
                try:r=capture()
                except Exception:
                    guard()
                    raise
                guard()
                diag.view(r)
                return r
            except FocusLost:recover()

    pause()
    if api.target.get('title')!='ROOT MES':raise RuntimeError('ROOT MES 창을 확인해 주세요.')
    api.activate()
    emit('MES 세척일보 · 생산일 {} · {}'.format(source_day,label))
    tab_clicked=document_clicked=False
    for attempt in range(18):
        report=snap()
        # 설비별공구관리 등 다른 문서가 앞이라 세척일보 탭이 숨은 경우에만 문서를 전환한다.
        if not inspect_only and not any(n.get('role')==37 and shown(n) and
                                        n.get('name','').strip()=='세척일보' for n in report['records']):
            if not document_clicked:
                documents=[n for n in report['records'] if n.get('role')==37 and shown(n) and
                           n.get('name','').strip()=='작업지시관리' and not n.get('selected')]
                if len(documents)!=1:
                    raise RuntimeError('ROOT MES에서 작업지시관리 문서를 열어 주세요.')
                doc=documents[0]
                guard()
                api.click_handle(doc['handle'],selection=box(doc))
                document_clicked=True
            pause(.14)
            continue
        tab=get_tab(report)
        if tab.get('selected'):break
        if inspect_only:raise RuntimeError('MES 세척일보를 열면 현재 순서를 확인할 수 있습니다.')
        if not tab_clicked:
            try:
                guard()
                api.click_handle(tab['handle'],selection=box(tab))
                tab_clicked=True
            except FocusLost:
                recover()
                continue
        pause(min(.16,.045+attempt*.025))
    else:raise RuntimeError('세척일보 탭을 열고 다시 실행해 주세요.')

    if inspect_only:
        initial=Page(report)
        if initial.day!=source_day:
            raise RuntimeError('순서 확인은 화면을 변경하지 않습니다. MES 생산일 {} · 지정 {}'.format(initial.day,source_day))
    else:
        initial=query_wash_day(report,source_day,api,snap,guard,pause,stop,emit,diag)
    if hasattr(capture,'restrict_tables'):
        capture.restrict_tables(initial.handles)
    mes_day=initial.day
    diag.day=mes_day
    emit('MES {}  ·  지후니우스 {}  ·  {}'.format(mes_day,source_day,label))
    def saved_order():
        plate,companies=source(source_day,number)
        return plate,source_order(companies,'지후니우스 {} · {}'.format(source_day,label))

    diag.add('MES {} · 지후니우스 {} · 왼쪽 {} · 오른쪽 {}'.format(mes_day,source_day,box(initial.left[0]),box(initial.right[0])))
    diag.set_phase('지후니우스 저장 자료')
    original=saved_order()
    goal=original[1]
    if not goal:
        raise RuntimeError('지후니우스에 저장된 업체가 없습니다.')

    def refresh():
        p=Page(snap())
        if p.date_stamp!=initial.date_stamp or p.handles!=initial.handles:
            raise RuntimeError('MES 세척일보의 생산일이나 표가 바뀌었습니다.')
        return p

    def span(grid):
        indices=[i for i,r in enumerate(grid.rows) if r.rect]
        if not indices:raise RuntimeError('표에 보이는 행이 없습니다.')
        return indices[0],indices[-1]

    # 다른 판의 선택 플래그나 행 순번을 판 번호로 사용하지 않는다.
    diag.add('저장 순서 {}곳'.format(len(goal)))
    diag.set_phase('판 번호 선택')
    history={}
    seen_rows={}
    left_size=None
    def plate_list(p):
        nonlocal left_size
        g=p.grid(LEFT)
        if left_size is None:left_size=len(g.rows)
        if len(g.rows)!=left_size:
            raise RuntimeError('작업 중 MES의 판 목록이 바뀌었습니다.')
        filled=[]
        for i,r in enumerate(g.rows):
            old=seen_rows.get(i)
            if r.data is not None:
                if old and old!=r.data:
                    raise RuntimeError('MES의 판 번호 또는 건수가 바뀌었습니다. 다시 조회해 주세요.')
                seen_rows[i]=r.data
            filled.append(r if r.data is not None else r._replace(data=old))
        return g._replace(rows=tuple(filled))

    for _ in range(70):
        try:
            left=plate_list(refresh())
            missing=next((i for i,r in enumerate(left.rows) if r.data is None),None)
            if missing is not None:
                seek=missing
            else:
                idx=index_of_plate(left,number)
                wanted=left.rows[idx]
                if wanted.rect:
                    expected_count=count(wanted.data[1])
                    jobs=count(wanted.data[3])
                    if not expected_count:raise RuntimeError('MES {}에 업체가 없습니다.'.format(label))
                    if min(wanted.rect[2:])<10:raise RuntimeError('세척 번호 칸이 너무 작습니다.')
                    guard()
                    if inspect_only:
                        diag.add('읽기 전용 · 현재 표시된 {} 확인'.format(label))
                        break
                    api.click_handle(left.handle,selection=wanted.rect)
                    diag.add('왼쪽 {} · {}곳 {}건 · 클릭 {}'.format(label,expected_count,jobs,wanted.rect))
                    break
                seek=idx
            if inspect_only:raise RuntimeError('MES 왼쪽에 확인할 판 번호가 보이도록 선택해 주세요.')
            a,b=span(left)
            step=(a,b,seek)
            if history.get(step)==1:
                history[step]=2
                pause(.14)
                continue
            if a<=seek<=b or step in history:
                raise RuntimeError('왼쪽 판 목록에서 {} 번호가 보이도록 창을 넓혀 주세요.'.format(label))
            guard()
            api.scroll_grid(left.handle,1 if seek<a else -1)
            history[step]=1
            pause(.055)
        except FocusLost:
            recover()
            history.clear()
    else:raise RuntimeError('지정한 세척 번호를 화면에 표시하지 못했습니다.')

    pointer.grid=initial.handles[1]
    emit('{} 선택 · 양쪽 업체 확인 중…'.format(label))

    evidence=None
    def screen_row(grid):
        if not hasattr(api,'active_row'):return None
        try:return api.active_row(grid)
        except (OSError,AttributeError,ValueError):
            return None

    def read():
        nonlocal evidence
        while True:
            try:
                p=refresh()
                l=plate_list(p)
                j=index_of_plate(l,number)
                if j!=idx or l.rows[j].data!=wanted.data or not l.rows[j].rect:
                    raise RuntimeError('왼쪽 {}의 위치나 건수가 바뀌었습니다.'.format(label))
                g=p.grid(RIGHT)
                actual_jobs=sum(count(line.data[2]) for line in g.rows)
                names=tuple(source_key(r.data[0]) for r in g.rows)
                observed=screen_row(l)
                guard()
                break
            except FocusLost:recover()
        def numbers(which):
            return ','.join(plate_id(l.rows[k].data[0]) for k in sorted(which)) or '-'
        diag.add('왼쪽 화면 {} · 선택 {} · 초점 {} / 오른쪽 {}곳 {}건 · 이름 일치 {} · MES만 {} · 지후니우스만 {} · 중복 {}'.format(
            numbers([observed]) if observed is not None else '-',numbers(marks(l,2)),numbers(marks(l,4)),
            len(names),actual_jobs,len(set(names)&set(goal)),len(set(names)-set(goal)),len(set(goal)-set(names)),len(names)-len(set(names))))
        if len(g.rows)!=expected_count or actual_jobs!=jobs:
            raise RuntimeError('{}은 {}곳 {}건인데 오른쪽에는 {}곳 {}건이 표시됩니다.'.format(
                label,expected_count,jobs,len(g.rows),actual_jobs))
        checked_names(g,goal)
        evidence=plate_evidence(l,j,observed)
        return g


    def contents(g):
        return tuple(r.data for r in g.rows)

    # 표를 새로 읽은 직후에는 방금 확인한 내용을 다음 동작의 출발점으로 사용한다.
    # 포커스가 돌아왔거나 스크롤했거나 소스 조회가 길어지면 무조건 다시 읽는다.
    last=None
    last_time=0
    last_epoch=-1
    def remember(g):
        nonlocal last,last_time,last_epoch
        last=g
        last_time=time.monotonic()
        last_epoch=recoveries
        return g

    diag.set_phase('판 표시와 업체 대조')
    stable=None
    for delay in (.055,.045,.085,.15,.26,.40,.60):
        pause(delay)
        try:
            grid=read()
            names=checked_names(grid,goal)
        except RuntimeError:
            stable=None
            if delay==.60:raise
            continue
        if evidence=='고유 집계' and stable!=contents(grid):
            stable=contents(grid)
            if delay==.60:raise RuntimeError('업체 목록이 아직 바뀌고 있어요. 판이 안정되면 다시 실행해 주세요.')
            continue
        remember(grid)
        break

    plan=moves_for(names,goal)
    diag.add('판 확인 {} · 계획 {}회 · 목표 위치 {}'.format(evidence,len(plan),[goal.index(n)+1 for n in names]))
    if inspect_only:
        if saved_order()!=original or contents(read())!=contents(grid):
            raise RuntimeError('확인 도중 순서가 바뀌었습니다. 변경한 내용은 없습니다.')
        positions=[str(i) for i,(a,b) in enumerate(zip(names,goal),1) if a!=b]
        diff='순서 다름 · 다른 행 '+', '.join(positions) if positions else '순서 일치'
        return '{} · 업체 {}곳 · {}건\n{}\n읽기 전용 · 이동 및 저장 없음'.format(label,len(names),jobs,diff)
    expected=contents(grid)
    confirmed=0
    pending=False

    def verify_source():
        if saved_order()!=original:
            raise RuntimeError('작업 중 지후니우스 저장 순서가 바뀌었습니다.')

    def verified(allow_recent=False):
        if allow_recent and last is not None and last_epoch==recoveries and time.monotonic()-last_time<.14:
            guard()
            g=last
        else:
            g=remember(read())
        if contents(g)!=expected:
            raise RuntimeError('작업 중 MES 업체 목록이 바뀌었습니다.')
        return g

    def aim(g,i,fraction,select=False):
        rect=g.rows[i].rect
        if not rect or min(rect[2:])<10:
            raise RuntimeError('업체 이름 칸을 화면에서 확인할 수 없습니다.')
        x,y,w,h=rect
        # 같은 업체 칸의 서로 다른 지점을 써서 더블클릭 대기를 피한다.
        return (x+(w//4 if select and w>=76 else w//2),y+int(h*fraction))

    def check_points(cell,*points):
        guard()
        api.verify(pointer.grid)
        pointer.press_cell=cell
        pointer.press_bounds=pointer.grid_bounds() if hasattr(pointer,'grid_bounds') else None
        target=points[0]
        # 마우스를 누르기 전만 재확인한다. 선택이나 드래그 자체는 반복하지 않는다.
        for attempt,delay in enumerate((0,.016,.04,.08)):
            if delay:pause(delay)
            guard()
            api.verify(pointer.grid)
            if pointer.press_bounds is not None and pointer.grid_bounds()!=pointer.press_bounds:
                raise RuntimeError('업체 선택 중 MES 표 위치가 바뀌었습니다.')
            actual=None
            covered=any(pointer.window_at(p)!=pointer.grid for p in points)
            if not covered:
                actual=pointer.move(target)
                guard()
                if in_start_cell(actual,target,cell):
                    covered=any(pointer.window_at(p)!=pointer.grid for p in (actual,)+points)
                    if not covered:
                        if attempt or actual!=target:
                            diag.add('업체 칸 확인 · 목표 {} · 실제 {} · 재확인 {}회'.format(target,actual,attempt))
                        return
            reason='다른 창이 MES 업체 칸을 가렸습니다.' if covered else '마우스가 업체 칸에 도달하지 못했습니다.'
            if attempt in (0,3):
                diag.add('{} 목표 {} · 실제 {} · 재확인 {}회'.format(reason,target,actual,attempt))
        guard()
        raise RuntimeError(reason)

    def show_move(start,end):
        pages=set()
        for _ in range(len(goal)+2):
            g=verified(not pages)
            low,high=span(g)
            if g.rows[start].rect:
                dest=max(low,min(end,high))
                if dest!=start and g.rows[dest].rect:return g,dest
            if (low,high) in pages:
                pause(.09)
                g=verified()
                if span(g)==(low,high):break
                continue
            pages.add((low,high))
            direction=1 if start<low or (start==low and end<low) else -1
            guard()
            api.scroll_grid(g.handle,direction)
            pause(.055)
        raise RuntimeError('옮길 두 업체가 보이도록 오른쪽 표를 조금 넓혀 주세요.')

    def selected(g,i,after_click=False):
        sel,focused=marks(g,2),marks(g,4)
        # 첫 선택 전에는 불분명한 선택을 직접 클릭으로 정리한다.
        if not after_click and sel|focused!={i}:return False
        screen=screen_row(g)
        if after_click:
            diag.add('오른쪽 {}행 · 화면 {} · 선택 {} · 초점 {}'.format(i+1,screen+1 if screen is not None else '-',
                sorted(k+1 for k in sel),sorted(k+1 for k in focused)))
        if screen is not None:
            if screen!=i:return False
            if sel|focused=={i}:return True
            return after_click and not any(r.row_mark&2 for k,r in enumerate(g.rows) if k!=i)
        return sel|focused=={i}

    def perform(start,end):
        nonlocal pending
        verify_source()
        diag.set_phase('업체 선택 전 확인')
        g,dest=show_move(start,end)
        pos=aim(g,start,.5)
        if not selected(g,start):
            select_at=aim(g,start,.5,True)
            check_points(g.rows[start].rect,select_at)
            diag.set_phase('업체 선택')
            pointer.click(select_at)
            for delay in (.018,.05,.12,.2):
                pause(delay)
                g=verified()
                if selected(g,start,True):break
            if not selected(g,start,True) or aim(g,start,.5)!=pos:
                marked=[j+1 for j,r in enumerate(g.rows) if (r.row_mark|r.cell_mark|r.other_mark)&6]
                raise RuntimeError('오른쪽 {}행만 선택할 수 없습니다. 현재 표시된 행 {}.'.format(start+1,marked))
        landing=aim(g,dest,.25 if dest<start else .75)
        check_points(g.rows[start].rect,pos,landing)
        after=list(expected)
        after.insert(dest,after.pop(start))
        after=tuple(after)
        emit('{}  ·  {}번째 업체를 {}번째로 이동 중…'.format(label,start+1,dest+1))
        guard()
        diag.set_phase('드래그')
        diag.add('이동 {}행 → {}행'.format(start+1,dest+1))
        pointer.drag_cells=(g.rows[start].rect,g.rows[dest].rect)
        pointer.trace=''
        before_press=getattr(pointer,'presses',None)
        drop_error=None
        pending=True
        try:
            pointer.drag(pos,landing)
        except FocusLost:
            # Pointer.hold에서 누르기 직전에 확인한 경우에만 재시도한다.
            pending=False
            raise
        except DropInterrupted:
            # 이미 마우스를 누른 경우엔 적용 여부만 확인한다.
            recover()
        except (OSError,RuntimeError) as exc:
            if before_press is not None and before_press==pointer.presses:
                pending=False
                raise
            if getattr(pointer,'holding',False):
                raise
            drop_error=exc
            diag.add('놓기 중 예외 · '+type(exc).__name__)
        finally:
            if pointer.trace:diag.add(pointer.trace)
        diag.drags+=1
        diag.set_phase('드래그 반영 확인')
        previous_result=None
        last_bad=None
        for delay in (.035,.055,.09,.16,.26,.47,.8):
            pause(delay)
            try:new_grid=read()
            except RuntimeError as error:
                if delay==.8:raise
                last_bad=error
                previous_result=None
                continue
            last_bad=None
            active=contents(new_grid)
            if active==after:
                if drop_error is not None and previous_result!=active and delay!=.8:
                    previous_result=active
                    continue
                diag.accepted+=1
                remember(new_grid)
                pending=False
                return dest,after
            if active!=expected:
                if previous_result!=active and delay!=.8:
                    previous_result=active
                    continue
                diag.add('예상과 다른 순서 · 현재 행의 목표 위치 {}'.format([goal.index(source_key(r[0]))+1 for r in active]))
                where=active.index(expected[start])+1 if expected[start] in active else None
                if where:
                    pending=False
                    raise RuntimeError('목표는 {}행이고 현재 {}행으로 확인돼 추가 이동을 멈췄습니다.'.format(dest+1,where))
                raise RuntimeError('MES의 이동 결과가 예상과 달라 추가 이동을 멈췄습니다.')
            previous_result=active
        if last_bad:raise last_bad
        pending=False
        reason=(str(drop_error)+'\n') if drop_error is not None else ''
        raise RuntimeError(reason+'MES를 다시 확인한 결과 이번 이동 전과 같은 순서입니다. 중복 드래그는 하지 않았습니다.')

    try:
        for start,end in plan:
            while start!=end:
                try:
                    start,expected=perform(start,end)
                except FocusLost:
                    if pending:raise RuntimeError('마지막 이동 결과를 확인해 주세요.')
                    recover()
                    continue
                confirmed+=1
        diag.set_phase('최종 순서')
        verify_source()
        if checked_names(verified(),goal)!=goal:
            raise RuntimeError('최종 순서가 지후니우스와 다릅니다.')

    except Exception as exc:
        if pending or confirmed:
            detail=' 마지막 이동은 확인하지 못했습니다.' if pending else ''
            failure=SplitCompanyError if isinstance(exc,SplitCompanyError) else RuntimeError
            raise failure('{}\n이동 {}회 확인. 이미 이동한 내용은 MES에 저장됩니다.{}'.format(
                exc,confirmed,detail)) from exc
        raise
    diag.add('완료 · 목표 순서와 전체 일치')
    result='{} · 업체 {}곳 · {}'.format(label,len(goal),'이동 {}회 완료'.format(confirmed) if confirmed else '이미 같은 순서')
    emit(result)
    return result+'\nMES {}  /  지후니우스 {}'.format(mes_day,source_day)


class ReaderCache:
    """프로그램이 열려 있는 동안 판독기만 재사용. 판과 날짜, 업체 목록은 매번 새로 읽는다."""
    def __init__(self):
        self.reader=None
        self.lock=threading.Lock()
        self.closed=False

    def warm(self):
        try:self.get()
        except Exception:pass

    def get(self):
        with self.lock:
            if self.closed:raise RuntimeError('프로그램이 종료 중입니다.')
            if self.reader and self.reader.process.poll() is not None:self._reset()
            if self.reader is None:self.reader=WashReader()
            self.reader.restrict_tables((0,0))
            return self.reader

    def _reset(self):
        reader,self.reader=self.reader,None
        if reader:
            try:reader.close()
            except Exception:pass

    def discard(self):
        with self.lock:self._reset()

    def close(self):
        with self.lock:
            self.closed=True
            self._reset()



def run_order(number, day, stop, emit, pool=None, target=None, diag=None, inspect_only=False):
    diag=diag or RunReport()
    diag.set_phase('ROOT MES 찾기')
    targets=visible_windows()
    diag.add('ROOT MES 창 {}개'.format(len(targets)))
    if len(targets)!=1:
        raise RuntimeError('ROOT MES 창을 하나만 열고 작업지시관리 탭을 열어 주세요.')
    if target and (targets[0]['pid'],targets[0]['handle'])!=(target['pid'],target['handle']):
        raise RuntimeError('실행을 누른 뒤 ROOT MES 창이 바뀌었습니다.')
    api=WindowsClicks(targets[0])
    api.stop=stop
    pointer=Pointer(api)
    pointer.stop=stop
    reader=None
    try:
        diag.set_phase('화면 판독기 준비')
        reader=pool.get() if pool else WashReader()
        def capture():
            return reader.capture(dict(api.target,mode='full'),'세척일보',stop)
        if hasattr(reader,"restrict_tables"):capture.restrict_tables=reader.restrict_tables
        try:
            return synchronize(number,day,api,pointer,capture,read_source,stop,emit,diag,inspect_only)
        except Exception:
            if pool:pool.discard()
            raise
    finally:
        if pointer.holding:
            try:pointer.drop()
            except Exception:pass
        if not inspect_only and api.u.GetForegroundWindow()==api.target['handle']:
            pointer.restore()
        if reader and pool is None:
            try:reader.close()
            except Exception:pass


SEQUENCES=tuple('{:02d}'.format(i) for i in range(1,31))+('O',)


def sequence_index(value):
    key=plate_id(value)
    return 30 if key=='O' else int(key)-1


class SequenceDrag:
    """세척순번 입력칸 세로 움직임만 순번 변경으로 해석한다. 가로 선택과 펼침은 Tk가 처리."""
    def __init__(self,field,variable):
        self.field,self.variable=field,variable
        self.reset()
        field.bind('<ButtonPress-1>',self.press)
        field.bind('<B1-Motion>',self.motion)
        field.bind('<ButtonRelease-1>',self.release)
        field.bind('<FocusOut>',self.reset)
        field.bind('<Escape>',self.cancel)

    def reset(self,event=None):
        self.origin=None
        self.direction=None

    def press(self,event):
        self.reset()
        if self.field.instate(('disabled',)):return
        if not str(self.field.identify(event.x,event.y)).endswith('textarea'):return
        self.original=self.variable.get()
        try:self.index=sequence_index(self.original)
        except RuntimeError:self.index=0
        self.step=max(8,round(self.field.winfo_fpixels('0.1i')))
        self.origin=(event.x_root,event.y_root)

    def motion(self,event):
        if self.origin is None:return
        dx=event.x_root-self.origin[0]
        dy=event.y_root-self.origin[1]
        if self.direction is None:
            if max(abs(dx),abs(dy))<max(4,self.step//2):return
            self.direction='select' if abs(dx)>abs(dy) else 'drag'
        if self.direction=='select':return
        steps=(abs(dy)+self.step//2)//self.step
        offset=steps if dy>=0 else -steps
        choice=SEQUENCES[max(0,min(len(SEQUENCES)-1,self.index+offset))]
        if choice!=self.variable.get():self.variable.set(choice)
        self.field.selection_range(0,'end')
        return 'break'

    def release(self,event):
        if self.origin is None:return
        moved=self.direction
        self.reset()
        if moved!='select':
            self.field.selection_range(0,'end')
            self.field.icursor('end')

    def cancel(self,event):
        if self.origin is not None and self.direction=='drag':
            self.variable.set(self.original)
            self.reset()
            self.field.selection_range(0,'end')
            return 'break'
