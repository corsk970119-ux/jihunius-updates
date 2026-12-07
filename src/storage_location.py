"""지후니우스 공유 저장 위치.

2026-11-17: 개인 폴더(…\\최지훈)에 있던 공유 자료를 생산공유폴더(…\\지후니우스 저장)로 옮깁니다.
2026-12-05: 생산공유폴더 서버가 바뀌어(srvc5352374b → 192.168.0.50) 자료를 새 서버의 같은 이름 폴더로 옮겼습니다
            (옮기기 프로그램 tools/storage_relocate.py로 사용자가 옮긴 뒤 경로를 알려 줌). NEW_ROOT가 지금 쓰는 위치이고,
            그 전에 옮겨 쓰던 위치는 EARLIER_ROOTS에 둡니다. 예전 위치를 기억하는 PC는 확인 없이 바로 지금 위치를 씁니다
            (자료는 이미 옮겨져 있고, 예전 서버가 살아 있는 동안 거기에 계속 저장하면 안 되므로).

- 옮기기 프로그램(tools/storage_move.py)이 자료를 복사·대조한 뒤 새 위치에 '옮김 완료' 표시 파일을 둡니다.
- 그 표시를 네트워크로 확인하는 것은 메인 프로그램뿐입니다(시작할 때 한 번, 그 뒤 1분마다, 창을 멈추지 않게 따로).
  확인한 사실은 이 PC에 기억합니다.
- 보조창(세척일보·돌출량·특수 돌출량·소재)과 저장 코드는 PC에 기억된 것만 봅니다(네트워크 확인 없음).
- 표시를 보기 전에는 지금까지처럼 예전 위치를 씁니다. 한 번 새 위치로 넘어간 PC는 예전 위치로 돌아가지 않습니다
  (새 위치가 잠깐 안 되더라도 예전 위치에 새 자료를 만들지 않도록).
"""
import json
import os
import threading
from pathlib import Path

OLD_PARENT = r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈'
NEW_ROOT = r'\\192.168.0.50\생산공유폴더\지후니우스 저장'
# 예전에 옮겨 쓰던 위치들(오래된 것부터). 서버가 또 바뀌면 그때의 NEW_ROOT를 여기 끝에 보태고 NEW_ROOT를 새 경로로 바꿉니다.
EARLIER_ROOTS = (r'\\srvc5352374b\생산공유폴더\지후니우스 저장',)
MARKER_NAME = '저장위치_옮김완료.json'
READY_NAME = '준비된 PC'
UPDATE_MARKER_NAME = '지후니우스_적용버전.json'
OLD_FOLDERS = {
    'wash': OLD_PARENT + r'\세척일보',
    'handover': OLD_PARENT + r'\지후니우스_인수인계',
    'protrusion': OLD_PARENT + r'\지후니우스_인수인계',
    'special': OLD_PARENT + r'\지후니우스_인수인계',
    'errors': OLD_PARENT + r'\지후니우스_인수인계\오류기록',
    'material': OLD_PARENT + r'\지후니우스_인수인계\소재재고조사',
    'wash_run': OLD_PARENT + r'\지후니우스_인수인계',
}
# 새 위치는 기능별 폴더로 나눕니다(사용자 요청 2026-11-17).
NEW_NAMES = {
    'wash': '세척일보',
    'handover': '인수인계',
    'protrusion': '돌출량 표',
    'special': '특수 돌출량',
    'errors': '오류기록',
    'material': '소재 사용량 조사',
    'wash_run': '세척완료',
}
CHECK_SECONDS = 60
STARTUP_WAIT = 1.5
NOTICE = ('지후니우스 저장 위치가 생산공유폴더로 옮겨졌습니다.\n\n'
          '이 PC는 지후니우스를 다시 실행한 뒤부터 새 위치를 씁니다.\n'
          '하던 작업을 마치고 완전 종료한 다음 다시 실행해 주세요.\n\n새 위치: ')


def state_path():
    override = os.environ.get('JIHUNIUS_STORAGE_STATE')
    if override:
        return Path(override)
    return Path(os.environ.get('LOCALAPPDATA') or str(Path.home())) / 'Jihunius' / 'storage_location.json'


def moved():
    """이 PC가 새 위치로 넘어갔는지. PC에 기억된 것만 봅니다(네트워크 없음).

    예전에 옮겨 쓰던 위치(EARLIER_ROOTS)를 기억하는 PC도 넘어간 것으로 봅니다: 그 자료는 지금 위치로 옮겨져 있습니다.
    """
    try:
        with state_path().open('rb') as stream:
            value = json.loads(stream.read(65536).decode('utf-8'))
    except (OSError, ValueError):
        return False
    return (isinstance(value, dict) and value.get('version') == 1 and value.get('moved') is True
            and (value.get('root') == NEW_ROOT or value.get('root') in EARLIER_ROOTS))


