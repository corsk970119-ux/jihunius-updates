"""현장관리에서 한 판만 체크하고 위쪽에 그 번호를 입력한다. 저장·확인창 조작은 허용하지 않는다."""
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
            stack.enter_context(patch.object(self.pop, 'SEQUENCE', self.plate.code(number)))

            def enter(pop, api, field, value, stop):
                self.assertEqual(field['handle'], 8102)
                self.assertEqual(site.captures[-1][1], '체크 검사 최종 상태 확인')
                self.assertEqual(site.selected(), [
                    i for i, row in enumerate(site.rows, 1)
                    if self.plate.code(row['세척순서']) == self.plate.code(number)])
                self.assertFalse(site.fields['세척순서'])
                site.fields['세척순서'] = value
                site.events.append('type ' + value)

            stack.enter_context(patch.object(self.plate, '_sequence_keys', side_effect=enter))
            for module, name in [(self.pop, 'ensure_sequence'), (self.pop, 'save_checked_pop')]:
                forbidden = stack.enter_context(patch.object(
                    module, name, create=True, side_effect=AssertionError(name)))
                stack.callback(forbidden.assert_not_called)
            stack.callback(site.click_handle.assert_not_called)
            for name in ('검사일', '작업자', '프로젝트No'):
                stack.callback(lambda key=name: self.assertEqual(fields[key], site.fields[key]))
            return self.plate.check_plate(self.pop, site.target, number, site, capture or site.capture,
                                          Stop(), lambda *args: None, site.report('mes_rows')[0])

    def success(self, number, selected, clicks):
        previous = self.site.fields['세척순서']
        result = self.check(number)
        self.assertEqual(result['check_status'], 'verified')
        self.assertEqual(result['target_count'], len(selected))
        self.assertEqual(result['save_status'], 'not_started')
        self.assertIs(result['save_performed'], False)
        self.assertEqual(sorted(self.site.clicks), clicks)
        self.assertEqual(self.site.selected(), selected)
        raw = 'O' if number == 'O' else str(int(number))
        self.assertEqual(self.site.events, ['query'] if previous else ['query', 'type ' + raw])
        self.assertEqual(self.site.fields['세척순서'], previous or raw)
        self.assertEqual(self.site.captures[-1][1], 'POP 상단 세척순서 확인')

    def test_prechecked_all_still_enters_number(self):
        self.arrange(('', '1', '11'))
        self.site.toggle(2)
        self.success('1', [2], [])

    def test_special_and_two_digit_numbers(self):
        for number in ('29', '30', 'O'):
            self.arrange(('', '1', '11', number))
            self.success(number, [4], [4])

    def test_changed_check_after_typing_is_detected(self):
        self.arrange(('', '1', '11'))
        def capture(target, label, stop):
            if label == 'POP 상단 세척순서 확인':
                self.site.toggle(2)
            return self.site.capture(target, label, stop)
        with self.assertRaises(RuntimeError):
            self.check(capture=capture)
        self.assertEqual(self.site.events, ['query', 'type 1'])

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
