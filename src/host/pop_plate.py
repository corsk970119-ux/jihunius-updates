"""새 현장관리 화면. 대상은 선택 바로 오른쪽의 세척 번호로만 정한다."""
import re

WASH_HEADERS = ('세척', '세척판', '세척순서', '세척번호', '세척순번', '세척차수', '세척판번호', '세척No')


def code(value):
    value = str(value or '').strip()
    if value in ('O', 'o', '완료'):
        return 'O'
    if re.fullmatch(r'[0-9]{1,2}', value) and 1 <= int(value) <= 30:
        return '%02d' % int(value)
    return None


def sequence_text(sequence):
    return 'O' if sequence == 'O' else str(int(sequence))


def neighbor(pop, headers):
    shown = [h for h in headers if not h.get('offscreen') and min(pop.bounds(h)[2:]) > 0]
    choices = [h for h in shown if h.get('name') == '선택']
    if len(choices) != 1:
        raise RuntimeError('POP 선택 열을 확인할 수 없습니다.')
    x,y,w,h = pop.bounds(choices[0])
    right = [c for c in shown if abs(pop.bounds(c)[0]-x-w) <= 4 and abs(pop.bounds(c)[1]-y) <= 3]
    if len(right) != 1:
        raise RuntimeError('선택 오른쪽 열이 가려졌거나 중복됩니다.')
    return right[0]


def plate_column(pop, report, view):
    table,headers,rows,children = pop.pop_grid(report)
    header = neighbor(pop, headers)
    name = header.get('name','').strip()
    if name.replace(' ','') not in WASH_HEADERS:
        raise RuntimeError('선택 바로 옆 열이 세척 번호인지 확인하지 못했습니다.')
    x,_,width,_ = pop.bounds(header)
    index = None
    for key in view['visible']:
        row = rows[int(key)-1]
        cells = [c for c in children[row['id']] if c.get('role') == 29]
        matches = [j for j,c in enumerate(cells) if not c.get('offscreen') and
                   abs(pop.bounds(c)[0]-x) <= 3 and abs(pop.bounds(c)[2]-width) <= 3]
        if len(matches) != 1 or (index is not None and index != matches[0]):
            raise RuntimeError('POP 세척 열과 실제 칸의 위치가 다릅니다.')
        index = matches[0]
    if index is None:
        raise RuntimeError('세척 번호가 있는 POP 행이 보이지 않습니다.')
    for i,row in enumerate(rows):
        if index >= len(view['raw'][i]):
            raise RuntimeError('세척 번호 칸이 누락되었습니다.')
        if row.get('cells_omitted'):
            continue
        cell = [c for c in children[row['id']] if c.get('role') == 29][index]
        cn = cell.get('name','').strip()
        if cn and cn != name and not re.fullmatch(re.escape(name)+r'\s+(?:row|행)\s*\d+',cn,re.I):
            raise RuntimeError('POP 세척 번호의 칸 이름이 바뀌었습니다.')
    return index


def query_node(pop, report):
    table,headers,_,_ = pop.pop_grid(report)
    if neighbor(pop, headers).get('name','').replace(' ','') not in WASH_HEADERS:
        raise RuntimeError('새 POP의 세척 번호 열을 확인해 주세요.')
    x,y,w,h = pop.bounds(pop.field_node(report, '세척순서', 42))
    project = pop.bounds(pop.field_node(report, '프로젝트No', 42))
    if project[0]+project[2] > x or abs(project[1]-y) > h/2:
        raise RuntimeError('POP 프로젝트No와 세척순서 위치가 다릅니다.')
    candidates = []
    for e in pop.nodes(report):
        if e.get('parent') != -1 or e.get('role') != 43 or e.get('offscreen'):
            continue
        if not (e.get('enabled') and e.get('state_known')):
            continue
        if e.get('name','').strip().replace(' ','') not in ('','조회','조회(F)','simpleButton1'):
            continue
        bx,by,bw,bh = pop.bounds(e)
        if (bw > 0 and bh > 0 and 0 <= bx-x-w <= h*2 and abs(by+bh/2-y-h/2) <= h/2
                and by+bh <= pop.bounds(table)[1]):
            candidates.append(e)
    if len(candidates) != 1:
        raise RuntimeError('POP 세척순서 오른쪽 조회 버튼을 구분하지 못했습니다.')
    return candidates[0]


def collect(pop, target, report, actual, api, capture, stop, emit):
    coverage = pop.collect_pop(target, report, actual, api, capture, stop, emit)
    if not coverage['rows']:
        raise RuntimeError('조회된 POP 목록이 비어 있어 저장하지 않았습니다.')
    index = plate_column(pop,report,coverage['current_view'])
    if index in coverage['columns'].values():
        raise RuntimeError('POP 세척 번호 열이 다른 열과 겹칩니다.')
    for key,values in zip(coverage['keys'],coverage['raw']):
        coverage['rows'][key]['세척']=values[index].strip()
    coverage['plate_index']=index
    return coverage


def binding(pop, report, api):
    handle=query_node(pop,report)['handle']
    api.verify(handle)
    r=api.rect(handle)
    return {'handle':handle,'class':api.text(handle,True),'text':api.text(handle),
            'size':[r.right-r.left,r.bottom-r.top],'purpose':'query'}



