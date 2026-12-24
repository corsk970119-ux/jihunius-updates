"""내장 세척 동기화의 실제 Pointer에 Windows 입력·판독만 모사한다."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from test_host_stability import load_app


START = (434, 445)
CELL = (390, 435, 179, 21)
PREVIOUS = (100, 298)


class WashPointerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = load_app()
        cls.engine = app.load_wash_module(app.WASH_ORDER_SOURCE, 'wash_pointer_test')

    def setUp(self):
        self.position = PREVIOUS
        self.moves = []
        self.buttons = []
        self.stale = False
        self.offset = (0, 0)
        self.u = u = Mock()
        u.GetSystemMetrics.side_effect = {23: 0, 76: 0, 77: 0, 78: 1920, 79: 1080}.__getitem__
        u.GetCursorPos.side_effect = self.read_position
        u.SetCursorPos.side_effect = self.place
        u.GetForegroundWindow.return_value = 11
        u.GetAsyncKeyState.return_value = 0
        u.GetDoubleClickTime.return_value = 500
        u.WindowFromPoint.return_value = 30
        api = SimpleNamespace(u=u, target={'handle': 11})
        self.pointer = p = self.engine.Pointer(api, sleep=lambda delay: None)
        p.grid = 30
        p.press_cell = CELL
        p._send = self.send

    def read_position(self, ref):
        if self.stale and self.moves:
            self.stale = False
            ref._obj.x, ref._obj.y = PREVIOUS
        else:
            ref._obj.x, ref._obj.y = self.position
        return True

    def place(self, x, y):
        self.moves.append((x, y))
        self.position = (x + self.offset[0], y + self.offset[1])
        return True

    def send(self, flags, x=0, y=0, data=0):
        if flags & 1:
            self.place(x * 1920 // 65536, y * 1080 // 65536)
        if flags & 0x1e:
            self.buttons.append(flags)

    def test_late_first_read_does_not_aim_past_first_company(self):
        self.stale = True
        self.assertEqual(self.pointer.move(START), START)
        self.assertFalse(self.stale)
        self.assertTrue(self.moves)
        for x, y in self.moves:
            self.assertLessEqual(abs(x - START[0]), 1)
            self.assertLessEqual(abs(y - START[1]), 1)
        self.assertEqual(self.buttons, [])

    def test_blocked_initial_motion_falls_back_before_press(self):
        self.pointer._send = lambda flags, *args: self.buttons.append(flags) if flags & 0x1e else None
        self.pointer.hold(START)
        self.u.SetCursorPos.assert_called_once_with(*START)
        self.assertEqual(self.position, START)
        self.assertEqual(self.buttons, [self.pointer.press_flag])
        self.pointer.drop()

    def test_small_offset_inside_cell_is_accepted(self):
        for offset in ((-2, 2), (2, -2)):
            with self.subTest(offset=offset):
                self.offset = offset
                self.position = PREVIOUS
                self.pointer.last_press = None
                self.buttons.clear()
                self.pointer.hold(START)
                self.assertEqual(self.buttons, [self.pointer.press_flag])
                self.pointer.drop()

    def test_different_row_on_same_grid_blocks_press(self):
        self.offset = (0, 21)
        with self.assertRaises(RuntimeError):
            self.pointer.hold(START)
        self.assertEqual(self.buttons, [])

    def test_only_actual_position_obstructed_blocks_press(self):
        self.offset = (2, -2)
        self.u.WindowFromPoint.side_effect = lambda pos: 30 if (pos.x, pos.y) == START else 99
        with self.assertRaises(RuntimeError):
            self.pointer.hold(START)
        self.assertEqual(self.buttons, [])

    def test_f9_after_move_blocks_press(self):
        self.u.GetAsyncKeyState.side_effect = lambda key: 0x8000 if key == 0x78 and self.moves else 0
        with self.assertRaises(self.engine.Stopped):
            self.pointer.hold(START)
        self.assertEqual(self.buttons, [])
