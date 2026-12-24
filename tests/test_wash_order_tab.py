"""세척동기화 탭과 CNC 날짜 폴더의 독립 동작을 실제 Tk 창에서 확인합니다."""
import os
import threading
import unittest
from datetime import date, datetime, timedelta
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_main_window_placement as placement


@unittest.skipUnless(os.environ.get('DISPLAY') or os.name == 'nt', 'requires Tk display')
class WashOrderTabTests(unittest.TestCase):
    setUp = placement.MainWindowPlacementTests.setUp
    cleanup = placement.MainWindowPlacementTests.cleanup
    close_app = placement.MainWindowPlacementTests.close_app
    launch = placement.MainWindowPlacementTests.launch

    def open_wash(self):
        if os.name == 'nt':
            self.stack.enter_context(patch.object(self.m.WashApp, 'refresh_day'))
        app = self.launch()
        app.tab_buttons['wash'].invoke()
        app.window.update()
        self.assertEqual(app.active_tab, 'wash')
        return app, app.wash_app

    def test_wash_page_shows_editable_pop_inputs_and_read_only_mes_day(self):
        before = date.today()
        app, wash = self.open_wash()
        self.assertEqual(app.tab_buttons['wash'].cget('text'), '세척동기화')
        self.assertIn(wash.pop_date.get(), (before.isoformat(), date.today().isoformat()))
        self.assertEqual(wash.date_input.get(), wash.pop_date.get())
        for widget, var, text in ((wash.date_input, wash.pop_date, '2026-12-24'),
                                  (wash.worker_input, wash.worker, '홍길동')):
            self.assertTrue(widget.instate(['!disabled', '!readonly']))
            widget.delete(0, 'end')
            widget.insert(0, text)
            self.assertEqual(var.get(), text)
        self.assertTrue(callable(wash.order.run_order))
        self.assertEqual(wash.mes_day.get(), '실행 시 확인')
        self.assertTrue(wash.date_field.instate(['readonly']))
        self.assertTrue(wash.copy_button.instate(['disabled']))
        for button, text in ((wash.run_button, 'START'), (wash.inspect_button, '순서 확인'),
                             (wash.mes_button, 'MES만 동기화'),
                             (wash.refresh_button, '다시 읽기'), (wash.copy_button, '점검 결과 복사')):
            self.assertEqual(button.cget('text'), text)
            self.assertTrue(button.winfo_ismapped(), text)
        self.assertFalse(wash.layout_button.winfo_ismapped())

    def test_typing_or_selecting_one_plate_does_not_start_a_run(self):
        app, wash = self.open_wash()
        field = wash.input
        self.assertIsInstance(field, ttk.Combobox)
        self.assertEqual((field.get(), wash.sequence.get()), ('06', '06'))
        self.assertEqual(str(field.cget('state')), 'normal')
        choices = tuple('{:02d}'.format(n) for n in range(1, 31)) + ('O',)
        self.assertEqual(tuple(wash.order.SEQUENCES), choices)
        self.assertEqual(tuple(field.cget('values')), choices)
        with patch.object(wash.order, 'run_order') as run:
            field.delete(0, 'end')
            field.insert(0, '22')
            self.assertEqual(wash.sequence.get(), '22')
            for number in ('02', '29', '30', 'O'):
                field.current(choices.index(number))
                field.event_generate('<<ComboboxSelected>>')
                app.window.update()
                self.assertEqual(wash.sequence.get(), number)
                self.assertFalse(wash.busy)
            run.assert_not_called()
        app.tab_buttons['mes'].invoke()
        app.tab_buttons['wash'].invoke()
        app.window.update()
        self.assertEqual(field.get(), 'O')

    def test_busy_state_prevents_another_job_but_allows_stop(self):
        app, wash = self.open_wash()
        controls = (wash.input, wash.date_input, wash.worker_input, wash.inspect_button,
                    wash.run_button, wash.mes_button, wash.refresh_button, wash.layout_button)
        wash.busy = True
        wash.controls()
        try:
            for widget in controls:
                self.assertTrue(widget.instate(['disabled']), str(widget))
            self.assertFalse(wash.stop.is_set())
            wash.stop_button.invoke()
            self.assertTrue(wash.stop.is_set())
        finally:
            wash.busy = False
            wash.controls()
        for widget in controls:
            self.assertFalse(widget.instate(['disabled']), str(widget))

    def prepare_actions(self):
        app, wash = self.open_wash()
        app.messagebox = Mock()
        # Windows 입력과 공유 폴더 접근을 막고 작업을 같은 스레드에서 실행합니다.
        def run(number, day, stop, progress, pool, target, diag, inspect_only):
            diag.day = '2026-12-23'
            return '순서 일치'

        def start_job(target, args, daemon):
            return SimpleNamespace(start=lambda: target(*args))

        self.stack.enter_context(patch.object(self.m, 'defer_ime_commit', return_value=False))
        self.stack.enter_context(patch.object(wash.order, 'visible_windows', return_value=[]))
        self.stack.enter_context(patch.object(app, 'suspend_machine_alerts'))
        self.stack.enter_context(patch.object(self.m, 'SuiteStorage', SimpleNamespace(folder=lambda name: self.tmp.name)))
        self.stack.enter_context(patch.object(self.m, 'run_bounded', side_effect=lambda fn: fn()))
        marker = self.stack.enter_context(patch.object(self.m, 'WashRunMarker'))
        marker.return_value.other.return_value = None
        engine = self.stack.enter_context(patch.object(wash.order, 'run_order', side_effect=run))
        pop = self.stack.enter_context(patch.object(wash, 'check_pop', return_value=3))
        self.save_pop = self.stack.enter_context(patch.object(wash.pop, 'save_checked_pop'))
        self.enter_sequence = self.stack.enter_context(patch.object(wash.pop, 'ensure_sequence'))
        self.actions = Mock()
        self.actions.attach_mock(engine, 'mes')
        self.actions.attach_mock(pop, 'pop')
        self.marker = marker
        self.fake_threading = SimpleNamespace(Thread=Mock(side_effect=start_job), Event=threading.Event)
        wash.mes_day.set('2026-12-22')
        wash.pop_date.set('2026-12-24')
        wash.sequence.set('2')
        return wash

    def press(self, wash, button):
        with patch.object(self.m, 'os', SimpleNamespace(name='nt')), patch.object(self.m, 'threading', self.fake_threading):
            button.invoke()
        wash.poll()
        self.assertFalse(wash.busy)
        self.save_pop.assert_not_called()
        self.enter_sequence.assert_not_called()

    def test_start_reads_fresh_mes_day_then_checks_pop_without_saving(self):
        wash = self.prepare_actions()
        wash.worker.set('홍길동')
        self.press(wash, wash.run_button)
        self.assertEqual([call[0] for call in self.actions.mock_calls], ['mes', 'pop'])
        args = self.actions.mes.call_args.args
        self.assertEqual(args[:2], ('2', None))
        self.assertIs(args[-1], False)
        self.actions.pop.assert_called_once_with(
            {'date': '2026-12-24', 'worker': '홍길동', 'sequence': '02'}, args[-2])
        self.assertEqual(wash.mes_day.get(), '2026-12-23')
        self.assertEqual(wash.pop_date.get(), '2026-12-24')
        self.assertEqual(wash.input.get(), '02')
        self.assertIn('저장 안 함', wash.status.get())
        self.marker.return_value.release.assert_called_once()

    def test_start_rejects_blank_worker_before_changing_mes(self):
        wash = self.prepare_actions()
        wash.worker.set('   ')
        self.press(wash, wash.run_button)
        self.actions.mes.assert_not_called()
        self.actions.pop.assert_not_called()
        self.marker.assert_not_called()

    def test_failed_mes_order_prevents_pop_check(self):
        wash = self.prepare_actions()
        wash.worker.set('홍길동')
        self.actions.mes.side_effect = RuntimeError('선택한 판이 다릅니다.')
        self.press(wash, wash.run_button)
        self.actions.mes.assert_called_once()
        self.actions.pop.assert_not_called()
        self.marker.return_value.release.assert_called_once()

    def test_mes_only_and_inspect_need_no_worker_and_never_start_pop(self):
        wash = self.prepare_actions()
        wash.worker.set('')
        for button, plate, inspecting in ((wash.inspect_button, 'O', True), (wash.mes_button, '2', False)):
            wash.sequence.set(plate)
            wash.mes_day.set('2026-12-22')
            self.press(wash, button)
            self.actions.mes.assert_called_once()
            self.assertEqual(self.actions.mes.call_args.args[:2], (plate, None))
            self.assertIs(self.actions.mes.call_args.args[-1], inspecting)
            self.assertEqual(self.marker.called, not inspecting)
            self.actions.mes.reset_mock()
            self.assertEqual(wash.mes_day.get(), '2026-12-23')
            self.assertEqual(wash.input.get(), 'O' if inspecting else '02')
            self.assertFalse(wash.copy_button.instate(['disabled']))
        self.actions.pop.assert_not_called()
        self.marker.return_value.release.assert_called_once()

    def test_pop_midnight_rollover_leaves_mes_day_plate_worker_and_cnc_folder_alone(self):
        app, wash = self.open_wash()
        today = date.fromisoformat(wash.pop_date.get())
        tomorrow = today + timedelta(days=1)
        wash.pop_date.set('2026-11-28')
        wash.worker.set('홍길동')
        wash.mes_day.set('2026-12-23')
        wash.sequence.set('22')
        folder = app.folder_input.get()
        wash.roll_pop_date(datetime.combine(today, datetime.max.time()))
        self.assertEqual(wash.date_input.get(), '2026-11-28')
        wash.roll_pop_date(datetime.combine(tomorrow, datetime.min.time()))
        self.assertEqual(wash.date_input.get(), tomorrow.isoformat())
        self.assertEqual((wash.mes_day.get(), wash.worker.get(), wash.input.get()), ('2026-12-23', '홍길동', '22'))
        self.assertEqual(app.folder_input.get(), folder)

    def test_cnc_folder_still_rolls_at_eight_without_changing_the_plate_or_mes_day(self):
        real_day = self.m.date_folder_day
        self.stack.enter_context(patch.object(
            self.m, 'date_folder_day', lambda now=None: real_day(datetime(2026, 12, 1, 21, 30) if now is None else now)))
        app, wash = self.open_wash()
        wash.sequence.set('22')
        wash.mes_day.set('2026-11-28')
        wash.pop_date.set('2026-12-01')
        app.folder_input.delete(0, 'end')
        app.folder_input.insert(0, '12.01')
        app.folder_day = date(2026, 12, 1)
        self.assertFalse(app.roll_date_folder(datetime(2026, 12, 2, 0, 0)))
        self.assertFalse(app.roll_date_folder(datetime(2026, 12, 2, 7, 59, 59)))
        self.assertEqual(app.folder_input.get(), '12.01')
        self.assertTrue(app.roll_date_folder(datetime(2026, 12, 2, 8, 0)))
        self.assertEqual(app.folder_input.get(), '12.02')
        self.assertEqual((wash.input.get(), wash.mes_day.get()), ('22', '2026-11-28'))
        self.assertEqual(wash.pop_date.get(), '2026-12-01')
        self.assertEqual(app.log.get('1.0', 'end').count('날짜 폴더 자동 변경'), 1)
