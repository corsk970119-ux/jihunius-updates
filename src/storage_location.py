"""지후니우스 공유 저장 위치.

2026-11-17: 개인 폴더(…\\최지훈)에 있던 공유 자료를 생산공유폴더(…\\지후니우스 저장)로 옮겼습니다.
2026-12-04: 생산공유폴더 서버가 없어져 한 번 더 옮깁니다. 새 경로는 옮기는 날에야 알 수 있어 여기에 적어 둘 수 없습니다
            (사용자 2026-12-04 "저장위치 경로를 미리 지정해 놓을 수가 없음"). 그래서 옮기기 프로그램
            (tools/storage_relocate.py)이 그날 고른 경로를 '안내 파일'에 적어 두고, 프로그램은 그 안내를 따라갑니다.

- 옮긴 위치마다 '옮김 완료' 표시 파일이 있고, 거기에 몇 번째로 옮긴 위치인지(step)가 적혀 있습니다
  (처음 옮긴 생산공유폴더의 표시에는 적혀 있지 않으며 1로 봅니다).
  프로그램은 지금보다 step이 큰 위치로만 넘어갑니다(예전 위치를 가리키는 낡은 안내를 따라 되돌아가지 않게).
- 안내 파일은 지금 쓰는 위치에서 찾고, 그 위치가 열리지 않을 때(서버가 없어졌을 때)만 개인 폴더에서도 찾습니다
  (옮기기 프로그램이 두 곳 모두에 남깁니다).
  안내가 가리키는 곳에 '옮김 완료' 표시가 있어야 넘어갑니다. 안내를 볼 수 없는 PC는 옮기기 프로그램을 그 PC에서
  한 번 실행해 새 위치를 알려 줍니다(이 PC의 기억 파일을 고쳐 씀).
- 네트워크로 확인하는 것은 메인 프로그램뿐입니다(시작할 때 한 번, 그 뒤 1분마다, 창을 멈추지 않게 따로).
  확인한 사실은 이 PC에 기억합니다.
- 보조창(세척일보·돌출량·특수 돌출량·소재)과 저장 코드는 PC에 기억된 것만 봅니다(네트워크 확인 없음).
- 한 번 새 위치로 넘어간 PC는 이전 위치로 돌아가지 않습니다
  (새 위치가 잠깐 안 되더라도 이전 위치에 새 자료를 만들지 않도록).
"""
import json
import ntpath
import os
import threading
from pathlib import Path

OLD_PARENT = r'\\192.168.0.254\내부공유폴더\생산관리\일일 업무 보고\최지훈'
NEW_ROOT = r'\\srvc5352374b\생산공유폴더\지후니우스 저장'    # 처음 옮긴 위치(step 1)
MARKER_NAME = '저장위치_옮김완료.json'
POINTER_NAME = '지후니우스_저장위치_안내.json'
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
# 옮긴 위치에서는 기능별 폴더로 나눕니다(사용자 요청 2026-11-17).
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
ROOT_PATIENCE = 0.6     # 지금 위치가 이 시간(초) 안에 답하지 않으면 없어진 서버로 보고 개인 폴더의 안내를 봅니다
NOTICE = ('지후니우스 저장 위치가 옮겨졌습니다.\n\n'
          '이 PC는 지후니우스를 다시 실행한 뒤부터 새 위치를 씁니다.\n'
          '하던 작업을 마치고 완전 종료한 다음 다시 실행해 주세요.\n\n새 위치: ')


def state_path():
    override = os.environ.get('JIHUNIUS_STORAGE_STATE')
    if override:
        return Path(override)
    return Path(os.environ.get('LOCALAPPDATA') or str(Path.home())) / 'Jihunius' / 'storage_location.json'


def _read_json(path):
    with open(str(path), 'rb') as stream:
        return json.loads(stream.read(65536).decode('utf-8'))


