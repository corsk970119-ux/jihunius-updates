"""3번판의 첫 업체를 누르기 직전 위치가 늦게 갱신되는 상황을 재현한다."""
import unittest
from unittest.mock import Mock, patch

from test_host_stability import load_app
from test_wash_order_engine import FakeMes


DAY = '2026-12-24'
GOAL = tuple('ABCDEFGHIJK')
ORDER = [4, 3, 8, 5, 7, 10, 6, 2, 1, 9, 11]


class PlateThree(FakeMes):
    def __init__(self):
        super().__init__()
        self.day = DAY
        self.names = [GOAL[i-1] for i in ORDER]
        self.cursor = (100, 298)
        self.motion = 'exact'
        self.started = False
        self.missed = False

    def capture(self, target, label, stop):
        report = super().capture(target, label, stop)
        for n in report['records']:
            x, y, w, h = n['bounds']
            if n['handle'] == 20 and n['role'] == 29:
                line = (y-246)//21
                n['bounds'] = (x+1, y, w, 20)
                n['state'] = 0
                if n['name'] == '세척':
                    n['value'] = str(line+1)
                    n['state'] = {0:4, 2:6}.get(line, 0)
                if line == 2 and n['name'] in ('거래처수', '건수'):
                    n['value'] = '11' if n['name'] == '거래처수' else '18'
            if n['handle'] == 30:
                if n['role'] == 24:
                    n['bounds'] = (352, 223, 1565, 400)
                elif n['role'] in (25, 29):
                    n['bounds'] = (x+1 if x == 389 else x+30, y, 179 if x == 389 else w, h)
                    if n['role'] == 29 and n['name'] == '건수':
                        # 건수도 거래처와 함께 이동한다.
                        n['value'] = '2' if self.names[(y-246)//21] in GOAL[:7] else '1'
        # 실제 화면에서 드러난 전체 표 15개 중 13개에는 세척일보 머리글이 없다.
        for i in range(13):
            report['records'].append(dict(kind='element', role=24, name='표', id=1000+i, handle=1000+i,
                                          parent=-1, bounds=(0, 179, 1918, 444), enabled=True, state_known=True))
        return report

    def click_handle(self, handle, selection):
        if handle != 20:
            return super().click_handle(handle, selection)
        assert selection == (78, 288, 44, 20)
        self.active = '3'
        self.plates.append('3')
        self.actions.append('판 선택')

    def active_row(self, grid):
        return 2 if grid.handle == 20 else self.row

    def index(self, point):
        x, y = point
        assert self.active == '3' and self.grid == 30
        assert 390 <= x < 569 and 246 <= y < 246+21*11
        return (y-246)//21

    def position(self):
        return self.cursor

    def move(self, point):
        self.started = True
        previous = self.cursor
        x, y = point
        self.cursor = (x+2, y-1) if self.motion in ('offset', 'late') else point
        if self.motion == 'late' and not self.missed:
            self.missed = True
            return previous
        if self.motion == 'other_row':
            self.cursor = (x, y+21)
        return self.cursor

    def window_at(self, point):
        if self.started:
            if self.motion == 'covered':
                return 999
            if self.motion == 'transient' and not self.missed:
                self.missed = True
                return 999
        return 30

    def click(self, point):
        assert self.window_at(self.cursor) == 30 and self.index(point) == self.index(self.cursor)
        super().click(point)

    def drag(self, start, end):
        assert self.window_at(self.cursor) == 30 and self.index(start) == self.index(self.cursor)
        super().drag(start, end)
        self.cursor = end


class StartCursorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = load_app()
        cls.engine = app.load_wash_module(app.WASH_ORDER_SOURCE, 'wash_cursor')

    def setUp(self):
        self.mes = PlateThree()
        self.stop = Mock()
        self.stop.wait.return_value = self.stop.is_set.return_value = False
        self.diag = self.engine.RunReport()

    def run_plate(self):
        pool = Mock()
        pool.get.return_value = self.mes
        with patch.multiple(self.engine, visible_windows=lambda: [self.mes.target],
                            WindowsClicks=lambda target: self.mes, Pointer=lambda api: self.mes,
                            read_source=lambda day, plate: ('p3', GOAL)):
            self.engine.run_order('3', DAY, self.stop, lambda text: None, pool=pool, diag=self.diag)
        self.assertEqual(self.mes.queries, [DAY])
        self.assertEqual(self.mes.plates, ['3'])
        self.assertEqual(tuple(self.mes.names), GOAL)
        self.assertEqual((len(self.mes.moves), self.diag.accepted, self.diag.drags), (6, 6, 6))
        report = self.diag.finish()
        self.assertIn('보이는 표 15개', report)
        self.assertIn('왼쪽 화면 3 · 선택 3 · 초점 1,3', report)
        self.assertIn('오른쪽 (352, 223, 1565, 400)', report)
        self.assertIn('오른쪽 11곳 18건', report)
        self.assertIn('목표 위치 ' + str(ORDER), report)

    def test_exact_cursor(self):
        self.run_plate()

    def test_nearby_position_in_same_cell(self):
        self.mes.motion = 'offset'
        self.run_plate()

    def test_previous_cursor_then_closer_position(self):
        self.mes.motion = 'late'
        self.run_plate()
        self.assertTrue(self.mes.missed)

    def test_transient_hit_after_pointer_moves(self):
        self.mes.motion = 'transient'
        self.run_plate()
        self.assertTrue(self.mes.missed)

    def test_foreign_window_or_wrong_row_never_pressed(self):
        for state in ('covered', 'other_row'):
            with self.subTest(state=state):
                self.mes = PlateThree()
                self.mes.motion = state
                with self.assertRaises(RuntimeError):
                    self.run_plate()
                self.assertEqual(self.mes.queries, [DAY])
                self.assertEqual(self.mes.plates, ['3'])
                self.assertFalse(self.mes.clicks or self.mes.moves)
