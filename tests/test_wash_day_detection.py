"""세척일보 생산일. 화면에 보이는 날짜와 다른 표의 날짜를 혼동하지 않는다."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_host_stability import load_app
import test_wash_order_engine as fixture
from test_wash_order_engine import FakeMes


DAY = '2026-12-24'


class WashDayDetectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = load_app()
        cls.engine = app.load_wash_module(app.WASH_ORDER_SOURCE, 'wash_day_detection')

    def setUp(self):
        self.mes = FakeMes()
        self.mes.day = DAY
        self.stop = Mock()
        self.stop.wait.return_value = self.stop.is_set.return_value = False
        self.source = Mock(return_value=('id22', tuple('AABC')))
        self.enter = Mock()
        env = patch.multiple(self.engine, os=SimpleNamespace(name='posix'),
                             visible_windows=lambda: [self.mes.target], WindowsClicks=lambda target: self.mes,
                             Pointer=lambda api: self.mes, read_source=self.source, enter_mes_day=self.enter)
        env.start()
        self.addCleanup(env.stop)

    def screen(self, *args, extra_grid=(0, 179, 1918, 444), **field):
        report = FakeMes.capture(self.mes, self.mes.target, '', self.stop)
        items = report['records']
        date = next(n for n in items if n['handle'] == 12)
        date.update(field)
        items.append(dict(kind='element', role=41, name='생산일', bounds=(47, 191, 31, 20),
                          id=800, handle=80, parent=-1, enabled=True, state_known=True))
        if extra_grid:
            items.insert(0, dict(kind='element', role=24, name='표', bounds=extra_grid, id=801,
                                 handle=81, parent=-1, enabled=True, state_known=True))
        return report

    def sync(self, day=DAY):
        pool = Mock()
        pool.get.return_value = self.mes
        return self.engine.run_order('22', day, self.stop, lambda text: None, pool=pool)

    def assert_day(self, report):
        self.assertEqual(self.engine.mes_production_controls(report)[2], DAY)
        self.assertEqual(self.engine.Page(report).day, DAY)

    def test_date_between_tab_and_real_plate_headers_despite_other_tables(self):
        for bounds in ((0, 179, 1918, 444), (40, 179, 300, 444), (0, 223, 24, 400)):
            with self.subTest(bounds=bounds):
                self.assert_day(self.screen(extra_grid=bounds))

    def test_production_label_and_editor_before_grid_layout(self):
        report = self.screen()
        report['records'] = [n for n in report['records'] if n['handle'] not in (20, 30)]
        self.assertEqual(self.engine.mes_production_controls(report)[2], DAY)

    def test_msaa_text_with_direction_marks_or_description_only(self):
        for field in (dict(name='', value='\u200e2026\u200f-12-\u200e24'),
                      dict(name='', value='', description=DAY)):
            with self.subTest(field=field):
                self.assert_day(self.screen(extra_grid=None, **field))

    def test_disabled_date_can_be_read_but_cannot_be_edited(self):
        self.mes.capture = lambda *args: self.screen(extra_grid=None, enabled=False)
        self.assert_day(self.mes.capture())
        with self.assertRaises(RuntimeError):
            self.sync('2026-12-23')
        self.enter.assert_not_called()
        self.assertFalse(self.mes.actions or self.mes.moves)

    def test_unresolved_conflict_or_date_outside_header_stops_before_query(self):
        for conflict in (False, True):
            with self.subTest(conflict=conflict):
                report = self.screen(extra_grid=None)
                items = report['records']
                field = next(n for n in items if n['handle'] == 12)
                if conflict:
                    items.append(dict(field, handle=82, id=802, name='2026-12-23', value='2026-12-23'))
                else:
                    field.update(bounds=(79, 653, 94, 20))
                self.mes.capture = lambda *args: report
                with self.assertRaises(RuntimeError):
                    self.engine.Page(report)
                with self.assertRaises(RuntimeError):
                    self.sync()
                self.enter.assert_not_called()
                self.assertFalse(self.mes.actions or self.mes.moves or self.source.called)

    def test_same_day_with_enclosing_table_queries_once_before_moving(self):
        self.mes.capture = self.screen
        self.sync()
        self.enter.assert_not_called()
        self.assertEqual(self.mes.queries, [DAY])
        self.assertEqual(self.mes.actions, ['조회', '판 선택'])
        self.assertEqual({c.args for c in self.source.call_args_list}, {(DAY, '22')})
        self.assertEqual(self.mes.names, list('ABC'))

    def test_date_disappearing_after_query_never_triggers_second_query_or_move(self):
        self.mes.capture = lambda *args: self.screen(name='', value='') if self.mes.queries else self.screen()
        with self.assertRaises(RuntimeError):
            self.sync()
        self.assertEqual(self.mes.queries, [DAY])
        self.enter.assert_not_called()
        self.assertFalse(self.mes.plates or self.mes.moves or self.source.called)

    def test_current_value_wins_and_scoped_reads_keep_production_editor(self):
        report = self.screen(name='2026-12-23', description='2026-12-22')
        self.assert_day(report)
        reader = SimpleNamespace(table_handles=(20, 30))
        handles = self.engine.WashReader.window_scope(reader, report)
        self.assertIn(12, handles)
        self.assertNotIn(81, handles)

    def test_exact_one_plate_screen_and_production_day_independent_of_detail_day(self):
        def one_plate(*args):
            report = self.screen()
            records = report['records']
            panel = next(n for n in records if n['handle'] == 20 and n['name'] == '데이터 패널')
            panel['child_count'] = 1
            rows = [n for n in records if n['parent'] == panel['id']]
            removed = {row['id'] for row in rows[1:]}
            report['records'] = [n for n in records if n['parent'] not in removed and n['id'] not in removed]
            for n in report['records']:
                if n['parent'] == rows[0]['id']:
                    n['value'] = {'세척':'1', '거래처수':'3', '설비수':'3', '건수':'6'}[n['name']]
                if n['handle'] == 30 and n['role'] == 29 and n['name'] == '건수':
                    n['value'] = '4' if n['bounds'][1] == 288 else '1'
            return report
        self.mes.capture = one_plate
        self.mes.names = list('ABC')
        self.mes.active = '1'
        pool = Mock()
        pool.get.return_value = self.mes
        with patch.object(fixture, 'PLATES', ('1',) + fixture.PLATES[1:]):
            self.engine.run_order('1', DAY, self.stop, lambda text: None, pool=pool)
        self.assertEqual(self.mes.plates, ['1'])
        self.assertEqual(self.mes.queries, [DAY])
        self.assertEqual(self.mes.actions, ['조회', '판 선택'])
        self.assertEqual({c.args for c in self.source.call_args_list}, {(DAY, '1')})
        self.enter.assert_not_called()
        self.assertFalse(self.mes.moves)

    def test_missing_date_report_has_geometry_and_no_cell_contents(self):
        report = self.screen(name='', value='')
        with self.assertRaises(self.engine.ProductionDateError) as exc:
            self.engine.mes_production_controls(report)
        diagnostic = self.engine.RunReport().finish(exc.exception)
        self.assertIn('40, 223, 300, 400', diagnostic)
        self.assertIn('79, 191, 94, 20', diagnostic)
        self.assertNotIn('2026-12-01', diagnostic)
