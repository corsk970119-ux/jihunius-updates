"""현장관리 상단 세척순서 전용. 체크가 검증된 뒤 번호만 입력하고 화면을 다시 읽는다."""
import ctypes as _seq_ct
from ctypes import wintypes as _seq_wt


class _SequenceFocus(_seq_ct.Structure):
    _fields_ = [('size', _seq_wt.DWORD), ('flags', _seq_wt.DWORD)] + [
        (k, _seq_wt.HWND) for k in ('active', 'focus', 'capture', 'menu', 'move', 'caret')
    ] + [('rect', _seq_wt.RECT)]


def _sequence_guard(pop, api, stop):
    if stop.is_set() or api.u.GetAsyncKeyState(0x78) & 0x8000:
        raise pop.Stopped('F9 중지')
    if api.u.GetForegroundWindow() != api.target['handle']:
        raise RuntimeError('POP 창이 앞에 없어 세척순서 입력을 중단했습니다.')
    if any(api.u.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 16, 17, 18, 91, 92)):
        raise RuntimeError('마우스 버튼이나 보조 키가 눌려 있어 세척순서를 입력하지 않았습니다.')


def _sequence_field(pop, report, api):
    field = pop.field_node(report, '세척순서', 42)
    project = pop.field_node(report, '프로젝트No', 42)
    x, y, w, h = pop.bounds(field)
    a, b, width, height = pop.bounds(project)
    if (not field.get('state_known') or not field.get('enabled') or field.get('password')
            or field['handle'] == project['handle'] or min(w, h) < 8
            or a + width > x or abs(b + height/2 - y - h/2) > h/2):
        raise RuntimeError('POP 상단 프로젝트No 오른쪽의 세척순서 칸을 확인할 수 없습니다.')
    api.verify(field['handle'])
    r = api.rect(field['handle'])
    if max(abs(i-j) for i, j in zip((x, y, x+w, y+h), (r.left, r.top, r.right, r.bottom))) > 3:
        raise RuntimeError('POP 세척순서 입력칸이 이동했습니다.')
    return field


def _sequence_editor(api, field, handle, box):
    """상단 필드 자체 또는 그 안에 뜬 WinForms EDIT만 허용한다."""
    if not handle:
        return False
    api.verify(handle)
    klass = api.text(handle, True).upper()
    edit = klass == 'EDIT' or klass.startswith('WINDOWSFORMS10.EDIT.')
    if handle != field['handle']:
        if not edit:
            return False
        ancestor = handle
        for _ in range(6):
            ancestor = api.u.GetParent(ancestor)
            if ancestor == field['handle']:
                break
            if not ancestor or ancestor == api.target['handle']:
                return False
        else:
            return False
    elif not edit and not klass.startswith(('WINDOWSFORMS10.WINDOW.', 'DEVEXPRESS.')):
        return False
    r = api.rect(handle)
    x, y, w, h = box
    if not (x-3 <= r.left < r.right <= x+w+3 and y-3 <= r.top < r.bottom <= y+h+3):
        return False
    if edit:
        style = api.u.GetWindowLongW
        style.argtypes = [_seq_wt.HWND, _seq_ct.c_int]
        style.restype = _seq_wt.LONG
        if style(handle, -16) & (0x20 | 0x800):  # ES_PASSWORD, ES_READONLY
            return False
    return True


