"""저장 위치 옮기기(서버가 바뀔 때) — 지후니우스의 공유 자료를 미리 백업해 두었다가, 새 경로가 정해지는 날 그곳으로 옮기는 프로그램.

    이 파일을 '지후니우스_저장위치_옮기기.pyw'로 복사해 회사 PC에서 더블클릭합니다(Python 3.8 이상, 추가 설치 없음).

생산공유폴더 서버가 없어지는데 새 경로는 그날이 돼야 알 수 있어(사용자 2026-12-04), 경로를 이 프로그램에서 그날 고릅니다.

1. [① 백업]  지금 위치의 자료를 통째로 이 PC의 백업 폴더에 복사하고 파일마다 다시 읽어 대조합니다.
             지금 위치는 읽기만 합니다. 누를 때마다 날짜·시각 이름의 폴더가 새로 생기고, 이전 백업은 지우지 않습니다.
             백업한 뒤에 저장된 것은 그 백업에 없으므로, 서버가 꺼지기 직전에 한 번 더 누릅니다.
2. [② 새 위치로 옮기기]  새 경로가 정해진 날, 모든 PC에서 지후니우스를 끄고 '새 위치' 칸에 그 폴더를 넣은 뒤 누릅니다.
             지금 위치가 아직 열리면 거기서 한 번 더 백업하고, 가장 최근 백업을 새 위치에 넣어 파일마다 대조한 다음
             → 새 위치에 '옮김 완료' 표시 → 안내 파일(다른 PC가 따라오게) → 이 PC가 새 위치를 쓰도록 기억.
   다른 PC  지후니우스(2026.12.04.1 이상)를 다시 켜면 안내를 보고 넘어옵니다. 넘어오지 않는 PC에서는 이 프로그램을
             실행해 같은 '새 위치'를 넣고 [②]를 누르면, 자료는 건드리지 않고 그 PC만 새 위치로 맞춥니다.

'옮김 완료' 표시·안내 파일·이 PC의 기억 파일은 src/storage_location.py와 같은 모양이어야 합니다
(tests/test_storage_relocate.py가 확인). 제품(지후니우스)에는 들어가지 않는 별도 프로그램입니다.
"""
import ctypes
import hashlib
import json
import ntpath
import os
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

TOOL_VERSION = 'R1'
REQUIRED_APP_VERSION = '2026.12.04.1'   # 안내 파일을 따라가는 첫 지후니우스 버전
PERSONAL = r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈'   # 서버가 없어졌을 때 PC들이 안내를 찾는 곳
FIRST_ROOT = r'\\srvc5352374b\생산공유폴더\지후니우스 저장'                  # 처음 옮긴 위치(step 1)
MARKER_NAME = '저장위치_옮김완료.json'
POINTER_NAME = '지후니우스_저장위치_안내.json'
READY_NAME = '준비된 PC'
UPDATE_MARKER_NAME = '지후니우스_적용버전.json'
NEW_NAMES = {'wash': '세척일보', 'handover': '인수인계', 'protrusion': '돌출량 표', 'special': '특수 돌출량',
             'errors': '오류기록', 'material': '소재 사용량 조사', 'wash_run': '세척완료'}
RECORD_NAME = '옮기기 기록'
BACKUP_PREFIX = '백업 '          # 백업 폴더 안에 '백업 2026-12-04 153000'처럼 생깁니다(경로가 길어지지 않게 짧게)
DATA_NAME = '자료'
MANIFEST_NAME = '백업 목록.json'
SUGGESTED_NAME = '지후니우스 저장'
NETWORK_WAIT = 12.0     # 없어진 서버에 물어볼 때 기다리는 시간(초)


class RelocateError(Exception):
    """하지 않고 멈춘 이유(사용자에게 그대로 보여 줍니다)."""


class CopyError(Exception):
    pass


def size_text(count):
    if count < 1024:
        return '{}B'.format(count)
    if count < 1024 * 1024:
        return '{:.1f}KB'.format(count / 1024)
    return '{:.1f}MB'.format(count / 1024 / 1024)


def explain(error):
    code = getattr(error, 'winerror', None)
    text = '{}: {}'.format(type(error).__name__, error)
    return ('[WinError {}] '.format(code) if code is not None and 'WinError' not in text else '') + text[:300]


def same(first, second):
    """같은 폴더를 가리키는 경로인지(대소문자·끝의 \\ 차이는 같은 것으로)."""
    if not first or not second:
        return False
    return ntpath.normcase(ntpath.normpath(str(first))) == ntpath.normcase(ntpath.normpath(str(second)))


def bounded(action, seconds=NETWORK_WAIT, default=None):
    """없어진 서버를 끝없이 기다리지 않게, 정해진 시간 안에 끝나지 않거나 실패하면 default를 돌려줍니다."""
    box = []

    def work():
        try:
            box.append(action())
        except Exception:
            pass
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(seconds)
    return box[0] if box else default


def reachable(folder):
    return bool(bounded(lambda: os.path.isdir(str(folder)), default=False))


def read_json(path, limit=64 * 1024 * 1024):
    with open(str(path), 'rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('파일이 너무 큽니다')
    return json.loads(data.decode('utf-8'))


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.쓰는중')
    try:
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=1)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass


