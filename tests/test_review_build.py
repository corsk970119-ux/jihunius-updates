"""검토용 exe 로 켠 지후니우스(사용자 요청 2026-12-10).

"검토본 깐다고 이 PC에 적용이 되어버리면 검토본을 받아서 해보는 의미가 없는데 … 따로 운용되야 의미가 있는데"

검토용 exe(tools/build_launcher.py --review)는 프로그램을 %LOCALAPPDATA%\\Jihunius\\review\\<버전-해시> 에 따로 풉니다.
안에 든 프로그램은 배포할 것과 같은 파일이므로, 검토용인지는 풀린 자리로만 압니다. 여기서는 프로그램 쪽을 봅니다:
자리로 검토용을 알아보는지, 창에 "검토용"이 적히는지, 켜져 있는 동안 이름표(mutex)를 드는지.
exe 쪽(따로 풀리는지, 원래 것이 켜져 있으면 안 켜는지)은 tests/test_launcher.py 에 있습니다.
"""
import gc
import os
import tempfile
import tkinter as tk
import unittest
from contextlib import ExitStack
from pathlib import Path, PureWindowsPath
from unittest.mock import Mock, patch

from test_host_stability import load_app

TAG = '2026.12.11.1-ab12cd34'


class ReviewPlaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def test_program_unpacked_by_the_review_exe_knows_it_is_a_review(self):
        m = self.m
        self.assertEqual(m.review_tag(Path('/x/AppData/Local/Jihunius/review') / TAG), TAG)
        self.assertEqual(m.review_tag(PureWindowsPath(r'C:\Users\cnc\AppData\Local\Jihunius\review') / TAG), TAG)
        self.assertEqual(m.review_tag(PureWindowsPath(r'c:\users\cnc\appdata\local\jihunius\Review') / TAG), TAG)

    def test_installed_program_and_other_places_are_not_reviews(self):
        m = self.m
        self.assertEqual(m.review_tag(), '')                                          # 저장소에서 켠 것
        for folder in (r'C:\Users\cnc\AppData\Local\Jihunius\app',                    # 원래 exe 가 푸는 자리
                       r'C:\Users\cnc\AppData\Local\Jihunius\review',
                       r'C:\Users\cnc\AppData\Local\Jihunius\review\app',
                       r'C:\Users\cnc\AppData\Local\Jihunius\review\2026.12.11.1',
                       r'C:\Users\cnc\AppData\Local\Jihunius\review\2026.12.11.1-AB12CD34',
                       r'C:\Users\cnc\AppData\Local\Jihunius\review\2026.12.11-ab12cd34',
                       r'C:\Users\cnc\Desktop\review\2026.12.11.1-ab12cd34',           # 사용자가 만든 같은 이름의 폴더
                       r'C:\Users\cnc\AppData\Local\Jihunius\app\2026.12.11.1-ab12cd34',
                       r'\\192.168.0.50\생산공유폴더\지후니우스'):
            with self.subTest(folder=folder):
                self.assertEqual(m.review_tag(PureWindowsPath(folder)), '')

    def test_review_holds_a_named_mark_the_review_exe_can_look_for(self):
        m = self.m
        library = Mock()
        library.CreateMutexW.return_value = 1234
        with patch.object(m, 'ctypes', Mock(WinDLL=Mock(return_value=library), c_void_p=object, c_int=object,
                                            c_wchar_p=object)), patch.object(m.os, 'name', 'nt'):
            self.assertTrue(m.hold_review_mark(TAG))
        library.CreateMutexW.assert_called_once_with(None, 0, 'Local\\JihuniusReview-' + TAG)
        self.assertEqual(m._REVIEW_MARK, 1234)                                        # 닫지 않고 들고 있음

    def test_no_mark_for_the_installed_program_or_outside_windows(self):
        m = self.m
        opened = Mock()
        with patch.object(m, 'ctypes', Mock(WinDLL=opened)):
            with patch.object(m.os, 'name', 'nt'):
                self.assertFalse(m.hold_review_mark(''))                               # 원래 지후니우스
            self.assertFalse(m.hold_review_mark(TAG))                                  # Windows 가 아님
        opened.assert_not_called()

    def test_failing_to_hold_the_mark_does_not_stop_the_review(self):
        m = self.m
        with patch.object(m, 'ctypes', Mock(WinDLL=Mock(side_effect=OSError('no kernel32')))), \
                patch.object(m.os, 'name', 'nt'):
            self.assertFalse(m.hold_review_mark(TAG))

    def test_mark_is_held_before_the_window_exists(self):
        # 검토용 exe 는 '지후니우스' 창이 보이는데 이름표가 없으면 원래 것이 켜져 있다고 봅니다. 그래서 창보다 먼저 듭니다.
        m = self.m
        order = []

        class Stop(Exception):
            pass

        def window(*args, **kwargs):
            order.append('window')
            raise Stop()

        lease = Mock()
        with patch.object(m.SuiteUpdater, 'managed_context', return_value={'current': {}}), \
                patch.object(m.SuiteUpdater, 'managed_lease', return_value=lease), \
                patch.object(m, 'review_tag', return_value=TAG), \
                patch.object(m, 'hold_review_mark', side_effect=lambda tag: order.append(('mark', tag))), \
                patch.object(m, 'configure_windows_app_identity'), \
                patch.object(m.SuiteStorage, 'startup_check'), \
                patch.object(tk, 'Tk', side_effect=window), patch.object(m.sys, 'argv', ['지후니우스.pyw']):
            with self.assertRaises(Stop):
                m.main()
        self.assertEqual(order, [('mark', TAG), 'window'])
        lease.release.assert_called_once_with()


