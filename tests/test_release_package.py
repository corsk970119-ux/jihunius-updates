"""Production package uses the managed updater and preserves the prior engines."""
import ast,base64,hashlib,re,sys,tempfile,unittest,zlib
from pathlib import Path
from unittest.mock import Mock,patch
from types import SimpleNamespace
from test_host_stability import load_app
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'releases/jihunius/2026.11.03.10'
sys.path.insert(0,str(ROOT/'tools'))
from embed_companions import companion_source


class NormalizeColors(ast.NodeTransformer):
 def visit_Constant(self,node):
  if isinstance(node.value,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',node.value):
   node.value='#COLOR'
  return node


class NormalizeCalendarColors(NormalizeColors):
 def visit_ClassDef(self,node):
  if node.name=='DatePicker':
   for method in node.body:
    if isinstance(method,ast.FunctionDef) and method.name=='draw':
     for call in ast.walk(method):
      if isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and call.func.attr=='Button':
       for kw in call.keywords:
        if kw.arg=='fg':kw.value=ast.Constant(value='APPROVED_CALENDAR_FOREGROUND')
  return self.generic_visit(node)


def assignments(path):
 result={}
 for n in ast.parse(path.read_text()).body:
  if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name):
   try:result[n.targets[0].id]=ast.literal_eval(n.value)
   except (ValueError,TypeError):pass
 return result

# Approved 2026-11-10 (사용자 "수정사항 전부 반영"): read-only screen reader limits only (35→80초).
# Approved 2026-11-11 (사용자 "기존 방식으로 안전한 방식으로 사용하자"): 읽는 방법은 그대로 두고
# 기다리는 시간만 늘림 — 판독기 80→300초·4만→12만 항목, 파이썬 대기 95→330초.
APPROVED_READER_LIMITS=(
 ('count>=120000 || clock.Elapsed.TotalSeconds>=300','count>=15000 || clock.Elapsed.TotalSeconds>=35'),
 ('deadline = time.monotonic()+330','deadline = time.monotonic()+45'),
 ("else '330초 제한 시간'","else '45초 제한 시간'"))

# Approved 2026-11-11: large-list reading/check-settling (see the comment at the comparison below).
LARGE_LIST_FUNCTIONS={'pop_view','collect_pop','check_matched','pop_steps','summary_values','read_settled',
                      'describe_cover'}  # describe_cover: 오류 기록용 글만 만듦(입력 없음)
LARGE_LIST_ADDITIONS={'SummaryUnavailable','TRANSIENT_VIEW_ERRORS','CHECK_SETTLE_SECONDS','LARGE_LIST_SUMMARY_READING'}

# Approved 2026-12-04 (사용자 "지후니우스 메인 가로범위 지금보다 더 작게 설정할 수 있게"): 메인 창을 예전 최소 폭(1000)보다
# 좁힐 수 있게 되면서, STL찾기의 기간 안내 글("시작·종료 날짜 모두 포함")이 줄 끝에서 잘리지 않게 창이 좁으면 기간 줄 아래로
# 내린다. 글자 자리만 옮기며 검색·기간 계산·버튼 동작은 그대로다. 아래 글자 바꿈으로 예전 배치로 되돌린 뒤 나머지를 그대로
# 비교하고, 자리를 옮기는 함수(place_period_hint) 하나만 비교에서 뺀다. 자리 옮김은 tests/test_main_layout.py가 확인한다.
APPROVED_STL_PERIOD_HINT=(
 ('options.grid(row=4, column=0, sticky="w", pady=(6, 0))','options.grid(row=3, column=0, sticky="w", pady=(6, 0))'),
 ('''        self.period_row = period_row
        self.period_hint = ttk.Label(settings, text="  시작·종료 날짜 모두 포함", style="STL.Caption.TLabel")
        self.period_hint.pack(in_=period_row, side="left")
        self.period_hint_inline = True
        period_row.bind("<Configure>", self.place_period_hint, add="+")
''','''        ttk.Label(period_row, text="  시작·종료 날짜 모두 포함", style="STL.Caption.TLabel").pack(side="left")
'''))