def _same(first, second):
    """같은 폴더를 가리키는 경로인지(대소문자·끝의 \\ 차이는 같은 것으로)."""
    if not first or not second:
        return False
    return ntpath.normcase(ntpath.normpath(str(first))) == ntpath.normcase(ntpath.normpath(str(second)))


def _state():
    """이 PC가 기억하는 위치: (경로, step, 바로 전 위치 또는 None). 넘어간 적이 없으면 None. 네트워크 없음."""
    try:
        value = _read_json(state_path())
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or value.get('moved') is not True:
        return None
    if value.get('version') == 1:                    # 처음 옮긴 위치(생산공유폴더)만 이 모양으로 기억했습니다
        return (NEW_ROOT, 1, None) if value.get('root') == NEW_ROOT else None
    if value.get('version') == 2:
        place, step, previous = value.get('root'), value.get('step'), value.get('previous')
        if (isinstance(place, str) and place.strip() and type(step) is int and step >= 2
                and (previous is None or isinstance(previous, str))):
            return place, step, previous or None
    return None


def moved():
    """이 PC가 옮긴 위치로 넘어갔는지. PC에 기억된 것만 봅니다(네트워크 없음)."""
    return _state() is not None


def root():
    """이 PC가 쓰는 옮긴 위치의 경로. 넘어간 적이 없으면 None(예전 개인 폴더를 씀)."""
    state = _state()
    return state[0] if state is not None else None


def remember(place=None, step=1, previous=None):
    """옮긴 위치로 넘어갔음을 이 PC에 기억합니다. place가 없으면 처음 옮긴 위치(생산공유폴더)."""
    if place is None or (step == 1 and _same(place, NEW_ROOT)):
        value = {'version': 1, 'moved': True, 'root': NEW_ROOT}
    else:
        # 예전 버전은 이 모양(version 2)을 '넘어가지 않음'으로 읽어 개인 폴더의 막아 둔 자리에서 멈춥니다(조용히 따로 저장하지 않음).
        value = {'version': 2, 'moved': True, 'root': str(place), 'step': int(step), 'previous': previous}
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.{}.tmp'.format(os.getpid()))
    try:
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass


def folder(feature):
    """기능별 공유 저장 폴더. 넘어간 PC는 옮긴 위치, 아니면 예전 위치."""
    place = root()
    if place is not None:
        return os.path.join(place, NEW_NAMES[feature])
    return OLD_FOLDERS[feature]


def previous_folder(feature):
    """두 번째 뒤로 옮긴 PC가 바로 전에 쓰던 그 기능의 폴더(미저장 입력 이어받기용). 처음 옮긴 PC·옮기지 않은 PC는 None."""
    state = _state()
    if state is None or not state[2]:
        return None
    return os.path.join(state[2], NEW_NAMES[feature])


def earlier_folders(feature):
    """이 PC가 지금 위치 전에 썼을 수 있는 그 기능의 폴더들(옮긴 위치들만, 개인 폴더는 빼고)."""
    state = _state()
    if state is None:
        return []
    found = []
    for place in (state[2], NEW_ROOT):
        if place and not _same(place, state[0]) and not any(_same(place, known) for known in found):
            found.append(place)
    return [os.path.join(place, NEW_NAMES[feature]) for place in found]


def update_marker():
    """한 PC가 새 배포 버전으로 켜졌을 때 그 버전을 적어 두는 표시 파일의 위치(사용자 요청 2026-12-03).

    다른 PC는 켤 때 이 파일을 읽고 버튼 없이 같은 버전으로 맞춰 켭니다(update_engine.follow_fleet).
    넘어간 PC는 옮긴 위치 바로 아래('옮김 완료' 표시 옆), 아니면 예전 인수인계 폴더입니다. 경로만 알려 주고 읽지 않습니다.
    """
    override = os.environ.get('JIHUNIUS_UPDATE_MARKER')
    if override:
        return override
    place = root()
    if place is not None:
        return os.path.join(place, UPDATE_MARKER_NAME)
    return os.path.join(OLD_FOLDERS['handover'], UPDATE_MARKER_NAME)