def clean_path(text):
    """칸에 넣은 경로를 다듬습니다. Z:\\… 같은 연결된 네트워크 드라이브는 \\\\서버\\공유\\… 로 바꿉니다(PC마다 문자가 다를 수 있어서)."""
    text = str(text or '').strip().strip('"').strip()
    if not text:
        return ''
    if os.name == 'nt':
        text = os.path.normpath(text)
        if len(text) >= 2 and text[1] == ':':
            try:
                mpr = ctypes.WinDLL('mpr')
                mpr.WNetGetConnectionW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
                mpr.WNetGetConnectionW.restype = ctypes.c_ulong
                size = ctypes.c_ulong(1024)
                buffer = ctypes.create_unicode_buffer(size.value)
                if mpr.WNetGetConnectionW(text[:2], buffer, ctypes.byref(size)) == 0 and buffer.value.startswith('\\\\'):
                    text = buffer.value.rstrip('\\') + text[2:]
            except Exception:
                pass
    if len(text) > 3:
        text = text.rstrip('\\/')
    return text


# ── 이 PC가 기억하는 저장 위치(src/storage_location.py와 같은 파일·같은 모양) ─────────────

def state_path():
    override = os.environ.get('JIHUNIUS_STORAGE_STATE')
    if override:
        return Path(override)
    return Path(os.environ.get('LOCALAPPDATA') or str(Path.home())) / 'Jihunius' / 'storage_location.json'


def read_state():
    """(경로, step, 바로 전 위치 또는 None). 옮긴 위치를 쓴 적이 없는 PC는 None."""
    try:
        value = read_json(state_path(), 65536)
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or value.get('moved') is not True:
        return None
    if value.get('version') == 1:
        return (FIRST_ROOT, 1, None) if value.get('root') == FIRST_ROOT else None
    if value.get('version') == 2:
        place, step, previous = value.get('root'), value.get('step'), value.get('previous')
        if (isinstance(place, str) and place.strip() and type(step) is int and step >= 2
                and (previous is None or isinstance(previous, str))):
            return place, step, previous or None
    return None


def write_state(place, step, previous):
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {'version': 2, 'moved': True, 'root': str(place), 'step': int(step),
                      'previous': str(previous) if previous else None})
    if read_state() != (str(place), int(step), str(previous) if previous else None):
        raise RelocateError('이 PC의 기억 파일을 쓰지 못했습니다: {}'.format(path))


def current_place():
    """이 PC가 지금 쓰는 위치(기억이 없으면 처음 옮긴 위치)."""
    state = read_state()
    return state[0] if state is not None else FIRST_ROOT


def marker_step(place):
    """그 위치의 '옮김 완료' 표시에 적힌 step. 표시가 없거나 못 읽으면 0, 적혀 있지 않으면 1."""
    def read():
        value = read_json(os.path.join(str(place), MARKER_NAME), 65536)
        if not isinstance(value, dict) or value.get('version') != 1 or value.get('moved') is not True:
            return 0
        step = value.get('step', 1)
        return step if type(step) is int and step >= 1 else 0
    return bounded(read, default=0)


def version_tuple(text):
    return tuple(int(part) for part in str(text).split('.'))


def installed_app_version():
    """이 PC에 설치 기록이 있는 지후니우스 중 가장 새 버전(없으면 None)."""
    base = Path(os.environ.get('LOCALAPPDATA') or str(Path.home())) / 'JihuniusTools' / 'desktop-v1'
    best = None
    try:
        states = list(base.glob('*/state.json'))
    except OSError:
        return None
    for state in states:
        try:
            version = str(read_json(state, 1024 * 1024)['current']['version'])
            if best is None or version_tuple(version) > version_tuple(best):
                best = version
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return best


def app_note():
    version = installed_app_version()
    try:
        if version is not None and version_tuple(version) >= version_tuple(REQUIRED_APP_VERSION):
            return '이 PC의 지후니우스: {} (새 위치를 따라가는 버전)'.format(version)
    except ValueError:
        pass
    return ('※ 이 PC의 지후니우스: {} → {} 이상으로 업데이트해야 새 위치를 씁니다(지후니우스 창의 [업데이트]).'.format(
        version or '설치 기록 없음', REQUIRED_APP_VERSION))


# ── 파일 다루기 ──────────────────────────────────────────────────────────────────

def transient(name):
    """복사하지 않는 파일: 잠금 파일, 저장 중 임시 파일(필요할 때 다시 생깁니다)."""
    return name.endswith(('.lock', '.tmp', '.옮기는중', '.쓰는중'))


def restorable(parts):
    """백업에는 담지만 새 위치에는 넣지 않는 것: 예전 위치의 표시·안내·적용 버전 표시, 실행 중 표시."""
    if len(parts) == 1 and parts[0] in (MARKER_NAME, POINTER_NAME, UPDATE_MARKER_NAME):
        return False
    if parts[0] == READY_NAME:
        return False
    if tuple(parts) == (NEW_NAMES['wash_run'], '세척완료_실행중.json'):
        return False
    return True


def walk_files(folder):
    """폴더 아래 모든 파일 [(상대 경로 조각들, 경로)]과 열지 못한 것 {이름: 이유}. 잠금·임시 파일과 '.locks' 폴더는 뺍니다."""
    found, problems = [], {}
    stack = [(str(folder), ())]
    while stack:
        current, parts = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name != '.locks':
                                stack.append((entry.path, parts + (entry.name,)))
                        elif not transient(entry.name):
                            found.append((parts + (entry.name,), Path(entry.path)))
                    except OSError as error:
                        problems['\\'.join(parts + (entry.name,))] = explain(error)
        except OSError as error:
            problems['\\'.join(parts) or '(맨 위 폴더)'] = explain(error)
    return sorted(found), problems


def stat_key(path):
    info = os.stat(str(path))
    return info.st_size, info.st_mtime_ns