def remember():
    """새 위치로 넘어갔음을 이 PC에 기억합니다."""
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.{}.tmp'.format(os.getpid()))
    try:
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump({'version': 1, 'moved': True, 'root': NEW_ROOT}, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass


def folder(feature):
    """기능별 공유 저장 폴더. 넘어간 PC는 새 위치, 아니면 예전 위치."""
    if moved():
        return os.path.join(NEW_ROOT, NEW_NAMES[feature])
    return OLD_FOLDERS[feature]


def previous_folder(feature):
    """넘어간 PC가 바로 전에 쓰던 옮긴 위치의 그 기능 폴더(미저장 입력 이어받기용). 그런 위치가 없으면 None."""
    if not EARLIER_ROOTS or not moved():
        return None
    return os.path.join(EARLIER_ROOTS[-1], NEW_NAMES[feature])


def earlier_folders(feature):
    """예전에 옮겨 쓰던 위치들의 그 기능 폴더(가장 최근 것부터). 이 PC가 기억해 둔 폴더가 그중 하나인지 볼 때 씁니다."""
    return [os.path.join(place, NEW_NAMES[feature]) for place in reversed(EARLIER_ROOTS)]


def update_marker():
    """한 PC가 새 배포 버전으로 켜졌을 때 그 버전을 적어 두는 표시 파일의 위치(사용자 요청 2026-12-03).

    다른 PC는 켤 때 이 파일을 읽고 버튼 없이 같은 버전으로 맞춰 켭니다(update_engine.follow_fleet).
    넘어간 PC는 새 위치 바로 아래('옮김 완료' 표시 옆), 아니면 예전 인수인계 폴더입니다. 경로만 알려 주고 읽지 않습니다.
    """
    override = os.environ.get('JIHUNIUS_UPDATE_MARKER')
    if override:
        return override
    if moved():
        return os.path.join(NEW_ROOT, UPDATE_MARKER_NAME)
    return os.path.join(OLD_FOLDERS['handover'], UPDATE_MARKER_NAME)


# ── 다른 PC가 붙잡고 있는 예전 내용 놓게 하기 (2026-12-07) ─────────────────────────────────────────
# 새 서버(\\192.168.0.50, 시놀로지 NAS)로 옮긴 뒤 두 PC가 같은 폴더에 "연결됨"인데도 한 PC에서 저장한 것이 다른 PC에
# 아예 보이지 않았습니다(사용자 보고 2026-12-07: 세척일보의 투입·포장완료가 공유되지 않음).
# 지후니우스는 임시 파일에 쓴 뒤 제자리에 바꿔 넣는데(os.replace), 이 서버는 그렇게 바뀐 파일을 다른 PC가 열어 둔 채
# (Windows가 닫은 파일도 한동안 열어 둔 것처럼 붙잡고 있음 — SMB 임대)로 두어도 알리지 않습니다. 그 PC는 붙잡고 있던
# 예전 파일만 계속 읽습니다. 예전 서버(Windows)는 바꿔 넣을 때 다른 PC가 놓게 했습니다.
# 그래서 공유폴더의 파일을 바꿔 넣기 직전에 그 파일을 '혼자 쓰기'로 한 번 열었다 닫습니다. 서버는 다른 PC가 붙잡은 것과
# 부딪치므로 그 PC들에게 놓으라고 알리고, 놓은 PC는 다음에 읽을 때 서버에서 새 파일을 받습니다. 파일 내용은 건드리지 않습니다.
# 현장 서버에서 직접 확인하지는 못했습니다(서버 쪽에서는 NAS의 SMB 고급 설정 'Opportunistic Locking'을 꺼도 같은 효과).
def is_network_path(path, drive_type=None):
    """Windows 경로로 봤을 때 공유폴더(\\\\서버\\… 또는 네트워크 드라이브)의 파일인지."""
    import ntpath
    if not isinstance(path, str) or not path:
        return False
    text = ntpath.normpath(path)
    if text.startswith('\\\\?\\'):
        return text.upper().startswith('\\\\?\\UNC\\')
    if text.startswith('\\\\'):
        return True
    drive = ntpath.splitdrive(text)[0]
    if len(drive) != 2 or drive[1] != ':':
        return False
    if drive_type is None:
        import ctypes
        drive_type = ctypes.windll.kernel32.GetDriveTypeW
    return drive_type(drive.upper() + '\\') == 4   # DRIVE_REMOTE


def release_other_readers(path):
    """공유폴더의 이 파일을 다른 PC들이 붙잡고 있으면 놓게 합니다(혼자 쓰기로 열었다 바로 닫음). 놓게 했으면 True.

    파일이 없거나 누가 실제로 쓰는 중이면 아무 일도 하지 않습니다. 내용·시각은 바뀌지 않습니다.
    읽기 직전에 부르면 이 PC가 붙잡고 있던 것도 놓습니다(Windows가 맞지 않는 열기 앞에서 붙잡은 것을 닫음) — 세척일보가 씁니다.
    """
    if os.name != 'nt':
        return False
    import ctypes
    from ctypes import wintypes
    text = os.path.abspath(os.fspath(path))
    if not is_network_path(text):
        return False
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    # 읽기 권한 · 공유 없음(0) · 있는 파일만(3). 공유 없음이 다른 PC가 붙잡은 것과 부딪쳐 서버가 놓게 합니다.
    handle = create(text, 0x80000000, 0, None, 3, 0x80, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        return False
    close(handle)
    return True


def install_fresh_replace(release=None):
    """이 프로세스의 os.replace 가 공유폴더의 파일을 바꿔 넣기 전에 release_other_readers 를 먼저 부르게 합니다.

    저장하는 곳이 여러 군데(세척일보·돌출량·특수 돌출량·인수인계·소재 연결)이고 세척일보 본문은 기준본에 고정돼 있어
    한곳에서 겁니다. 놓게 하는 일이 실패해도 저장은 그대로 합니다. Windows가 아니면(시험용 release 없이) 아무것도 하지 않습니다.
    """
    if getattr(os.replace, 'jihunius_fresh', False):
        return False
    if release is None:
        if os.name != 'nt':
            return False
        release = release_other_readers
    original = os.replace

    def replace(src, dst, *args, **kwargs):
        if not args and not kwargs:
            try:
                release(dst)
            except Exception:
                pass
        return original(src, dst, *args, **kwargs)
    replace.jihunius_fresh = True
    replace.jihunius_original = original
    os.replace = replace
    return True


def marker_present():
    """새 위치에 '옮김 완료' 표시가 있는지(네트워크). 못 읽으면 없는 것으로 봅니다."""
    try:
        with open(os.path.join(NEW_ROOT, MARKER_NAME), 'rb') as stream:
            value = json.loads(stream.read(65536).decode('utf-8'))
    except (OSError, ValueError):
        return False
    return isinstance(value, dict) and value.get('version') == 1 and value.get('moved') is True


def check():
    """표시를 확인해, 있으면 이 PC에 기억합니다. 새 위치로 넘어간 상태인지 돌려줍니다."""
    if moved():
        return True
    if not marker_present():
        return False
    remember()
    return moved()


def announce(version):
    """옮기기 전: 이 PC가 새 위치를 아는 버전으로 켜졌다는 것을 새 위치에 남깁니다.

    옮기기 프로그램이 이 목록을 보여 주어, 아직 업데이트하지 않은 PC가 있는지 옮기기 전에 알 수 있습니다.
    새 위치 폴더가 이미 있을 때만 쓰고, 실패해도 아무 일도 하지 않습니다.
    """
    import socket
    import time
    if not os.path.isdir(NEW_ROOT):
        return False
    folder = os.path.join(NEW_ROOT, READY_NAME)
    try:
        os.mkdir(folder)
    except FileExistsError:
        pass
    host = socket.gethostname()
    name = ''.join(letter if letter.isalnum() or letter in '-_' else '_' for letter in host)[:60] or 'PC'
    path = os.path.join(folder, name + '.json')
    temporary = path + '.{}.tmp'.format(os.getpid())
    try:
        with open(temporary, 'w', encoding='utf-8') as stream:
            json.dump({'pc': host, 'version': str(version), 'at': time.strftime('%Y-%m-%d %H:%M:%S')},
                      stream, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass
    return True


def startup_check(version=None, wait=None):
    """프로그램을 켤 때 한 번. 새 서버가 느려도 창이 늦게 뜨지 않게 잠깐만 기다립니다."""
    if moved():
        return True
    worker = threading.Thread(target=_quiet_check, args=(version,), daemon=True)
    worker.start()
    worker.join(STARTUP_WAIT if wait is None else wait)
    return moved()


def _quiet_check(version=None):
    try:
        if not check() and version:
            announce(version)
    except Exception:
        pass


class Watcher:
    """켜져 있는 동안 저장 위치가 옮겨지면, 다시 실행하라고 한 번 알립니다."""

    def __init__(self, app, interval=None):
        self.app = app
        self.window = app.window
        self.interval = int((CHECK_SECONDS if interval is None else interval) * 1000)
        self.worker = None
        self.notified = False
        if not moved():
            self.window.after(self.interval, self.tick)

    def tick(self):
        try:
            if not self.window.winfo_exists():
                return
        except Exception:
            return
        if moved():
            self.notify()
            return
        if self.worker is None or not self.worker.is_alive():
            self.worker = threading.Thread(target=_quiet_check, daemon=True)
            self.worker.start()
        self.window.after(self.interval, self.tick)

    def notify(self):
        if self.notified:
            return
        self.notified = True
        box = getattr(self.app, 'messagebox', None)
        if box is None:
            from tkinter import messagebox as box
        box.showinfo('저장 위치가 옮겨졌습니다', NOTICE + NEW_ROOT, parent=self.window)


def attach(app):
    app._storage_watcher = Watcher(app)
    return app._storage_watcher