def marker_step(place):
    """그 위치의 '옮김 완료' 표시에 적힌 step(네트워크). 표시가 없거나 못 읽으면 0, 적혀 있지 않으면 1."""
    try:
        value = _read_json(os.path.join(place, MARKER_NAME))
    except (OSError, ValueError):
        return 0
    if not isinstance(value, dict) or value.get('version') != 1 or value.get('moved') is not True:
        return 0
    step = value.get('step', 1)
    return step if type(step) is int and step >= 1 else 0


def marker_present():
    """처음 옮긴 위치(생산공유폴더)에 '옮김 완료' 표시가 있는지(네트워크). 못 읽으면 없는 것으로 봅니다."""
    return marker_step(NEW_ROOT) >= 1


def pointer_target(path):
    """안내 파일에 적힌 다음 위치의 경로(네트워크). 없거나 못 읽으면 None."""
    try:
        value = _read_json(path)
    except (OSError, ValueError):
        return None
    target = value.get('next') if isinstance(value, dict) and value.get('version') == 1 else None
    return target.strip() if isinstance(target, str) and target.strip() else None


def _notice_in_current_place(current):
    """지금 위치의 안내가 가리키는 곳(없으면 None)과, 지금 위치가 열리는지(네트워크)."""
    target = pointer_target(os.path.join(current, POINTER_NAME))
    return target, target is not None or os.path.isdir(current)


def next_location():
    """지금 위치 다음으로 옮겨진 위치를 찾습니다(네트워크). (경로, step) 또는 None.

    개인 폴더의 안내는 지금 위치가 열리지 않을 때만 봅니다(평소에는 그 서버에 접속하지 않게). 없어진 서버는 '없다'는
    답도 한참 뒤에 오므로, 지금 위치가 ROOT_PATIENCE 안에 답하지 않으면 열리지 않는 것으로 보고 개인 폴더를 봅니다
    (그래야 서버가 없어진 날 프로그램을 켜자마자 새 위치로 넘어갑니다).
    """
    state = _state()
    current, current_step = (state[0], state[1]) if state is not None else (None, 0)

    def usable(target):
        if target is None or _same(target, current):
            return None
        step = marker_step(target)
        return (target, step) if step >= 2 and step > current_step else None

    personal = True
    if current is not None:
        box = []
        worker = threading.Thread(target=lambda: box.append(_notice_in_current_place(current)), daemon=True)
        worker.start()
        worker.join(ROOT_PATIENCE)
        if box:
            target, opened = box[0]
            found = usable(target)
            if found is not None:
                return found
            # 지금 위치가 열리고 안내도 없으면 옮겨지지 않은 것입니다. 안내가 가리키는 곳이 쓸 수 없는 곳이면
            # (그 사이 한 번 더 옮겨져 그곳마저 없어진 경우) 개인 폴더의 안내를 봅니다.
            personal = not opened or target is not None
    if personal:
        return usable(pointer_target(os.path.join(OLD_PARENT, POINTER_NAME)))
    return None


def check():
    """표시와 안내를 확인해, 넘어갈 위치가 있으면 이 PC에 기억합니다. 옮긴 위치로 넘어간 상태인지 돌려줍니다."""
    if not moved() and marker_present():
        remember()
    found = next_location()
    if found is not None:
        remember(found[0], found[1], root())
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
    """프로그램을 켤 때 한 번. 서버가 느리거나 없어졌어도 창이 늦게 뜨지 않게 잠깐만 기다립니다."""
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
        self.started = root()          # 켤 때 쓰던 위치(이것과 달라지면 옮겨진 것)
        self.window.after(self.interval, self.tick)

    def tick(self):
        try:
            if not self.window.winfo_exists():
                return
        except Exception:
            return
        if not _same(root(), self.started) and root() is not None:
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
        box.showinfo('저장 위치가 옮겨졌습니다', NOTICE + str(root() or NEW_ROOT), parent=self.window)


def attach(app):
    app._storage_watcher = Watcher(app)
    return app._storage_watcher
