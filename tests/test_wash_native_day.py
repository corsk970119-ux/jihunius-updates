"""실제 MES에 접근하지 않고 WinForms 생산일 편집기와 상위 창의 읽기만 검증한다."""
import ctypes
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch


class NativeDayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = ModuleType('order')
        base = Path(__file__).resolve().parents[1] / 'src' / 'host'
        for name in ('wash_order_windows.py', 'wash_mes_date.py', 'wash_order.py'):
            exec(compile((base / name).read_text(encoding='utf-8'), name, 'exec'), vars(cls.m))

    def setUp(self):
        self.left = dict(bounds=(40, 223, 300, 400))
        self.tab = dict(bounds=(322, 153, 70, 26))
        self.report = dict(target=dict(handle=11, pid=100, title='ROOT MES'),
                           records=[dict(kind='native_window', handle=20)])
        self.values = {20: '2026-12-24'}
        self.u = u = Mock()
        for ctx in (patch.object(self.m, 'os', SimpleNamespace(name='nt')),
                    patch.object(ctypes, 'WinDLL', return_value=u, create=True),
                    patch.object(self.m, 'uia_dates', return_value=[])):
            ctx.start()
            self.addCleanup(ctx.stop)
        u.GetForegroundWindow.return_value = 11
        u.IsWindowVisible.return_value = u.IsWindowEnabled.return_value = True
        u.GetAncestor.return_value = 11
        u.IsChild.side_effect = lambda p, h: p == 11 or (p, h) == (20, 21)
        u.WindowFromPoint.return_value = 20
        u.GetWindowLongW.return_value = 0
        u.GetWindowThreadProcessId.side_effect = lambda h, ptr: setattr(ptr._obj, 'value', 100)

        def rect(h, ptr):
            r = ptr._obj
            r.left, r.top, r.right, r.bottom = 79, 191, 173 if h == 20 else 156, 211
            return 1

        def klass(h, buf, count):
            buf.value = 'WindowsForms10.Window.8.app.0' if h == 20 else 'WindowsForms10.EDIT.app.0'
            return len(buf.value)

        def text(h, msg, length, buf, flags, ms, result):
            self.assertEqual((msg, flags), (0x000D, 2))
            self.assertLessEqual(ms, 160)
            buf._obj.value = self.values.get(h, '')
            return 1

        u.GetWindowRect.side_effect = rect
        u.GetClassNameW.side_effect = klass
        u.SendMessageTimeoutW.side_effect = text

    def read(self):
        return list(self.m.read_native_dates(self.report, self.left, self.tab))

    def nodes(self):
        return self.m.native_day_nodes(self.report, self.left, self.tab)

    def test_parent_winforms_and_created_child_count_once(self):
        self.u.WindowFromPoint.return_value = 21
        self.values[21] = self.values[20]
        self.assertEqual(self.read(), [('창', (79, 191, 94, 20), '2026-12-24')])
        field, = self.nodes()
        self.assertEqual((field['handle'], field['role'], field['enabled']), (20, 47, True))
        self.assertEqual(self.u.SendMessageTimeoutW.call_count, 2)
        self.m.uia_dates.assert_not_called()

    def test_only_child_reports_value(self):
        self.u.WindowFromPoint.return_value = 21
        self.values = {21: '2026-12-24'}
        self.assertEqual(self.read(), [('EDIT', (79, 191, 77, 20), '2026-12-24')])
        self.assertEqual(self.nodes()[0]['handle'], 21)

    def test_disabled_value_is_read_only(self):
        self.u.IsWindowEnabled.return_value = False
        self.assertFalse(self.nodes()[0]['enabled'])
        self.assertEqual(self.read()[0][2], '2026-12-24')

    def test_foreign_covered_or_password_field_never_read(self):
        self.u.GetForegroundWindow.return_value = 77
        self.assertEqual(self.read(), [])
        self.u.GetForegroundWindow.return_value = 11
        self.u.WindowFromPoint.return_value = 77
        self.assertEqual(self.read(), [])
        del self.report['_native_day']
        self.u.WindowFromPoint.return_value = 21
        self.u.GetWindowLongW.return_value = 0x20
        self.assertEqual(self.read(), [])
        self.u.SendMessageTimeoutW.assert_not_called()
        self.m.uia_dates.assert_not_called()

    def test_uia_cached_only_for_this_report(self):
        self.values.clear()
        self.m.uia_dates.return_value = [(20, '2026-12-24')]
        self.assertEqual(self.read()[0][2], '2026-12-24')
        self.assertEqual(self.nodes()[0]['handle'], 20)
        self.m.uia_dates.assert_called_once()
        self.report = dict(target=self.report['target'], records=self.report['records'])
        self.values[20] = '2026-12-23'
        self.assertEqual(self.read()[0][2], '2026-12-23')
        self.m.uia_dates.assert_called_once()
