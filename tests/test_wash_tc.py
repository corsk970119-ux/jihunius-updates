"""세척일보 TC (사용자 요청 2026-12-04).

- 판마다 버튼 하나(투입 왼쪽)로 1차TCE → 1차건조. 과정마다 10분.
  2026-12-04에는 그 뒤에 2차TC → 2차건조가 있었고 2026-12-07에 없앰(사용자: "2차세척 관련 기능은 없애줘
  앞으로 1차 tc 1차 건조만 할듯"). 2차가 있던 버전이 적어 둔 2차TC·2차건조는 TC를 마친 판으로 보임.
- 10분이 끝나면 그 판이 빨강으로 깜빡이고 알림음 한 번. 버튼을 누르면 다음 과정으로 넘어감.
  화면 오른쪽 아래에 뜨던 10분 알림창은 2026-12-08에 없앰(사용자: "호기 알람처럼 카톡알람처럼 뜨는건 없어도 될듯
  이거 보면 되니까").
- 판 추가 버튼 위에 TC 현황 줄(사용자 요청 2026-12-08: "tc들어간 판은 표시가 됐으면 … 5번판 tc몇분 혹은 건조몇분
  이런식으로 판추가,완료판 위에", "건조중인 판 없으면 안뜨고 있으면 판순서대로"): 가는 판은 "5번판 · TCE 8분 남음"(하늘),
  10분이 끝나고 아직 누르지 않은 판은 "4번판 · 건조 끝"(빨강). 한 줄에 둘씩 폭을 꽉 채움("최대 2판 … 2개 꽉차게").
  칸을 누르면 그 판이 판 목록의 가운데에 오게 옮겨 감(사용자 요청 2026-12-08: "알람 누르면 그 판이 중심에 있게 위치
  이동하는 기능도 추가하자").
- 10분이 가는 중에 한 번 더 누르면 그 과정이 끝남(취소가 아님).
- TC 판은 하늘. 투입(노랑)·포장완료(초록)와 그 버튼들은 그대로.
- 색은 일의 순서(TC세척 → 투입 → 포장완료)에서 뒤쪽 것이 먼저: 투입을 누르면 노랑, 포장완료면 초록.
- 1차건조까지 다 끝난 뒤 한 번 더 누르면 TC 기록을 지움(한 번 물음).
- 1차TCE를 누르고 2시간이 지나면, 누른 그 PC의 화면 가운데에 "판 투입 2시간 경과 · 판 추가 투입 요망" 팝업.
  다음 판을 넣을 때를 알리는 것이라 그 판의 투입·포장완료와는 상관없고, 색·깜빡임·10분 알람은 그대로.
  2시간은 PC마다 하나만 셈: 그 PC에서 가장 나중에 누른 1차TCE가 기준이고 다음 판에 1차TCE를 누르면 다시 셈
  (사용자 요청 2026-12-07: "이 pc에서 1차 tc 넣은 시간 기준으로 뜨고 그다음에 넣으면 그 타이머가 초기화").
- 현황(버튼 글자·남은 시간·판 색·깜빡임·현황 줄)은 세척일보를 켠 모든 PC에 같이 보이고, 10분 알림음은 그 과정을
  시작한(버튼을 누른) PC에서만 남(사용자 요청 2026-12-07: "현황은 양쪽pc공유하되 알람은 누른 pc에서만").
"""
import copy
import importlib.util
import json
import os
import tempfile
import time
import tkinter as tk
import unittest
import uuid
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKY, RED, YELLOW, GREEN = '#8ec5f2', '#c62f2f', '#f3d97a', '#9acba6'


class Stub:
    """업데이트·창 위치 보조(통합본에서 붙는 것)는 여기서 쓰지 않습니다."""
    def __init__(self, *args, **kwargs):
        self.active = False
        self.ready = True

    @staticmethod
    def restore_draft(app):
        pass


def load(name='wash_log_tc_test'):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'src/wash_log.py')
    module = importlib.util.module_from_spec(spec)
    module.CompanionUpdateBridge = module.WashLogUpdateSave = module.CompanionWindowState = Stub
    spec.loader.exec_module(module)
    return module


def ago(seconds):
    return (datetime.now().astimezone() - timedelta(seconds=seconds)).isoformat(timespec='seconds')


def plate(number, put='', washed=None, tc=None, kind=None, cells=3):
    value = {'id': str(uuid.uuid4()), 'number': number, 'cells': ['업체{}'.format(number)] + [''] * (cells - 1), 'put': put}
    if washed:
        value['washed'] = washed
    if tc is not None:
        value['tc'] = tc
    if kind:
        value['type'] = kind
    return value


