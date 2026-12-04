"""공유 저장 위치: '옮김 완료' 표시를 보기 전에는 예전 위치, 본 뒤에는 새 위치만 씁니다.

서버가 바뀌어 한 번 더 옮길 때는(SecondMoveTests) 그날 정해진 경로를 안내 파일로 알게 됩니다.
"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path, PureWindowsPath
from types import ModuleType
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'src'))
from embed_companions import companion_source
from test_host_stability import load_app


def same(first, second):
    """Windows 경로로 봤을 때 같은 곳인지(이 시험은 Linux에서도 돌기 때문에 구분자를 맞춰 비교)."""
    return PureWindowsPath(str(first)) == PureWindowsPath(str(second))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Sandbox(unittest.TestCase):
    """PC에 기억하는 파일과 새 위치를 임시 폴더로 돌립니다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.new = self.base / 'new' / '지후니우스 저장'
        self.new.mkdir(parents=True)
        self.state = self.base / 'pc' / 'storage_location.json'
        environment = patch.dict(os.environ, {'JIHUNIUS_STORAGE_STATE': str(self.state),
                                              'LOCALAPPDATA': str(self.base / 'pc')})
        environment.start()
        self.addCleanup(environment.stop)
        # 다른 시험이 보조창 프로그램을 불러오며 남긴 저장 위치 모듈이 있으면 잠시 치워 둡니다.
        left = sys.modules.pop('jihunius_storage', None)
        if left is not None:
            self.addCleanup(sys.modules.__setitem__, 'jihunius_storage', left)

    def storage(self):
        module = load('src/storage_location.py', 'storage_' + uuid.uuid4().hex)
        module.NEW_ROOT = str(self.new)
        return module

    def mark_moved(self, storage, value=None):
        (self.new / storage.MARKER_NAME).write_text(
            json.dumps({'version': 1, 'moved': True} if value is None else value), encoding='utf-8')

    def as_companion_module(self, storage):
        previous = sys.modules.get('jihunius_storage')
        sys.modules['jihunius_storage'] = storage
        self.addCleanup(lambda: sys.modules.pop('jihunius_storage', None) if previous is None
                        else sys.modules.__setitem__('jihunius_storage', previous))


