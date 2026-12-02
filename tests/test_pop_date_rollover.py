"""세척완료의 POP 검사일 칸 자동 변경(사용자 요청 2026-12-02): 켜 둔 채로 밤 12시를 넘기면 그날 날짜로 바뀝니다.

켤 때 오늘 날짜를 넣는 것, 작업자·세척순번, 세척완료 실행 흐름, 날짜 폴더 칸(오전 8시)은 그대로입니다.
"""
import os
import time
import tkinter as tk
import unittest
from datetime import date, datetime
from unittest.mock import Mock, patch

import test_main_window_placement as placement
from test_host_stability import load_app


class PopDateDayTests(unittest.TestCase):
    def setUp(self):
        self.m = load_app()

    def test_the_day_starts_at_midnight(self):
        day = self.m.pop_date_day
        for now, expected in ((datetime(2026, 12, 1, 23, 59, 59), date(2026, 12, 1)),    # 밤 12시 전: 아직 그날
                              (datetime(2026, 12, 2, 0, 0, 0), date(2026, 12, 2)),       # 밤 12시 정각부터 다음 날
                              (datetime(2026, 12, 2, 7, 59, 59), date(2026, 12, 2)),     # 날짜 폴더(오전 8시)와는 따로
                              (datetime(2026, 12, 2, 8, 0, 0), date(2026, 12, 2)),
                              (datetime(2026, 11, 30, 23, 59, 59), date(2026, 11, 30)),  # 달이 바뀌는 밤
                              (datetime(2026, 12, 1, 0, 0, 0), date(2026, 12, 1)),
                              (datetime(2026, 12, 31, 23, 59, 59), date(2026, 12, 31)),  # 해가 바뀌는 밤
                              (datetime(2027, 1, 1, 0, 0, 0), date(2027, 1, 1)),
                              (datetime(2028, 2, 28, 23, 59, 59), date(2028, 2, 28)),    # 윤년
                              (datetime(2028, 2, 29, 0, 0, 0), date(2028, 2, 29)),
                              (datetime(2028, 3, 1, 0, 0, 0), date(2028, 3, 1))):
            self.assertEqual(day(now), expected, now)
        self.assertIn(day(), (day(datetime.now()), date.today()))