def match_plate(rows,sequence,allow_empty=False):
    found={'matched':[], 'already_selected':[]}
    for key,row in rows.items():
        mark=row['선택']
        if mark not in ('선택','선택안됨'):
            raise RuntimeError('POP {}행의 체크 상태를 확인하지 못했습니다.'.format(key))
        if code(row['세척'])!=sequence:
            if mark=='선택':
                raise RuntimeError('POP {}행에 다른 번호 또는 빈 번호가 체크돼 있어 저장하지 않았습니다.'.format(key))
            continue
        # 행마다 독립적으로 처리한다. 같은 프로젝트가 여러 행에 있어도 판 번호만 기준이다.
        group='already_selected' if mark=='선택' else 'matched'
        found[group].append({'project':row['프로젝트No'],'pop':dict(row,row=key)})
    if not allow_empty and not any(found.values()):
        raise RuntimeError('POP에서 선택 오른쪽의 세척 번호가 {}인 행이 없습니다. 저장하지 않았습니다.'.format(sequence))
    return found


class GridInput:
    """모든 행이 보일 때 스크롤 막대가 없어도 기존의 전체 체크 검증은 그대로 수행한다."""
    def __init__(self,api):
        self.api=api

    def __getattr__(self,name):
        return getattr(self.api,name)

    def scroll_result_grid(self,view,direction,stop):
        visible=set(view['visible'])
        if set(view['keys'])==visible:return
        if view['keys'][0 if direction==1 else -1] in visible:return
        self.api.scroll_result_grid(view,direction,stop)


def verified_view(pop,report,coverage,targets):
    view=pop.pop_view(report)
    if (view['handle']!=coverage['handle'] or view['keys']!=coverage['keys'] or
            plate_column(pop,report,view)!=coverage['plate_index'] or
            [h.get('name','') for h in pop.pop_grid(report)[1]]!=coverage['headers']):
        raise RuntimeError('POP 표 또는 세척순서 열이 달라져 저장하지 않았습니다.')
    select=coverage['columns']['선택']
    for key,old,new in zip(view['keys'],coverage['raw'],view['raw']):
        wanted=list(old)
        if key in targets:wanted[select]='선택'
        if new!=wanted:
            raise RuntimeError('POP {}행의 내용 또는 체크가 달라져 저장하지 않았습니다.'.format(key))


def check_plate(pop,target,sequence,api,capture,stop,emit,initial_report):
    sequence=code(sequence)
    if not sequence:raise RuntimeError('세척순번을 확인해 주세요.')
    def guard(delay=0):
        if stop.wait(delay):raise pop.Stopped('사용자 중지')
    guard()
    current=pop.read_conditions(initial_report)
    if not current['worker']:raise RuntimeError('POP 작업자가 비어 있습니다.')
    expected=dict(current,sequence=sequence)
    pop.validate_conditions(initial_report,expected,check_sequence=False)
    query_node(pop,initial_report)
    # 조회로 사람의 다른 체크를 지우지 않는다. 검사일과 작업자는 호출자가 이미 적용했다.
    before=capture(dict(target,mode='pop_full'),'POP 조회 전 체크 상태',stop)
    pop.validate_conditions(before,current)
    if pop.pop_grid(before)[2]:
        original=collect(pop,target,before,current,api,capture,stop,emit)
        match_plate(original['rows'],sequence,allow_empty=True)
    if current['sequence'] and code(current['sequence'])!=sequence:
        raise RuntimeError('POP 위쪽 세척순서에 다른 번호가 있습니다. 그 칸을 비운 뒤 다시 실행해 주세요.')
    button=binding(pop,before,api)
    guard()
    api.query_click(button)
    emit('log','POP 조회 · 선택 바로 오른쪽의 세척 번호 확인 중')
    guard(.65)
    def read():
        guard()
        report=capture(dict(target,mode='pop_full'),'POP 조회 후 전체 목록 1회 판독',stop)
        return collect(pop,target,report,current,api,capture,stop,emit)
    # 빈 화면→조회 목록 전환 및 다시 그리는 동안의 중간 행은 확정하지 않는다.
    previous=None
    for attempt in range(5):
        try:
            coverage=pop.read_settled(read,stop,tries=2)
        except pop.Stopped:raise
        except RuntimeError:
            if attempt==4:raise
            previous=None
        else:
            signature=(coverage['handle'],coverage['headers'],coverage['raw'])
            if signature==previous:break
            previous=signature
        guard(.18+.1*attempt)
    else:raise RuntimeError('조회한 POP 목록이 계속 바뀌어 체크하지 않았습니다.')
    matching=match_plate(coverage['rows'],sequence)
    if any(not coverage['enabled'].get(str(p['pop']['row'])) for p in matching['matched']):
        raise RuntimeError('체크할 수 없는 POP 대상이 있어 시작하지 않았습니다.')
    targets={str(p['pop']['row']) for group in matching.values() for p in group}
    result=dict(conditions=expected,coverage=coverage,matching=matching,check_status='in_progress',
                target_count=len(targets),save_status='not_started',save_performed=False)
    emit('result',result)
    emit('log','POP 세척순번 {} · {}행을 확인합니다.'.format(sequence,len(targets)))
    checks=pop.check_matched(target,current,coverage,matching['matched'],GridInput(api),capture,stop,emit)
    guard()
    final=coverage['final_report']
    verified_view(pop,final,coverage,targets)
    pop.validate_conditions(final,current)
    guard()
    emit('log','POP {}건 체크 확인 · 상단 세척순서 확인 중'.format(len(targets)))
    fresh=set_sequence(pop,target,expected,api,capture,stop,emit,final)
    guard()
    # 번호 입력으로 체크가 풀리거나 조회 결과가 달라진 경우 성공으로 표시하지 않는다.
    verified_view(pop,fresh,coverage,targets)
    coverage['final_report']=fresh
    result.update(checks_performed=bool(checks),verified_checks=checks,check_status='verified',
                  sequence_verified=True)
    emit('log','POP {}건 체크 · 세척순서 {} 확인 · 저장 안 함'.format(len(targets),sequence_text(sequence)))
    return result