class StorageLocationTests(Sandbox):
    def test_before_the_move_every_feature_uses_the_old_location(self):
        storage = self.storage()
        self.assertFalse(storage.moved())
        self.assertFalse(storage.check())
        parent = r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈'
        self.assertEqual(storage.folder('wash'), parent + r'\세척일보')
        for feature in ('handover', 'protrusion', 'special', 'wash_run'):
            self.assertEqual(storage.folder(feature), parent + r'\지후니우스_인수인계')
        self.assertEqual(storage.folder('errors'), parent + r'\지후니우스_인수인계\오류기록')
        self.assertEqual(storage.folder('material'), parent + r'\지후니우스_인수인계\소재재고조사')
        self.assertFalse(self.state.exists())

    def test_marker_switches_this_pc_to_feature_folders_and_is_remembered(self):
        storage = self.storage()
        self.mark_moved(storage)
        self.assertFalse(storage.moved())                       # 확인하기 전에는 아직 예전 위치
        self.assertTrue(storage.check())
        self.assertTrue(storage.moved())
        names = {'wash': '세척일보', 'handover': '인수인계', 'protrusion': '돌출량 표', 'special': '특수 돌출량',
                 'errors': '오류기록', 'material': '소재 사용량 조사', 'wash_run': '세척완료'}
        for feature, name in names.items():
            self.assertEqual(Path(storage.folder(feature)), self.new / name)
        self.assertEqual(len({storage.folder(feature) for feature in names}), len(names))
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8')),
                         {'version': 1, 'moved': True, 'root': str(self.new)})

    def test_a_pc_that_moved_never_goes_back_even_if_the_new_location_disappears(self):
        storage = self.storage()
        self.mark_moved(storage)
        storage.check()
        (self.new / storage.MARKER_NAME).unlink()
        again = self.storage()                                   # 프로그램을 다시 켠 것처럼
        self.assertTrue(again.moved())
        self.assertTrue(again.check())
        self.assertEqual(Path(again.folder('handover')), self.new / '인수인계')

    def test_unreadable_or_foreign_markers_do_not_switch(self):
        storage = self.storage()
        for value in ({'version': 2, 'moved': True}, {'version': 1, 'moved': 'yes'}, {'version': 1}, [], 'x'):
            self.mark_moved(storage, value)
            self.assertFalse(storage.check(), value)
        (self.new / storage.MARKER_NAME).write_bytes(b'{"version": 1, "moved": tr')
        self.assertFalse(storage.check())
        self.assertFalse(self.state.exists())

    def test_state_for_another_destination_or_a_damaged_state_file_counts_as_not_moved(self):
        storage = self.storage()
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text(json.dumps({'version': 1, 'moved': True, 'root': 'somewhere else'}), encoding='utf-8')
        self.assertFalse(storage.moved())
        self.state.write_text('{', encoding='utf-8')
        self.assertFalse(storage.moved())

    def test_companions_and_stores_never_touch_the_network(self):
        storage = self.storage()
        self.mark_moved(storage)
        with patch.object(storage, 'marker_present', side_effect=AssertionError('network')):
            self.assertFalse(storage.moved())
            self.assertTrue(storage.folder('wash').endswith('세척일보'))

    def test_startup_check_does_not_wait_for_a_slow_server(self):
        storage = self.storage()
        release = threading.Event()
        self.addCleanup(release.set)

        def slow():
            release.wait(5)
            return False

        with patch.object(storage, 'marker_present', slow):
            started = time.monotonic()
            self.assertFalse(storage.startup_check(wait=.2))
            self.assertLess(time.monotonic() - started, 1.5)
        self.mark_moved(storage)
        self.assertTrue(storage.startup_check(wait=2))
        with patch.object(storage, 'marker_present', side_effect=AssertionError('network')):
            self.assertTrue(storage.startup_check(wait=2))       # 넘어간 뒤에는 처음 옮긴 위치의 표시를 다시 보지 않음

    def test_watcher_asks_once_for_a_restart_when_the_move_happens_while_running(self):
        storage = self.storage()
        scheduled = []
        window = Mock()
        window.winfo_exists.return_value = True
        window.after.side_effect = lambda delay, callback: scheduled.append((delay, callback))
        app = Mock(window=window)
        watcher = storage.attach(app)
        self.assertEqual([delay for delay, _ in scheduled], [60000])
        scheduled.pop()[1]()                                     # 1분 뒤: 아직 표시 없음
        watcher.worker.join(5)
        app.messagebox.showinfo.assert_not_called()
        self.assertEqual(len(scheduled), 1)
        self.mark_moved(storage)
        scheduled.pop()[1]()                                     # 다음 확인에서 표시 발견
        watcher.worker.join(5)
        scheduled.pop()[1]()
        app.messagebox.showinfo.assert_called_once()
        title, text = app.messagebox.showinfo.call_args.args
        self.assertIn('옮겨졌습니다', title)
        self.assertIn('다시 실행', text)
        self.assertIn(str(self.new), text)
        self.assertEqual(scheduled, [])                          # 알린 뒤에는 더 확인하지 않음
        watcher.notify()
        app.messagebox.showinfo.assert_called_once()

    def test_before_the_move_a_started_pc_leaves_its_name_and_version_in_the_new_place(self):
        storage = self.storage()
        self.assertFalse(storage.startup_check('2026.11.17.2', wait=5))
        ready = list((self.new / storage.READY_NAME).glob('*.json'))
        self.assertEqual(len(ready), 1)
        value = json.loads(ready[0].read_text(encoding='utf-8'))
        self.assertEqual((value['version'], bool(value['pc']), bool(value['at'])), ('2026.11.17.2', True, True))
        self.assertEqual(list((self.new / storage.READY_NAME).glob('*.tmp')), [])
        self.assertFalse(storage.startup_check(None, wait=5))            # 버전을 모르면 남기지 않음(덮어쓰지도 않음)
        self.mark_moved(storage)
        ready[0].unlink()
        self.assertTrue(storage.startup_check('2026.11.17.2', wait=5))
        self.assertEqual(list((self.new / storage.READY_NAME).glob('*.json')), [])   # 옮긴 뒤에는 남기지 않음

    def test_nothing_is_created_when_the_new_place_does_not_exist(self):
        storage = self.storage()
        storage.NEW_ROOT = str(self.base / '없는 폴더' / '지후니우스 저장')
        self.assertFalse(storage.startup_check('2026.11.17.2', wait=5))
        self.assertFalse((self.base / '없는 폴더').exists())
        self.assertFalse(storage.announce('2026.11.17.2'))

    def test_a_failing_check_never_stops_the_program_from_starting(self):
        storage = self.storage()
        with patch.object(storage, 'marker_present', side_effect=RuntimeError('unexpected')):
            self.assertFalse(storage.startup_check('2026.11.17.2', wait=5))
        with patch.object(storage, 'announce', side_effect=PermissionError(13, 'denied')):
            self.assertFalse(storage.startup_check('2026.11.17.2', wait=5))

    def test_watcher_keeps_quiet_on_a_pc_that_already_moved_and_nothing_changed(self):
        storage = self.storage()
        self.mark_moved(storage)
        storage.check()
        scheduled = []
        window = Mock()
        window.winfo_exists.return_value = True
        window.after.side_effect = lambda delay, callback: scheduled.append((delay, callback))
        app = Mock(window=window)
        watcher = storage.attach(app)
        for _round in range(3):                                  # 한 번 더 옮겨질 수 있어 계속 확인은 하지만
            scheduled.pop()[1]()
            watcher.worker.join(5)
        self.assertEqual(len(scheduled), 1)
        app.messagebox.showinfo.assert_not_called()              # 바뀐 것이 없으면 알리지 않음