@unittest.skipUnless(os.environ.get('DISPLAY') or os.name == 'nt', 'requires Tk display')
class PopDateRolloverTests(unittest.TestCase):
    setUp = placement.MainWindowPlacementTests.setUp
    cleanup = placement.MainWindowPlacementTests.cleanup
    close_app = placement.MainWindowPlacementTests.close_app

    def launch(self, started=datetime(2026, 12, 1, 21, 30)):
        """12월 1일 밤 9시 반에 켠 것처럼: POP 검사일 칸은 2026-12-01.

        프로그램이 스스로 보는 시계(1초마다)는 켠 시각에 멈춰 둡니다 — 시각을 넘겨 주는 호출만 날짜를 넘깁니다.
        """
        real_day = self.m.pop_date_day
        self.stack.enter_context(patch.object(
            self.m, 'pop_date_day', lambda now=None: real_day(started if now is None else now)))
        root = tk.Tk()
        app = self.m.IntegrationApp(root)
        self.apps.append(app)
        app.messagebox = Mock()
        wash = app.wash_app
        self.assertEqual(wash.pop_date.get(), started.date().isoformat())
        self.assertEqual(wash.pop_day, started.date())
        root.update()
        return app, wash

    def log_text(self, app):
        return app.log.get('1.0', 'end')

    def test_starting_the_program_still_puts_today_in_the_box(self):
        before = date.today()
        root = tk.Tk(); app = self.m.IntegrationApp(root); self.apps.append(app)
        wash = app.wash_app
        self.assertIn(wash.pop_date.get(), (before.isoformat(), date.today().isoformat()))
        self.assertEqual(wash.input.get(), wash.pop_date.get())             # 칸에 보이는 글자도 같음
        self.assertEqual(wash.pop_day.isoformat(), wash.pop_date.get())
        self.assertFalse(wash.roll_pop_date(datetime.combine(wash.pop_day, datetime.min.time())))   # 켠 직후에는 바꿀 것이 없음
        self.assertNotIn('POP 검사일 자동 변경', self.log_text(app))

    def test_box_changes_to_the_new_day_at_midnight_and_only_then(self):
        app, wash = self.launch()
        for now in (datetime(2026, 12, 1, 21, 31), datetime(2026, 12, 1, 23, 59, 59)):
            self.assertFalse(wash.roll_pop_date(now), now)
            self.assertEqual(wash.pop_date.get(), '2026-12-01', now)
        self.assertNotIn('POP 검사일 자동 변경', self.log_text(app))
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0, 0)))
        self.assertEqual(wash.pop_date.get(), '2026-12-02')
        self.assertEqual(wash.input.get(), '2026-12-02')
        self.assertIn('POP 검사일 자동 변경(밤 12시): 2026-12-01 → 2026-12-02', self.log_text(app))
        self.assertEqual(wash.pop.iso_date(wash.pop_date.get()), '2026-12-02')   # START가 읽는 날짜
        # 같은 날에는 다시 바꾸지 않습니다.
        for now in (datetime(2026, 12, 2, 0, 0, 1), datetime(2026, 12, 2, 8, 0), datetime(2026, 12, 2, 23, 59, 59)):
            self.assertFalse(wash.roll_pop_date(now), now)
        self.assertEqual(self.log_text(app).count('POP 검사일 자동 변경'), 1)

    def test_start_after_midnight_runs_with_the_new_date(self):
        app, wash = self.launch()
        wash.worker.set('홍길동')
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0, 3)))
        started = []
        wash.work = lambda run, expected, numbers: started.append((run, dict(expected), list(numbers)))

        class WindowsName:
            name = 'nt'                                   # START는 Windows에서만 진행합니다

            def __getattr__(self, attribute):
                return getattr(os, attribute)

        with patch.object(self.m, 'os', WindowsName()), patch.object(self.m, 'complete_windows_ime', lambda: False):
            wash.launch(True)
            deadline = time.monotonic() + 5
            while not started and time.monotonic() < deadline:
                time.sleep(.005)
        wash.busy = False; wash.controls()
        self.assertEqual(started, [(True, {'date': '2026-12-02', 'worker': '홍길동', 'sequence': '06'}, list(range(1, 11)))])
        app.messagebox.showerror.assert_not_called()

    def test_only_the_date_box_changes(self):
        app, wash = self.launch()
        wash.worker.set('홍길동'); wash.sequence.set('07')
        status, layout_status = wash.status.get(), wash.layout_status.get()
        folder, year = app.folder_input.get(), app.year_input.get()
        states = [str(entry.cget('state')) for entry in wash.entries]
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0)))
        self.assertEqual(wash.pop_date.get(), '2026-12-02')
        self.assertEqual((wash.worker.get(), wash.sequence.get()), ('홍길동', '07'))
        self.assertEqual((wash.status.get(), wash.layout_status.get()), (status, layout_status))
        self.assertEqual((app.folder_input.get(), app.year_input.get()), (folder, year))   # 날짜 폴더 칸은 오전 8시에 따로
        self.assertEqual([str(entry.cget('state')) for entry in wash.entries], states)
        self.assertEqual(states, ['normal', 'normal', 'readonly'])
        self.assertFalse(wash.busy)
        for button in (wash.run_button, wash.layout_button):
            self.assertEqual(str(button.cget('state')), 'normal')

    def test_the_date_folder_rollover_does_not_touch_the_inspection_date(self):
        real_day = self.m.date_folder_day
        self.stack.enter_context(patch.object(
            self.m, 'date_folder_day', lambda now=None: real_day(datetime(2026, 12, 1, 21, 30) if now is None else now)))
        app, wash = self.launch()
        app.folder_input.delete(0, 'end'); app.folder_input.insert(0, '12.01')
        app.folder_day = date(2026, 12, 1)                                  # 날짜 폴더 칸도 12월 1일에 켠 것처럼
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0)))
        self.assertEqual(app.folder_input.get(), '12.01')                    # 밤 12시: POP 검사일만
        self.assertTrue(app.roll_date_folder(datetime(2026, 12, 2, 8, 0)))
        self.assertEqual(app.folder_input.get(), '12.02')                    # 오전 8시: 날짜 폴더만
        self.assertEqual(wash.pop_date.get(), '2026-12-02')
        self.assertEqual(self.log_text(app).count('POP 검사일 자동 변경'), 1)
        self.assertEqual(self.log_text(app).count('날짜 폴더 자동 변경'), 1)

    def test_a_date_typed_by_hand_stays_until_the_next_midnight(self):
        app, wash = self.launch()
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0)))
        wash.pop_date.set('2026-11-28')                                      # 지난 날 것을 처리하려고 고침
        for now in (datetime(2026, 12, 2, 0, 0, 5), datetime(2026, 12, 2, 8, 0), datetime(2026, 12, 2, 23, 59, 59)):
            self.assertFalse(wash.roll_pop_date(now), now)
            self.assertEqual(wash.pop_date.get(), '2026-11-28', now)
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 3, 0, 0)))
        self.assertEqual(wash.pop_date.get(), '2026-12-03')
        self.assertIn('POP 검사일 자동 변경(밤 12시): 2026-11-28 → 2026-12-03', self.log_text(app))

    def test_box_already_showing_the_new_day_is_left_alone(self):
        for typed in ('2026-12-02', '2026.12.2', '2026/12/02', '2026년 12월 2일'):   # START가 같은 날짜로 읽는 표기들
            app, wash = self.launch()
            wash.pop_date.set(typed)                                         # 밤 12시 전에 미리 고쳐 둠
            self.assertFalse(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0)), typed)
            self.assertEqual(wash.pop_date.get(), typed)
            self.assertNotIn('POP 검사일 자동 변경', self.log_text(app))
            wash.pop_date.set('2026-11-28')
            self.assertFalse(wash.roll_pop_date(datetime(2026, 12, 2, 0, 1)), typed)   # 그날 몫은 이미 지나감
            self.assertEqual(wash.pop_date.get(), '2026-11-28')

    def test_an_unreadable_or_empty_box_becomes_the_new_day(self):
        for typed, shown in (('', '(빈 칸)'), ('12.01', '12.01'), ('2026-13-45', '2026-13-45')):
            app, wash = self.launch()
            wash.pop_date.set(typed)
            self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0)), typed)
            self.assertEqual(wash.pop_date.get(), '2026-12-02')
            self.assertIn('POP 검사일 자동 변경(밤 12시): {} → 2026-12-02'.format(shown), self.log_text(app))

    def test_nothing_changes_while_a_run_is_going_and_the_box_changes_once_it_ends(self):
        app, wash = self.launch()
        wash.busy = True; wash.controls()                                    # 세척완료(또는 MES 정렬) 실행 중
        for now in (datetime(2026, 12, 2, 0, 0), datetime(2026, 12, 2, 0, 20)):
            self.assertFalse(wash.roll_pop_date(now), now)
            self.assertEqual(wash.pop_date.get(), '2026-12-01', now)
        self.assertEqual(str(wash.input.cget('state')), 'disabled')
        self.assertNotIn('POP 검사일 자동 변경', self.log_text(app))
        wash.busy = False; wash.controls()
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 20, 1)))
        self.assertEqual(wash.pop_date.get(), '2026-12-02')
        self.assertEqual(str(wash.input.cget('state')), 'normal')

    def test_a_file_job_on_the_main_tab_does_not_hold_the_change_back(self):
        app, wash = self.launch()
        app.set_busy(True, '파일만 가져오기 중...')                              # 가져오기는 POP 검사일을 쓰지 않습니다
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0)))
        self.assertEqual(wash.pop_date.get(), '2026-12-02')
        app.set_busy(False)

    def test_days_missed_while_the_pc_slept_catch_up_at_once(self):
        app, wash = self.launch(started=datetime(2026, 11, 27, 15, 0))       # 금요일 오후에 켜 둠
        self.assertEqual(wash.pop_date.get(), '2026-11-27')
        self.assertTrue(wash.roll_pop_date(datetime(2026, 11, 30, 8, 30)))   # 월요일 아침에 깨어남
        self.assertEqual(wash.pop_date.get(), '2026-11-30')
        self.assertEqual(self.log_text(app).count('POP 검사일 자동 변경'), 1)

    def test_month_and_year_change_write_the_date_like_the_start_value(self):
        app, wash = self.launch(started=datetime(2026, 11, 30, 22, 0))
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 1, 0, 0)))
        self.assertEqual(wash.pop_date.get(), '2026-12-01')
        app, wash = self.launch(started=datetime(2026, 12, 31, 22, 0))
        self.assertTrue(wash.roll_pop_date(datetime(2027, 1, 1, 0, 0)))
        self.assertEqual(wash.pop_date.get(), '2027-01-01')                  # 연도까지 든 날짜라 해가 바뀌어도 그대로 맞음
        self.assertEqual(wash.pop.iso_date(wash.pop_date.get()), '2027-01-01')

    def test_a_clock_set_back_follows_the_clock(self):
        app, wash = self.launch()
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 2, 0, 0)))
        self.assertTrue(wash.roll_pop_date(datetime(2026, 12, 1, 23, 50)))   # PC 시계를 바로잡아 전날로 돌아감
        self.assertEqual(wash.pop_date.get(), '2026-12-01')

    def test_running_program_checks_the_clock_by_itself(self):
        self.m.POP_DATE_POLL_MS = 20
        clock = [datetime(2026, 12, 1, 21, 30)]
        real_day = self.m.pop_date_day
        self.stack.enter_context(patch.object(
            self.m, 'pop_date_day', lambda now=None: real_day(clock[0] if now is None else now)))
        root = tk.Tk(); app = self.m.IntegrationApp(root); self.apps.append(app)
        wash = app.wash_app
        self.assertEqual(wash.pop_date.get(), '2026-12-01')                  # 켤 때의 날짜

        def run(seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                root.update(); time.sleep(.005)

        def wait_for(text):
            deadline = time.monotonic() + 5
            while wash.pop_date.get() != text and time.monotonic() < deadline:
                root.update(); time.sleep(.005)
            self.assertEqual(wash.pop_date.get(), text)

        run(.2)
        self.assertEqual(wash.pop_date.get(), '2026-12-01')
        clock[0] = datetime(2026, 12, 1, 23, 59, 59); run(.2)
        self.assertEqual(wash.pop_date.get(), '2026-12-01')
        clock[0] = datetime(2026, 12, 2, 0, 0, 0)
        wait_for('2026-12-02')
        clock[0] = datetime(2026, 12, 3, 0, 0, 0)                            # 다음 날도 이어서
        wait_for('2026-12-03')
        self.assertEqual(self.log_text(app).count('POP 검사일 자동 변경'), 2)
        # 탭을 옮겨 다녀도, 다른 탭을 보고 있어도 바뀝니다.
        app.tab_buttons['cnc'].invoke(); root.update()
        clock[0] = datetime(2026, 12, 4, 0, 0, 0)
        wait_for('2026-12-04')


if __name__ == '__main__':
    unittest.main()