def approved_stl_period_hint(text):
 for new,old in APPROVED_STL_PERIOD_HINT:
  if text.count(new)!=1:raise AssertionError('STL 기간 안내 자리가 승인된 모양과 다릅니다: '+new.strip()[:60])
  text=text.replace(new,old)
 return text

# Approved 2026-12-04 (사용자: "세척일보에 이제 1차tc 2차tc 기능을 넣어야함 … 10분 알람 타이머", "배포까지 해놔줘"):
# 세척일보의 1차·2차 TC. 기존 정의에는 걸어 두는 줄만 더했고(아래 이름들), 나머지는 전부 새 정의다.
# - 새 함수(모듈): TC 상태 계산·버튼 글자·알림 글·알림창 띄우기·소리. 새 메서드(App): 버튼·색·시계·알림·창 넓히기.
# - 기존 정의에 더한 것: App.__init__ 의 self.start_tc(), make_card 의 self.add_tc_button(pid), paint_card 의
#   self.paint_tc(card,p), apply_op 의 `elif kind == 'tc'` 갈래, describe_operation 의 이름표 한 칸('tc').
# 투입·포장완료·칸 편집·저장·되돌리기 등 기존 동작은 그대로 기준본에 고정돼 있다. 새 동작은 tests/test_wash_tc.py가 확인한다.
# Approved 2026-12-08 (사용자: "tc들어간 판은 표시가 됐으면 … 5번판 tc몇분 혹은 건조몇분 이런식으로 판추가,완료판 위에",
# "호기 알람처럼 카톡알람처럼 뜨는건 없어도 될듯 이거 보면 되니까"): 판 추가 버튼 위의 TC 현황 줄 — 새 함수 tc_strip_items ·
# 새 메서드 paint_tc_strip(tick_tc 가 부름) · fit_tc_strip(좁은 창에서 글자 줄이기) · show_tc_plate(칸을 누르면 그 판을
# 판 목록 가운데로 — "알람 누르면 그 판이 중심에 있게 위치 이동하는 기능도 추가하자"). 10분 알림창(tc_alarm_text · show_tc_alarm · dismiss_tc_alarm)은 없앴다.
# 둘 다 TC의 정의 안에서만 바뀌었고 기존 정의는 건드리지 않았다.
WASH_TC_FUNCTIONS={'tc_stage','tc_button_text','monitor_work_area','show_toast_noactivate','tc_alarm_sound','this_pc','tc_strip_items'}
WASH_TC_METHODS={'start_tc','add_tc_button','paint_tc','press_tc','tick_tc','widen_for_tc',
                 'check_tc_next','show_tc_next','close_tc_next','paint_tc_strip','fit_tc_strip','show_tc_plate'}   # 뒤의 셋: 1차TC 2시간 뒤 '판 추가 투입' 팝업(2026-12-04 요청)
WASH_TC_HOOKS={'start_tc','add_tc_button','paint_tc'}

def approved_reader_limits(text):
 for new,old in APPROVED_READER_LIMITS:
  text=text.replace(new,old)
 return text