class SecondMoveTests(Sandbox):
    """서버가 없어져 한 번 더 옮길 때: 새 경로는 그날 옮기기 프로그램이 남긴 안내 파일로 압니다."""

    def setUp(self):
        super().setUp()
        self.personal = self.base / 'personal' / '최지훈'
        self.personal.mkdir(parents=True)
        self.third = self.base / 'next-server' / '지후니우스 저장'
        self.fourth = self.base / 'another-server' / '지후니우스 저장'

    def storage(self):
        module = super().storage()
        module.OLD_PARENT = str(self.personal)
        return module

    def at_first_place(self):
        storage = self.storage()
        self.mark_moved(storage)
        self.assertTrue(storage.check())
        self.assertEqual(Path(storage.root()), self.new)
        return storage

    def relocated(self, storage, place, step=2):
        place.mkdir(parents=True, exist_ok=True)
        value = {'version': 1, 'moved': True} if step is None else {'version': 1, 'moved': True, 'step': step}
        (place / storage.MARKER_NAME).write_text(json.dumps(value), encoding='utf-8')

    def point(self, storage, where, target):
        (Path(where) / storage.POINTER_NAME).write_text(
            json.dumps({'version': 1, 'next': str(target)}, ensure_ascii=False), encoding='utf-8')

    def remove_first_server(self):
        import shutil
        shutil.rmtree(str(self.new.parent))

    def test_a_moved_pc_follows_the_notice_left_in_its_current_place(self):
        storage = self.at_first_place()
        self.relocated(storage, self.third)
        self.assertEqual(Path(storage.root()), self.new)         # 안내가 없으면 그대로
        self.assertTrue(storage.check())
        self.assertEqual(Path(storage.root()), self.new)
        self.point(storage, self.new, self.third)
        self.assertTrue(storage.check())
        self.assertEqual(Path(storage.root()), self.third)
        for feature, name in storage.NEW_NAMES.items():
            self.assertEqual(Path(storage.folder(feature)), self.third / name)
            self.assertEqual(Path(storage.previous_folder(feature)), self.new / name)
            self.assertEqual([Path(text) for text in storage.earlier_folders(feature)], [self.new / name])
        self.assertEqual(Path(storage.update_marker()), self.third / storage.UPDATE_MARKER_NAME)
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8')),
                         {'version': 2, 'moved': True, 'root': str(self.third), 'step': 2, 'previous': str(self.new)})
        again = self.storage()                                   # 프로그램을 다시 켠 것처럼
        self.assertEqual(Path(again.root()), self.third)

    def test_a_notice_is_followed_only_to_a_place_that_was_really_moved_to(self):
        storage = self.at_first_place()
        self.point(storage, self.new, self.third)
        self.assertTrue(storage.check())
        self.assertEqual(Path(storage.root()), self.new)         # 그곳에 '옮김 완료' 표시가 없음
        self.relocated(storage, self.third, step=None)           # 폴더째 복사돼 온 예전 표시(step 없음)
        storage.check()
        self.assertEqual(Path(storage.root()), self.new)
        for value in ({'version': 1, 'moved': True, 'step': '2'}, {'version': 1, 'moved': True, 'step': True},
                      {'version': 1, 'moved': False, 'step': 2}, {'version': 2, 'moved': True, 'step': 2}):
            (self.third / storage.MARKER_NAME).write_text(json.dumps(value), encoding='utf-8')
            storage.check()
            self.assertEqual(Path(storage.root()), self.new, value)
        for text in ('{', '[]', '{"version": 1}', '{"version": 1, "next": 7}', '{"version": 2, "next": "x"}'):
            (self.new / storage.POINTER_NAME).write_text(text, encoding='utf-8')
            self.relocated(storage, self.third)
            storage.check()
            self.assertEqual(Path(storage.root()), self.new, text)
        self.point(storage, self.new, self.third)
        storage.check()
        self.assertEqual(Path(storage.root()), self.third)

    def test_when_the_server_is_gone_the_notice_in_the_personal_folder_is_followed(self):
        storage = self.at_first_place()
        self.relocated(storage, self.third)
        self.point(storage, self.personal, self.third)
        seen = []
        real = storage.pointer_target
        with patch.object(storage, 'pointer_target', side_effect=lambda path: seen.append(Path(path)) or real(path)):
            storage.check()
            self.assertEqual(Path(storage.root()), self.new)     # 지금 위치가 열리는 동안에는 개인 폴더를 보지 않음
            self.assertEqual(seen, [self.new / storage.POINTER_NAME])
            self.remove_first_server()
            storage.check()
        self.assertEqual(Path(storage.root()), self.third)
        self.assertEqual(seen[1:], [self.new / storage.POINTER_NAME, self.personal / storage.POINTER_NAME])
        self.assertEqual(Path(storage.previous_folder('protrusion')), self.new / '돌출량 표')

    def test_a_dead_server_does_not_hold_up_the_personal_folder_notice(self):
        storage = self.at_first_place()
        self.relocated(storage, self.third)
        self.point(storage, self.personal, self.third)
        release = threading.Event()
        self.addCleanup(release.set)
        real = storage.pointer_target

        def read(path):
            if Path(path).parent == self.new:                    # 없어진 서버: 답이 한참 뒤에 옴
                release.wait(10)
                return None
            return real(path)
        storage.ROOT_PATIENCE = .1
        with patch.object(storage, 'pointer_target', side_effect=read):
            started = time.monotonic()
            self.assertTrue(storage.startup_check('2026.12.04.1', wait=5))
            self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(Path(storage.root()), self.third)       # 켜자마자(창이 뜨기 전에) 새 위치

    def test_a_pc_that_never_moved_goes_straight_to_the_latest_place(self):
        storage = self.storage()
        self.remove_first_server()                               # 새 PC: 처음 옮긴 서버는 이미 없음
        self.assertFalse(storage.check())
        self.relocated(storage, self.third)
        self.point(storage, self.personal, self.third)
        self.assertTrue(storage.check())
        self.assertEqual(Path(storage.root()), self.third)
        self.assertIsNone(storage.previous_folder('protrusion'))
        self.assertEqual(Path(storage.folder('handover')), self.third / '인수인계')
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8'))['previous'], None)

    def test_a_pc_never_follows_a_stale_notice_back_to_an_earlier_place(self):
        storage = self.at_first_place()
        self.relocated(storage, self.third, step=2)
        self.relocated(storage, self.fourth, step=3)
        self.point(storage, self.new, self.third)
        storage.check()
        self.point(storage, self.third, self.fourth)
        storage.check()
        self.assertEqual(Path(storage.root()), self.fourth)
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8'))['step'], 3)
        import shutil
        shutil.rmtree(str(self.fourth.parent))                   # 지금 위치가 잠깐 안 열림
        self.point(storage, self.personal, self.third)           # 개인 폴더에 남은 낡은 안내
        storage.check()
        self.assertEqual(Path(storage.root()), self.fourth)
        self.point(storage, self.personal, self.new)
        storage.check()
        self.assertEqual(Path(storage.root()), self.fourth)

    def test_a_pc_two_moves_behind_catches_up_through_the_personal_folder(self):
        storage = self.at_first_place()
        self.remove_first_server()
        self.relocated(storage, self.fourth, step=3)
        self.point(storage, self.personal, self.fourth)
        storage.check()
        self.assertEqual(Path(storage.root()), self.fourth)
        self.assertEqual([Path(text) for text in storage.earlier_folders('wash')], [self.new / '세척일보'])

    def test_a_notice_that_leads_to_a_place_already_gone_falls_back_to_the_personal_folder(self):
        storage = self.at_first_place()                          # 처음 위치의 서버는 아직 살아 있고
        self.point(storage, self.new, self.third)                # 그 안내가 가리키는 두 번째 위치는 이미 없어짐
        self.relocated(storage, self.fourth, step=3)
        self.point(storage, self.personal, self.fourth)
        storage.check()
        self.assertEqual(Path(storage.root()), self.fourth)
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8'))['step'], 3)

    def test_startup_follows_the_move_before_the_window_and_never_waits_for_a_dead_server(self):
        storage = self.at_first_place()
        self.relocated(storage, self.third)
        self.point(storage, self.new, self.third)
        self.assertTrue(storage.startup_check('2026.12.04.1', wait=5))
        self.assertEqual(Path(storage.root()), self.third)
        self.assertFalse((self.third / storage.READY_NAME).exists())     # 옮긴 PC는 '준비된 PC'를 남기지 않음
        release = threading.Event()
        self.addCleanup(release.set)
        with patch.object(storage, 'next_location', side_effect=lambda: release.wait(5) and None):
            started = time.monotonic()
            self.assertTrue(storage.startup_check(wait=.2))
            self.assertLess(time.monotonic() - started, 1.5)
        with patch.object(storage, 'next_location', side_effect=RuntimeError('unexpected')):
            self.assertTrue(storage.startup_check(wait=5))               # 확인이 실패해도 쓰던 위치로 켜짐
        self.assertEqual(Path(storage.root()), self.third)

    def test_watcher_asks_once_for_a_restart_when_a_moved_pc_is_moved_again_while_running(self):
        storage = self.at_first_place()
        scheduled = []
        window = Mock()
        window.winfo_exists.return_value = True
        window.after.side_effect = lambda delay, callback: scheduled.append((delay, callback))
        app = Mock(window=window)
        watcher = storage.attach(app)
        scheduled.pop()[1]()
        watcher.worker.join(5)
        app.messagebox.showinfo.assert_not_called()
        self.relocated(storage, self.third)
        self.remove_first_server()                               # 서버가 없어지고
        self.point(storage, self.personal, self.third)           # 옮기기 프로그램이 개인 폴더에 안내를 남김
        scheduled.pop()[1]()
        watcher.worker.join(5)
        scheduled.pop()[1]()
        app.messagebox.showinfo.assert_called_once()
        title, text = app.messagebox.showinfo.call_args.args
        self.assertIn('옮겨졌습니다', title)
        self.assertIn('다시 실행', text)
        self.assertIn(str(self.third), text)
        self.assertNotIn(str(self.new), text)
        self.assertEqual(scheduled, [])

    def test_companions_read_only_what_this_pc_remembers_after_the_second_move(self):
        storage = self.at_first_place()
        self.relocated(storage, self.third)
        self.point(storage, self.new, self.third)
        storage.check()
        for name in ('marker_present', 'marker_step', 'pointer_target', 'next_location'):
            blocked = patch.object(storage, name, side_effect=AssertionError('network'))
            blocked.start()
            self.addCleanup(blocked.stop)
        self.assertTrue(storage.moved())
        self.assertEqual(Path(storage.root()), self.third)
        self.assertEqual(Path(storage.folder('wash')), self.third / '세척일보')
        self.assertEqual(Path(storage.previous_folder('special')), self.new / '특수 돌출량')
        self.assertEqual(Path(storage.update_marker()), self.third / storage.UPDATE_MARKER_NAME)

    def test_damaged_or_foreign_second_move_state_counts_as_not_moved(self):
        storage = self.storage()
        self.state.parent.mkdir(parents=True, exist_ok=True)
        for value in ({'version': 2, 'moved': True, 'root': '', 'step': 2, 'previous': None},
                      {'version': 2, 'moved': True, 'root': 'X', 'step': 1, 'previous': None},
                      {'version': 2, 'moved': True, 'root': 'X', 'step': '2', 'previous': None},
                      {'version': 2, 'moved': True, 'root': 'X', 'step': 2, 'previous': 5},
                      {'version': 2, 'moved': False, 'root': 'X', 'step': 2, 'previous': None},
                      {'version': 3, 'moved': True, 'root': 'X', 'step': 2, 'previous': None}):
            self.state.write_text(json.dumps(value), encoding='utf-8')
            self.assertFalse(storage.moved(), value)
            self.assertIsNone(storage.root())
            self.assertEqual(storage.earlier_folders('wash'), [])