class ReviewWindowTests(unittest.TestCase):
    """실제 창: 검토용으로 켠 것만 제목 옆에 '검토용'이 적힙니다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, LOCALAPPDATA=self.tmp.name, APPDATA=self.tmp.name))
        self.m = load_app(); self.apps = []; self.addCleanup(self.cleanup)
        self.stack.enter_context(patch.object(self.m.MachineMonitor, 'start'))
        self.stack.enter_context(patch.object(self.m.IntegrationApp, 'refresh_destination'))
        self.stack.enter_context(patch.object(self.m.IntegrationApp, 'refresh_handover'))
        tray = Mock(); tray.start.return_value = True; tray.available = True
        self.tray = self.stack.enter_context(patch.object(self.m, 'SuiteWindowsTray', return_value=tray))

        def children(*args, **kwargs):
            value = Mock(); value.running_keys.return_value = []; value.material_visible.return_value = False
            value.sessions = {}
            return value
        self.stack.enter_context(patch.object(self.m, 'SuiteCompanionManager', side_effect=children))

    def cleanup(self):
        for app in self.apps:
            if not app._suite_stopped:
                for timer in app.window.tk.call('after', 'info'):
                    app.window.after_cancel(timer)
                app._finish_suite_shutdown()
        self.apps.clear(); self.m = None; gc.collect()

    def launch(self, review=False):
        if review:
            self.stack.enter_context(patch.object(
                self.m, 'APP_DIR', Path(self.tmp.name) / 'Jihunius' / 'review' / TAG))
        root = tk.Tk(); app = self.m.IntegrationApp(root); self.apps.append(app); root.update()
        return app

    def test_installed_program_shows_no_review_mark(self):
        app = self.launch()
        self.assertIsNone(app.review_label)
        self.assertEqual(app.window.title(), '지후니우스')
        self.assertEqual(self.tray.call_args.kwargs['title'], '지후니우스')

    def test_review_is_marked_beside_the_title_with_its_version(self):
        app = self.launch(review=True)
        self.assertEqual(str(app.review_label.cget('text')), '검토용\n' + self.m.SUITE_APP_VERSION)
        self.assertTrue(app.review_label.winfo_ismapped())
        self.assertGreater(app.review_label.winfo_x(), app.title_label.winfo_x())      # 제목 바로 오른쪽
        self.assertLess(app.review_label.winfo_x(), app._suite_buttons['wash-log'].winfo_x())
        # 창 제목은 exe 가 떠 있는 창을 찾는 이름이라 원래 것과 같습니다(원래 exe 를 눌러도 또 켜지지 않게).
        self.assertEqual(app.window.title(), '지후니우스')
        self.assertEqual(self.tray.call_args.kwargs['title'], '지후니우스 검토용')

    def test_review_mark_does_not_push_the_header_buttons_out_at_the_narrowest_window(self):
        plain = self.launch()
        limit = plain.minimum_width
        app = self.launch(review=True)
        self.assertLessEqual(app.minimum_width, self.m.MAIN_WIDTH_LIMIT)
        app.window.geometry('{}x{}'.format(app.minimum_width, app.window.winfo_height())); app.window.update()
        row = app.title_label.master
        for key, button in app._suite_buttons.items():
            with self.subTest(button=key):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_x() + button.winfo_width(), row.winfo_width())
                self.assertLessEqual(button.winfo_x() + button.winfo_width(), app.header_actions.winfo_x()
                                     if app.header_actions.winfo_ismapped() and app.header_actions.winfo_width() > 1
                                     else row.winfo_width())
        self.assertGreaterEqual(app.minimum_width, limit)                             # 원래 것보다 좁아지지는 않음


if __name__ == '__main__':
    unittest.main()
