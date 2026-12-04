"""서버가 바뀔 때의 저장 위치 옮기기 프로그램: 미리 백업해 두었다가, 그날 정해진 경로로 옮기고 PC들이 따라오게 합니다."""
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = load('tools/storage_relocate.py', 'storage_relocate_test')


def snapshot(folder):
    """폴더 안 모든 파일의 경로·내용 해시(바뀐 것이 없는지 비교용)."""
    result = {}
    for path in sorted(Path(folder).rglob('*')):
        if path.is_file():
            result[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


class Sandbox(unittest.TestCase):
    """없어질 서버(지금 위치) · 새 서버 · 개인 폴더 · PC 두 대."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.old = self.base / 'old-server' / '지후니우스 저장'
        self.new = self.base / 'new-server' / '공유' / '지후니우스 저장'
        self.new.parent.mkdir(parents=True)
        self.personal = self.base / 'personal' / '최지훈'
        self.personal.mkdir(parents=True)
        self.backups = self.base / 'pc-a' / '지후니우스 백업'
        self.fill_old()
        for name, value in (('FIRST_ROOT', str(self.old)), ('PERSONAL', str(self.personal)), ('NETWORK_WAIT', 5.0)):
            patcher = patch.object(tool, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.use_pc('pc-a', {'version': 1, 'moved': True, 'root': str(self.old)})

    def fill_old(self):
        old = self.old
        (old / '세척일보' / '세척일보' / '2026년' / '12월').mkdir(parents=True)
        for day in ('2026-12-02', '2026-12-03', '2026-12-04'):
            (old / '세척일보' / '세척일보' / '2026년' / '12월' / (day + '.json')).write_text(
                json.dumps({'day': day, 'rows': ['세척 ' + day]}, ensure_ascii=False), encoding='utf-8')
        (old / '세척일보' / '저장정보.json').write_text('{"format": 2, "id": "11112222aaaabbbbccccddddeeeeffff"}', encoding='utf-8')
        (old / '세척일보' / '공구대.json').write_text('{"tools": [1, 2]}', encoding='utf-8')
        (old / '세척일보' / 'wash_log_data.lock').write_bytes(b'')
        (old / '세척일보' / '백업' / '세척일보' / '2026-12-03').mkdir(parents=True)
        (old / '세척일보' / '백업' / '세척일보' / '2026-12-03' / 'a.json').write_text('backup-a', encoding='utf-8')
        (old / '인수인계').mkdir()
        for number in range(3):
            name = '{:032x}'.format(number + 1)
            (old / '인수인계' / (name + '.json')).write_text(json.dumps({'id': name, 'title': '메모'}), encoding='utf-8')
        (old / '돌출량 표').mkdir()
        (old / '돌출량 표' / '돌출량_현황표.json').write_text('{"version": 3, "revision": 41}', encoding='utf-8')
        (old / '돌출량 표' / '돌출량_현황표.json.stage_v1.tmp').write_bytes(b'half')
        (old / '돌출량 표' / '.locks').mkdir()
        (old / '돌출량 표' / '.locks' / 'pc.json').write_text('{}', encoding='utf-8')
        (old / '특수 돌출량').mkdir()
        (old / '특수 돌출량' / '특수_돌출량.json').write_text('{"schema": 1, "revision": 7}', encoding='utf-8')
        (old / '소재 사용량 조사').mkdir()
        (old / '소재 사용량 조사' / 'owner.json').write_text('{"token": "t"}', encoding='utf-8')
        (old / '오류기록').mkdir()
        (old / '오류기록' / 'generation.json').write_text('{"epoch": "abc"}', encoding='utf-8')
        (old / '세척완료').mkdir()
        (old / '세척완료' / '세척완료_실행중.json').write_text('{"pc": "x"}', encoding='utf-8')
        (old / '옮기기 기록').mkdir()
        (old / '옮기기 기록' / '옮긴 파일 목록.json').write_text('{"version": 1, "files": []}', encoding='utf-8')
        (old / '준비된 PC').mkdir()
        (old / '준비된 PC' / 'PC.json').write_text('{}', encoding='utf-8')
        (old / tool.MARKER_NAME).write_text('{"version": 1, "moved": true, "from": "개인 폴더"}', encoding='utf-8')
        (old / tool.UPDATE_MARKER_NAME).write_text('{"schema": 1}', encoding='utf-8')

    def use_pc(self, name, state=None):
        """이 뒤의 동작을 그 PC에서 하는 것으로 합니다."""
        self.state = self.base / name / 'local' / 'Jihunius' / 'storage_location.json'
        if state is not None:
            self.state.parent.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        if getattr(self, 'environment', None) is not None:
            self.environment.stop()
        self.environment = patch.dict(os.environ, {'JIHUNIUS_STORAGE_STATE': str(self.state),
                                                   'LOCALAPPDATA': str(self.base / name / 'local')})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def product(self):
        """그 PC에서 켠 지후니우스의 저장 위치 모듈."""
        module = load('src/storage_location.py', 'storage_' + uuid.uuid4().hex)
        module.NEW_ROOT = str(self.old)
        module.OLD_PARENT = str(self.personal)
        return module

    def data(self):
        """새 위치에 그대로 보여야 하는 자료(잠금·임시·표시 파일을 뺀 것)."""
        return {name: digest for name, digest in snapshot(self.old).items()
                if tool.restorable(tuple(name.split('/'))) and not tool.transient(name.rsplit('/', 1)[-1])
                and '.locks' not in name.split('/')}

    def moved_data(self, folder=None):
        found = snapshot(folder or self.new)
        return {name: digest for name, digest in found.items()
                if name not in (tool.MARKER_NAME, tool.POINTER_NAME) and not name.startswith('옮기기 기록/서버 옮기기 ')}

    def relocate(self, answers=None, source=None, new=None, backups=None):
        asked = []

        def decide(kind, text):
            asked.append(kind)
            return (answers or {}).get(kind, True)
        report = tool.relocate(str(source or self.old), str(backups or self.backups), str(new or self.new), decide=decide)
        return report, asked


class SharedShapeTests(unittest.TestCase):
    def test_names_and_state_file_match_the_program(self):
        product = load('src/storage_location.py', 'storage_' + uuid.uuid4().hex)
        self.assertEqual(tool.FIRST_ROOT, product.NEW_ROOT)
        self.assertEqual(tool.PERSONAL, product.OLD_PARENT)
        for name in ('MARKER_NAME', 'POINTER_NAME', 'READY_NAME', 'UPDATE_MARKER_NAME', 'NEW_NAMES'):
            self.assertEqual(getattr(tool, name), getattr(product, name), name)
        with patch.dict(os.environ, {'LOCALAPPDATA': '/x/local'}):
            os.environ.pop('JIHUNIUS_STORAGE_STATE', None)
            self.assertEqual(tool.state_path(), product.state_path())
        host = (ROOT / 'src/host/jihunius_main.py').read_text(encoding='utf-8')
        self.assertIn("SUITE_APP_VERSION = '", host)
        current = host.split("SUITE_APP_VERSION = '", 1)[1].split("'", 1)[0]
        self.assertGreaterEqual(tool.version_tuple(current), tool.version_tuple(tool.REQUIRED_APP_VERSION))

    def test_tool_runs_on_python_3_8_and_needs_nothing_installed(self):
        import ast
        source = (ROOT / 'tools/storage_relocate.py').read_text(encoding='utf-8')
        tree = ast.parse(source, feature_version=(3, 8))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split('.')[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module.split('.')[0])
        self.assertLessEqual(imported, {'ctypes', 'hashlib', 'json', 'ntpath', 'os', 'socket', 'sys', 'threading', 'time',
                                        'datetime', 'pathlib', 'tkinter'})


class BackupTests(Sandbox):
    def test_backup_copies_everything_and_only_reads_the_current_place(self):
        before = snapshot(self.old)
        info, report = tool.backup(self.old, self.backups)
        self.assertEqual(snapshot(self.old), before)                          # 지금 위치는 그대로
        saved = snapshot(info['data'])
        expected = {name: digest for name, digest in before.items()
                    if not tool.transient(name.rsplit('/', 1)[-1]) and '.locks' not in name.split('/')}
        self.assertEqual(saved, expected)
        self.assertIn(tool.MARKER_NAME, saved)                                # 표시 파일도 백업에는 담음
        self.assertNotIn('세척일보/wash_log_data.lock', saved)
        manifest = json.loads((info['folder'] / tool.MANIFEST_NAME).read_text(encoding='utf-8'))
        self.assertEqual(len(manifest['files']), len(expected))
        for entry in manifest['files']:
            self.assertEqual(entry['sha256'], expected['/'.join(entry['path'])])
        self.assertEqual((manifest['failed'], manifest['changing'], manifest['step']), ({}, [], 1))
        self.assertEqual(Path(manifest['from']), self.old)
        self.assertIn('파일 {}개'.format(len(expected)), report)
        self.assertIn(str(info['folder']), report)
        self.assertNotIn('※', report)

    def test_modified_times_are_kept(self):
        target = self.old / '인수인계' / ('{:032x}.json'.format(1))
        os.utime(str(target), ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
        info, _report = tool.backup(self.old, self.backups)
        self.assertEqual(os.stat(str(info['data'] / '인수인계' / target.name)).st_mtime_ns, 1_700_000_000_000_000_000)

    def test_every_backup_gets_its_own_folder_and_the_latest_is_found_first(self):
        first, _report = tool.backup(self.old, self.backups)
        (self.old / '인수인계' / ('{:032x}.json'.format(9))).write_text('{"id": "new"}', encoding='utf-8')
        with patch.object(tool, 'datetime') as clock:
            from datetime import datetime, timedelta
            clock.now.return_value = datetime.now() + timedelta(minutes=5)
            second, _report = tool.backup(self.old, self.backups)
        self.assertNotEqual(first['folder'], second['folder'])
        self.assertTrue((first['folder'] / tool.MANIFEST_NAME).is_file())     # 이전 백업은 그대로
        found = tool.find_backups(self.backups)
        self.assertEqual([info['folder'] for info in found], [second['folder'], first['folder']])
        self.assertEqual([info['folder'] for info in tool.find_backups(second['folder'])], [second['folder']])
        (self.backups / '끝나지 않은 백업' / tool.DATA_NAME).mkdir(parents=True)   # 목록 파일이 없는 것은 백업으로 보지 않음
        self.assertEqual(len(tool.find_backups(self.backups)), 2)

    def test_unreadable_files_are_listed_and_the_rest_is_still_backed_up(self):
        blocked = self.old / '세척일보' / '공구대.json'
        real = Path.read_bytes

        def read(path):
            if path == blocked:
                raise PermissionError(13, 'Access is denied', str(path))
            return real(path)
        with patch.object(Path, 'read_bytes', read), patch.object(tool.time, 'sleep') as waited:
            info, report = tool.backup(self.old, self.backups)
        self.assertGreaterEqual(waited.call_count, 2)                         # 잠깐 잡힌 파일일 수 있어 몇 번 다시 해 봄
        manifest = info['manifest']
        self.assertEqual(list(manifest['failed']), ['세척일보\\공구대.json'])
        self.assertFalse((info['data'] / '세척일보' / '공구대.json').exists())
        self.assertTrue((info['data'] / '세척일보' / '저장정보.json').is_file())
        self.assertIn('※ 읽지 못해 백업에 빠진 것 1개', report)
        self.assertIn('공구대.json', report)

    def test_a_file_that_was_only_busy_for_a_moment_is_backed_up_on_the_next_try(self):
        busy = self.old / '세척일보' / '공구대.json'
        real = Path.read_bytes
        tries = []

        def read(path):
            if path == busy and len(tries) < 2:
                tries.append(1)
                raise PermissionError(13, 'The process cannot access the file', str(path))
            return real(path)
        with patch.object(Path, 'read_bytes', read), patch.object(tool.time, 'sleep'):
            info, report = tool.backup(self.old, self.backups)
        self.assertEqual(info['manifest']['failed'], {})
        self.assertEqual((info['data'] / '세척일보' / '공구대.json').read_bytes(), busy.read_bytes())
        self.assertNotIn('※', report)

    def test_files_that_change_during_the_backup_are_copied_again(self):
        target = self.old / '돌출량 표' / '돌출량_현황표.json'
        real = tool.copy_file
        state = {'done': False}

        def copy(source, destination, expected=None):
            result = real(source, destination, expected)
            if Path(source) == target and not state['done']:
                state['done'] = True
                target.write_text('{"version": 3, "revision": 42, "changed": true}', encoding='utf-8')
            return result
        with patch.object(tool, 'copy_file', copy):
            info, report = tool.backup(self.old, self.backups)
        self.assertEqual((info['data'] / '돌출량 표' / target.name).read_bytes(), target.read_bytes())
        self.assertEqual(info['manifest']['changing'], [])
        self.assertNotIn('계속 바뀐', report)

    def test_backup_refuses_a_missing_place_or_a_backup_folder_inside_it(self):
        with self.assertRaises(tool.RelocateError):
            tool.backup(self.base / '없는 서버' / '지후니우스 저장', self.backups)
        with self.assertRaises(tool.RelocateError):
            tool.backup(self.old, self.old / '백업해둠')
        self.assertFalse((self.old / '백업해둠').exists())
        self.assertFalse(self.backups.exists())


class RelocateTests(Sandbox):
    def test_move_while_the_old_server_is_still_there(self):
        report, asked = self.relocate()
        self.assertEqual(asked, ['start'])
        self.assertEqual(self.moved_data(), self.data())                       # 자료가 그대로 새 위치에
        self.assertFalse((self.new / '세척완료' / '세척완료_실행중.json').exists())
        self.assertFalse((self.new / tool.UPDATE_MARKER_NAME).exists())
        self.assertFalse((self.new / '준비된 PC').exists())
        marker = json.loads((self.new / tool.MARKER_NAME).read_text(encoding='utf-8'))
        self.assertEqual((marker['version'], marker['moved'], marker['step']), (1, True, 2))
        self.assertEqual(len(tool.find_backups(self.backups)), 1)             # 옮기기 직전에 한 번 더 백업
        for place in (self.old, self.personal):
            self.assertEqual(Path(json.loads((place / tool.POINTER_NAME).read_text(encoding='utf-8'))['next']), self.new)
        self.assertIn('옮기기 완료', report)
        self.assertEqual(report.count(': 남김 ('), 2)
        product = self.product()                                               # 이 PC의 지후니우스
        self.assertEqual(Path(product.root()), self.new)
        self.assertEqual(Path(product.folder('wash')), self.new / '세척일보')
        self.assertEqual(Path(product.previous_folder('protrusion')), self.old / '돌출량 표')
        self.use_pc('pc-b', {'version': 1, 'moved': True, 'root': str(self.old)})
        other = self.product()                                                 # 다른 PC: 다시 켜면 안내를 보고 넘어옴
        self.assertEqual(Path(other.root()), self.old)
        self.assertTrue(other.startup_check('2026.12.04.1', wait=5))
        self.assertEqual(Path(other.root()), self.new)

    def test_move_after_the_old_server_is_gone_uses_the_latest_backup(self):
        tool.backup(self.old, self.backups)
        (self.old / '인수인계' / ('{:032x}.json'.format(7))).write_text('{"id": "서버 꺼지기 직전 메모"}', encoding='utf-8')
        with patch.object(tool, 'datetime') as clock:
            from datetime import datetime, timedelta
            clock.now.return_value = datetime.now() + timedelta(minutes=3)
            tool.backup(self.old, self.backups)
        expected = self.data()
        shutil.rmtree(str(self.old.parent))                                    # 서버가 없어짐
        report, asked = self.relocate()
        self.assertEqual(asked, ['start'])
        self.assertEqual(self.moved_data(), expected)
        self.assertIn('인수인계/{:032x}.json'.format(7), self.moved_data())
        self.assertEqual(json.loads((self.new / tool.MARKER_NAME).read_text(encoding='utf-8'))['step'], 2)
        self.assertFalse(self.old.parent.exists())                             # 없는 서버에 아무것도 만들지 않음
        self.assertIn('지금까지 쓰던 위치: 남기지 못함', report)
        self.assertIn('개인 폴더: 남김', report)
        self.assertEqual(len(tool.find_backups(self.backups)), 2)
        self.use_pc('pc-b', {'version': 1, 'moved': True, 'root': str(self.old)})
        other = self.product()
        self.assertTrue(other.startup_check('2026.12.04.1', wait=5))           # 개인 폴더의 안내를 보고 넘어옴
        self.assertEqual(Path(other.root()), self.new)
        self.assertEqual(Path(other.folder('handover')), self.new / '인수인계')

    def test_on_another_pc_the_tool_only_points_that_pc_at_the_moved_place(self):
        self.relocate()
        shutil.rmtree(str(self.old.parent))
        shutil.rmtree(str(self.personal))                                      # 안내를 볼 곳이 하나도 없는 PC
        (self.new / '인수인계' / 'after.json').write_text('옮긴 뒤에 쓴 메모', encoding='utf-8')
        before = snapshot(self.new)
        self.use_pc('pc-b', {'version': 1, 'moved': True, 'root': str(self.old)})
        other = self.product()
        other.startup_check('2026.12.04.1', wait=5)
        self.assertEqual(Path(other.root()), self.old)                         # 저절로는 넘어오지 못함
        report, asked = self.relocate(backups=self.base / 'pc-b' / '지후니우스 백업')
        self.assertEqual(asked, [])                                            # 묻지 않고 그 PC만 맞춤
        self.assertIn('이 PC를 새 위치로 맞췄습니다', report)
        self.assertEqual(snapshot(self.new), before)                           # 자료는 건드리지 않음
        self.assertEqual(Path(self.product().root()), self.new)
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8')),
                         {'version': 2, 'moved': True, 'root': str(self.new), 'step': 2, 'previous': str(self.old)})
        report, asked = self.relocate(backups=self.base / 'pc-b' / '지후니우스 백업')
        self.assertIn('이미 이 위치를 쓰고 있습니다', report)
        self.use_pc('pc-new')                                                  # 지후니우스를 처음 쓰는 PC
        report, asked = self.relocate(backups=self.base / 'pc-new' / '백업')
        self.assertEqual(asked, [])
        self.assertEqual(Path(self.product().root()), self.new)

    def test_pressing_it_again_on_the_first_pc_never_copies_over_newer_data(self):
        self.relocate()
        (self.new / '돌출량 표' / '돌출량_현황표.json').write_text('{"version": 3, "revision": 99}', encoding='utf-8')
        before = snapshot(self.new)
        with self.assertRaises(tool.RelocateError) as caught:                  # '지금 위치' 칸은 이 PC의 새 위치로 채워짐
            self.relocate(source=tool.current_place())
        self.assertIn('지금 위치와 같습니다', str(caught.exception))
        report, asked = self.relocate()                                        # 예전 경로를 손으로 넣어도
        self.assertEqual(asked, [])
        self.assertIn('이미 이 위치를 쓰고 있습니다', report)
        self.assertEqual(snapshot(self.new), before)

    def test_declining_at_the_start_changes_nothing_anywhere(self):
        state = self.state.read_bytes()
        before = snapshot(self.old)
        with self.assertRaises(tool.RelocateError) as caught:
            self.relocate({'start': False})
        self.assertIn('취소', str(caught.exception))
        self.assertFalse(self.new.exists())
        self.assertFalse(self.backups.exists())
        self.assertEqual(snapshot(self.old), before)
        self.assertEqual(self.state.read_bytes(), state)
        self.assertEqual(list(self.personal.iterdir()), [])

    def test_data_already_copied_to_the_new_place_by_someone_else_is_not_duplicated(self):
        shutil.copytree(str(self.old), str(self.new))                          # 서버를 옮기며 폴더째 복사해 준 경우
        report, asked = self.relocate()
        self.assertEqual(asked, ['start'])                                     # 내용이 같으면 묻지 않음
        self.assertIn('새로 넣은 파일 0개', report)
        self.assertEqual(json.loads((self.new / tool.MARKER_NAME).read_text(encoding='utf-8'))['step'], 2)
        self.assertEqual(Path(self.product().root()), self.new)
        for name, digest in self.data().items():
            self.assertEqual(snapshot(self.new)[name], digest)

    def test_a_copied_old_marker_alone_never_counts_as_moved(self):
        shutil.copytree(str(self.old), str(self.new))
        self.use_pc('pc-b', {'version': 1, 'moved': True, 'root': str(self.old)})
        (self.old / tool.POINTER_NAME).write_text(json.dumps({'version': 1, 'next': str(self.new)}), encoding='utf-8')
        other = self.product()
        other.check()
        self.assertEqual(Path(other.root()), self.old)                         # 폴더째 복사돼 온 예전 표시로는 넘어가지 않음

    def test_different_files_already_in_the_new_place_are_decided_by_the_user(self):
        for answer in (True, False):
            with self.subTest(answer=answer):
                if self.new.exists():
                    shutil.rmtree(str(self.new))
                self.use_pc('pc-a', {'version': 1, 'moved': True, 'root': str(self.old)})
                shutil.copytree(str(self.old), str(self.new))
                table = self.new / '돌출량 표' / '돌출량_현황표.json'
                table.write_text('{"version": 3, "revision": 40, "older copy": true}', encoding='utf-8')
                (self.new / '인수인계' / 'only-here.json').write_text('새 위치에만 있는 파일', encoding='utf-8')
                report, asked = self.relocate({'conflict': answer})
                self.assertEqual(asked, ['start', 'conflict'])
                self.assertEqual((self.new / '인수인계' / 'only-here.json').read_text(encoding='utf-8'), '새 위치에만 있는 파일')
                if answer:
                    self.assertEqual(table.read_bytes(), (self.old / '돌출량 표' / table.name).read_bytes())
                    kept = list((self.new / '옮기기 기록').glob('덮어쓰기 전 */돌출량 표/돌출량_현황표.json'))
                    self.assertEqual(len(kept), 1)
                    self.assertIn('older copy', kept[0].read_text(encoding='utf-8'))
                else:
                    self.assertIn('older copy', table.read_text(encoding='utf-8'))
                    self.assertEqual(list((self.new / '옮기기 기록').glob('덮어쓰기 전 *')), [])
                self.assertEqual(json.loads((self.new / tool.MARKER_NAME).read_text(encoding='utf-8'))['step'], 2)

    def test_cancelling_the_conflict_question_leaves_the_new_place_unmarked(self):
        shutil.copytree(str(self.old), str(self.new))
        (self.new / '돌출량 표' / '돌출량_현황표.json').write_text('{"other": 1}', encoding='utf-8')
        state = self.state.read_bytes()
        with self.assertRaises(tool.RelocateError):
            self.relocate({'conflict': None})
        self.assertEqual(tool.marker_step(self.new), 1)                        # 복사돼 온 예전 표시 그대로
        self.assertEqual(self.state.read_bytes(), state)
        self.assertFalse((self.old / tool.POINTER_NAME).exists())

    def test_without_any_backup_the_user_chooses_existing_data_or_a_fresh_start(self):
        shutil.copytree(str(self.old), str(self.new))
        shutil.rmtree(str(self.old.parent))
        before = self.moved_data()
        with self.assertRaises(tool.RelocateError):
            self.relocate({'existing': False})
        self.assertEqual(tool.marker_step(self.new), 1)
        report, asked = self.relocate()
        self.assertEqual(asked, ['start', 'existing'])
        self.assertEqual(self.moved_data(), before)
        self.assertEqual(tool.marker_step(self.new), 2)
        self.assertIn('새 위치에 이미 있던 자료를 그대로 씁니다', report)

        empty = self.base / 'new-server' / '공유' / '빈 곳'
        self.use_pc('pc-c', {'version': 1, 'moved': True, 'root': str(self.old)})
        with self.assertRaises(tool.RelocateError):
            self.relocate({'fresh': False}, new=empty, backups=self.base / 'pc-c' / '백업')
        self.assertEqual(tool.marker_step(empty), 0)
        report, asked = self.relocate(new=empty, backups=self.base / 'pc-c' / '백업')
        self.assertEqual(asked, ['start', 'fresh'])
        self.assertEqual(sorted(path.name for path in empty.iterdir() if path.is_dir()),
                         sorted(list(tool.NEW_NAMES.values()) + [tool.RECORD_NAME]))
        self.assertEqual(Path(self.product().folder('wash')), empty / '세척일보')

    def test_a_folder_copied_by_hand_works_as_the_backup(self):
        copied = self.base / 'usb' / '지후니우스 저장 복사본'
        shutil.copytree(str(self.old), str(copied))
        expected = self.data()
        shutil.rmtree(str(self.old.parent))
        report, asked = self.relocate(backups=copied)
        self.assertEqual(asked, ['start'])
        self.assertEqual(self.moved_data(), expected)

    def test_a_damaged_backup_file_is_reported_and_the_user_decides(self):
        info, _report = tool.backup(self.old, self.backups)
        shutil.rmtree(str(self.old.parent))
        (info['data'] / '특수 돌출량' / '특수_돌출량.json').write_text('깨진 내용', encoding='utf-8')
        state = self.state.read_bytes()
        with self.assertRaises(tool.RelocateError) as caught:
            self.relocate({'partial': False})
        self.assertIn('특수_돌출량.json', str(caught.exception))
        self.assertEqual(tool.marker_step(self.new), 0)                        # 옮김 완료로 표시하지 않음
        self.assertEqual(self.state.read_bytes(), state)
        self.assertFalse((self.new / '특수 돌출량' / '특수_돌출량.json').exists())
        report, asked = self.relocate()                                        # 다시 누르면 이어서
        self.assertEqual(asked, ['start', 'partial'])
        self.assertIn('※ 넣지 못한 파일 1개', report)
        self.assertEqual(tool.marker_step(self.new), 2)
        self.assertTrue((self.new / '돌출량 표' / '돌출량_현황표.json').is_file())

    def test_unreachable_new_place_or_empty_boxes_are_refused_before_anything_happens(self):
        for new in ('', '   ', str(self.base / '없는 서버' / '공유' / '지후니우스 저장')):
            with self.assertRaises(tool.RelocateError):
                tool.relocate(str(self.old), str(self.backups), new, decide=lambda kind, text: self.fail('asked'))
        with self.assertRaises(tool.RelocateError):
            tool.relocate(str(self.old), str(self.backups), str(self.old) + os.sep, decide=lambda kind, text: self.fail('asked'))
        self.assertFalse(self.backups.exists())

    def test_a_second_relocation_goes_one_step_further(self):
        self.relocate()
        third = self.base / 'third-server' / '지후니우스 저장'
        third.parent.mkdir(parents=True)
        (self.new / '인수인계' / 'later.json').write_text('두 번째 위치에서 쓴 메모', encoding='utf-8')
        report, asked = self.relocate(source=tool.current_place(), new=third)
        self.assertEqual(asked, ['start'])
        self.assertEqual(tool.marker_step(third), 3)
        self.assertEqual((third / '인수인계' / 'later.json').read_text(encoding='utf-8'), '두 번째 위치에서 쓴 메모')
        product = self.product()
        self.assertEqual(Path(product.root()), third)
        self.assertEqual(Path(product.previous_folder('wash')), self.new / '세척일보')
        self.use_pc('pc-b', {'version': 1, 'moved': True, 'root': str(self.old)})
        other = self.product()                                                 # 두 번 뒤처진 PC도 차례로 따라옴
        other.check()
        other.check()
        self.assertEqual(Path(other.root()), third)

    def test_report_tells_what_to_do_when_no_notice_could_be_left(self):
        tool.backup(self.old, self.backups)
        shutil.rmtree(str(self.old.parent))
        shutil.rmtree(str(self.personal))
        report, _asked = self.relocate()
        self.assertIn('다른 PC는 저절로 넘어오지 않습니다', report)
        self.assertIn('그 PC를 새 위치로 맞춥니다', report)
        self.assertEqual(Path(self.product().root()), self.new)

    def test_result_is_also_kept_in_the_new_place(self):
        report, _asked = self.relocate()
        records = sorted(path.name for path in (self.new / '옮기기 기록').iterdir())
        self.assertTrue(any(name.startswith('서버 옮기기 결과 ') and name.endswith('.txt') for name in records))
        self.assertTrue(any(name.startswith('서버 옮기기 목록 ') and name.endswith('.json') for name in records))
        self.assertIn('옮긴 파일 목록.json', records)                           # 처음 옮길 때의 기록도 그대로 따라옴


if __name__ == '__main__':
    unittest.main()