def copy_file(source, target, expected=None):
    """복사하고 다시 읽어 같은지 확인합니다. (크기, sha256). expected가 있으면 원본이 그 내용인지도 봅니다."""
    data = Path(source).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and digest != expected:
        raise CopyError('백업 파일의 내용이 백업할 때와 다릅니다')
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + '.옮기는중')
    descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_BINARY', 0), 0o600)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(target))
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass
    try:
        info = os.stat(str(source))
        os.utime(str(target), ns=(info.st_atime_ns, info.st_mtime_ns))
    except OSError:
        pass
    if target.read_bytes() != data:
        raise CopyError('복사한 파일이 원본과 다릅니다')
    return len(data), digest


def top_counts(entries):
    """맨 위 폴더별 (파일 수, 크기) 줄."""
    counts = {}
    for parts, size in entries:
        name = parts[0] + '\\' if len(parts) > 1 else '(맨 위 파일)'
        counts.setdefault(name, [0, 0])
        counts[name][0] += 1
        counts[name][1] += size
    return ['  {}: 파일 {}개 · {}'.format(name, count, size_text(size)) for name, (count, size) in sorted(counts.items())]


def listed(names, limit=12):
    names = list(names)
    return ['  ' + name for name in names[:limit]] + (['  … 외 {}개'.format(len(names) - limit)] if len(names) > limit else [])


# ── ① 백업 ───────────────────────────────────────────────────────────────────────