class HostStorageTests(Sandbox):
    def host(self):
        module = load_app()
        module.SuiteStorage.NEW_ROOT = str(self.new)
        return module

    def test_host_stores_use_the_old_folders_until_the_marker_was_seen(self):
        m = self.host()
        old = PureWindowsPath(m.HANDOVER_SHARED_PARENT) / m.HANDOVER_FOLDER_NAME
        self.assertTrue(same(m.HandoverStore().path, old))
        self.assertTrue(same(m.SuiteStorage.folder('errors'), old / '오류기록'))
        self.assertTrue(same(m.SuiteStorage.folder('wash_run'), old))
        (self.new / m.SuiteStorage.MARKER_NAME).write_text('{"version": 1, "moved": true}', encoding='utf-8')
        self.assertTrue(same(m.HandoverStore().path, old))        # 확인 전
        self.assertTrue(m.SuiteStorage.startup_check(wait=5))
        self.assertEqual(m.HandoverStore().path, self.new / '인수인계')
        self.assertEqual(Path(m.SuiteStorage.folder('errors')), self.new / '오류기록')
        self.assertEqual(Path(m.SuiteStorage.folder('wash_run')), self.new / '세척완료')

    def test_explicit_handover_folder_is_untouched(self):
        m = self.host()
        self.assertEqual(m.HandoverStore(self.base / 'custom').path, self.base / 'custom')

    def test_startup_checks_before_the_window_and_watches_afterwards(self):
        m = self.host()
        order = []
        with patch.object(m.SuiteUpdater, 'managed_context', return_value={'test': True}), \
                patch.object(m.SuiteUpdater, 'managed_lease', return_value=Mock()), \
                patch.object(m.SuiteUpdater, 'attach'), patch.object(m.SuiteUpdater, 'mark_ready'), \
                patch.object(m, 'configure_windows_app_identity'), \
                patch.object(m.SuiteStorage, 'startup_check', side_effect=lambda version: order.append(('check', version))), \
                patch.object(m.SuiteStorage, 'attach', side_effect=lambda app: order.append('watch')), \
                patch.object(m, 'IntegrationApp', side_effect=lambda window: order.append('app') or Mock()), \
                patch('tkinter.Tk', return_value=Mock()):
            m.main()
        self.assertEqual(order, [('check', m.SUITE_APP_VERSION), 'app', 'watch'])