class StageTests(unittest.TestCase):
    """화면 없이: 상태 계산, 버튼 글자, 저장."""
    @classmethod
    def setUpClass(cls):
        cls.m = load('wash_log_tc_logic')

    def at(self, seconds):
        return self.moment - timedelta(seconds=seconds)

    def setUp(self):
        self.moment = datetime(2026, 12, 4, 14, 20, 0).astimezone()

    def stage(self, tc):
        if tc and isinstance(tc.get('at'), datetime):
            tc = dict(tc, at=tc['at'].isoformat(timespec='seconds'))
        return self.m.tc_stage({'tc': tc} if tc is not None else {}, self.moment)

    def test_each_step_runs_ten_minutes_then_alarms_until_the_button_is_pressed(self):
        self.assertEqual((self.m.TC_STEPS, self.m.TC_SECONDS), (('1차TCE', '1차건조'), 600))
        self.assertEqual(self.stage(None), ('idle', 0, 0))
        for step in (1, 2):
            with self.subTest(step=step):
                self.assertEqual(self.stage({'step': step, 'at': self.at(0)}), ('run', step, 600))
                self.assertEqual(self.stage({'step': step, 'at': self.at(599)}), ('run', step, 1))
                self.assertEqual(self.stage({'step': step, 'at': self.at(600)}), ('alarm', step, 0))     # 딱 10분에 알람
                self.assertEqual(self.stage({'step': step, 'at': self.at(3600)}), ('alarm', step, -3000))  # 누를 때까지 알람
                ended = {'step': step, 'at': self.at(200).isoformat(), 'end': self.at(5).isoformat()}
                self.assertEqual(self.stage(ended), ('done' if step == 2 else 'wait', step, 0))            # 끝낸 과정은 알람 없음

    def test_second_wash_steps_written_by_an_older_version_read_as_finished(self):
        # 사용자 요청 2026-12-07: "2차세척 관련 기능은 없애줘 앞으로 1차 tc 1차 건조만 할듯".
        for step in (3, 4):                                                                              # 예전의 2차TC · 2차건조
            for tc in ({'step': step, 'at': self.at(0)}, {'step': step, 'at': self.at(599)}, {'step': step, 'at': self.at(600)},
                       {'step': step, 'at': self.at(3600)}, {'step': step, 'at': self.at(200), 'end': self.at(5).isoformat()},
                       {'step': step, 'at': '?'}, {'step': step}):
                self.assertEqual(self.stage(tc), ('done', 2, 0), tc)                                     # 가는 중이든 끝났든: 남은 시간·알람 없이 TC를 마친 판
        self.assertEqual(self.m.tc_button_text(*self.stage({'step': 3, 'at': self.at(10)})), 'TCE 취소')

    def test_unreadable_values_never_alarm_or_crash(self):
        for tc in ('1차', 3, [], {}, {'step': 0, 'at': 'x'}, {'step': 5, 'at': self.at(0).isoformat()}, {'step': '1'}):
            self.assertEqual(self.m.tc_stage({'tc': tc}, self.moment), ('idle', 0, 0), tc)
        self.assertEqual(self.m.tc_stage({'tc': None}, self.moment), ('idle', 0, 0))                       # 되돌리기 뒤의 모습
        for at in ('', None, '어제', '2026-12-04T14:00:00'):                                               # 시각을 읽을 수 없음(시간대 없음 포함)
            self.assertEqual(self.m.tc_stage({'tc': {'step': 1, 'at': at}}, self.moment), ('wait', 1, 0), at)
            self.assertEqual(self.m.tc_stage({'tc': {'step': 2, 'at': at}}, self.moment), ('done', 2, 0), at)
        self.assertEqual(self.m.tc_stage({'tc': {'step': 1}}, self.moment), ('wait', 1, 0))

    def test_button_says_the_time_left_while_running_and_the_next_step_otherwise(self):
        text = self.m.tc_button_text
        self.assertEqual(text('idle', 0, 0), '1차TCE')
        self.assertEqual([text('run', step, 461.2) for step in (1, 2)], ['TCE 07:42', '건조 07:42'])
        self.assertEqual([text('run', 1, left) for left in (600, 599.9, 599, 60, 0.2)],
                         ['TCE 10:00', 'TCE 10:00', 'TCE 09:59', 'TCE 01:00', 'TCE 00:01'])
        self.assertEqual(text('run', 2, 725), '건조 10:00')                    # 다른 PC의 시계가 빨라도 10분을 넘겨 적지 않음
        for kind in ('alarm', 'wait'):
            self.assertEqual(text(kind, 1, 0), '1차건조', kind)
        self.assertEqual((text('alarm', 2, -3), text('done', 2, 0)), ('TCE 완료', 'TCE 취소'))    # 다 끝난 판: 한 번 더 누르면 취소
        # 버튼에 차례로 나오는 글자(2차TC·2차건조는 없음)
        walk = [text('idle', 0, 0)]
        for step in (1, 2):
            walk += [text('run', step, 599), text('alarm', step, 0)]
        self.assertEqual(walk, ['1차TCE', 'TCE 09:59', '1차건조', '건조 09:59', 'TCE 완료'])

    def test_status_line_lists_running_and_finished_plates_in_plate_order(self):
        # 사용자 요청 2026-12-08: "5번판 tc몇분 혹은 건조몇분 이런식으로", "건조중인 판 없으면 안뜨고 있으면 판순서대로".
        at = lambda seconds: self.at(seconds).isoformat(timespec='seconds')
        items = lambda *plates: [item[:2] for item in self.m.tc_strip_items(list(plates), self.moment)]
        self.assertEqual(items(), [])
        self.assertEqual(self.m.tc_strip_items([{'id': 'a', 'number': 1}, {'id': 'b', 'number': 2, 'tc': {'step': 1, 'at': at(600)}},
                                                {'id': 'c', 'number': 3, 'tc': {'step': 2, 'at': at(30)}}], self.moment),
                         [('2번판 · TCE 끝', True, 'b'), ('3번판 · 건조 10분 남음', False, 'c')])                         # 칸마다 눌렀을 때 찾아갈 판
        self.assertEqual(items({'number': 1}, {'number': 2, 'put': at(50)}, {'number': 3, 'tc': None}), [])           # TC에 들어간 판이 없으면 없음
        self.assertEqual(items({'number': 7, 'tc': {'step': 2, 'at': at(439)}}, {'number': 6},
                               {'number': 5, 'tc': {'step': 1, 'at': at(168)}}),
                         [('7번판 · 건조 3분 남음', False), ('5번판 · TCE 8분 남음', False)])                             # 번호 순이 아니라 판이 놓인 순서
        left = lambda seconds: items({'number': 5, 'tc': {'step': 1, 'at': at(600 - seconds)}})[0][0]
        self.assertEqual([left(seconds) for seconds in (600, 541, 540, 61, 60, 1)],
                         ['5번판 · TCE {}분 남음'.format(n) for n in (10, 10, 9, 2, 1, 1)])                               # 남은 시간은 분으로 올림(0분은 없음)
        self.assertEqual(items({'number': 5, 'tc': {'step': 2, 'at': at(-125)}}), [('5번판 · 건조 10분 남음', False)])   # 다른 PC의 시계가 빨라도 10분까지
        self.assertEqual(items({'number': 4, 'tc': {'step': 1, 'at': at(600)}}, {'number': 5, 'put': at(900), 'tc': {'step': 2, 'at': at(4000)}}),
                         [('4번판 · TCE 끝', True), ('5번판 · 건조 끝', True)])                                           # 10분이 끝나고 아직 누르지 않은 판(투입한 판도)
        self.assertEqual(items({'number': 30, 'type': 'cnt', 'tc': {'step': 1, 'at': at(10)}},
                               {'number': 0, 'type': 'complete', 'tc': {'step': 2, 'at': at(10)}}),
                         [('CNT30 · TCE 10분 남음', False), ('완료판 · 건조 10분 남음', False)])
        for tc in ({'step': 1, 'at': at(100), 'end': at(5)}, {'step': 2, 'at': at(700), 'end': at(5)}, {'step': 3, 'at': at(10)},
                   {'step': 4, 'at': at(600)}, {'step': 1, 'at': '?'}, '1차', {}):
            self.assertEqual(items({'number': 5, 'tc': tc}), [], tc)                                                     # 끝낸 과정 · 예전의 2차 · 읽을 수 없는 값
        self.assertEqual(items({'number': 5, 'put': at(900), 'washed': at(5), 'tc': {'step': 2, 'at': at(602)}},
                               {'number': 6, 'put': at(900), 'washed': at(5), 'tc': {'step': 2, 'at': at(100)}}), [])    # 포장완료된 판은 뺌

    def day(self, *plates):
        return {'format': 2, 'id': 'store', 'tools': [''] * 9, 'notes': [], 'days': {'2026-12-04': {'manual_plates': True, 'plates': list(plates)}}}

    def send(self, data, **op):
        self.m.apply_op(data, dict(op, kind='tc', day='2026-12-04'))

    def test_saving_starts_and_ends_steps_only_from_the_value_the_presser_saw(self):
        target, other = plate(1, put=ago(900)), plate(2, put=ago(300))
        data = self.day(target, other); untouched = copy.deepcopy(other)
        with patch.object(self.m, 'now', return_value='T1'):
            self.send(data, plate=target['id'], old=None, step=1, pc='CNC-1')
        self.assertEqual(target['tc'], {'step': 1, 'at': 'T1', 'pc': 'CNC-1'})                       # 과정을 시작한 PC: 10분 알람이 뜰 곳
        self.assertEqual(target['tc_first'], {'at': 'T1', 'pc': 'CNC-1'})                            # 2시간 알람의 기준: 누른 시각과 PC
        with self.assertRaises(self.m.ConflictError):                                                # PC 이름을 뺀 값은 본 값이 아님
            self.send(data, plate=target['id'], old={'step': 1, 'at': 'T1'}, end=True)
        with patch.object(self.m, 'now', return_value='T2'):
            self.send(data, plate=target['id'], old={'step': 1, 'at': 'T1', 'pc': 'CNC-1'}, end=True)  # 가는 중에 한 번 더: 끝
        self.assertEqual(target['tc'], {'step': 1, 'at': 'T1', 'pc': 'CNC-1', 'end': 'T2'})          # 끝내도 시작한 PC는 그대로
        ended = dict(target['tc'])
        with patch.object(self.m, 'now', return_value='T3'):
            self.send(data, plate=target['id'], old=ended, step=2, pc='CNC-2')                       # 다음 과정은 다른 PC에서 시작
        self.assertEqual(target['tc'], {'step': 2, 'at': 'T3', 'pc': 'CNC-2'})                       # 그 과정의 알람은 그 PC에
        self.assertEqual(target['tc_first'], {'at': 'T1', 'pc': 'CNC-1'})                            # 과정이 넘어가도 처음 시각·PC는 그대로
        with self.assertRaises(self.m.ConflictError):                                                # 다른 PC가 먼저 누름
            self.send(data, plate=target['id'], old=ended, step=2, pc='CNC-1')
        with self.assertRaises(self.m.ConflictError):
            self.send(data, plate=target['id'], old=None, step=1)
        self.assertEqual(target['tc'], {'step': 2, 'at': 'T3', 'pc': 'CNC-2'})
        with patch.object(self.m, 'now', return_value='T4'):
            self.send(data, plate=target['id'], old=dict(target['tc']), step=2)                      # 예전 버전이 시작한 과정: PC 이름 없음
        self.assertEqual(target['tc'], {'step': 2, 'at': 'T4'})
        self.assertEqual((other, target['put'], target['cells'], target.get('washed')),
                         (untouched, target['put'], ['업체1', '', ''], None))                         # 다른 판·다른 칸은 그대로
        with self.assertRaises(RuntimeError):                                                        # 다른 PC에서 지운 판
            self.send(data, plate='없는 판', old=None, step=1)
        finished = {'step': 2, 'at': 'T7', 'end': 'T8'}
        target['tc'] = dict(finished)
        with self.assertRaises(self.m.ConflictError):                                                # 다 끝난 것을 본 사람만 지울 수 있음
            self.send(data, plate=target['id'], old={'step': 2, 'at': 'T7'}, clear=True)
        self.send(data, plate=target['id'], old=finished, clear=True)                                # 다 끝난 뒤 한 번 더: TC 기록을 지움
        self.assertNotIn('tc', target)
        self.assertNotIn('tc_first', target)                                                         # 2시간 알람의 기준도 같이 지움
        with patch.object(self.m, 'now', return_value='T9'):
            self.send(data, plate=target['id'], old=None, step=1)                                    # PC 이름 없이 온 누름(그럴 일은 없지만)
        self.assertEqual(target['tc_first'], {'at': 'T9', 'pc': ''})
        self.send(data, plate=target['id'], old={'step': 1, 'at': 'T9'}, end=True)
        self.send(data, plate=target['id'], old=dict(target['tc']), step=2)
        self.send(data, plate=target['id'], old=dict(target['tc']), step=1)                          # 1차TCE를 다시 누르면 그때가 새 기준
        self.assertEqual(target['tc_first']['at'], target['tc']['at'])
        target.pop('tc'); target.pop('tc_first')
        self.assertEqual(self.m.tc_stage(target, self.moment), ('idle', 0, 0))
        op = {'kind': 'tc', 'day': '2026-12-04', 'plate': target['id'], 'old': None, 'step': 1}
        self.assertEqual(self.m.describe_operation(op, data), '2026-12-04 1번 · TCE 과정 변경')
        self.assertEqual(self.m.operation_scope(op), 'daily')

    def test_ctrl_z_takes_a_wrong_press_back(self):
        target = plate(3, put=ago(100))
        data = self.day(target)
        for old, op in ((None, {'step': 1}), ({'step': 1, 'at': 'T1'}, {'end': True}), ({'step': 1, 'at': 'T1', 'end': 'T2'}, {'clear': True})):
            before = copy.deepcopy(data)
            with patch.object(self.m, 'now', return_value='T1' if old is None else 'T2'):
                self.send(data, plate=target['id'], old=old, **op)
            record = self.m.undo_record(before, data, {'kind': 'tc', 'day': '2026-12-04'})
            changed = {'tc', 'tc_first'} if 'step' in op or 'clear' in op else {'tc'}                # 시작·취소는 2시간 알람의 기준도 함께
            self.assertEqual({(patch_['target'], patch_['field']) for patch_ in record['patches']}, {('field', name) for name in changed})
            undone = copy.deepcopy(data)
            self.m.apply_op(undone, record)
            self.assertEqual(self.m.tc_stage(undone['days']['2026-12-04']['plates'][0], self.moment)[0],
                             'idle' if old is None else self.m.tc_stage({'tc': old}, self.moment)[0])
            self.assertEqual(undone['days']['2026-12-04']['plates'][0].get('tc'), old)
            if old is None:
                self.assertIsNone(undone['days']['2026-12-04']['plates'][0].get('tc_first'))         # 잘못 누른 1차TCE를 되돌리면 알람도 없음

    def test_other_work_on_the_plate_keeps_the_tc_value(self):
        # 이 칸을 모르는 예전 버전도 판을 통째로 읽고 쓰므로, 투입·포장완료·칸 편집·순서 바꾸기를 거쳐도 남아 있어야 한다.
        # 2차가 있던 버전이 적은 값(step 3)도 고쳐 쓰지 않고 그대로 둔다.
        tc = {'step': 3, 'at': ago(120)}
        target, other = plate(1, put='P', tc=dict(tc)), plate(2)
        data = self.day(target, other); day = '2026-12-04'
        self.m.apply_op(data, {'kind': 'cells', 'day': day, 'plate': target['id'], 'changes': [[1, '', '새 업체']]})
        self.m.apply_op(data, {'kind': 'washed', 'day': day, 'plate': target['id'], 'old': None, 'value': True})
        self.m.apply_op(data, {'kind': 'washed', 'day': day, 'plate': target['id'], 'old': target['washed'], 'value': False})
        self.m.apply_op(data, {'kind': 'put', 'day': day, 'plate': target['id'], 'old': 'P', 'value': False})
        self.m.apply_op(data, {'kind': 'row', 'day': day, 'plate': target['id']})
        self.m.apply_op(data, {'kind': 'reorder', 'day': day, 'old': [target['id'], other['id']], 'order': [other['id'], target['id']]})
        self.assertEqual(target['tc'], tc)
        self.m.apply_op(data, {'kind': 'delete', 'day': day, 'plate': target['id'], 'old': copy.deepcopy(target)})
        record = data['days'][day]['deleted'][-1]
        self.m.apply_op(data, {'kind': 'restore', 'day': day, 'record': record['id']})                 # 지웠다 살린 판도
        self.assertEqual(next(p for p in data['days'][day]['plates'] if p['id'] == target['id'])['tc'], tc)

    def test_store_writes_the_step_into_the_shared_day_file(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(self.m, 'HOME_TEST', True):
            store = self.m.Store(folder)
            data = store.connect('2026-12-04')
            first = data['days']['2026-12-04']['plates'][0]
            data, receipt = store.update({'kind': 'tc', 'day': '2026-12-04', 'plate': first['id'], 'old': None, 'step': 1}, receipt=True)
            saved = json.loads(store.day_path('2026-12-04').read_text(encoding='utf-8'))['plates'][0]
            self.assertEqual((saved['tc']['step'], set(saved['tc'])), (1, {'step', 'at'}))
            self.assertEqual(self.m.tc_stage(saved)[0], 'run')
            self.assertEqual(Store_read(store)['tc'], saved['tc'])                                     # 다른 PC가 읽는 값
            with self.assertRaises(self.m.ConflictError):
                store.update({'kind': 'tc', 'day': '2026-12-04', 'plate': first['id'], 'old': None, 'step': 1})
            store.update(receipt)                                                                      # 되돌리기
            self.assertIsNone(Store_read(store).get('tc'))


def Store_read(store):
    return store.read('2026-12-04')['days']['2026-12-04']['plates'][0]


@unittest.skipUnless(os.environ.get('DISPLAY') or os.name == 'nt', 'requires Tk display')
class ScreenTests(unittest.TestCase):
    """실제 세척일보 창: 버튼 자리, 색, 누름, 시계, 알림."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, LOCALAPPDATA=self.tmp.name))
        self.m = load('wash_log_tc_screen_{}'.format(uuid.uuid4().hex))
        # 화면 배율은 같은 프로세스에서 앞서 연 창이 남긴 값을 물려받으므로(다른 테스트가 2.2까지 올림) 100%로 정해 둡니다.
        first = tk.Tk(); first.tk.call('tk', 'scaling', 96 / 72); first.destroy()
        self.stack.enter_context(patch.object(self.m.App, 'connect', lambda app, folder: None))
        self.sound = self.stack.enter_context(patch.object(self.m, 'tc_alarm_sound'))
        self.apps = []; self.addCleanup(self.close_all)
        self.sent = []
        # 프로그램이 스스로 거는 시계(반 초마다 tick_tc, 켜고 0.4초 뒤 widen_for_tc)는 여기서 직접 부릅니다.
        # 느린 PC에서 테스트 도중에 저절로 돌면 깜빡임·창 폭이 그때그때 달라지기 때문입니다. self.clock 을 켜면 원래대로 돕니다.
        self.clock = False
        real_after = self.m.App.after

        def after(app, delay, callback=None, *args):
            if not self.clock and getattr(callback, '__name__', '') in ('tick_tc', 'widen_for_tc'):
                return None
            return real_after(app, delay, callback, *args)
        self.stack.enter_context(patch.object(self.m.App, 'after', after))

    def close_all(self):
        for app in self.apps:
            app.closing = True; app.stop.set()
            for timer in app.tk.call('after', 'info'):
                app.after_cancel(timer)
            app.destroy()

    def launch(self, *plates, settings=None):
        if settings is not None:
            path = Path(self.tmp.name) / 'WashLog'; path.mkdir(parents=True, exist_ok=True)
            (path / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
        app = self.m.App(); self.apps.append(app)
        app.tools_visible = False; app.toolframe.pack_forget()
        app.data['days'][app.day] = {'manual_plates': True, 'plates': list(plates)}

        def send(op):
            op = dict(op); op.setdefault('day', app.day)
            if op.get('plate') in app.cards:
                op['plate'] = app.cards[op['plate']]['plate']['id']
            self.sent.append(copy.deepcopy(op))
            self.m.apply_op(app.data, op); app.render()
            return True
        app.send = send
        app.render(); app.update()
        return app

    def card(self, app, value):
        return app.cards[value['id']]

    def look(self, app, value):
        card = self.card(app, value)
        tree = card['tree']
        return {'card': card['frame'].cget('bg'), 'head': card['head'].cget('bg'), 'title': (card['title'].cget('bg'), card['title'].cget('fg')),
                'rows': {str(tree.tag_configure(tag, 'background')) for tag in ('even', 'odd')}, 'button': card['tc'].options['text']}

    def painted(self, app, value, color):
        look = self.look(app, value)
        return (look['card'], look['head'], look['title'][0], look['rows']) == (color, color, color, {color})

    def press(self, app, value):
        app.tc_pressed.clear()                      # 사람이 1초 넘게 띄워 누르는 것처럼
        self.card(app, value)['tc'].invoke(); app.update()

    def test_button_sits_left_of_the_put_button_and_keeps_one_width(self):
        value = plate(12, put=ago(500), kind=None)
        app = self.launch(value, plate(30, kind='cnt'))
        with patch.object(self.m, 'monitor_work_area', return_value=(0, 0, 3000, 1100)):
            app.widen_for_tc(); app.update()                                                         # 처음 켰을 때의 폭(버튼만큼 넓어진 뒤)
        for target in app.data['days'][app.day]['plates']:
            card = self.card(app, target); head = card['head']
            buttons = sorted((w for w in head.winfo_children() if isinstance(w, self.m.RoundedButton)), key=lambda w: w.winfo_x())
            self.assertEqual([b.options['text'] for b in buttons][:1], ['1차TCE'])
            self.assertEqual([b.options['text'] for b in buttons][1:], ['취소' if target['put'] else '투입', '포장완료', '전체 복사', '⋯'])
            self.assertIs(buttons[0], card['tc'])
            edges = [card['title'].winfo_x() + card['title'].winfo_width()] + [edge for b in buttons for edge in (b.winfo_x(), b.winfo_x() + b.winfo_width())]
            self.assertEqual(edges, sorted(edges))                                                   # 제목 | TC | 투입 | 포장완료 | 전체 복사 | ⋯, 겹치지 않음
            self.assertLessEqual(edges[-1], head.winfo_width())
            order = [str(w) for w in head.tk.splitlist(head.tk.call('winfo', 'children', head))]
            self.assertEqual(order.index(str(card['tc'])) + 1, order.index(str(card['put'])))        # Tab으로 옮길 때도 투입 바로 앞
            self.assertEqual(card['tc'].winfo_width(), app.tc_width)
        widths = set()
        target = app.data['days'][app.day]['plates'][0]
        for tc in (None, {'step': 1, 'at': ago(10)}, {'step': 2, 'at': ago(599)}, {'step': 1, 'at': ago(700)}, {'step': 1, 'at': ago(5), 'end': ago(1)},
                   {'step': 2, 'at': ago(700)}, {'step': 2, 'at': ago(50), 'end': ago(1)}):
            target['tc'] = tc; app.render(); app.update()
            widths.add((self.card(app, target)['tc'].winfo_width(), self.card(app, target)['put'].winfo_x()))
        self.assertEqual(len(widths), 1)                                                             # 글자가 바뀌어도 옆 버튼이 밀리지 않음

    def test_one_button_walks_first_tc_then_first_drying_and_nothing_after(self):
        value = plate(4)
        app = self.launch(value)
        self.assertEqual(self.look(app, value)['card'], '#060b16')                                   # 아직 아무 불도 없음
        self.press(app, value)                                                                       # 1차TCE 시작
        self.assertEqual(self.sent[-1], {'kind': 'tc', 'plate': value['id'], 'old': None, 'step': 1, 'pc': app.tc_pc, 'day': app.day})
        self.assertEqual((app.tc_pc, value['tc_first']['pc']), (self.m.this_pc(), self.m.this_pc()))       # 누른 PC를 함께 적음
        self.assertIn(self.look(app, value)['button'], ('TCE 10:00', 'TCE 09:59'))
        self.assertTrue(self.painted(app, value, SKY))
        value['tc'] = {'step': 1, 'at': ago(605)}; app.render(); app.update()                        # 10분이 지남
        self.assertEqual(self.look(app, value)['button'], '1차건조')                                  # 다음에 시작할 과정
        self.press(app, value)
        self.assertEqual({k: self.sent[-1].get(k) for k in ('kind', 'step', 'end', 'pc')},
                         {'kind': 'tc', 'step': 2, 'end': None, 'pc': app.tc_pc})                    # 과정마다 누른 PC를 함께 보냄
        self.assertEqual(self.sent[-1]['old']['step'], 1)
        self.assertEqual((value['tc']['step'], 'end' in value['tc'], value['tc']['pc']), (2, False, app.tc_pc))
        self.assertIn(self.look(app, value)['button'], ['건조 10:00', '건조 09:59'])
        self.assertTrue(self.painted(app, value, SKY))                                               # 건조 중에도 하늘
        value['tc'] = {'step': 2, 'at': ago(605)}; app.render(); app.update()
        self.assertEqual(self.look(app, value)['button'], 'TCE 완료')                                  # 1차건조 뒤에 2차TC는 없음
        self.press(app, value)                                                                       # 1차건조 알람 뒤: 끝
        self.assertEqual((self.sent[-1].get('end'), 'step' in self.sent[-1]), (True, False))
        self.assertEqual(self.m.tc_stage(value)[0], 'done')
        self.assertEqual(self.look(app, value)['button'], 'TCE 취소')
        self.assertTrue(self.painted(app, value, SKY))                                               # 투입 전까지 하늘 그대로
        self.assertEqual([op.get('step') for op in self.sent], [1, 2, None])                         # 2차를 시작하는 누름은 어디에도 없음

    def test_second_wash_records_from_an_older_version_show_as_finished_and_never_alarm(self):
        # 사용자 요청 2026-12-07: "2차세척 관련 기능은 없애줘 앞으로 1차 tc 1차 건조만 할듯".
        # 2차가 있던 버전이 적어 둔 판(다른 PC가 아직 예전 버전이거나, 지난 날짜의 일보)을 이 버전이 볼 때.
        running, due, ended = (plate(1, tc={'step': 3, 'at': ago(100)}), plate(2, tc={'step': 4, 'at': ago(600)}),
                               plate(3, tc={'step': 3, 'at': ago(300), 'end': ago(10)}))
        app = self.launch(running, due, ended)
        for _ in range(4):
            app.tick_tc()
        app.update()
        self.assertEqual((self.strip(app), self.sound.call_count), ([], 0))                           # 2차의 10분 알람은 없음(현황 줄에도 없음)
        for value in (running, due, ended):
            self.assertEqual(self.look(app, value)['button'], 'TCE 취소', value['number'])             # 남은 시간도 2차 과정 이름도 없음
            self.assertTrue(self.painted(app, value, SKY), value['number'])                          # 깜빡이지 않고, 보라도 아님
        legacy = copy.deepcopy(running['tc'])
        with patch.object(self.m.messagebox, 'askyesno', return_value=True):
            self.press(app, running)                                                                 # TC를 마친 판처럼: 한 번 더 누르면 기록을 지움
        self.assertEqual(self.sent, [{'kind': 'tc', 'plate': running['id'], 'old': legacy, 'clear': True, 'day': app.day}])
        self.assertEqual((self.look(app, running)['button'], self.look(app, running)['card']), ('1차TCE', '#060b16'))

    def test_pressing_once_more_after_everything_is_done_cancels_the_tc(self):
        finished = {'step': 2, 'at': ago(900), 'end': ago(200)}
        value = plate(5, tc=dict(finished))
        app = self.launch(value)
        self.assertEqual(self.look(app, value)['button'], 'TCE 취소')
        with patch.object(self.m.messagebox, 'askyesno', return_value=False) as ask:
            self.press(app, value)
            self.assertEqual(ask.call_args.args, ('TCE 취소', '5번 판의 TCE 기록을 지울까요?'))          # 투입·포장완료의 취소처럼 한 번 물음
        self.assertEqual((self.sent, value['tc']), ([], finished))                                   # 아니요: 그대로
        with patch.object(self.m.messagebox, 'askyesno', return_value=True):
            self.press(app, value)
        self.assertEqual(self.sent[-1], {'kind': 'tc', 'plate': value['id'], 'old': finished, 'clear': True, 'day': app.day})
        self.assertNotIn('tc', value)
        self.assertEqual((self.look(app, value)['button'], self.look(app, value)['card']), ('1차TCE', '#060b16'))   # 처음 모습으로
        self.press(app, value)                                                                       # 다시 처음부터 할 수 있음
        self.assertEqual((value['tc']['step'], self.m.tc_stage(value)[0]), (1, 'run'))
        value['tc'] = {'step': 2, 'at': ago(605)}; app.render()
        button = self.card(app, value)['tc']
        with patch.object(self.m.time, 'monotonic', return_value=500.0), patch.object(self.m.messagebox, 'askyesno') as ask:
            app.tc_pressed.clear(); button.invoke(); button.invoke()                                 # 'TCE 완료'를 두 번 눌러도(더블클릭)
            self.assertEqual((self.m.tc_stage(value)[0], ask.call_count), ('done', 0))               # 끝나기만 하고 취소를 묻지 않음

    def test_pressing_again_while_the_time_runs_ends_that_step_instead_of_cancelling(self):
        value = plate(7, tc={'step': 1, 'at': ago(200)})
        app = self.launch(value)
        with patch.object(self.m.messagebox, 'askyesno') as ask, patch.object(self.m.messagebox, 'showinfo') as info:
            self.press(app, value)
            self.assertEqual((ask.call_count, info.call_count), (0, 0))                              # 묻지 않음
        self.assertEqual({k: self.sent[-1].get(k) for k in ('kind', 'end', 'step')}, {'kind': 'tc', 'end': True, 'step': None})
        self.assertEqual((value['tc']['step'], self.m.tc_stage(value)[0]), (1, 'wait'))              # 1차TCE가 끝남(없던 일이 되지 않음)
        self.assertEqual(self.look(app, value)['button'], '1차건조')
        app.tc_flash = True; app.tick_tc(); app.update()
        self.assertTrue(self.painted(app, value, SKY))                                               # 직접 끝낸 것은 알람이 없음
        self.assertEqual(self.sound.call_count, 0)
        self.press(app, value)                                                                       # 다음 과정 시작
        self.assertEqual((value['tc']['step'], self.m.tc_stage(value)[0]), (2, 'run'))
        value['tc'] = {'step': 2, 'at': ago(30)}; app.render()
        self.press(app, value)                                                                       # 1차건조를 가는 중에 끝내면 바로 TC 끝
        self.assertEqual((self.m.tc_stage(value)[0], self.look(app, value)['button']), ('done', 'TCE 취소'))

    def test_double_click_does_not_end_the_step_it_just_started(self):
        value = plate(2)
        app = self.launch(value)
        button = self.card(app, value)['tc']
        with patch.object(self.m.time, 'monotonic', return_value=1000.0):
            button.invoke(); button.invoke()                                                         # 한 번 누른 것이 두 번으로 들어감
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.m.tc_stage(value)[0], 'run')
        with patch.object(self.m.time, 'monotonic', return_value=1000.9):
            button.invoke()
        self.assertEqual(len(self.sent), 1)
        with patch.object(self.m.time, 'monotonic', return_value=1001.1):                            # 1초 뒤의 누름은 받음
            button.invoke()
        self.assertEqual((len(self.sent), self.m.tc_stage(value)[0]), (2, 'wait'))
        app.tc_pressed.clear()
        app.pending_updates['job'] = {'kind': 'tc', 'plate': value['id']}                            # 앞의 누름이 아직 저장 중
        button.invoke()
        self.assertEqual(len(self.sent), 2)
        app.pending_updates.clear()
        app.send = lambda op: False                                                                  # 연결이 끊겨 보내지 못한 누름은 세지 않음
        button.invoke()
        self.assertEqual(app.tc_pressed, {})

    def test_finished_ten_minutes_blink_red_until_pressed_and_sound_once(self):
        running, ending, stale, packed, loaded = (plate(1, tc={'step': 1, 'at': ago(100)}),
                                                  plate(4, tc={'step': 1, 'at': ago(601)}),
                                                  plate(5, tc={'step': 1, 'at': ago(600 + 61)}),
                                                  plate(6, put=ago(9000), washed=ago(5), tc={'step': 2, 'at': ago(602)}),
                                                  plate(7, put=ago(50), tc={'step': 2, 'at': ago(600)}))
        app = self.launch(running, ending, stale, packed, loaded)
        app.tc_flash = False; app.tick_tc(); app.update()                                            # 깜빡임 켜짐
        self.assertEqual(self.sound.call_count, 1)                                                   # 방금 끝난 판이 둘이어도 소리 한 번
        self.assertEqual(self.windows(app), [])                                                      # 알림창은 뜨지 않음(2026-12-08에 없앰)
        self.assertTrue(self.painted(app, ending, RED) and self.painted(app, stale, RED))            # 오래된 것도 깜빡이기는 함
        self.assertTrue(self.painted(app, loaded, RED))
        self.assertEqual(self.look(app, ending)['title'], (RED, '#ffffff'))
        self.assertTrue(self.painted(app, running, SKY) and self.painted(app, packed, GREEN))        # 포장완료된 판은 초록 그대로
        app.tick_tc(); app.update()                                                                  # 깜빡임 꺼짐
        self.assertTrue(self.painted(app, ending, SKY) and self.painted(app, stale, SKY))
        self.assertTrue(self.painted(app, loaded, YELLOW))                                           # 투입한 판은 빨강 ↔ 노랑
        for _ in range(6):
            app.tick_tc()
        self.assertEqual((self.sound.call_count, self.windows(app)), (1, []))                        # 같은 알람을 되풀이하지 않음
        self.press(app, ending)                                                                      # 버튼을 누르면 다음 과정, 알람 멈춤
        self.assertEqual((ending['tc']['step'], self.m.tc_stage(ending)[0]), (2, 'run'))
        self.press(app, loaded)                                                                      # 투입한 판: 누르면 TC 끝, 노랑으로
        app.tc_flash = False; app.tick_tc(); app.update()
        self.assertTrue(self.painted(app, ending, SKY) and self.painted(app, loaded, YELLOW))
        self.assertEqual(self.sound.call_count, 1)
        ending['tc'] = {'step': 2, 'at': ago(600)}; app.render()                                     # 그 다음 과정이 끝나면 다시 알림
        app.tick_tc()
        self.assertEqual((self.sound.call_count, self.windows(app)), (2, []))

    def test_stale_alarms_blink_without_a_sound(self):
        stale, packed = plate(5, tc={'step': 1, 'at': ago(600 + 61)}), plate(6, put=ago(9000), washed=ago(5), tc={'step': 2, 'at': ago(602)})
        app = self.launch(stale, packed)                                                             # 끝난 지 1분이 넘은 것 · 포장완료된 판
        app.tc_flash = False; app.tick_tc(); app.update()
        self.assertTrue(self.painted(app, stale, RED) and self.painted(app, packed, GREEN))
        self.assertEqual(self.sound.call_count, 0)

    def test_ten_minute_sound_plays_only_on_the_pc_that_started_the_step_while_every_pc_blinks(self):
        # 사용자 요청 2026-12-07: "현황은 양쪽pc공유하되 알람은 누른 pc에서만 뜨는게".
        here = self.m.this_pc()
        self.assertTrue(here)
        theirs, handed_over = (plate(2, tc={'step': 2, 'at': ago(601), 'pc': here + '-다른PC'}),
                               plate(4, tc={'step': 1, 'at': ago(603), 'pc': here + '-다른PC'}))
        app = self.launch(theirs, handed_over)
        app.tc_flash = False; app.tick_tc(); app.update()
        self.assertEqual(self.sound.call_count, 0)                                                   # 다른 PC가 시작한 것은 소리가 나지 않음
        for value in (theirs, handed_over):                                                          # 현황(깜빡임·다음 과정 이름·현황 줄)은 모두 같이 보임
            self.assertTrue(self.painted(app, value, RED), value['number'])
        self.assertEqual([self.look(app, value)['button'] for value in (theirs, handed_over)], ['TCE 완료', '1차건조'])
        self.assertEqual(self.strip(app), [('2번판 · 건조 끝', RED), ('4번판 · TCE 끝', RED)])
        for _ in range(4):
            app.tick_tc()
        self.assertEqual(self.sound.call_count, 0)                                                   # 나중에도 나지 않음
        self.press(app, handed_over)                                                                 # 다른 PC가 시작한 판의 다음 과정을 이 PC에서 누름
        self.assertEqual(handed_over['tc'], {'step': 2, 'at': handed_over['tc']['at'], 'pc': here})
        handed_over['tc'] = dict(handed_over['tc'], at=ago(600)); app.render()
        app.tick_tc(); app.update()
        self.assertEqual(self.sound.call_count, 1)                                                   # 그 과정의 알람은 이 PC에서 남
        mine = self.launch(plate(1, tc={'step': 1, 'at': ago(600), 'pc': here}), settings={})
        mine.tc_flash = False; mine.tick_tc(); mine.update()
        self.assertEqual(self.sound.call_count, 2)                                                   # 이 PC가 시작한 것
        legacy = self.launch(plate(3, tc={'step': 2, 'at': ago(602)}), settings={})                  # PC 이름을 적기 전의 프로그램이 시작한 과정
        legacy.tc_flash = False; legacy.tick_tc(); legacy.update()
        self.assertEqual(self.sound.call_count, 3)                                                   # 누가 시작했는지 모르는 것은 전처럼 모든 PC에서
        with patch.object(self.m, 'this_pc', return_value=''):                                       # 이 PC의 이름을 알 수 없을 때
            nameless = self.launch(plate(5, tc={'step': 1, 'at': ago(600), 'pc': here}), plate(6), settings={})
        self.assertEqual(nameless.tc_pc, '')
        before = self.sound.call_count
        nameless.tc_flash = False; nameless.tick_tc(); nameless.update()
        self.assertEqual(self.sound.call_count, before)                                              # 다른 PC가 시작한 것은 나지 않음
        unnamed = nameless.data['days'][nameless.day]['plates'][1]
        self.press(nameless, unnamed)                                                                # 이름 없는 PC가 시작하면 PC 이름을 적지 못함
        self.assertEqual(unnamed['tc'], {'step': 1, 'at': unnamed['tc']['at']})
        unnamed['tc'] = dict(unnamed['tc'], at=ago(600)); nameless.render()
        nameless.tick_tc(); nameless.update()
        self.assertEqual(self.sound.call_count, before + 1)                                          # 그런 과정은 전처럼 모든 PC에서 알림(놓치지 않게)

    # ── 판 추가 버튼 위의 TC 현황 줄 (사용자 요청 2026-12-08) ─────────────────────────────────
    def strip(self, app):
        """현황 줄에 보이는 칸들 [(글자, 바탕색)] — 왼쪽 위부터. 줄이 감춰져 있으면 []."""
        strip = getattr(app, 'tc_strip', None)
        if strip is None or not strip.winfo_manager():
            return []
        cells = sorted(strip.winfo_children(), key=lambda w: (int(w.grid_info()['row']), int(w.grid_info()['column'])))
        return [(w.cget('text'), w.cget('bg')) for w in cells]

    def windows(self, app):
        """떠 있는 딴 창(알림창·팝업)."""
        return [w for w in app.winfo_children() if isinstance(w, tk.Toplevel) and w.winfo_exists()]

    def add_buttons(self, app):
        return next(w for w in app.work_panes.winfo_children()
                    if any(isinstance(b, self.m.RoundedButton) and b.options['text'] == '＋ 판 추가' for b in w.winfo_children()))

    def test_status_line_sits_right_above_the_add_buttons_and_two_plates_fill_the_width(self):
        first, idle, second = plate(4, tc={'step': 2, 'at': ago(439)}), plate(6), plate(5, tc={'step': 1, 'at': ago(168)})
        app = self.launch(first, idle, second)
        self.assertEqual(self.strip(app), [])
        app.tick_tc(); app.update()
        self.assertEqual(self.strip(app), [('4번판 · 건조 3분 남음', SKY), ('5번판 · TCE 8분 남음', SKY)])     # 판이 놓인 순서대로
        strip, buttons = app.tc_strip, self.add_buttons(app)
        self.assertEqual({w.cget('fg') for w in strip.winfo_children()}, {self.m.TC_TEXT})
        self.assertGreaterEqual(strip.winfo_y(), app.canvas.master.winfo_y() + app.canvas.master.winfo_height())   # 판 목록 아래
        self.assertLessEqual(strip.winfo_y() + strip.winfo_height(), buttons.winfo_y())                      # 판 추가 버튼 바로 위
        self.assertLessEqual(buttons.winfo_y() - (strip.winfo_y() + strip.winfo_height()), 6)
        left, right = sorted(strip.winfo_children(), key=lambda w: w.winfo_x())
        self.assertEqual(left.winfo_width(), right.winfo_width())                                            # 두 칸이 반씩
        self.assertGreaterEqual(left.winfo_width() + right.winfo_width(), strip.winfo_width() - 6)           # 폭을 꽉 채움
        self.assertGreaterEqual(strip.winfo_width(), buttons.winfo_width() - 2)
        self.assertEqual([b.options['text'] for b in sorted(buttons.winfo_children(), key=lambda w: w.winfo_x())],
                         ['＋ 판 추가', '＋ 완료판 추가', '＋ CNT판 추가'])                                    # 버튼들은 그대로
        self.assertGreater(left.winfo_reqwidth(), 0)
        self.assertLessEqual(max(left.winfo_reqwidth(), right.winfo_reqwidth()), left.winfo_width())         # 글자가 잘리지 않음(처음 켠 폭에서)

    def test_status_line_follows_the_plates_and_hides_when_nothing_runs(self):
        one, two, three = plate(4), plate(5), plate(7, kind='cnt')
        app = self.launch(one, two, three)
        list_height = app.canvas.master.winfo_height()
        app.tick_tc(); app.update()
        self.assertEqual((self.strip(app), app.canvas.master.winfo_height()), ([], list_height))             # TC에 들어간 판이 없으면 줄이 없음(전과 같은 화면)
        self.press(app, two); app.tick_tc(); app.update()
        self.assertEqual(self.strip(app), [('5번판 · TCE 10분 남음', SKY)])
        only = app.tc_strip.winfo_children()[0]
        self.assertGreaterEqual(only.winfo_width(), app.tc_strip.winfo_width() - 4)                          # 하나뿐이면 그 하나가 줄을 다 씀
        self.assertLess(app.canvas.master.winfo_height(), list_height)                                       # 줄만큼 판 목록이 줄어듦(가리지 않음)
        two['tc'] = dict(two['tc'], at=ago(600)); app.render(); app.tick_tc(); app.update()
        self.assertEqual(self.strip(app), [('5번판 · TCE 끝', RED)])                                          # 10분이 끝나면 빨강
        self.assertEqual(app.tc_strip.winfo_children()[0].cget('fg'), '#ffffff')
        app.tick_tc(); app.tick_tc(); app.update()
        self.assertEqual(self.strip(app), [('5번판 · TCE 끝', RED)])                                          # 판은 깜빡여도 줄은 깜빡이지 않음
        self.press(app, two); self.press(app, one); self.press(app, three); app.tick_tc(); app.update()
        self.assertEqual(self.strip(app), [('4번판 · TCE 10분 남음', SKY), ('5번판 · 건조 10분 남음', SKY), ('CNT7 · TCE 10분 남음', SKY)])
        cells = sorted(app.tc_strip.winfo_children(), key=lambda w: (w.winfo_y(), w.winfo_x()))
        self.assertEqual(cells[0].winfo_y(), cells[1].winfo_y())                                             # 셋이면 둘 + 아래에 하나
        self.assertGreater(cells[2].winfo_y(), cells[0].winfo_y())
        self.assertGreaterEqual(cells[2].winfo_width(), app.tc_strip.winfo_width() - 4)
        kept = list(app.tc_strip.winfo_children())
        app.tick_tc(); app.update()
        self.assertEqual(list(app.tc_strip.winfo_children()), kept)                                          # 달라진 것이 없으면 다시 만들지 않음
        self.press(app, two); app.tick_tc(); app.update()                                                    # 가는 중에 한 번 더: 그 과정이 끝남
        self.assertEqual([text for text, color in self.strip(app)], ['4번판 · TCE 10분 남음', 'CNT7 · TCE 10분 남음'])
        app.send({'kind': 'washed', 'plate': one['id'], 'old': None, 'value': True}); app.tick_tc(); app.update()
        self.assertEqual([text for text, color in self.strip(app)], ['CNT7 · TCE 10분 남음'])                 # 포장완료된 판은 빠짐
        self.press(app, three); app.tick_tc(); app.update()
        self.assertEqual((self.strip(app), app.canvas.master.winfo_height()), ([], list_height))             # 다 끝나면 줄이 사라지고 판 목록이 제자리로
        self.assertEqual(self.windows(app), [])

    def test_status_line_shortens_its_words_instead_of_clipping_in_a_narrow_window(self):
        first, second = plate(4, tc={'step': 2, 'at': ago(1)}), plate(5, tc={'step': 1, 'at': ago(1)})
        scaled = tk.Tk(); scaled.tk.call('tk', 'scaling', 96 / 72 * 1.65); scaled.destroy()                  # 현장 화면처럼 165% 배율(글자가 그만큼 큼)
        app = self.launch(first, second)
        app.tick_tc(); app.update()
        forms = [['4번판 · 건조 10분 남음', '5번판 · TCE 10분 남음'], ['4번판 · 건조 10분', '5번판 · TCE 10분'], ['4번판 건조 10분', '5번판 TCE 10분']]
        measure = app.tc_strip_font.measure
        seen = []
        for width in list(range(640, 260, -20)) + [640]:                                                     # 창을 좁혔다가 다시 넓힘
            app.geometry('{}x940'.format(width)); app.update()
            words = [text for text, color in self.strip(app)]
            self.assertIn(words, forms, width)                                                               # 두 칸이 늘 같은 꼴
            cells = sorted(app.tc_strip.winfo_children(), key=lambda w: w.winfo_x())
            room = min(cell.winfo_width() for cell in cells) - 2 * 4 - 2
            if words != forms[-1]:
                self.assertLessEqual(max(measure(text) for text in words), room, width)                      # 글자가 잘리지 않음
            if forms.index(words):
                longer = forms[forms.index(words) - 1]
                self.assertGreater(max(measure(text) for text in longer) + 4, room, width)                   # 들어가는데 괜히 줄이지 않음
            seen.append(forms.index(words))
        self.assertEqual((seen[0], seen[-1]), (0, 0))                                                        # 넓으면 "남음"까지, 다시 넓히면 돌아옴
        self.assertEqual(seen[:-1], sorted(seen[:-1]))
        self.assertGreater(max(seen), 0)                                                                     # 가장 좁은 창에서는 줄여 씀
        ended = plate(6, tc={'step': 1, 'at': ago(600)})
        other = self.launch(ended, settings={})
        other.geometry('280x940'); other.tick_tc(); other.update()
        self.assertEqual(self.strip(other), [('6번판 · TCE 끝', RED)])                                        # 짧은 글자는 그대로

    def middle_gap(self, app, value):
        """판의 가운데가 판 목록(보이는 곳)의 가운데에서 얼마나 떨어져 있는지(픽셀, 아래쪽이 +)."""
        frame = self.card(app, value)['frame']
        return (frame.winfo_rooty() + frame.winfo_height() / 2) - (app.canvas.winfo_rooty() + app.canvas.winfo_height() / 2)

    def click_cell(self, app, text):
        cell = next(w for w in app.tc_strip.winfo_children() if w.cget('text') == text)
        cell.event_generate('<Button-1>', x=5, y=5); app.update()

    def test_clicking_a_status_cell_brings_that_plate_to_the_middle_of_the_list(self):
        # 사용자 요청 2026-12-08: "그 밑에 알람 누르면 그 판이 중심에 있게 위치 이동하는 기능도 추가하자".
        plates = [plate(n, cells=6) for n in range(1, 13)]
        top, middle, low, last = plates[0], plates[5], plates[8], plates[11]
        for value, tc in ((top, {'step': 1, 'at': ago(100)}), (middle, {'step': 2, 'at': ago(100)}), (low, {'step': 1, 'at': ago(600)}),
                          (last, {'step': 1, 'at': ago(100)})):
            value['tc'] = tc
        app = self.launch(*plates)
        app.tick_tc(); app.update()
        self.assertEqual([text for text, color in self.strip(app)], ['1번판 · TCE 9분 남음', '6번판 · 건조 9분 남음', '9번판 · TCE 끝', '12번판 · TCE 9분 남음'])
        self.assertEqual({w.cget('cursor') for w in app.tc_strip.winfo_children()}, {'hand2'})               # 누를 수 있는 칸
        view = app.canvas.winfo_height()
        self.assertGreater(app.gridframe.winfo_height(), 2 * view)                                           # 한 화면에 다 들어오지 않는 날
        self.assertEqual(app.canvas.yview()[0], 0.0)
        self.assertGreater(self.middle_gap(app, middle), view / 2)                                           # 6번 판은 화면 아래에 있어 안 보임
        before = (copy.deepcopy(app.data), list(self.sent), app.edit)
        self.click_cell(app, '6번판 · 건조 9분 남음')
        self.assertLessEqual(abs(self.middle_gap(app, middle)), 2)                                           # 그 판이 판 목록의 가운데로
        self.click_cell(app, '9번판 · TCE 끝')                                                                # 끝난 판(빨강 칸)도 같음
        self.assertLessEqual(abs(self.middle_gap(app, low)), 2)
        self.click_cell(app, '9번판 · TCE 끝')
        self.assertLessEqual(abs(self.middle_gap(app, low)), 2)                                              # 다시 눌러도 그 자리
        self.click_cell(app, '1번판 · TCE 9분 남음')
        self.assertEqual(app.canvas.yview()[0], 0.0)                                                         # 맨 위의 판: 갈 수 있는 데까지(맨 위)
        self.assertGreaterEqual(self.card(app, top)['frame'].winfo_rooty(), app.canvas.winfo_rooty())
        self.click_cell(app, '12번판 · TCE 9분 남음')
        frame = self.card(app, last)['frame']
        self.assertGreaterEqual(frame.winfo_rooty(), app.canvas.winfo_rooty())                               # 맨 아래의 판: 통째로 보임
        self.assertLessEqual(frame.winfo_rooty() + frame.winfo_height(), app.canvas.winfo_rooty() + view)
        self.assertEqual(app.canvas.yview()[1], 1.0)                                                         # 갈 수 있는 데까지(맨 아래)
        self.assertEqual((app.data, self.sent, app.edit), before)                                            # 보는 자리만 옮김: 저장·편집 없음
        self.assertEqual(self.windows(app), [])
        shown = app.canvas.yview()
        app.show_tc_plate('없는 판'); app.update()                                                           # 그 사이에 지워진 판
        self.assertEqual(app.canvas.yview(), shown)

    def test_clicking_a_status_cell_leaves_a_short_list_alone_and_tops_a_plate_taller_than_the_view(self):
        short = plate(4, tc={'step': 1, 'at': ago(100)})
        app = self.launch(plate(3), short)
        app.tick_tc(); app.update()
        self.click_cell(app, '4번판 · TCE 9분 남음')
        self.assertEqual(app.canvas.yview(), (0.0, 1.0))                                                     # 판이 다 보이는 날: 옮길 것이 없음
        tall = plate(8, tc={'step': 1, 'at': ago(100)}, cells=70)
        other = self.launch(plate(7, cells=20), tall, plate(9, cells=20), settings={})
        other.tick_tc(); other.update()
        frame = self.card(other, tall)['frame']
        self.assertGreater(frame.winfo_height(), other.canvas.winfo_height())
        self.click_cell(other, '8번판 · TCE 9분 남음')
        self.assertLessEqual(abs(frame.winfo_rooty() - other.canvas.winfo_rooty()), 4)                       # 보이는 곳보다 긴 판: 제목 줄이 맨 위

    def test_status_line_ignores_the_popup_copy_of_a_plate(self):
        value = plate(4, tc={'step': 1, 'at': ago(100)})
        app = self.launch(value)
        app.open_plate_popup(value['id']); app.update()
        app.tick_tc(); app.update()
        self.assertEqual(self.strip(app), [('4번판 · TCE 9분 남음', SKY)])                                    # 팝업으로 열어 둔 판을 두 번 적지 않음

    def test_clock_repaints_only_what_changed(self):
        idle, waiting, running = plate(1, put=ago(60)), plate(2, tc={'step': 1, 'at': ago(900), 'end': ago(5)}), plate(3, tc={'step': 2, 'at': ago(100)})
        app = self.launch(idle, waiting, running)
        moment = datetime.now().astimezone()
        for value in (idle, waiting, running):                                                       # 이 시각의 모습으로 한 번 칠해 둠
            app.paint_tc(self.card(app, value), value, moment)
        paints = {}
        for value in (idle, waiting, running):
            button = self.card(app, value)['tc']
            original = button.configure
            def record(*args, key=value['number'], original=original, **kwargs):
                paints[key] = paints.get(key, 0) + 1
                return original(*args, **kwargs)
            button.configure = record
        for value in (idle, waiting, running):
            app.paint_tc(self.card(app, value), value, moment, changed_only=True)
        self.assertEqual(paints, {})                                                                 # 같은 초에는 다시 칠하지 않음
        app.paint_tc(self.card(app, running), running, moment + timedelta(seconds=1), changed_only=True)
        self.assertEqual(paints, {3: 1})                                                             # 1초가 지난 판만
        app.tick_tc(); app.tick_tc()
        self.assertEqual({key for key in paints}, {3})                                               # 시계는 가는 중인 판만 건드림

    def test_later_stage_wins_the_color_tc_then_put_then_packed(self):
        # 일의 순서는 TC세척 → 투입 → 포장완료. 뒤쪽 것을 누르면 그 색이 들어와야 한다(사용자 보고 2026-12-04:
        # "투입 누르면 노란색으로 바뀌어야해" — TC를 마친 판이 투입을 눌러도 보라로 남아 있었다).
        value = plate(8)
        app = self.launch(value)
        card = self.card(app, value)
        self.press(app, value)
        self.assertTrue(self.painted(app, value, SKY))                                               # TC 중: 하늘
        card['put'].invoke(); app.update()
        self.assertEqual({k: self.sent[-1][k] for k in ('kind', 'old', 'value')}, {'kind': 'put', 'old': '', 'value': True})
        self.assertTrue(self.painted(app, value, YELLOW))                                            # 투입을 누르면 노랑
        self.assertEqual(self.look(app, value)['title'][1], '#27200d')
        self.assertTrue(card['title'].cget('text').startswith('8번 · '))                             # 제목(투입 시각)은 그대로
        app.tc_flash = False; app.tick_tc(); app.tick_tc(); app.update()
        self.assertTrue(self.painted(app, value, YELLOW))                                            # 시계가 돌아도 노랑
        self.assertEqual(self.look(app, value)['button'][:4], 'TCE ')                                 # 버튼의 남은 시간은 계속 감
        for tc in ({'step': 1, 'at': ago(30), 'end': ago(5)}, {'step': 2, 'at': ago(200)}, {'step': 2, 'at': ago(900), 'end': ago(100)}):
            value['tc'] = tc; app.render(); app.update()
            self.assertTrue(self.painted(app, value, YELLOW), tc)                                    # TC가 어느 과정이든, 다 끝났든 노랑
        card['washed'].invoke(); app.update()
        self.assertEqual({k: self.sent[-1][k] for k in ('kind', 'old', 'value')}, {'kind': 'washed', 'old': None, 'value': True})
        self.assertTrue(self.painted(app, value, GREEN))                                             # 포장완료를 누르면 초록
        self.assertEqual((card['put'].options['text'], card['washed'].options['text']), ('취소', '완료취소'))
        count = len(self.sent)
        with patch.object(self.m.messagebox, 'showinfo') as info, patch.object(self.m.messagebox, 'askyesno') as ask:
            self.press(app, value)                                                                   # 포장완료된 판의 TC는 건드리지 않음
        self.assertEqual((len(self.sent), info.call_args.args, ask.call_count), (count, ('포장완료된 판', '완료취소 후 TCE를 눌러주세요.'), 0))
        with patch.object(self.m.messagebox, 'askyesno', return_value=True):
            card['washed'].invoke(); app.update()                                                    # 완료취소: 투입 색으로
            self.assertTrue(self.painted(app, value, YELLOW))
            card['put'].invoke(); app.update()                                                       # 투입 취소: TC 색으로
        self.assertEqual((value['put'], self.m.tc_stage(value)[0]), ('', 'done'))
        self.assertTrue(self.painted(app, value, SKY))
        for widget in card['head'].winfo_children():                                                 # 버튼 모서리 바탕도 지금 판 색
            if isinstance(widget, self.m.RoundedButton):
                self.assertEqual(widget.cget('bg'), SKY)

    def test_popup_card_shows_the_same_button_and_alarms_only_once(self):
        value = plate(4, put=ago(900), tc={'step': 1, 'at': ago(600)})
        app = self.launch(value)
        app.open_plate_popup(value['id']); app.update()
        popup = app.cards['popup:' + value['id']]
        self.assertEqual(popup['tc'].options['text'], '1차건조')
        app.tc_flash = False; app.tick_tc(); app.update()
        self.assertEqual(self.sound.call_count, 1)                                                   # 팝업을 열어 둬도 알림은 한 번
        self.assertEqual((popup['frame'].cget('bg'), self.card(app, value)['frame'].cget('bg')), (RED, RED))
        app.tc_pressed.clear(); popup['tc'].invoke(); app.update()                                   # 팝업에서 눌러도 같은 판
        self.assertEqual((self.sent[-1]['plate'], self.sent[-1]['step']), (value['id'], 2))
        self.assertEqual((popup['tc'].options['text'][:2], self.card(app, value)['tc'].options['text'][:2]), ('건조', '건조'))
        app.destroy_popup(value['id']); app.tick_tc()

    # ── 1차TCE 2시간 뒤 '판 추가 투입 요망' 팝업 ──────────────────────────────────────────────
    def first(self, app, seconds, pc=None):
        return {'at': ago(seconds), 'pc': app.tc_pc if pc is None else pc}

    def popup_words(self, app):
        return [w.cget('text') for w in app.tc_next_window.winfo_children()[0].winfo_children() if isinstance(w, tk.Label)]

    def test_two_hours_after_the_first_tc_this_pc_is_told_to_put_in_another_plate(self):
        self.assertEqual((self.m.TC_NEXT_SECONDS, self.m.TC_NEXT_GRACE), (7200, 600))
        value = plate(3, tc={'step': 2, 'at': ago(4000), 'end': ago(3300)})
        app = self.launch(value)
        value['tc_first'] = self.first(app, 7190); app.render()
        looks = self.look(app, value)
        app.tick_tc(); app.update()
        self.assertEqual((app.tc_next_window, self.sound.call_count), (None, 0))                     # 2시간이 되기 전에는 아무것도 없음
        value['tc_first'] = self.first(app, 7200); app.render()
        started = datetime.fromisoformat(value['tc_first']['at']).strftime('%H:%M')
        app.tick_tc(); app.update()                                                                  # 딱 2시간
        popup = app.tc_next_window
        self.assertTrue(popup.winfo_exists() and popup.winfo_viewable())
        self.assertEqual(self.popup_words(app), ['지후니우스 · 세척일보 알람', '판 투입 2시간 경과', '판 추가 투입 요망',
                                                 '3번 판 · 1차TCE ' + started + ' 시작'])
        self.assertEqual((popup.cget('bg'), self.sound.call_count), (RED, 1))                        # 빨강 팝업, 소리 한 번
        screen = (app.winfo_screenwidth(), app.winfo_screenheight())
        middle = (popup.winfo_x() + popup.winfo_width() / 2, popup.winfo_y() + popup.winfo_height() / 2)
        self.assertLessEqual(abs(middle[0] - screen[0] / 2), 1); self.assertLessEqual(abs(middle[1] - screen[1] / 2), 1)   # 화면 가운데
        self.assertGreaterEqual(popup.winfo_width(), 320)
        for _ in range(8):
            app.tick_tc()
        app.update()
        self.assertIs(app.tc_next_window, popup)                                                     # 확인을 누를 때까지 그대로, 다시 울리지 않음
        self.assertEqual(self.sound.call_count, 1)
        self.assertEqual(self.look(app, value), looks)                                               # 판 색·버튼은 그대로(깜빡이지 않음)
        button = next(w for w in popup.winfo_children()[0].winfo_children() if isinstance(w, tk.Button))
        self.assertEqual(button.cget('text'), '확인')
        button.invoke(); app.update()
        self.assertEqual((popup.winfo_exists(), app.tc_next_window, app.tc_next_lines), (0, None, []))
        for _ in range(4):
            app.tick_tc()
        self.assertEqual((app.tc_next_window, self.sound.call_count), (None, 1))                     # 확인한 뒤에는 다시 뜨지 않음
        self.assertEqual(self.sent, [])                                                              # 저장되는 것은 없음(알림만)

    def test_popup_is_for_the_next_plate_so_put_in_or_packed_does_not_matter(self):
        put, packed, mid = (plate(1, put=ago(600), tc={'step': 2, 'at': ago(5000), 'end': ago(4000)}),
                            plate(2, put=ago(900), washed=ago(60), tc={'step': 2, 'at': ago(5000), 'end': ago(4000)}),
                            plate(30, kind='cnt', tc={'step': 2, 'at': ago(100)}))
        app = self.launch(put, packed, mid)
        together = self.first(app, 7200)                                                             # 같은 때 누른 것으로 적힌 판들
        for value in (put, packed, mid):
            value['tc_first'] = dict(together)
        app.render(); app.tick_tc(); app.update()
        words = self.popup_words(app)
        self.assertEqual([w.split(' · ')[0] for w in words[3:]], ['1번 판', '2번 판', 'CNT30'])      # 투입·포장완료한 판, 과정 중인 판 모두
        self.assertEqual(self.sound.call_count, 1)                                                   # 같이 2시간이 된 판은 한 팝업, 소리 한 번
        self.assertTrue(self.painted(app, put, YELLOW) and self.painted(app, packed, GREEN))         # 색은 그대로

    def test_popup_only_on_the_pc_that_pressed_and_not_for_cancelled_or_stale_ones(self):
        other_pc, cancelled, unreadable, old, late, no_name = (
            plate(1, tc={'step': 2, 'at': ago(5000), 'end': ago(4000)}), plate(2), plate(3, tc={'step': 1, 'at': ago(100)}),
            plate(4, tc={'step': 2, 'at': ago(5000), 'end': ago(4000)}), plate(5, tc={'step': 2, 'at': ago(9000), 'end': ago(8000)}),
            plate(6, tc={'step': 2, 'at': ago(5000), 'end': ago(4000)}))
        app = self.launch(other_pc, cancelled, unreadable, old, late, no_name)
        other_pc['tc_first'] = self.first(app, 7300, pc=app.tc_pc + '-다른PC')                        # 다른 PC에서 누른 판
        cancelled['tc_first'] = self.first(app, 7300)                                                # TC가 없는 판(취소됨)
        unreadable['tc_first'] = {'at': '어제', 'pc': app.tc_pc}                                      # 시각을 읽을 수 없음
        late['tc_first'] = self.first(app, 7200 + 601)                                               # 꺼져 있다가 한참 뒤에 켬
        no_name['tc_first'] = self.first(app, 7300, pc='')                                           # PC 이름 없이 적힌 것
        app.render()
        for _ in range(3):
            app.tick_tc()
        app.update()
        self.assertEqual((app.tc_next_window, self.sound.call_count), (None, 0))
        old['tc_first'] = self.first(app, 7200 + 599); app.render()                                  # 10분 안에 켠 경우는 띄움
        app.tick_tc(); app.update()
        self.assertEqual([w.split(' · ')[0] for w in self.popup_words(app)[3:]], ['4번 판'])
        with patch.object(self.m, 'this_pc', return_value=''):                                       # 이 PC의 이름을 알 수 없으면 띄우지 않음
            nameless = self.launch(plate(7, tc={'step': 1, 'at': ago(50)}), settings={})
        self.assertEqual(nameless.tc_pc, '')
        value = nameless.data['days'][nameless.day]['plates'][0]
        value['tc_first'] = {'at': ago(7300), 'pc': ''}; nameless.render(); nameless.tick_tc()
        self.assertIsNone(nameless.tc_next_window)

    def test_one_timer_per_pc_restarts_with_the_next_first_tc_and_survives_a_look_at_another_date(self):
        # 사용자 요청 2026-12-07: "이 pc에서 1차 tc 넣은 시간 기준으로 뜨고 그다음에 넣으면 그 타이머가 초기화 됐으면".
        first, second = plate(1, tc={'step': 1, 'at': ago(60)}), plate(2, tc={'step': 1, 'at': ago(30)})
        app = self.launch(first, second)
        first['tc_first'] = self.first(app, 60); second['tc_first'] = self.first(app, 30)
        app.render()
        now = datetime.now().astimezone()
        app.check_tc_next(now)
        self.assertEqual(len(app.tc_next_wait), 2)                                                   # 기다릴 것을 챙겨 둠
        today = app.day
        app.day = '2026-01-02'; app.data['days'][app.day] = {'manual_plates': True, 'plates': [plate(9)]}
        app.render(); app.update()                                                                   # 다른 날짜를 열어 봄
        app.check_tc_next(now + timedelta(seconds=7200 - 59)); app.update()                          # 1번 판을 누른 지 2시간
        self.assertEqual((app.tc_next_window, self.sound.call_count), (None, 0))                     # 그 뒤에 2번 판을 눌렀으므로 뜨지 않음
        self.assertEqual(len(app.tc_next_wait), 2)
        app.check_tc_next(now + timedelta(seconds=7200 - 31)); app.update()
        self.assertIsNone(app.tc_next_window)
        app.check_tc_next(now + timedelta(seconds=7200 - 29)); app.update()                          # 마지막에 누른 2번 판에서 2시간
        self.assertEqual([w.split(' · ')[0] for w in self.popup_words(app)[3:]], ['2번 판'])         # 팝업은 한 번, 마지막 판 기준
        self.assertEqual((self.sound.call_count, app.tc_next_wait), (1, {}))
        shown = app.tc_next_window
        for later in (7200, 7200 + 300, 7200 + 601):
            app.check_tc_next(now + timedelta(seconds=later))
        self.assertEqual((app.tc_next_window, self.sound.call_count), (shown, 1))                    # 1번 판의 2시간은 나중에도 뜨지 않음
        app.day = today; app.render()
        app.check_tc_next(now + timedelta(seconds=7200 + 30))
        self.assertEqual((app.tc_next_wait, self.sound.call_count), ({}, 1))                         # 그 날짜로 돌아와도 다시 세지 않음
        third = plate(3, tc={'step': 1, 'at': ago(10)}); third['tc_first'] = self.first(app, 10)     # 그 뒤에 다음 판에 1차TCE
        app.data['days'][today]['plates'].append(third); app.render()
        app.check_tc_next(now)
        self.assertEqual(len(app.tc_next_wait), 1)                                                   # 그때부터 다시 2시간
        app.check_tc_next(now + timedelta(seconds=7200 + 30)); app.update()
        self.assertEqual([w.split(' · ')[0] for w in self.popup_words(app)[3:]], ['2번 판', '3번 판'])   # 확인하기 전이면 같은 팝업에 줄을 더함
        self.assertEqual((shown.winfo_exists(), self.sound.call_count, app.tc_next_wait), (0, 2, {}))
        app.close_tc_next()
        fourth = plate(4, tc={'step': 1, 'at': ago(10)}); fourth['tc_first'] = self.first(app, 10)
        app.data['days'][today]['plates'].append(fourth); app.render()
        app.check_tc_next(now)
        self.assertEqual(len(app.tc_next_wait), 1)
        with patch.object(self.m.messagebox, 'askyesno', return_value=True):                         # 그 판의 TC를 끝까지 한 뒤 취소하면
            fourth['tc'] = {'step': 2, 'at': ago(900), 'end': ago(100)}; app.render()
            self.press(app, fourth)
        self.assertNotIn('tc_first', fourth)
        app.check_tc_next(now + timedelta(seconds=7300))
        self.assertEqual((app.tc_next_wait, app.tc_next_window), ({}, None))                         # 기다리던 알람도 없어짐

    def test_pressing_first_tc_on_the_next_plate_restarts_the_two_hours_and_undo_gives_them_back(self):
        one, two, elsewhere = plate(1), plate(2), plate(3, tc={'step': 1, 'at': ago(5)})
        app = self.launch(one, two, elsewhere)
        base = datetime.now().astimezone().replace(microsecond=0)
        stamp = lambda seconds: (base + timedelta(seconds=seconds)).isoformat(timespec='seconds')
        elsewhere['tc_first'] = {'at': stamp(1800), 'pc': app.tc_pc + '-다른PC'}; app.render()        # 다른 PC가 그 사이에 누른 판
        with patch.object(self.m, 'now', return_value=stamp(0)):
            self.press(app, one)                                                                     # 이 PC에서 1번 판 1차TCE
        with patch.object(self.m, 'now', return_value=stamp(3600)):
            self.press(app, two)                                                                     # 한 시간 뒤 2번 판 1차TCE
        self.assertEqual((one['tc_first'], two['tc_first']),
                         ({'at': stamp(0), 'pc': app.tc_pc}, {'at': stamp(3600), 'pc': app.tc_pc}))
        app.check_tc_next(base + timedelta(seconds=7200)); app.update()                              # 1번 판에서 2시간
        self.assertEqual((app.tc_next_window, self.sound.call_count), (None, 0))                     # 뜨지 않음: 2번 판을 넣으면서 다시 세기 시작
        app.check_tc_next(base + timedelta(seconds=9000)); app.update()                              # 다른 PC가 누른 판은 이 PC의 타이머와 상관없음
        self.assertIsNone(app.tc_next_window)
        app.check_tc_next(base + timedelta(seconds=3600 + 7199)); app.update()
        self.assertIsNone(app.tc_next_window)
        app.check_tc_next(base + timedelta(seconds=3600 + 7200)); app.update()                       # 2번 판에서 딱 2시간
        self.assertEqual(self.popup_words(app)[3:], ['2번 판 · 1차TCE ' + (base + timedelta(seconds=3600)).strftime('%H:%M') + ' 시작'])
        self.assertEqual(self.sound.call_count, 1)
        app.close_tc_next()
        # 나중에 누른 것을 되돌리면(Ctrl+Z) 그 앞에 누른 판이 다시 기준이 된다.
        three, four = plate(5), plate(6)
        again = self.launch(three, four)
        with patch.object(self.m, 'now', return_value=stamp(0)):
            self.press(again, three)
        with patch.object(self.m, 'now', return_value=stamp(60)):
            self.press(again, four)
        again.check_tc_next(base + timedelta(seconds=120))
        self.assertEqual(len(again.tc_next_wait), 2)
        four.pop('tc'); four.pop('tc_first'); again.render()                                         # 잘못 누른 것을 되돌림
        again.check_tc_next(base + timedelta(seconds=7199)); again.update()
        self.assertIsNone(again.tc_next_window)
        again.check_tc_next(base + timedelta(seconds=7200)); again.update()
        self.assertEqual([w.split(' · ')[0] for w in self.popup_words(again)[3:]], ['5번 판'])
        self.assertEqual((self.sound.call_count, again.tc_next_wait), (2, {}))

    def test_popup_falls_back_to_a_plain_window_and_then_to_the_status_line(self):
        value = plate(8, tc={'step': 1, 'at': ago(100)})
        app = self.launch(value)
        value['tc_first'] = self.first(app, 7200); app.render()
        with patch.object(self.m, 'show_toast_noactivate', side_effect=OSError('창 속성 변경 실패')):
            app.tick_tc(); app.update()
        popup = app.tc_next_window
        self.assertTrue(popup.winfo_viewable() and popup.attributes('-topmost'))                     # 입력을 빼앗지 않는 방법이 안 되면 보통 창으로
        self.assertEqual(self.sound.call_count, 1)
        app.close_tc_next()
        with patch.object(self.m, 'monitor_work_area', side_effect=OSError('모니터 확인 실패')):
            app.show_tc_next(['8번 판 · 1차TCE 12:18 시작'])
        self.assertIsNone(app.tc_next_window)
        self.assertEqual(app.status.get(), '판 투입 2시간 경과 · 판 추가 투입 요망 · 8번 판 · 1차TCE 12:18 시작')   # 창을 못 띄우면 아랫줄 글로
        self.assertEqual(self.sound.call_count, 2)
        app.tick_tc(); app.tick_tc()                                                                 # 시계는 계속 돎

    def test_window_is_widened_by_the_button_once_per_pc(self):
        app = self.launch(plate(1))
        self.assertEqual((app.winfo_width(), app.cfg.get('tc_width')), (320, None))                  # 켠 직후: 예전 폭
        with patch.object(self.m, 'monitor_work_area', return_value=(0, 0, 3000, 1000)):
            app.widen_for_tc(); app.update()
        extra = app.tc_width + 2
        self.assertEqual((app.winfo_width(), app.winfo_height(), app.cfg['tc_width']), (320 + extra, 940, extra))
        saved = json.loads((Path(self.tmp.name) / 'WashLog' / 'settings.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['tc_width'], extra)                                                   # 이 PC에 적어 둠
        app.geometry('300x940'); app.update()
        app.widen_for_tc(); app.update()
        self.assertEqual(app.winfo_width(), 300)                                                     # 그 뒤로는 사용자가 맞춘 폭 그대로
        again = self.launch(plate(1), settings=saved)
        again.widen_for_tc(); again.update()
        self.assertEqual(again.winfo_width(), 320)                                                   # 다시 켜도 또 넓히지 않음

    def test_widening_waits_for_the_remembered_size_and_stays_on_the_monitor(self):
        waiting = self.launch(plate(1))
        extra = waiting.tc_width + 2
        waiting._window_state.ready = False
        self.clock = True                                                                            # 다시 해 보는 시계는 돌게 둠
        with patch.object(self.m, 'monitor_work_area', return_value=(0, 0, 3000, 1100)):
            waiting.widen_for_tc(); waiting.update()
            self.assertEqual((waiting.winfo_width(), waiting.cfg.get('tc_width')), (320, None))      # 기억해 둔 크기를 되살리기 전에는 기다림
            waiting._window_state.ready = True
            deadline = time.monotonic() + 5
            while not waiting.cfg.get('tc_width') and time.monotonic() < deadline:
                waiting.update(); time.sleep(.02)
            waiting.update()
        self.clock = False
        self.assertEqual((waiting.winfo_width(), waiting.cfg.get('tc_width')), (320 + extra, extra))  # 되살린 뒤에 스스로 넓힘
        docked = self.launch(plate(2), settings={})
        docked.geometry('400x700+1500+40'); docked.update()                                          # 모니터 오른쪽 끝에 붙여 둔 창
        with patch.object(self.m, 'monitor_work_area', return_value=(0, 0, 1920, 1040)):
            docked.widen_for_tc(); docked.update()
        self.assertEqual((docked.winfo_width(), docked.winfo_height(), docked.winfo_y()), (400 + extra, 700, 40))
        self.assertEqual((docked.winfo_x(), docked.winfo_x() + docked.winfo_width()), (1500 - extra, 1900))   # 오른쪽 끝은 그대로, 왼쪽으로 넓어짐
        roomy = self.launch(plate(3), settings={})
        roomy.geometry('400x700+300+40'); roomy.update()
        with patch.object(self.m, 'monitor_work_area', return_value=(0, 0, 1920, 1040)):             # 오른쪽에 자리가 있으면 오른쪽으로
            roomy.widen_for_tc(); roomy.update()
        self.assertEqual((roomy.winfo_x(), roomy.winfo_width()), (300, 400 + extra))
        other = self.launch(plate(4), settings={})
        other.geometry('320x940+100+50'); other.update()
        with patch.object(self.m, 'monitor_work_area', side_effect=OSError('모니터 확인 실패')):
            other.widen_for_tc(); other.update()
        self.assertEqual((other.winfo_x(), other.winfo_width()), (100, 320 + extra))                 # 모니터를 못 읽어도 넓히기는 함

    def test_the_program_starts_its_own_clock(self):
        value = plate(4, tc={'step': 1, 'at': ago(600)})
        self.clock = True
        with patch.object(self.m, 'monitor_work_area', return_value=(0, 0, 3000, 1100)):
            app = self.launch(value)
            deadline = time.monotonic() + 5
            while not (app.cfg.get('tc_width') and self.sound.call_count) and time.monotonic() < deadline:
                app.update(); time.sleep(.02)
        self.assertEqual(self.sound.call_count, 1)                                                   # 켜 두기만 해도 10분이 끝나면 알림
        self.assertEqual(app.winfo_width(), 320 + app.tc_width + 2)                                  # 켜고 조금 뒤 한 번 넓어짐


if __name__ == '__main__':
    unittest.main()