def _sequence_keys(pop, api, field, value, stop):
    """마우스 클릭 후 실제 키보드 초점을 확인하고 한 묶음으로 입력한다."""
    u = api.u
    box = pop.bounds(field)
    x, y, w, h = box
    point = _seq_wt.POINT(x+w//2, y+h//2)
    _sequence_guard(pop, api, stop)
    hit = u.WindowFromPoint(point)
    if not _sequence_editor(api, field, hit, box):
        raise RuntimeError('POP 세척순서 칸이 가려졌거나 편집할 수 없습니다.')
    r = api.rect(hit)
    api.click_handle(hit, selection=((r.left, r.top, r.right-r.left, r.bottom-r.top),
                                     (point.x-1, point.y-1, 2, 2)))
    read = u.GetGUIThreadInfo
    read.argtypes = [_seq_wt.DWORD, _seq_ct.POINTER(_SequenceFocus)]
    read.restype = _seq_wt.BOOL

    def focus():
        _sequence_guard(pop, api, stop)
        info = _SequenceFocus()
        info.size = _seq_ct.sizeof(info)
        if (not read(0, _seq_ct.byref(info)) or info.flags & 0x1e
                or info.active != api.target['handle'] or info.capture):
            return None
        return info.focus

    for wait in (.025, .05, .1):
        if stop.wait(wait):
            raise pop.Stopped('사용자 중지')
        editor = focus()
        if editor and _sequence_editor(api, field, editor, box):
            break
    else:
        raise RuntimeError('POP 세척순서 입력칸의 초점을 확인하지 못해 입력을 중단했습니다.')

    events = [(17, 0, 0), (65, 0, 0), (65, 0, 2), (17, 0, 2)]  # Ctrl+A
    if value == 'O':
        events.extend(((0, ord('O'), 4), (0, ord('O'), 6)))  # 한글 입력 상태에서도 영문 O
    else:
        for vk in map(ord, value):
            events.extend(((vk, 0, 0), (vk, 0, 2)))
    events.extend(((9, 0, 0), (9, 0, 2)))  # Tab으로 확정. Enter는 보내지 않는다.

    def send(batch):
        items = (api.Input * len(batch))()
        for item, (vk, scan, flags) in zip(items, batch):
            item.type = 1
            item.payload.ki.vk, item.payload.ki.scan, item.payload.ki.flags = vk, scan, flags
        return u.SendInput(len(items), items, _seq_ct.sizeof(api.Input))

    if (not _sequence_editor(api, field, u.WindowFromPoint(point), box)
            or focus() != editor):
        raise RuntimeError('세척순서 입력 직전에 초점이 바뀌었습니다.')
    sent = send(events)
    if sent != len(events):
        down = {}
        for vk, scan, flags in events[:sent]:
            if flags & 2:
                down.pop((vk, scan), None)
            else:
                down[(vk, scan)] = flags
        if down:
            send([(vk, scan, down[vk, scan] | 2) for vk, scan in reversed(list(down))])
        raise RuntimeError('POP 세척순서 입력이 일부만 전달됐습니다. 칸을 확인해 주세요.')


def set_sequence(pop, target, expected, api, capture, stop, emit, report):
    requested = expected['sequence']
    if (requested != pop.SEQUENCE or requested not in pop.SEQUENCE_VALUES
            or expected.get('project_filter') or any(target[k] != api.target[k] for k in ('handle', 'pid'))):
        raise RuntimeError('POP 세척순서 대상이나 요청 번호를 확인해 주세요.')
    _sequence_guard(pop, api, stop)
    before = pop.validate_conditions(report, expected, check_sequence=False)['sequence']
    field = _sequence_field(pop, report, api)
    if before and code(before) != requested:
        raise RuntimeError('POP 세척순서에 다른 값이 있어 덮어쓰지 않았습니다.')
    # 지후니우스의 01~09는 새 현장관리의 일반 입력칸에 1~9로 보낸다.
    if not before:
        _sequence_keys(pop, api, field, sequence_text(requested), stop)
    # 화면 반영을 기다리는 동안 입력은 반복하지 않는다.
    for delay in ((0,) if before else (.065, .15, .25)):
        if stop.wait(delay):
            raise pop.Stopped('사용자 중지')
        _sequence_guard(pop, api, stop)
        fresh = capture(dict(target, mode='pop_full'), 'POP 상단 세척순서 확인', stop)
        _sequence_guard(pop, api, stop)
        actual = pop.validate_conditions(fresh, expected, check_sequence=False)['sequence']
        if _sequence_field(pop, fresh, api)['handle'] != field['handle']:
            raise RuntimeError('세척순서 입력 중 POP 화면이 바뀌었습니다.')
        if code(actual) == requested:
            emit('log', 'POP 세척순서 ' + actual + ' 확인')
            return fresh
        if actual:
            break
    raise RuntimeError('POP 상단 세척순서가 요청대로 반영되지 않았습니다. 입력칸을 확인해 주세요.')