class PrivatePackageTests(unittest.TestCase):
 def test_automation_and_conversion_payloads_unchanged(self):
  before=assignments(BASE/'app.pyw');after=assignments(ROOT/'apps/jihunius/app.pyw')
  keys=[k for k in before if (k.endswith('_SOURCE') or k.startswith('WASH_')) and isinstance(before[k],(str,bytes))]
  self.assertIn('WASH_MES_SOURCE',keys);self.assertIn('WASH_POP_SOURCE',keys)
  self.assertIn('STL_FINDER_SOURCE',keys)
  self.assertEqual(before['CARD_MODIFIER_BYTES'],after['CARD_MODIFIER_BYTES'])
  for k in keys:
   if k=='WASH_POP_SOURCE':
    # Only the completion-dialog reader/wait was intentionally changed.
    # check_capture: same conditions, clearer message when the reader limit is reached.
    allowed={'save_dialog_messages','save_dialog_button','save_checked_pop','check_capture'}
    # Approved 2026-11-11 (사용자 "세척완료 … 앞으로 같은 문제가 발생하지 않게 보완해줘", 현장 오류 기록:
    # 80초 읽기 한도·체크 미반영·체크 칸 가려짐): 화면 밖 행은 요약값으로 읽고, 체크 반영을 기다리며,
    # 일시적 판독 어긋남은 다시 읽는다. 클릭 대상·횟수 기준과 저장 전 검증은 그대로이며
    # tests/test_wash_large_list.py가 예전 구현과의 동등성(짧은 목록)과 새 동작을 검증한다.
    allowed|=LARGE_LIST_FUNCTIONS
    old=ast.parse(before[k]);new=ast.parse(approved_reader_limits(after[k]))
    for tree in (old,new):
     tree.body=[n for n in tree.body if not (isinstance(n,ast.FunctionDef) and n.name in allowed)]
     tree.body=[n for n in tree.body if not (isinstance(n,ast.ClassDef) and n.name in LARGE_LIST_ADDITIONS)]
     tree.body=[n for n in tree.body if not (isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name)
                and n.targets[0].id in LARGE_LIST_ADDITIONS)]
    self.assertEqual(ast.dump(old,include_attributes=False),ast.dump(new,include_attributes=False),k)
   elif k=='STL_FINDER_SOURCE':
    # Defaults and legacy-default loading changed intentionally. Path behavior
    # is covered by test_program_paths; the entire search engine stays pinned.
    old=ast.parse(before[k]);new=ast.parse(approved_stl_period_hint(after[k]))
    for tree in (old,new):
     tree.body=[n for n in tree.body if not (isinstance(n,ast.Assign)
        and isinstance(n.targets[0],ast.Name)
        and n.targets[0].id in {'DEFAULT_FOLDER','LEGACY_DEFAULT_FOLDER'})]
     # Approved visual refresh changes only ttk styling and literal colors.
     # Keep every search/ranking/matching function pinned to the prior release.
     tree.body=[n for n in tree.body if not (isinstance(n,ast.FunctionDef)
        and n.name=='configure_app_style')]
     NormalizeCalendarColors().visit(tree)
     for node in tree.body:
      if isinstance(node,ast.ClassDef) and node.name=='App':
       node.body=[n for n in node.body if not (isinstance(n,ast.FunctionDef) and n.name in ('load_settings','place_period_hint'))]
    self.assertEqual(ast.dump(old,include_attributes=False),ast.dump(new,include_attributes=False),k)
   elif k=='WASH_MES_SOURCE':self.assertEqual(before[k],approved_reader_limits(after[k]),k)
   else:self.assertEqual(before[k],after[k],k)
  # Error hooks are observational. All original wash-log application definitions
  # still match the last release after removing only the new diagnostic calls.
  previous=assignments(ROOT/'releases/jihunius/2026.11.04.2/app.pyw')['SUITE_COMPANIONS']['wash-log']
  old=zlib.decompress(base64.b64decode(previous['compressed'])).decode()
  class StripDiagnostics(NormalizeColors):
   def visit_Expr(self,node):
    if isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name) and node.value.func.id=='_diagnostic_error':return None
    # Approved 2026-11-16 (사용자: "세척일보 미확인 채팅 있을 시 채팅 펼치기 창이 반짝반짝 거렸으면 좋겠음"):
    # refresh_note_notice 끝에서 깜빡임을 켜고 끄는 호출 한 줄 — self.blink_note_notice(unread). 읽음 처리·전송은 그대로.
    if (isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Attribute) and node.value.func.attr=='blink_note_notice'
        and isinstance(node.value.func.value,ast.Name) and node.value.func.value.id=='self'):return None
    # Approved 2026-12-04 (TC): 걸어 두는 호출 세 줄 — self.start_tc() · self.add_tc_button(pid) · self.paint_tc(card,p).
    if (isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Attribute) and node.value.func.attr in WASH_TC_HOOKS
        and isinstance(node.value.func.value,ast.Name) and node.value.func.value.id=='self'):return None
    return self.generic_visit(node)
   def visit_If(self,node):
    # Approved 2026-12-04 (TC): apply_op 의 `elif kind == 'tc':` 갈래 하나. 빼고 나면 앞뒤 갈래가 예전처럼 이어진다.
    node=self.generic_visit(node)
    test=node.test
    if (isinstance(test,ast.Compare) and isinstance(test.left,ast.Name) and test.left.id=='kind' and len(test.ops)==1
        and isinstance(test.ops[0],ast.Eq) and isinstance(test.comparators[0],ast.Constant) and test.comparators[0].value=='tc'):
     return node.orelse
    return node
   def visit_Dict(self,node):
    # Approved 2026-12-04 (TC): describe_operation 의 작업 이름표에 'tc' 한 칸(2026-12-10부터 글자는 'TCE 과정 변경').
    node=self.generic_visit(node)
    keep=[i for i,key in enumerate(node.keys) if not (isinstance(key,ast.Constant) and key.value=='tc'
          and isinstance(node.values[i],ast.Constant) and node.values[i].value=='TCE 과정 변경')]
    node.keys=[node.keys[i] for i in keep];node.values=[node.values[i] for i in keep]
    return node
   def visit_Try(self,node):
    # Approved N3 visual: shared thin-scrollbar style call only (ttk layout/colors, no behavior).
    # Approved 2026-11-12: the same block also installs the shared Korean-input helper (install_korean_input).
    # Approved 2026-11-18 (사용자: "세척일보처럼 위에가 다 검은색이였으면"): the same block also darkens the title bars of
    # the windows opened from here (install_dark_titlebars) — window frame color only.
    if any(isinstance(n,ast.alias) and n.name=='install_thin_scrollbars' for n in ast.walk(node)):return None
    return self.generic_visit(node)
   def visit_For(self,node):
    # Approved N3 visual: thin scrollbar style loop only (ttk layout/colors, no behavior).
    if isinstance(node.target,ast.Tuple) and [getattr(e,'id','') for e in node.target.elts]==['_orient','_sticky']:return None
    return self.generic_visit(node)
   def visit_Call(self,node):
    node=self.generic_visit(node)
    # Approved 2026-11-12 (사용자: "Enter를 치면 마지막 글자가 남음"): 입력을 가져가기 전에 조합 중인 한글을
    # 그 입력칸에 확정해 넣는다 — self.after_idle(동작) → self.after_ime(동작, 입력칸). 동작 자체는 그대로.
    if isinstance(node.func,ast.Attribute) and node.func.attr=='after_ime' and len(node.args)==2:
     target=node.args[0]
     if isinstance(target,ast.Attribute) and target.attr=='focus_set':return ast.Call(func=target,args=[],keywords=[])
     node.func.attr='after_idle';node.args=node.args[:1]
    # Approved 2026-11-18 (사용자: "세척일보 라고만 적혀있고 뒤에 공유작업 어쩌구는 안써있으면 좋겠음"):
    # 창 제목 글자만 — self.title('세척일보 · 공유 작업장') → self.title('세척일보').
    if (isinstance(node.func,ast.Attribute) and node.func.attr=='title' and isinstance(node.func.value,ast.Name)
        and node.func.value.id=='self' and len(node.args)==1 and isinstance(node.args[0],ast.Constant)
        and node.args[0].value=='세척일보 · 공유 작업장'):node.args[0].value='세척일보'
    return node
   def visit_ClassDef(self,node):
    # Approved 2026-11-12: the helper method itself (IME 확정 후 실행) is new; everything else stays pinned.
    node.body=[item for item in node.body if not (isinstance(item,ast.FunctionDef) and item.name=='after_ime')]
    # Approved 2026-11-16: the blink helper itself (버튼 색만 번갈아 칠함) is new; everything else stays pinned.
    node.body=[item for item in node.body if not (isinstance(item,ast.FunctionDef) and item.name=='blink_note_notice')]
    # Approved 2026-12-04 (TC): 새 메서드들. 기존 메서드는 그대로 고정.
    node.body=[item for item in node.body if not (isinstance(item,ast.FunctionDef) and item.name in WASH_TC_METHODS)]
    if node.name=='RoundedButton':
     for method in node.body:
      if isinstance(method,ast.FunctionDef) and method.name=='draw':
       # Approved shallow bevel: strip only decorative lines, keep the full
       # underlying polygon/text/focus code and all interactions pinned.
       method.body=[statement for statement in method.body if not (
        isinstance(statement,ast.If) and statement.body and all(
         isinstance(item,ast.Expr) and isinstance(item.value,ast.Call)
         and isinstance(item.value.func,ast.Attribute)
         and item.value.func.attr=='create_line' for item in statement.body))]
       for call in ast.walk(method):
        if isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and call.func.attr=='create_polygon':
         for kw in call.keywords:
          if kw.arg=='outline':kw.value=ast.Constant(value='APPROVED_BUTTON_OUTLINE')
    return self.generic_visit(node)
  old_defs={n.name:ast.dump(StripDiagnostics().visit(n),include_attributes=False) for n in ast.parse(old).body if isinstance(n,(ast.ClassDef,ast.FunctionDef))}
  for n in ast.parse((ROOT/'src/wash_log.py').read_text()).body:
   if isinstance(n,(ast.ClassDef,ast.FunctionDef)) and n.name!='_diagnostic_error' and n.name not in WASH_TC_FUNCTIONS:
    self.assertEqual(ast.dump(StripDiagnostics().visit(n),include_attributes=False),old_defs[n.name],n.name)
 def test_embedded_sources_match_reviewed_sources(self):
  payloads=assignments(ROOT/'apps/jihunius/app.pyw')['SUITE_COMPANIONS']
  self.assertEqual(set(payloads),{'wash-log','protrusion','special-table','material'})
  for key,payload in payloads.items():
   data=zlib.decompress(base64.b64decode(payload['compressed']))
   self.assertEqual(data,companion_source(ROOT,key),key)
   self.assertEqual(hashlib.sha256(data).hexdigest(),payload['sha256'])
   compile(data,key,'exec')
 def test_production_launch_uses_updater_entrypoint(self):
  m=load_app()
  self.assertFalse(hasattr(m,'SUITE_PRIVATE_BUILD'))
  with patch.object(m.SuiteUpdater,'managed_context',return_value=None),patch.object(m.SuiteUpdater,'launch',return_value=0) as launch,patch.object(m,'IntegrationApp') as app:
   m.main();launch.assert_called_once();app.assert_not_called()
 def test_managed_production_launch_attaches_update_checks(self):
  m=load_app();root=Mock();app=Mock();lease=Mock();context={'test':True}
  with patch.object(m.SuiteUpdater,'managed_context',return_value=context),patch.object(m.SuiteUpdater,'managed_lease',return_value=lease),patch.object(m.SuiteUpdater,'attach') as attach,patch.object(m.SuiteUpdater,'mark_ready') as ready,patch.object(m,'IntegrationApp',return_value=app),patch.object(m,'configure_windows_app_identity'),patch('tkinter.Tk',return_value=root):
   m.main();attach.assert_called_once_with(app,context,m.SUITE_APP_VERSION,fleet=m.suite_update_marker());ready.assert_called_once_with(context)
   root.mainloop.assert_called_once();lease.release.assert_called_once()

if __name__=='__main__':unittest.main()
