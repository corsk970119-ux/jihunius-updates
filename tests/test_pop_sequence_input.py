"""상단 세척순서 실제 키 패킷·포커스·재판독만 모사한다. 외부 입력은 발생하지 않는다."""
import ctypes
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HOST = Path(__file__).resolve().parents[1] / 'src' / 'host'


def module(*files):
    result = ModuleType('sequence_test')
    for f in files:
        exec(compile((HOST / f).read_text(encoding='utf-8'), f, 'exec'), vars(result))
    return result


class SequenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seq = module('pop_plate.py', 'pop_sequence_input.py')
        cls.pop = module('wash_pop.py')

    def setUp(self):
        self.target = dict(pid=100, handle=101)
        self.u = Mock()
        with patch.object(ctypes, 'WinDLL', return_value=self.u, create=True):
            self.api = self.pop.WindowsClicks(self.target)
        self.api.verify = Mock()
        self.api.click_handle = Mock()
        self.api.text = lambda h, klass: 'WindowsForms10.EDIT.app.0' if h == 21 else 'WindowsForms10.Window.8.app.0'
        self.api.rect = lambda h: SimpleNamespace(left=1565, top=119, right=1676, bottom=174)
        self.focus = 21
        self.u.GetAsyncKeyState.return_value = 0
        self.u.GetForegroundWindow.return_value = 101
        self.u.WindowFromPoint.return_value = 21
        self.u.GetParent.return_value = 20
        self.u.GetWindowLongW.return_value = 0
        def focus(thread, p):
            p._obj.active, p._obj.focus = 101, self.focus
            return True
        self.u.GetGUIThreadInfo.side_effect = focus
        self.events = []
        def send(count, items, size):
            self.events.append([(a.payload.ki.vk, a.payload.ki.scan, a.payload.ki.flags) for a in items])
            self.assertTrue(all(a.type == 1 for a in items))
            return count
        self.send = send
        self.u.SendInput.side_effect = self.send
        self.stop = SimpleNamespace(wait=lambda t: False, is_set=lambda: False)
        self.raw = ''
        self.new = '1'
        self.worker = '검사자'
        self.calls = []

    def report(self, sequence, worker='검사자'):
        records = []
        def add(role, handle, x, y, w, name='', value=''):
            records.append(dict(id=handle, parent=-1, kind='element', role=role, name=name, value=value,
                                bounds=[x, y, w, 55], enabled=True, state_known=True, handle=handle))
        add(41, 19, 1500, 119, 60, '세척순서')
        add(42, 20, 1565, 119, 111, value=sequence)
        add(41, 10, 1250, 119, 110, '프로젝트No')
        add(42, 11, 1372, 119, 110)
        add(41, 7, 90, 119, 140, '검사일')
        add(47, 8, 240, 119, 450, value='2026-12-24')
        add(41, 4, 90, 250, 140, '작업자')
        add(42, 5, 240, 250, 450, value=worker)
        records.append(dict(kind='finish'))
        return dict(records=records, exit_code=0)

    def capture(self, target, label, stop):
        self.assertEqual(target, dict(self.target, mode='pop_full'))
        self.calls.append(self.report(self.new, self.worker))
        return self.calls[-1]

    def execute(self, seq='01'):
        self.pop.SEQUENCE = seq
        expected = dict(date='2026-12-24', worker='검사자', sequence=seq, project_filter='')
        run = self.seq.set_sequence
        return run(self.pop, self.target, expected, self.api, self.capture,
                   self.stop, lambda *args: None, self.report(self.raw))

    def test_numbers_and_letter(self):
        for seq, display, entered in [('01', '1', '1'), ('02', '02', '2'), ('22', '22', '22'), ('O', '완료', 'O')]:
            self.new = display
            self.assertIs(self.execute(seq), self.calls[-1])
            keys = self.events[-1]
            self.assertEqual(keys[:4], [(17, 0, 0), (65, 0, 0), (65, 0, 2), (17, 0, 2)])
            self.assertEqual(keys[-2:], [(9, 0, 0), (9, 0, 2)])
            self.assertEqual(''.join(chr(vk or scan) for vk, scan, f in keys[4:-2] if not f & 2), entered)
            self.assertNotIn(13, [vk for vk, _, _ in keys])
        self.assertEqual(self.api.click_handle.call_count, 4)

    def test_direct_devexpress_field(self):
        self.focus = 20
        self.u.WindowFromPoint.return_value = 20
        self.execute()
        self.assertEqual(self.events[0][4:6], [(49, 0, 0), (49, 0, 2)])

    def test_existing_number_rechecked_without_typing(self):
        self.raw = '01'
        self.execute()
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.events or self.api.click_handle.called)

    def test_wrong_or_lost_focus(self):
        self.focus = 11
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertFalse(self.events)
        self.focus = 21
        self.u.GetParent.return_value = 11
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertFalse(self.events)

    def test_blocked_or_stopped_before_input(self):
        self.u.GetWindowLongW.return_value = 0x800
        with self.assertRaises(RuntimeError):
            self.execute()
        self.u.GetAsyncKeyState.side_effect = lambda vk: 0x8000 if vk == 120 else 0
        with self.assertRaises(self.pop.Stopped):
            self.execute()
        self.assertFalse(self.api.click_handle.called or self.events)

    def test_partial_input_releases_ctrl_and_a_without_retry(self):
        def partial(n, items, size):
            return min(2, self.send(n, items, size))
        self.u.SendInput.side_effect = partial
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertEqual(self.events[1:], [[(65, 0, 2), (17, 0, 2)]])
        self.assertFalse(self.calls)

    def test_mismatch_no_second_typing(self):
        self.new = ''
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertEqual(len(self.events), 1)
        self.worker = '바뀜'
        self.new = '1'
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertEqual(len(self.events), 2)

    def test_unknown_filter_cannot_be_overwritten(self):
        self.raw = '임의값'
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertFalse(self.api.click_handle.called or self.events)
