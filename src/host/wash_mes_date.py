"""ROOT MES 세척일보 생산일 편집. 날짜 재판독과 조회는 호출자가 담당한다."""


class _MesDayFocus(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('flags', wintypes.DWORD)] + [
        (name, wintypes.HWND) for name in ('active', 'focus', 'capture', 'menu', 'move', 'caret')
    ] + [('rect', wintypes.RECT)]


class _MesDayKey(ctypes.Structure):
    _fields_ = [('vk', ctypes.c_uint16), ('scan', ctypes.c_uint16), ('flags', ctypes.c_uint32),
                ('time', ctypes.c_uint32), ('extra', ctypes.c_size_t)]


def enter_mes_day(api, field, day, stop):
    """생산일 문자 영역만 클릭하고 해당 편집기에 ISO 날짜와 Tab을 한 번 보낸다."""
    if not isinstance(day, str) or extract_day(day) != day:
        raise RuntimeError('MES 생산일을 YYYY-MM-DD 형식으로 확인해 주세요.')
    u, root, handle = api.u, api.target['handle'], field.get('handle')
    x, y, w, h = box(field)
    if (api.target.get('title') != 'ROOT MES' or not handle or handle == root or field.get('role') != 47
            or not field.get('state_known') or not field.get('enabled') or field.get('password')
            or field.get('offscreen') or min(w, h) < 8):
        raise RuntimeError('MES 생산일의 입력 가능한 날짜 칸을 확인하지 못했습니다.')

    def guard():
        if stop.is_set() or u.GetAsyncKeyState(0x78) & 0x8000:
            raise Stopped('F9 중지')
        if u.GetForegroundWindow() != root:
            raise RuntimeError('MES 창이 앞에 없어 생산일 입력을 중단했습니다.')
        if any(u.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 16, 17, 18, 91, 92)):
            raise RuntimeError('마우스 버튼이나 보조 키가 눌려 있어 생산일을 입력하지 않았습니다.')

    def editor(hwnd):
        if not hwnd or (hwnd != handle and not u.IsChild(handle, hwnd)):
            return False
        api.verify(hwnd)
        name = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(hwnd, name, len(name))
        klass = name.value.upper()
        if klass == 'EDIT' or klass.startswith('WINDOWSFORMS10.EDIT.'):
            if u.GetWindowLongW(hwnd, -16) & (0x20 | 0x800):  # 암호 또는 읽기 전용
                return False
        elif hwnd != handle or not klass.startswith(('WINDOWSFORMS10.WINDOW.', 'DEVEXPRESS.')):
            return False
        r = api.rect(hwnd)
        return x-3 <= r.left < r.right <= x+w+3 and y-3 <= r.top < r.bottom <= y+h+3

    guard()
    api.verify(handle)
    r = api.rect(handle)
    if max(abs(a-b) for a, b in zip((x, y, x+w, y+h), (r.left, r.top, r.right, r.bottom))) > 3:
        raise RuntimeError('MES 생산일 칸의 위치가 바뀌었습니다.')
    point = wintypes.POINT(x+w//3, y+h//2)  # 오른쪽 달력 버튼을 피한다.
    hit = u.WindowFromPoint(point)
    if not editor(hit):
        raise RuntimeError('MES 생산일 칸이 가려졌거나 편집할 수 없습니다.')
    api.click_handle(hit, selection=(point.x-1, point.y-1, 2, 2))
    read = u.GetGUIThreadInfo
    read.argtypes = [wintypes.DWORD, ctypes.POINTER(_MesDayFocus)]
    read.restype = wintypes.BOOL

    def focus():
        guard()
        info = _MesDayFocus()
        info.size = ctypes.sizeof(info)
        if read(0, ctypes.byref(info)) and info.active == root and not (info.flags & 0x1e or info.capture):
            return info.focus

    for delay in (.025, .05, .1):
        if stop.wait(delay):
            raise Stopped('사용자 중지')
        focused = focus()
        if editor(focused):
            break
    else:
        raise RuntimeError('MES 생산일 칸에 입력 초점이 없어 중단했습니다.')

    def send(keys):
        items = (api.Input * len(keys))()
        for item, values in zip(items, keys):
            item.type = 1
            # 기존 마우스용 INPUT의 공용체 공간에 KEYBDINPUT을 같은 정렬로 쓴다.
            key = _MesDayKey.from_buffer(item.payload)
            key.vk, key.scan, key.flags = values
        return u.SendInput(len(items), items, ctypes.sizeof(api.Input))

    events = [(17, 0, 0), (65, 0, 0), (65, 0, 2), (17, 0, 2)]  # Ctrl+A
    events.extend((0, ord(c), flags) for c in day for flags in (4, 6))
    events.extend(((9, 0, 0), (9, 0, 2)))  # Tab
    if not editor(u.WindowFromPoint(point)) or not editor(focused) or focus() != focused:
        raise RuntimeError('MES 생산일 입력 직전에 초점이 바뀌었습니다.')
    sent = send(events)
    if sent != len(events):
        down = {}
        for vk, scan, flags in events[:sent]:
            if flags & 2:
                down.pop((vk, scan), None)
            else:
                down[vk, scan] = flags
        if down:
            send([(vk, scan, down[vk, scan] | 2) for vk, scan in reversed(list(down))])
        raise RuntimeError('MES 생산일 입력이 일부만 전달됐습니다. 생산일을 확인해 주세요.')
