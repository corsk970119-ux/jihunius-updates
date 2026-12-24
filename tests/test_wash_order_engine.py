"""본체에 내장된 세척일보 순서 동기화. MES 접근성 기록과 입력만 모사한다."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_host_stability import Value, load_app


DAY = '2026-12-23'
PLATES = ('2', '12', '21', '22', '29', '30', 'O')


class FakeMes:
    """12와 22는 집계가 같고 접근성 선택과 초점은 12에 남아 있는 화면."""
    target = dict(title='ROOT MES', handle=11, pid=100)
    u = SimpleNamespace(GetForegroundWindow=lambda: 11)
    holding = False

    def __init__(self):
        self.day = DAY
        self.active = '12'
        self.stuck = self.change_day = False
        self.names = list('BCA')
        self.row = 0
        self.plates, self.moves, self.clicks = [], [], []
        self.drop_error = False
        self.apply = True
        self.reads_after_drop = 0

    def capture(self, target, label, stop):
        if self.moves:
            self.reads_after_drop += 1
        records = []

        def node(role, name, bounds, handle=11, parent=-1, **extra):
            key = len(records) + 1
            records.append(dict(kind='element', id=key, role=role, name=name, bounds=bounds,
                                handle=handle, parent=parent, enabled=True, state_known=True, **extra))
            return key

        def grid(handle, x, headers, widths, rows, marked):
            table = node(24, '표', (x, 223, 300, 400), handle)
            header = node(28, '머리글 패널', (x, 223, 300, 22), handle, table)
            panel = node(10, '데이터 패널', (x, 245, 300, 378), handle, table, child_count=len(rows))
            columns = [(x + 37 + sum(widths[:i]), w) for i, w in enumerate(widths)]
            for title, (cx, w) in zip(headers, columns):
                node(25, title, (cx, 223, w, 22), handle, header)
            for i, values in enumerate(rows):
                y = 246 + 21 * i
                row = node(28, '행', (x + 1, y, 298, 21), handle, panel, child_count=len(values))
                for j, (title, value, (cx, w)) in enumerate(zip(headers, values, columns)):
                    node(29, title, (cx, y, w, 21), handle, row, value=str(value),
                         state=6 if i == marked and j == 0 else 0)

        node(37, '세척일보', (322, 153, 70, 26), selected=True)
        node(47, self.day, (79, 191, 94, 20), value=self.day)
        node(47, '지시일', (359, 653, 94, 20), value='2026-12-01')
        grid(20, 40, ('세척', '거래처수', '설비수', '건수'), (44, 64, 49, 45),
             [(p, 3, 2, 6) if p in ('12', '22') else (p, 1, 1, 1) for p in PLATES], PLATES.index('12'))
        grid(30, 352, ('거래처', '설비수', '건수'), (150, 49, 45),
             [(n, 1, 2) for n in self.names], self.row)
        return dict(records=records, target=target, exit_code=0)

    def active_row(self, grid):
        return PLATES.index(self.active) if grid.handle == 20 else self.row

    def click_handle(self, handle, selection):
        x, y, w, h = selection
        assert (handle, x, w, h) == (20, 77, 44, 21)
        self.plates.append(PLATES[(y - 246) // 21])
        if not self.stuck:
            self.active = self.plates[-1]
        if self.change_day:
            self.day = '2026-12-24'

    def index(self, point):
        x, y = point
        assert self.active == '22' and self.grid == 30 and 389 <= x < 539
        assert 246 <= y < 246 + 21 * len(self.names)
        return (y - 246) // 21

    def click(self, point):
        self.row = self.index(point)
        self.clicks.append(self.row)

    def drag(self, start, end):
        i, j = self.index(start), self.index(end)
        assert i == self.row and i != j
        self.moves.append((i, j))
        if self.apply:
            self.names.insert(j, self.names.pop(i))
            self.row = j
        if self.drop_error:
            raise RuntimeError('드롭 직후 예외')

    def check(self): pass
    def activate(self): pass
    def restore(self): pass
    def verify(self, handle): assert handle == 30
    def move(self, point): return point
    def window_at(self, point): return 30


class WashOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = load_app()
        cls.engine = app.load_wash_module(app.WASH_ORDER_SOURCE, 'wash_order_test')

    def setUp(self):
        self.mes = FakeMes()
        self.pool = Mock()
        self.pool.get.return_value = self.mes
        self.stop = Mock()
        self.stop.wait.return_value = self.stop.is_set.return_value = False
        self.source = Mock(return_value=('id22', tuple('AABC')))
        env = patch.multiple(self.engine, visible_windows=lambda: [self.mes.target],
                             WindowsClicks=lambda target: self.mes, Pointer=lambda api: self.mes,
                             read_source=self.source)
        env.start()
        self.addCleanup(env.stop)

    def sync(self, inspect=False):
        return self.engine.run_order('22', None, self.stop, lambda text: None,
                                     pool=self.pool, inspect_only=inspect)

    def test_actual_number_and_mes_date_adjacent_repeat_and_second_run(self):
        self.assertEqual(self.engine.preview_mes_day(self.pool, self.stop), DAY)
        self.assertFalse(self.mes.plates)
        self.sync()
        self.assertEqual(self.mes.plates, ['22'])
        self.assertEqual(self.mes.names, list('ABC'))
        self.sync()
        self.assertEqual(self.mes.moves, [(2, 0)])
        self.assertEqual({c.args for c in self.source.call_args_list}, {(DAY, '22')})

    def test_split_company_stops_before_plate_click(self):
        self.source.return_value = ('id22', tuple('ABAC'))
        with self.assertRaisesRegex(self.engine.SplitCompanyError, '중복.*A.*1번 칸과 3번 칸'):
            self.sync()
        self.assertFalse(self.mes.plates or self.mes.moves)

    def test_wrong_plate_despite_identical_names_and_counts(self):
        self.mes.stuck = True
        with self.assertRaisesRegex(RuntimeError, '12번판'):
            self.sync()
        self.assertEqual(self.mes.plates, ['22'])
        self.assertFalse(self.mes.clicks or self.mes.moves)

    def test_production_day_changed_at_selection(self):
        self.mes.change_day = True
        with self.assertRaisesRegex(RuntimeError, '생산일'):
            self.sync()
        self.assertFalse(self.mes.clicks or self.mes.moves)

    def test_different_company_same_count(self):
        self.source.return_value = ('id22', tuple('ABD'))
        with self.assertRaisesRegex(RuntimeError, '업체가 달라'):
            self.sync()
        self.assertFalse(self.mes.clicks or self.mes.moves)

    def test_inspection_never_clicks(self):
        with self.assertRaises(RuntimeError):
            self.sync(inspect=True)
        self.mes.active = '22'
        self.assertIn('다름', self.sync(inspect=True))
        self.mes.names = list('ABC')
        self.assertIn('일치', self.sync(inspect=True))
        self.assertFalse(self.mes.plates or self.mes.clicks or self.mes.moves)

    def test_drop_error_after_save_never_repeats(self):
        self.mes.drop_error = True
        self.sync()
        self.assertEqual(self.mes.names, list('ABC'))
        self.assertEqual(self.mes.moves, [(2, 0)])
        self.assertGreaterEqual(self.mes.reads_after_drop, 2)

    def test_drop_error_without_change_never_repeats(self):
        self.mes.drop_error, self.mes.apply = True, False
        with self.assertRaisesRegex(RuntimeError, '같은 순서'):
            self.sync()
        self.assertEqual(self.mes.moves, [(2, 0)])
        self.assertGreater(self.mes.reads_after_drop, 0)

    def test_sequence_drag_cancel_restores_original(self):
        field, number = Mock(), Value('06')
        field.instate.return_value = False
        field.identify.return_value = 'textarea'
        field.winfo_fpixels.return_value = 10
        selector = self.engine.SequenceDrag(field, number)
        event = SimpleNamespace(x=8, y=6, x_root=40, y_root=50)
        selector.press(event)
        event.y_root += 160
        selector.motion(event)
        self.assertEqual(number.get(), '22')
        selector.cancel(event)
        self.assertEqual(number.get(), '06')
