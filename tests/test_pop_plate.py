"""현장관리에서 한 판만 체크한다. 상단 입력·저장·확인창 조작은 허용하지 않는다."""
from contextlib import ExitStack
import unittest
from unittest.mock import patch

from test_host_stability import load_app
from test_wash_large_list import Stop
from wash_pop_site import PopSite


class PopPlateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        m = load_app()
        cls.plate = m.load_wash_module(m.POP_PLATE_SOURCE, 'pop_plate')
        cls.pop = m.load_wash_module(m.WASH_POP_SOURCE, 'pop')

    def arrange(self, numbers=('', '1', '11', '21', '10', '2')):
        rows = [(number, 'P%04d' % i, i % 10 + 1) for i, number in enumerate(numbers)]
        self.site = PopSite(rows)

    def check(self, number='01', capture=None):
        with ExitStack() as stack:
            site = self.site.install(self.pop, stack)
            fields = site.fields.copy()
            for module, name in [(self.plate, 'set_sequence'), (self.plate, 'clear_sequence'),
                                 (self.pop, 'ensure_sequence'), (self.pop, 'save_checked_pop')]:
                forbidden = stack.enter_context(patch.object(
                    module, name, create=True, side_effect=AssertionError(name)))
                stack.callback(forbidden.assert_not_called)
            stack.callback(site.click_handle.assert_not_called)
            stack.callback(self.assertEqual, fields, site.fields)
            return self.plate.check_plate(self.pop, site.target, number, site, capture or site.capture,
                                          Stop(), lambda *args: None, site.report('mes_rows')[0])

    def success(self, number, selected, clicks):
        result = self.check(number)
        self.assertEqual(result['check_status'], 'verified')
        self.assertEqual(result['target_count'], len(selected))
        self.assertEqual(result['save_status'], 'not_started')
        self.assertIs(result['save_performed'], False)
        self.assertEqual(sorted(self.site.clicks), clicks)
        self.assertEqual(self.site.selected(), selected)
        self.assertEqual(self.site.events, ['query'])

    def test_first_blank_then_one_only(self):
        self.arrange()
        self.success('01', [2], [2])

    def test_22_scans_all_38_rows_and_leaves_two_blanks(self):
        self.arrange([''] + ['22'] * 36 + [''])
        self.site.top = 12
        rows = list(range(2, 38))
        self.success('22', rows, rows)

    def test_matching_prechecked_row_is_not_toggled_off(self):
        self.arrange(('', '1', '01', '11'))
        self.site.toggle(2)
        self.success('01', [2, 3], [3])

    def test_matching_top_number_stays_unpadded(self):
        self.arrange()
        self.site.fields['세척순서'] = '1'
        self.success('01', [2], [2])

    def test_other_top_number_stops_before_query(self):
        for value in ('11', '2', '잘못된 번호'):
            with self.subTest(value=value):
                self.arrange()
                self.site.fields['세척순서'] = value
                with self.assertRaises(RuntimeError):
                    self.check()
                self.assertFalse(self.site.events or self.site.clicks)

    def test_wrong_plate_or_blank_already_checked(self):
        for row in (1, 3, 6):
            with self.subTest(row=row):
                self.arrange()
                self.site.toggle(row)
                with self.assertRaises(RuntimeError):
                    self.check()
                self.assertEqual(self.site.selected(), [row])
                self.assertFalse(self.site.events or self.site.clicks)

    def test_no_matching_number(self):
        self.arrange(('', '11', '21'))
        with self.assertRaises(RuntimeError):
            self.check()
        self.assertFalse(self.site.clicks)

    def test_same_project_is_selected_only_by_number(self):
        self.arrange(('', '2', '12', '21', '22', '02'))
        for row in self.site.rows:
            row['프로젝트No'] = 'P0001'
        self.success('02', [2, 6], [2, 6])

    def test_other_plate_selected_after_query_blocks_all_clicks(self):
        self.arrange()
        self.site.mutate_after_first_list_read = lambda: self.site.toggle(3)
        with self.assertRaises(RuntimeError):
            self.check()
        self.assertEqual(self.site.events, ['query'])
        self.assertEqual(self.site.selected(), [3])
        self.assertFalse(self.site.clicks)

    def test_final_snapshot_rejects_changed_plate_or_unexpected_check(self):
        for row, change in [(2, dict(세척순서='11')), (2, dict(선택='선택안됨')),
                            (1, dict(선택='선택')), (14, dict(세척순서='1'))]:
            with self.subTest(row=row, change=change):
                self.arrange(['', '1'] + ['11'] * 12)

                def capture(target, label, stop):
                    if label == '체크 검사 최종 상태 확인':
                        self.site.rows[row - 1].update(change)
                    return self.site.capture(target, label, stop)

                with self.assertRaises(RuntimeError):
                    self.check(capture=capture)
                self.assertEqual(self.site.clicks, [2])