def backup(source, backup_parent, log=lambda text: None):
    """지금 위치를 통째로 백업합니다(읽기만). (백업 정보, 결과 글)을 돌려줍니다."""
    source, backup_parent = Path(str(source)), Path(str(backup_parent))
    if not reachable(source):
        raise RelocateError('지금 위치를 열 수 없어 백업하지 못했습니다: {}'.format(source))
    if same(source, backup_parent) or ntpath.normcase(str(backup_parent)).startswith(ntpath.normcase(str(source)) + '\\'):
        raise RelocateError('백업 폴더가 지금 위치 안에 있습니다. 이 PC의 다른 폴더를 골라 주세요.')
    log('지금 위치의 파일을 세는 중…')
    files, problems = walk_files(source)
    if not files:
        raise RelocateError('지금 위치에서 파일을 하나도 찾지 못했습니다. 경로를 확인해 주세요: {}\n{}'.format(
            source, '\n'.join('{} · {}'.format(name, reason) for name, reason in problems.items())))
    started = datetime.now()
    name = BACKUP_PREFIX + started.strftime('%Y-%m-%d %H%M%S')
    target = backup_parent / name
    try:
        backup_parent.mkdir(parents=True, exist_ok=True)
        number = 1
        while True:                                   # 같은 초에 두 번 눌러도 폴더를 따로 만듭니다
            try:
                target.mkdir()
                break
            except FileExistsError:
                number += 1
                target = backup_parent / '{} ({})'.format(name, number)
        (target / DATA_NAME).mkdir()
    except OSError as error:
        raise RelocateError('백업 폴더를 만들지 못했습니다: {}\n({})'.format(target, explain(error)))
    copied, snapshot, failed = {}, {}, dict(problems)
    pending = files
    for _round in range(4):
        stuck = False
        for index, (parts, path) in enumerate(pending, 1):
            if index == 1 or index % 20 == 0 or index == len(pending):
                log('백업 중… {} / {} (끝날 때까지 기다려 주세요)'.format(index, len(pending)))
            name = '\\'.join(parts)
            try:
                key = stat_key(path)
                size, digest = copy_file(path, (target / DATA_NAME).joinpath(*parts))
                copied[parts] = {'path': list(parts), 'size': size, 'sha256': digest, 'mtime_ns': key[1]}
                snapshot[parts] = key
                failed.pop(name, None)
            except (OSError, CopyError) as error:
                failed[name] = explain(error)
                stuck = True
        log('백업하는 동안 바뀐 것이 없는지 확인 중…')
        if stuck:
            time.sleep(0.7)                           # 다른 프로그램이 잠깐 잡고 있던 파일은 다시 해 봅니다
        again, _problems = walk_files(source)
        pending = []
        for parts, path in again:                     # 바뀐 파일, 새로 생긴 파일, 읽지 못했던 파일
            try:
                if stat_key(path) != snapshot.get(parts):
                    pending.append((parts, path))
            except OSError:
                pass
        if not pending:
            break
    changing = sorted(name for name in ('\\'.join(parts) for parts, _path in pending) if name not in failed)
    entries = [copied[parts] for parts in sorted(copied)]
    manifest = {'version': 1, 'kind': 'jihunius-storage-backup', 'tool': TOOL_VERSION,
                'from': str(source), 'step': max(1, marker_step(source)), 'at': started.isoformat(timespec='seconds'),
                'pc': socket.gethostname(), 'files': entries, 'failed': failed, 'changing': changing}
    try:
        write_json(target / MANIFEST_NAME, manifest)
    except OSError as error:
        raise RelocateError('백업 목록을 쓰지 못했습니다(백업이 끝나지 않은 것으로 봅니다): {}\n({})'.format(target, explain(error)))
    total = sum(entry['size'] for entry in entries)
    lines = ['지후니우스 저장 자료 백업 완료 · {}'.format(datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
             'PC {}'.format(socket.gethostname()), '백업한 곳(읽기만 함): {}'.format(source), '백업 폴더: {}'.format(target), '',
             '파일 {}개 · {} (파일마다 다시 읽어 원본과 같은지 확인함)'.format(len(entries), size_text(total))]
    lines += top_counts((tuple(entry['path']), entry['size']) for entry in entries)
    if failed:
        lines += ['', '※ 읽지 못해 백업에 빠진 것 {}개:'.format(len(failed))]
        lines += listed('{} · {}'.format(name, reason) for name, reason in sorted(failed.items()))
    if changing:
        lines += ['', '※ 백업하는 동안 계속 바뀐 파일 {}개(지후니우스가 켜져 있는 PC가 있음 — 마지막 상태가 아닐 수 있음):'.format(len(changing))]
        lines += listed(changing)
    if str(backup_parent).startswith(('\\\\', '//')):
        lines += ['', '※ 백업 폴더가 네트워크 위치입니다. 없어지는 서버가 아닌지 확인해 주세요.']
    lines += ['', '이 백업 뒤에 저장된 것은 여기에 없습니다. 서버가 꺼지기 직전에 [① 백업]을 한 번 더 눌러 주세요.',
              '새 경로가 정해지면 이 PC에서 [② 새 위치로 옮기기]를 누르면 됩니다.']
    info = {'folder': target, 'data': target / DATA_NAME, 'manifest': manifest}
    return info, '\n'.join(lines)


def find_backups(backup_parent):
    """백업 폴더에 있는 끝까지 된 백업들(최근 것부터). 고른 폴더가 백업 하나 그 자체여도 됩니다."""
    backup_parent = Path(str(backup_parent))
    found = []
    candidates = [backup_parent]
    try:
        with os.scandir(str(backup_parent)) as entries:
            candidates += [Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return found
    for folder in candidates:
        try:
            manifest = read_json(folder / MANIFEST_NAME)
            if (isinstance(manifest, dict) and manifest.get('kind') == 'jihunius-storage-backup'
                    and isinstance(manifest.get('files'), list) and (folder / DATA_NAME).is_dir()):
                found.append({'folder': folder, 'data': folder / DATA_NAME, 'manifest': manifest})
        except (OSError, ValueError):
            pass
    return sorted(found, key=lambda info: str(info['manifest'].get('at', '')), reverse=True)


def plain_copy(folder):
    """탐색기로 통째로 복사해 둔 폴더(기능별 폴더가 바로 보이는 폴더)면 백업처럼 씁니다."""
    folder = Path(str(folder))
    try:
        if not any((folder / name).is_dir() for name in NEW_NAMES.values()):
            return None
    except OSError:
        return None
    files, problems = walk_files(folder)
    entries = []
    for parts, path in files:
        try:
            entries.append({'path': list(parts), 'size': os.stat(str(path)).st_size, 'sha256': None})
        except OSError as error:
            problems['\\'.join(parts)] = explain(error)
    return {'folder': folder, 'data': folder,
            'manifest': {'from': '(손으로 복사해 둔 폴더)', 'at': '', 'files': entries, 'failed': problems, 'changing': [], 'step': 1}}


def backup_line(info):
    manifest = info['manifest']
    files = [entry for entry in manifest['files'] if restorable(entry['path'])]
    line = '{} · 파일 {}개 · {}'.format(str(manifest.get('at', '')).replace('T', ' ') or info['folder'].name, len(files),
                                     size_text(sum(entry['size'] for entry in files)))
    if manifest.get('failed'):
        line += ' · 빠진 것 {}개'.format(len(manifest['failed']))
    return line


# ── ② 새 위치로 옮기기 ─────────────────────────────────────────────────────────────

def has_data(new_root):
    for name in NEW_NAMES.values():
        try:
            with os.scandir(os.path.join(str(new_root), name)) as entries:
                if any(True for _entry in entries):
                    return True
        except OSError:
            pass
    return False


def foreign_entries(folder):
    """고른 폴더에 지후니우스 것이 아닌 항목이 있는지(있으면 그 안에 '지후니우스 저장'을 만들자고 물어봅니다)."""
    known = set(NEW_NAMES.values()) | {RECORD_NAME, READY_NAME, MARKER_NAME, POINTER_NAME, UPDATE_MARKER_NAME}

    def look():
        with os.scandir(str(folder)) as entries:
            return sorted(entry.name for entry in entries if entry.name not in known)
    return bounded(look, default=[])


def check_writable(new_root):
    path = Path(str(new_root)) / ('.지후니우스_쓰기확인_{}.tmp'.format(os.getpid()))
    try:
        path.write_bytes(b'ok')
        os.replace(str(path), str(path) + '2')
        if Path(str(path) + '2').read_bytes() != b'ok':
            raise OSError('다시 읽은 내용이 다릅니다')
    finally:
        for leftover in (path, Path(str(path) + '2')):
            try:
                leftover.unlink()
            except OSError:
                pass


def write_pointer(place, new_root, step, source):
    value = {'version': 1, 'next': str(new_root), 'step': step, 'from': str(source),
             'at': datetime.now().isoformat(timespec='seconds'), 'by': socket.gethostname()}

    def work():
        if not os.path.isdir(str(place)):
            return False
        write_json(Path(str(place)) / POINTER_NAME, value)
        return read_json(Path(str(place)) / POINTER_NAME, 65536).get('next') == str(new_root)
    return bool(bounded(work, default=False))


def point_this_pc(new_root, step, state):
    """이미 옮겨진 위치를 이 PC가 쓰게 합니다(자료는 건드리지 않음)."""
    if state is not None and same(state[0], new_root):
        return '\n'.join(['이 PC는 이미 이 위치를 쓰고 있습니다. 바꾼 것이 없습니다.', '위치: {}'.format(state[0]), '', app_note()])
    if state is not None and state[1] > step:
        raise RelocateError('이 PC는 이미 더 나중에 옮긴 위치를 쓰고 있습니다: {}\n넣은 경로는 그 전의 위치입니다: {}'.format(state[0], new_root))
    write_state(new_root, step, state[0] if state is not None else None)
    return '\n'.join(['이 PC를 새 위치로 맞췄습니다 · {}'.format(datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
                      'PC {}'.format(socket.gethostname()), '새 위치: {}'.format(new_root),
                      '(이미 옮겨져 있는 위치라 자료는 건드리지 않았습니다)', '',
                      '지후니우스를 완전 종료했다가 다시 켜면 새 위치를 씁니다.', app_note()])


def relocate(source, backup_parent, new_root, log=lambda text: None, decide=lambda kind, text: True):
    """자료를 새 위치로 옮기고 이 PC와 다른 PC가 그 위치를 쓰게 합니다. 결과 글을 돌려줍니다.

    decide(kind, text): 'start'(시작해도 되는지)·'existing'(백업 없이 새 위치에 있는 자료를 쓸지)·'fresh'(빈 상태로 시작할지)·
    'partial'(넣지 못한 파일을 빼고 계속할지)는 True/False, 'conflict'(새 위치에 내용이 다른 파일이 있을 때)는
    True=백업 내용으로 맞춤 / False=새 위치 것을 둠 / None=취소.
    """
    source, new_root = clean_path(source), clean_path(new_root)
    if not new_root:
        raise RelocateError("'새 위치' 칸에 옮길 폴더를 넣어 주세요.")
    if not source:
        raise RelocateError("'지금 위치' 칸이 비어 있습니다.")
    if same(source, new_root):
        raise RelocateError('새 위치가 지금 위치와 같습니다. 바꾼 것이 없습니다.\n위치: {}'.format(new_root))
    state = read_state()
    log('새 위치를 확인하는 중…')
    exists = reachable(new_root)
    if not exists and not reachable(os.path.dirname(new_root)):
        raise RelocateError('새 위치를 열 수 없습니다. 경로와 이 PC의 접속을 확인해 주세요: {}'.format(new_root))
    log('지금 위치가 열리는지 확인하는 중…(서버가 없어졌으면 조금 걸립니다)')
    alive = reachable(source)
    backups = find_backups(backup_parent)
    chosen = backups[0] if backups else plain_copy(backup_parent)
    # 지금 위치가 몇 번째로 옮긴 곳인지: 이 PC의 기억 → 그 위치의 표시 → 백업에 적어 둔 것 순서로 압니다.
    if state is not None and same(state[0], source):
        source_step = state[1]
    elif alive:
        source_step = max(1, marker_step(source))
    else:
        noted = chosen['manifest'].get('step') if chosen is not None else None
        source_step = noted if type(noted) is int and noted >= 1 else 1
    found_step = marker_step(new_root) if exists else 0
    if found_step >= 2 and found_step > source_step:
        return point_this_pc(new_root, found_step, state)        # 다른 PC에서 이미 옮겨 놓은 위치

    if not alive and chosen is not None and not same(chosen['manifest'].get('from'), source) and chosen['manifest'].get('at'):
        source_note = '  (백업한 곳: {})'.format(chosen['manifest'].get('from'))
    else:
        source_note = ''
    question = ['새 위치: {}'.format(new_root), '']
    if alive:
        question += ['지금 위치가 아직 열립니다. 거기서 한 번 더 백업한 뒤 그 자료를 새 위치에 넣습니다.']
    elif chosen is not None:
        question += ['지금 위치는 열리지 않습니다. 이 백업을 새 위치에 넣습니다:', '  ' + backup_line(chosen) + source_note]
    else:
        question += ['지금 위치는 열리지 않고, 백업 폴더에 백업도 없습니다.', '  백업 폴더: {}'.format(backup_parent)]
    if not new_root.startswith('\\\\') and os.name == 'nt':
        question += ['', '※ 새 위치가 이 PC 안의 폴더로 보입니다. 다른 PC는 이 위치를 볼 수 없습니다.']
    question += ['', '모든 PC에서 지후니우스를 완전 종료했나요?(트레이 포함)',
                 '끝나면 이 PC와, 안내를 본 다른 PC가 새 위치를 씁니다. 이전 위치로 되돌아가지 않습니다.', '', '지금 옮길까요?']
    if not decide('start', '\n'.join(question)):
        raise RelocateError('취소했습니다. 바꾼 것이 없습니다.')

    notes = []
    if alive:
        chosen, _report = backup(source, backup_parent, log)
        notes.append('옮기기 직전에 지금 위치를 한 번 더 백업했습니다: {}'.format(chosen['folder']))
    if not exists:
        try:
            os.makedirs(new_root, exist_ok=True)
        except OSError as error:
            raise RelocateError('새 위치 폴더를 만들지 못했습니다: {}\n({})'.format(new_root, explain(error)))
    log('새 위치에 쓸 수 있는지 확인하는 중…')
    try:
        check_writable(new_root)
    except OSError as error:
        raise RelocateError('새 위치에 쓸 수 없어 옮기지 않았습니다: {}\n({})'.format(new_root, explain(error)))
    target_root = Path(new_root)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    record = target_root / RECORD_NAME
    occupied = has_data(new_root)

    copied, kept, lost = [], [], {}
    if chosen is None:
        if occupied:
            text = ('백업이 없습니다. 새 위치에는 이미 지후니우스 자료가 있습니다.\n{}\n\n'
                    '새 위치에 있는 자료를 그대로 쓰도록 옮김 완료로 표시할까요?'.format(new_root))
            if not decide('existing', text):
                raise RelocateError('취소했습니다. 바꾼 것이 없습니다.')
            notes.append('백업 없이, 새 위치에 이미 있던 자료를 그대로 씁니다.')
        else:
            text = ('백업이 없고 새 위치도 비어 있습니다.\n{}\n\n지난 자료(세척일보·인수인계·돌출량 표·특수 돌출량·소재 연결) 없이 '
                    '빈 상태로 새로 시작할까요?\n\n백업을 다른 곳에 두었다면 [취소]하고 "백업 폴더" 칸에 그 폴더를 넣어 주세요.'.format(new_root))
            if not decide('fresh', text):
                raise RelocateError('취소했습니다. 바꾼 것이 없습니다.')
            notes.append('백업이 없어 빈 상태로 새로 시작합니다.')
    else:
        entries = [entry for entry in chosen['manifest']['files'] if restorable(entry['path'])]
        todo, differ, newer_there = [], [], 0
        log('새 위치에 이미 있는 자료와 견주는 중…')
        for entry in entries:
            parts = tuple(entry['path'])
            target = target_root.joinpath(*parts)
            try:
                present = target.read_bytes()
            except FileNotFoundError:
                todo.append(entry)
                continue
            except OSError:
                differ.append(entry)
                continue
            try:
                mine = chosen['data'].joinpath(*parts).read_bytes()
            except OSError:
                todo.append(entry)                                # 복사 단계에서 '넣지 못한 파일'로 잡힙니다
                continue
            if present == mine:
                kept.append(entry)
                continue
            differ.append(entry)
            try:
                if os.stat(str(target)).st_mtime_ns > os.stat(str(chosen['data'].joinpath(*parts))).st_mtime_ns:
                    newer_there += 1
            except OSError:
                pass
        overwrite = True
        if differ:
            text = ('새 위치에 이미 자료가 있고, 백업과 내용이 다른 파일이 {}개 있습니다.\n'
                    '  새 위치 쪽이 더 최근: {}개 · 백업 쪽이 더 최근(또는 같음): {}개\n{}\n\n'
                    '[예] 백업 내용으로 맞춤 (새 위치에 있던 것은 "{}" 폴더에 보관)\n'
                    '[아니요] 새 위치에 있는 것을 그대로 둠 (백업에만 있는 파일은 넣음)\n[취소] 아무것도 하지 않음').format(
                        len(differ), newer_there, len(differ) - newer_there,
                        '\n'.join(listed('\\'.join(entry['path']) for entry in differ[:6])), RECORD_NAME)
            answer = decide('conflict', text)
            if answer is None:
                raise RelocateError('취소했습니다. 바꾼 것이 없습니다.')
            overwrite = bool(answer)
            notes.append('새 위치에 있던 내용이 다른 파일 {}개: {}'.format(
                len(differ), '백업 내용으로 맞추고 있던 것은 "{}\\덮어쓰기 전 {}"에 보관'.format(RECORD_NAME, stamp)
                if overwrite else '새 위치에 있던 것을 그대로 둠'))
        if differ and overwrite:
            for entry in differ:
                parts = tuple(entry['path'])
                try:
                    copy_file(target_root.joinpath(*parts), (record / ('덮어쓰기 전 ' + stamp)).joinpath(*parts))
                    todo.append(entry)
                except (OSError, CopyError) as error:
                    lost['\\'.join(parts)] = '있던 파일을 보관하지 못해 그대로 둠 · ' + explain(error)
        else:
            kept += differ
        for index, entry in enumerate(todo, 1):
            if index == 1 or index % 20 == 0 or index == len(todo):
                log('새 위치에 넣는 중… {} / {} (끝날 때까지 기다려 주세요)'.format(index, len(todo)))
            parts = tuple(entry['path'])
            try:
                size, digest = copy_file(chosen['data'].joinpath(*parts), target_root.joinpath(*parts), entry.get('sha256'))
                copied.append({'path': list(parts), 'size': size, 'sha256': digest})
            except (OSError, CopyError) as error:
                lost['\\'.join(parts)] = explain(error)
        if lost:
            text = ('새 위치에 넣지 못한 파일이 {}개 있습니다.\n{}\n\n이 파일들 없이 계속할까요?\n'
                    '[취소]하면 옮김 완료로 표시하지 않습니다(원인을 고친 뒤 [②]를 다시 누르면 이어서 합니다).').format(
                        len(lost), '\n'.join(listed('{} · {}'.format(name, reason) for name, reason in sorted(lost.items()))))
            if not decide('partial', text):
                raise RelocateError('멈췄습니다. 옮김 완료로 표시하지 않았고, 이 PC와 다른 PC는 아직 이전 위치를 씁니다.\n'
                                    '넣지 못한 파일:\n' + '\n'.join(listed('{} · {}'.format(name, reason)
                                                                     for name, reason in sorted(lost.items()))))

    log('옮김 완료로 표시하는 중…')
    step = source_step + 1
    try:
        for name in NEW_NAMES.values():
            (target_root / name).mkdir(exist_ok=True)
        record.mkdir(exist_ok=True)
        write_json(record / '서버 옮기기 목록 {}.json'.format(stamp), {
            'version': 1, 'from': source, 'to': new_root, 'step': step,
            'backup': str(chosen['folder']) if chosen is not None else None,
            'copied': copied, 'already_there': [entry['path'] for entry in kept], 'not_copied': lost})
        write_json(target_root / MARKER_NAME, {
            'version': 1, 'moved': True, 'step': step, 'moved_at': datetime.now().isoformat(timespec='seconds'),
            'from': source, 'by': socket.gethostname(), 'files': len(copied) + len(kept), 'tool': TOOL_VERSION})
        if marker_step(new_root) != step:
            raise OSError('표시 파일을 다시 읽지 못했습니다')
    except OSError as error:
        raise RelocateError('새 위치에 "옮김 완료" 표시를 쓰지 못했습니다. 이 PC와 다른 PC는 아직 이전 위치를 씁니다.\n'
                            '[②]를 다시 누르면 이어서 합니다.\n(' + explain(error) + ')')
    write_state(new_root, step, source)
    log('다른 PC가 따라오도록 안내를 남기는 중…(서버가 없어졌으면 조금 걸립니다)')
    left = [(label, place, write_pointer(place, new_root, step, source))
            for label, place in (('지금까지 쓰던 위치', source), ('개인 폴더', PERSONAL))]

    lines = ['지후니우스 저장 위치 옮기기 완료 · {}'.format(datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
             'PC {}'.format(socket.gethostname()), '이전: {}'.format(source), '새 위치: {}'.format(new_root), '']
    if chosen is not None:
        lines += ['넣은 자료: {} ({})'.format(backup_line(chosen), chosen['folder']),
                  '새로 넣은 파일 {}개 · {} (파일마다 다시 읽어 같은지 확인함) · 이미 같은 내용으로 있던 파일 {}개'.format(
                      len(copied), size_text(sum(entry['size'] for entry in copied)), len(kept))]
        lines += top_counts((tuple(entry['path']), entry['size']) for entry in copied)
        if chosen['manifest'].get('failed'):
            lines += ['※ 그 백업에 처음부터 빠져 있던 것 {}개:'.format(len(chosen['manifest']['failed']))]
            lines += listed('{} · {}'.format(name, reason) for name, reason in sorted(chosen['manifest']['failed'].items()))
    if lost:
        lines += ['※ 넣지 못한 파일 {}개:'.format(len(lost))]
        lines += listed('{} · {}'.format(name, reason) for name, reason in sorted(lost.items()))
    lines += notes
    lines += ['', '이 PC: 새 위치를 쓰도록 맞췄습니다. ' + app_note(), '', '다른 PC가 따라오게 남긴 안내:']
    lines += ['  {}: {} ({})'.format(label, '남김' if ok else '남기지 못함(열리지 않음)', place) for label, place, ok in left]
    if any(ok for _label, _place, ok in left):
        lines += ['', '다른 PC: 지후니우스({} 이상)를 완전 종료했다가 다시 켜면 새 위치로 넘어옵니다.'.format(REQUIRED_APP_VERSION),
                  '  넘어오지 않는 PC에서는 이 프로그램을 실행해 "새 위치" 칸에 같은 경로를 넣고 [②]를 누르면 그 PC만 맞춥니다.']
    else:
        lines += ['', '안내를 남길 곳이 열리지 않아 다른 PC는 저절로 넘어오지 않습니다.',
                  '다른 PC마다: 지후니우스를 {} 이상으로 업데이트하고, 이 프로그램을 실행해 "새 위치" 칸에 같은 경로를 넣고'.format(
                      REQUIRED_APP_VERSION), '  [②]를 누르면 그 PC를 새 위치로 맞춥니다(자료는 건드리지 않음).']
    lines += ['', '다음: 지후니우스를 켜서 세척일보·인수인계·돌출량 표·특수 돌출량·소재 사용량 조사가 그대로 보이는지 확인해 주세요.',
              '백업 폴더는 확인이 끝날 때까지 지우지 마세요.']
    report = '\n'.join(lines)
    try:
        (record / '서버 옮기기 결과 {}.txt'.format(stamp)).write_text(report, encoding='utf-8')
    except OSError:
        pass
    return report


# ── 화면 ─────────────────────────────────────────────────────────────────────────

def default_backup_folder():
    return str(Path(os.environ.get('USERPROFILE') or str(Path.home())) / '지후니우스 백업')


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    root = tk.Tk()
    root.title('지후니우스 저장 위치 옮기기 (서버가 바뀔 때)')
    root.geometry('920x680')
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text='① 미리 백업(서버가 꺼지기 직전에 한 번 더) → ② 새 경로가 정해지면, 모든 PC에서 지후니우스를 끄고 새 위치로 옮기기\n'
                          '   다른 PC가 저절로 넘어오지 않으면 그 PC에서 이 프로그램을 실행해 같은 새 위치를 넣고 ②').pack(anchor='w')
    paths = ttk.Frame(frame)
    paths.pack(fill='x', pady=(8, 4))
    values = {'source': tk.StringVar(value=current_place()), 'backup': tk.StringVar(value=default_backup_folder()),
              'target': tk.StringVar(value='')}
    rows = (('source', '지금 위치', False), ('backup', '백업 폴더(이 PC)', True), ('target', '새 위치(그날 넣음)', True))
    for row, (key, label, browse) in enumerate(rows):
        ttk.Label(paths, text=label, width=20).grid(row=row, column=0, sticky='w', pady=2)
        ttk.Entry(paths, textvariable=values[key]).grid(row=row, column=1, sticky='ew', pady=2)
        if browse:
            def choose(variable=values[key]):
                chosen = filedialog.askdirectory(parent=root, mustexist=False)
                if chosen:
                    variable.set(clean_path(chosen))
            ttk.Button(paths, text='찾기', width=6, command=choose).grid(row=row, column=2, padx=(6, 0))
    paths.columnconfigure(1, weight=1)
    bar = ttk.Frame(frame)
    bar.pack(fill='x', pady=(4, 8))
    buttons = {}
    for key, label in (('backup', '① 백업'), ('move', '② 새 위치로 옮기기'), ('copy', '결과 복사')):
        buttons[key] = ttk.Button(bar, text=label)
        buttons[key].pack(side='left', padx=(0, 8))
    buttons['copy'].configure(state='disabled')
    status = tk.StringVar(value='오늘은 [① 백업]만 누르면 됩니다. "새 위치" 칸은 새 경로가 정해진 날에 넣습니다.')
    ttk.Label(frame, textvariable=status).pack(anchor='w')
    text = tk.Text(frame, wrap='word', font=('맑은 고딕', 10))
    text.pack(fill='both', expand=True, pady=(6, 0))
    result = {'text': '', 'events': []}

    def put_clipboard():
        root.clipboard_clear()
        root.clipboard_append(result['text'])
        status.set('결과를 복사했습니다. 그대로 붙여넣어 보내 주세요.')
    buttons['copy'].configure(command=put_clipboard)

    def ask(kind, question):
        """작업 스레드에서 부릅니다: 화면 스레드가 물어보고 답할 때까지 기다립니다."""
        holder = {'done': threading.Event(), 'answer': None}
        result['events'].append(('ask', (kind, question, holder)))
        holder['done'].wait()
        return holder['answer']

    def work(action, source, backup_folder, target):
        report = lambda message: result['events'].append(('log', message))
        try:
            if action == 'backup':
                _info, output = backup(clean_path(source), clean_path(backup_folder), log=report)
            else:
                output = relocate(source, clean_path(backup_folder), target, log=report, decide=ask)
        except RelocateError as error:
            output = '하지 않았습니다.\n\n' + str(error)
        except Exception as error:
            output = '오류로 멈췄습니다: ' + explain(error) + '\n\n다시 누르면 처음부터 다시 합니다(이미 넣은 파일은 건너뜁니다).'
        result['events'].append(('done', (action, output)))

    def begin(action):
        if action == 'move':
            target = clean_path(values['target'].get())
            if not target:
                messagebox.showinfo('새 위치', '"새 위치" 칸에 옮길 폴더를 넣어 주세요.\n(새 경로가 정해진 날에 누르는 버튼입니다)', parent=root)
                return
            values['target'].set(target)
            extra = foreign_entries(target)
            inside = os.path.join(target, SUGGESTED_NAME)
            if extra and marker_step(inside) >= 2:
                values['target'].set(inside)                     # 다른 PC에서 이미 그 안에 옮겨 둔 경우
            elif extra and not same(os.path.basename(target), SUGGESTED_NAME):
                answer = messagebox.askyesnocancel(
                    '새 위치', '고른 폴더에 다른 파일·폴더가 있습니다({} 등 {}개).\n\n'
                    '그 안에 "{}" 폴더를 만들어 거기에 둘까요?\n  {}\n\n'
                    '[예] 그 폴더에 둠   [아니요] 고른 폴더에 바로 둠'.format(extra[0], len(extra), SUGGESTED_NAME, inside), parent=root)
                if answer is None:
                    return
                if answer:
                    values['target'].set(inside)
        for key in ('backup', 'move', 'copy'):
            buttons[key].configure(state='disabled')
        text.delete('1.0', 'end')
        threading.Thread(target=work, args=(action, values['source'].get(), values['backup'].get(), values['target'].get()),
                         daemon=True).start()
    for key in ('backup', 'move'):
        buttons[key].configure(command=lambda chosen=key: begin(chosen))

    def poll():
        while result['events']:
            kind, value = result['events'].pop(0)
            if kind == 'log':
                status.set(value)
                continue
            if kind == 'ask':
                which, question, holder = value
                if which == 'conflict':
                    holder['answer'] = messagebox.askyesnocancel('저장 위치 옮기기', question, parent=root, icon='warning')
                else:
                    holder['answer'] = messagebox.askokcancel('저장 위치 옮기기', question, parent=root, icon='warning',
                                                              default='ok' if which == 'start' else 'cancel')
                holder['done'].set()
                continue
            action, output = value
            result['text'] = output
            text.insert('1.0', output)
            for key in ('backup', 'move', 'copy'):
                buttons[key].configure(state='normal')
            saved = ''
            try:
                name = '저장위치{}결과_{}.txt'.format({'backup': '백업', 'move': '옮기기'}[action],
                                                 datetime.now().strftime('%Y%m%d-%H%M%S'))
                (Path(sys.argv[0]).resolve().parent / name).write_text(output, encoding='utf-8')
                saved = ' · 파일로도 저장: ' + name
            except OSError:
                pass
            try:
                put_clipboard()
                status.set('끝났습니다. 결과를 복사했습니다' + saved)
            except tk.TclError:
                status.set('끝났습니다. [결과 복사]를 눌러 주세요' + saved)
        root.after(150, poll)
    poll()
    root.mainloop()


if __name__ == '__main__':
    try:
        main()
    except Exception as failure:                      # .pyw는 창 없이 꺼지므로 이유를 보여 줍니다
        if os.name == 'nt':
            ctypes.windll.user32.MessageBoxW(0, '실행하지 못했습니다.\n\n' + explain(failure), '지후니우스 저장 위치 옮기기', 0x10)
        raise