class CompanionStorageTests(Sandbox):
    def moved_storage(self):
        storage = self.storage()
        self.mark_moved(storage)
        self.assertTrue(storage.check())
        self.as_companion_module(storage)
        return storage

    def test_protrusion_table_follows_the_move_and_keeps_unsaved_input(self):
        protrusion = load('src/protrusion.py', 'protrusion_' + uuid.uuid4().hex)
        self.assertEqual(protrusion.shared_folder(), protrusion.SHARED_FOLDER)          # 단독 실행·시험
        old_path = protrusion.SHARED_FOLDER / protrusion.SHARED_FILENAME
        pending = {'memo': {'key': 'memo', 'base': '', 'value': '아직 저장 못 한 메모', 'seq': 1}}
        protrusion.PendingRecovery(old_path).save(pending)                              # 옮기기 전에 보관된 입력
        storage = self.moved_storage()
        self.assertEqual(protrusion.shared_folder(), self.new / '돌출량 표')
        self.assertEqual(protrusion.SharedStore().folder, self.new / '돌출량 표')
        self.assertEqual(Path(protrusion.SharedStoreClient().folder), self.new / '돌출량 표')
        new_path = protrusion.SharedStore().path
        self.assertTrue(same(protrusion.previous_shared_path(new_path), old_path))
        recovery = protrusion.PendingRecovery(new_path, previous_shared_path=protrusion.previous_shared_path(new_path))
        loaded = recovery.load()
        self.assertEqual({key: (item['base'], item['value']) for key, item in loaded.items()},
                         {'memo': ('', '아직 저장 못 한 메모')})
        self.assertTrue(recovery.path.exists())
        self.assertFalse(protrusion.PendingRecovery(old_path).path.exists())            # 이어받은 뒤 예전 보관본은 지움
        again = protrusion.PendingRecovery(new_path, previous_shared_path=protrusion.previous_shared_path(new_path))
        self.assertEqual(again.load()['memo']['value'], '아직 저장 못 한 메모')
        again.save({})
        self.assertEqual(protrusion.PendingRecovery(
            new_path, previous_shared_path=protrusion.previous_shared_path(new_path)).load(), {})
        self.assertIsNone(protrusion.previous_shared_path(old_path))
        self.assertTrue(storage.moved())

    def test_protrusion_before_the_move_has_nothing_to_adopt(self):
        protrusion = load('src/protrusion.py', 'protrusion_' + uuid.uuid4().hex)
        self.as_companion_module(self.storage())
        self.assertTrue(same(protrusion.shared_folder(), protrusion.SHARED_FOLDER))
        self.assertIsNone(protrusion.previous_shared_path(protrusion.SHARED_FOLDER / protrusion.SHARED_FILENAME))

    def test_special_table_follows_the_move_and_keeps_unsaved_input(self):
        special = load('src/special_table.py', 'special_' + uuid.uuid4().hex)
        self.assertEqual(special.shared_folder(), special.SHARED_FOLDER)
        operation = {'kind': 'notes', 'base': '', 'value': '아직 저장 못 한 특이사항'}
        special.PendingDraft(special.SHARED_FOLDER).save([operation])
        self.moved_storage()
        self.assertEqual(special.shared_folder(), self.new / '특수 돌출량')
        self.assertEqual(special.TableStore().folder, self.new / '특수 돌출량')
        new_folder = special.shared_folder()
        draft = special.PendingDraft(new_folder, previous=special.previous_folder(new_folder))
        self.assertEqual(draft.load(), [operation])
        self.assertTrue(draft.path.exists())
        self.assertFalse(special.PendingDraft(special.SHARED_FOLDER).path.exists())
        self.assertEqual(special.PendingDraft(new_folder, previous=special.previous_folder(new_folder)).load(), [operation])
        self.assertIsNone(special.previous_folder(special.SHARED_FOLDER))
        self.assertEqual(special.TableStore(self.base / 'custom').folder, self.base / 'custom')

    def test_material_link_folder_follows_the_move_unless_overridden(self):
        try:
            import material_ui
        except Exception as error:                                # pragma: no cover - 화면 없는 환경
            self.skipTest(str(error))
        with patch.dict(os.environ):
            os.environ.pop('JIHUNIUS_MATERIAL_SHARED', None)
            self.assertEqual(material_ui.shared_folder(), material_ui.DEFAULT_SHARE)
            self.moved_storage()
            self.assertEqual(Path(material_ui.shared_folder()), self.new / '소재 사용량 조사')
            os.environ['JIHUNIUS_MATERIAL_SHARED'] = str(self.base / 'elsewhere')
            self.assertEqual(material_ui.shared_folder(), str(self.base / 'elsewhere'))

    def run_wash_log(self, moved, saved_folder, state=None):
        """배포본에 실리는 세척일보 프로그램을 그대로 불러옵니다(창은 만들지 않음)."""
        source = companion_source(ROOT, 'wash-log').decode('utf-8')
        probe = load('src/storage_location.py', 'storage_' + uuid.uuid4().hex)
        if moved:
            self.state.parent.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps(state or {'version': 1, 'moved': True, 'root': probe.NEW_ROOT},
                                             ensure_ascii=False), encoding='utf-8')
        settings = self.base / 'pc' / 'WashLog' / 'settings.json'
        settings.parent.mkdir(parents=True, exist_ok=True)
        if saved_folder is not None:
            settings.write_text(json.dumps({'folder': saved_folder, 'dept': '가공'}, ensure_ascii=False), encoding='utf-8')
        name = 'wash_log_embedded_' + uuid.uuid4().hex
        module = ModuleType(name)
        module.__file__ = str(ROOT / 'src/wash_log.py')
        sys.modules[name] = module
        self.addCleanup(sys.modules.pop, name, None)
        previous = sys.modules.get('jihunius_storage')
        self.addCleanup(lambda: sys.modules.pop('jihunius_storage', None) if previous is None
                        else sys.modules.__setitem__('jihunius_storage', previous))
        exec(compile(source, name, 'exec'), module.__dict__)
        saved = json.loads(settings.read_text(encoding='utf-8')) if settings.exists() else None
        return module, saved, probe

    def test_wash_log_keeps_the_old_default_before_the_move(self):
        old_default = r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈\세척일보'
        module, saved, _probe = self.run_wash_log(False, old_default)
        self.assertEqual(module.DEFAULT_FOLDER, old_default)
        self.assertEqual(saved, {'folder': old_default, 'dept': '가공'})

    def test_wash_log_default_and_remembered_default_folder_move_together(self):
        old_default = r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈\세척일보'
        module, saved, probe = self.run_wash_log(True, old_default.upper().replace('세척일보', '세척일보') + '\\')
        expected = os.path.join(probe.NEW_ROOT, '세척일보')
        self.assertEqual(module.DEFAULT_FOLDER, expected)
        self.assertEqual(module.DEFAULT_PARENT, probe.NEW_ROOT)
        self.assertEqual(saved, {'folder': expected, 'dept': '가공'})       # 다른 설정은 그대로

    def test_wash_log_folder_the_user_chose_is_left_alone(self):
        chosen = r'D:\다른 폴더\세척일보'
        module, saved, probe = self.run_wash_log(True, chosen)
        self.assertEqual(module.DEFAULT_FOLDER, os.path.join(probe.NEW_ROOT, '세척일보'))
        self.assertEqual(saved, {'folder': chosen, 'dept': '가공'})

    def test_wash_log_without_saved_settings_just_uses_the_new_default(self):
        module, saved, probe = self.run_wash_log(True, None)
        self.assertEqual(module.DEFAULT_FOLDER, os.path.join(probe.NEW_ROOT, '세척일보'))
        self.assertIsNone(saved)

    def moved_again_storage(self):
        """생산공유폴더를 쓰다가 한 번 더 옮겨진 PC."""
        storage = self.moved_storage()
        self.third = self.base / 'next-server' / '지후니우스 저장'
        self.third.mkdir(parents=True)
        storage.remember(str(self.third), 2, storage.root())
        self.assertEqual(Path(storage.root()), self.third)
        return storage

    def test_protrusion_table_follows_the_second_move_and_keeps_unsaved_input(self):
        protrusion = load('src/protrusion.py', 'protrusion_' + uuid.uuid4().hex)
        first = self.new / '돌출량 표' / protrusion.SHARED_FILENAME
        pending = {'memo': {'key': 'memo', 'base': '', 'value': '서버가 꺼져 저장 못 한 메모', 'seq': 1}}
        protrusion.PendingRecovery(first).save(pending)                                 # 예전 서버 앞으로 보관된 입력
        self.moved_again_storage()
        self.assertEqual(protrusion.shared_folder(), self.third / '돌출량 표')
        new_path = protrusion.SharedStore().path
        self.assertEqual(new_path, self.third / '돌출량 표' / protrusion.SHARED_FILENAME)
        self.assertEqual(protrusion.previous_shared_path(new_path), first)
        recovery = protrusion.PendingRecovery(new_path, previous_shared_path=protrusion.previous_shared_path(new_path))
        self.assertEqual({key: item['value'] for key, item in recovery.load().items()},
                         {'memo': '서버가 꺼져 저장 못 한 메모'})
        self.assertFalse(protrusion.PendingRecovery(first).path.exists())
        self.assertIsNone(protrusion.previous_shared_path(first))

    def test_special_table_follows_the_second_move_and_keeps_unsaved_input(self):
        special = load('src/special_table.py', 'special_' + uuid.uuid4().hex)
        operation = {'kind': 'notes', 'base': '', 'value': '서버가 꺼져 저장 못 한 특이사항'}
        special.PendingDraft(self.new / '특수 돌출량').save([operation])
        self.moved_again_storage()
        new_folder = special.shared_folder()
        self.assertEqual(new_folder, self.third / '특수 돌출량')
        self.assertEqual(special.previous_folder(new_folder), self.new / '특수 돌출량')
        draft = special.PendingDraft(new_folder, previous=special.previous_folder(new_folder))
        self.assertEqual(draft.load(), [operation])
        self.assertFalse(special.PendingDraft(self.new / '특수 돌출량').path.exists())

    def test_material_link_folder_follows_the_second_move(self):
        try:
            import material_ui
        except Exception as error:                                # pragma: no cover - 화면 없는 환경
            self.skipTest(str(error))
        with patch.dict(os.environ):
            os.environ.pop('JIHUNIUS_MATERIAL_SHARED', None)
            self.moved_again_storage()
            self.assertEqual(Path(material_ui.shared_folder()), self.third / '소재 사용량 조사')

    def test_wash_log_remembered_folder_follows_the_second_move(self):
        probe = load('src/storage_location.py', 'storage_' + uuid.uuid4().hex)
        third = r'\\새서버\공유\지후니우스 저장'
        state = {'version': 2, 'moved': True, 'root': third, 'step': 2, 'previous': probe.NEW_ROOT}
        expected = os.path.join(third, '세척일보')
        # 생산공유폴더로 옮긴 뒤 기억해 둔 폴더(표기가 조금 달라도), 그리고 그 전 개인 폴더를 아직 기억하던 PC
        for saved_folder in (probe.NEW_ROOT.upper() + '\\세척일보\\',
                             r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈\세척일보'):
            module, saved, _probe = self.run_wash_log(True, saved_folder, state=state)
            self.assertEqual(module.DEFAULT_FOLDER, expected)
            self.assertEqual(module.DEFAULT_PARENT, third)
            self.assertEqual(saved, {'folder': expected, 'dept': '가공'}, saved_folder)
        module, saved, _probe = self.run_wash_log(True, r'D:\다른 폴더\세척일보', state=state)
        self.assertEqual(module.DEFAULT_FOLDER, expected)
        self.assertEqual(saved, {'folder': r'D:\다른 폴더\세척일보', 'dept': '가공'})   # 직접 고른 폴더는 그대로

    def test_every_companion_carries_the_storage_module(self):
        for key in ('protrusion', 'wash-log', 'special-table', 'material'):
            source = companion_source(ROOT, key).decode('utf-8')
            self.assertEqual(source.count("_storage_sys.modules['jihunius_storage'] = _storage_module"), 1, key)
            self.assertEqual(source.count('if _storage_module.moved():'), 1 if key == 'wash-log' else 0, key)


if __name__ == '__main__':
    unittest.main()
