"""생산일 입력의 실제 Windows 패킷과 포커스 검사를 외부 입력 없이 확인한다."""
import ctypes
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class MesDayKeysTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = ModuleType('order')
        host = Path(__file__).resolve().parents[1] / 'src' / 'host'
        for name in ('wash_order_windows.py', 'wash_mes_date.py', 'wash_order.py'):
            exec(compile((host / name).read_text(encoding='utf-8'), name, 'exec'), vars(cls.m))

    def setUp(self):
        self.u = Mock()
        with patch.object(ctypes, 'WinDLL', return_value=self.u, create=True):
            self.api = self.m.WindowsClicks(dict(pid=10, handle=11, title='ROOT MES'))
        self.api.verify = Mock()
        self.api.rect = lambda h: SimpleNamespace(left=79, top=191, right=173 if h == 20 else 155, bottom=211)
        self.api.click_handle = Mock()
        self.field = dict(handle=20, role=47, state_known=True, enabled=True, bounds=[79, 191, 94, 20])
        self.stop = SimpleNamespace(is_set=lambda: False, wait=lambda t: False)
        self.u.GetAsyncKeyState.return_value = 0
        self.u.GetForegroundWindow.return_value = 11
        self.u.GetWindowLongW.return_value = 0
        self.u.WindowFromPoint.return_value = 21
        self.u.IsChild.side_effect = lambda parent, child: (parent, child) == (20, 21)
        self.focus = 21

        def klass(handle, buf, size):
            buf.value = 'WindowsForms10.Window.8.app.0' if handle == 20 else 'WindowsForms10.EDIT.app.0'
            return len(buf.value)

        def focus(thread, ptr):
            ptr._obj.active, ptr._obj.focus = 11, self.focus
            return 1

        self.u.GetClassNameW.side_effect = klass
        self.u.GetGUIThreadInfo.side_effect = focus
        self.sent = []

        def send(count, items, size):
            self.assertEqual(size, ctypes.sizeof(self.api.Input))
            self.assertTrue(all(i.type == 1 for i in items))
            # KEYBDINPUT의 앞 8바이트는 Windows 32/64비트에서 동일하다.
            import struct
            self.sent.append([struct.unpack_from('<HHI', bytes(i.payload)) for i in items])
            return count

        self.send = self.u.SendInput.side_effect = send

    def enter(self, day='2026-12-23'):
        self.m.enter_mes_day(self.api, self.field, day, self.stop)

    def test_edit_child_only_iso_and_tab(self):
        self.enter()
        self.api.click_handle.assert_called_once()
        self.assertEqual(self.api.click_handle.call_args.args[0], 21)
        x, y, w, h = self.api.click_handle.call_args.kwargs['selection']
        self.assertTrue(79 <= x < x+w <= 155 and 191 <= y < y+h <= 211)
        keys = [(17, 0, 0), (65, 0, 0), (65, 0, 2), (17, 0, 2)]
        keys.extend((0, ord(c), action) for c in '2026-12-23' for action in (4, 6))
        self.assertEqual(self.sent, [keys + [(9, 0, 0), (9, 0, 2)]])

    def test_direct_editor_and_child_created_on_focus(self):
        self.focus = self.u.WindowFromPoint.return_value = 20
        self.enter()
        self.focus = 21
        self.u.WindowFromPoint.side_effect = [20, 21]
        self.enter()
        self.assertEqual(len(self.sent), 2)

    def test_reject_invalid_input_before_click(self):
        for day in ('2026-02-29', '2026-1-1', '20261223', '2026-12-23\r'):
            with self.assertRaises(RuntimeError):
                self.enter(day)
        for attrs in (dict(handle=11), dict(role=42), dict(enabled=False), dict(offscreen=True),
                      dict(password=True), dict(bounds=(79, 202, 94, 20))):
            with patch.dict(self.field, attrs), self.assertRaises(RuntimeError):
                self.enter()
        self.api.click_handle.assert_not_called()
        self.assertFalse(self.sent)

    def test_cover_wrong_focus_and_readonly(self):
        self.u.WindowFromPoint.return_value = 33
        with self.assertRaises(RuntimeError):
            self.enter()
        self.u.WindowFromPoint.return_value = 21
        self.u.GetWindowLongW.return_value = 0x800
        with self.assertRaises(RuntimeError):
            self.enter()
        self.api.click_handle.assert_not_called()
        self.u.GetWindowLongW.return_value = 0
        self.focus = 33
        with self.assertRaises(RuntimeError):
            self.enter()
        self.assertFalse(self.sent)

    def test_focus_lost_or_f9_after_click(self):
        self.api.click_handle.side_effect = lambda *a, **k: setattr(self.u.GetForegroundWindow, 'return_value', 88)
        with self.assertRaises((self.m.FocusLost, RuntimeError)):
            self.enter()
        self.u.GetForegroundWindow.return_value = 11
        self.api.click_handle.side_effect = lambda *a, **k: setattr(
            self.u.GetAsyncKeyState, 'side_effect', lambda vk: 0x8000 if vk == 0x78 else 0)
        with self.assertRaises(self.m.Stopped):
            self.enter()
        self.assertFalse(self.sent)

    def test_partial_send_releases_only_pressed_keys(self):
        self.u.SendInput.side_effect = lambda n, items, size: min(2, self.send(n, items, size))
        with self.assertRaises(RuntimeError):
            self.enter()
        self.assertEqual(self.sent[1:], [[(65, 0, 2), (17, 0, 2)]])
