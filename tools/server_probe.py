"""지후니우스 서버 점검 — 공유폴더 서버가 얼마나 빨리 답하는지 PC에서 직접 재 봅니다(2026-12-07).

새 서버(\\\\192.168.0.50)로 옮긴 뒤 두 PC 사이에 세척일보·돌출량·인수인계가 늦게 보인다는 보고가 있어 만들었습니다.
여기(개발 환경)서는 현장 서버에 닿을 수 없으므로 PC에서 실행해 결과 글을 받아 봅니다.

- 지후니우스 자료는 읽기만 합니다. 쓰기 시험은 '지후니우스 저장\\서버점검' 폴더 안에서만 하고, 끝나면 만든 파일을 지웁니다.
- 두 PC에서 같은 때에 실행하면, 한 PC가 쓴 것이 다른 PC에 몇 초 뒤에 보이는지도 잽니다.
- Python 3.8 이상, 표준 라이브러리만 씁니다. 실행: 지후니우스_서버점검.pyw 를 두 번 누름.
"""
import json
import os
import platform
import queue
import socket
import subprocess
import sys
import threading
import time
from datetime import date, datetime

ROOT = os.environ.get('JIHUNIUS_PROBE_ROOT') or r'\\192.168.0.50\생산공유폴더\지후니우스 저장'
PROBE_NAME = '서버점검'
TOGETHER_SECONDS = float(os.environ.get('JIHUNIUS_PROBE_SECONDS') or 40)
REPEAT = 15
VERSION = '1'


def pc_name():
    name = socket.gethostname() or 'PC'
    return ''.join(letter if letter.isalnum() or letter in '-_' else '_' for letter in name)[:40] or 'PC'


def describe(error):
    code = getattr(error, 'winerror', None)
    tag = 'WinError {}'.format(code) if code else 'errno {}'.format(getattr(error, 'errno', None))
    return '{} [{}] {}'.format(type(error).__name__, tag, str(error)[:90])


def middle(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else 0.0


def measure(label, action, repeat=REPEAT):
    """같은 일을 여러 번 해서 걸린 시간(ms)의 중간값·최댓값과 실패를 한 줄로."""
    spent, errors = [], []
    for index in range(repeat):
        started = time.perf_counter()
        try:
            action(index)
        except Exception as error:
            errors.append(describe(error))
        spent.append((time.perf_counter() - started) * 1000)
    line = '{:<34} 중간 {:>7.1f} ms · 최대 {:>8.1f} ms'.format(label, middle(spent), max(spent) if spent else 0)
    if errors:
        line += ' · 실패 {}/{}회: {}'.format(len(errors), repeat, errors[0])
    return line


def command_output(arguments, seconds=15):
    try:
        done = subprocess.run(arguments, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=seconds,
                              stdin=subprocess.DEVNULL, creationflags=0x08000000 if os.name == 'nt' else 0)
    except Exception as error:
        return '(실행하지 못함: {})'.format(describe(error))
    data = done.stdout or b''
    for encoding in ('utf-8', 'cp949'):
        try:
            return data.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return data.decode('cp949', 'replace').strip()


def read_bytes(path):
    with open(path, 'rb') as stream:
        return stream.read()


def write_file(path, data, sync):
    with open(path, 'wb') as stream:
        stream.write(data)
        if sync:
            stream.flush()
            os.fsync(stream.fileno())


def replace_into(path, data, sync=True):
    """지후니우스가 저장하는 방식 그대로: 임시 파일에 쓰고 제자리에 바꿔 넣습니다."""
    temporary = '{}.{}.{}.tmp'.format(path, os.getpid(), time.perf_counter_ns())
    try:
        write_file(temporary, data, sync)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def byte_lock(path, wait=5.0):
    """세척일보의 잠금 방식(파일의 첫 바이트를 잠금). 잠그기까지 기다린 시간(초)과 잠금을 푸는 함수를 돌려줍니다."""
    stream = open(path, 'a+b')
    try:
        stream.seek(0, 2)
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        started = time.perf_counter()
        while True:
            stream.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.perf_counter() - started >= wait:
                    raise
                time.sleep(0.05)
        waited = time.perf_counter() - started
    except BaseException:
        stream.close()
        raise

    def release():
        try:
            stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()
    return waited, release


def exclusive_open(path):
    """돌출량 표의 잠금 방식(다른 PC가 못 열게 혼자 엶). Windows에서만."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(path, 0xC0000000, 0, None, 4, 0x80, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.CloseHandle(handle)


def environment(emit):
    emit('■ 이 PC')
    emit('PC 이름: {} · {} · Python {}'.format(socket.gethostname(), platform.platform(), platform.python_version()))
    emit('잰 시각: {} · 점검 프로그램 {}'.format(datetime.now().strftime('%Y-%m-%d %H:%M:%S'), VERSION))
    emit('점검 대상: ' + ROOT)
    local = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    for label, path in (('세척일보 설정', os.path.join(local, 'WashLog', 'settings.json')),
                        ('저장 위치 기억', os.path.join(local, 'Jihunius', 'storage_location.json'))):
        try:
            value = json.loads(read_bytes(path).decode('utf-8'))
            shown = {key: value[key] for key in ('folder', 'root', 'moved') if isinstance(value, dict) and key in value}
            emit('{}: {}'.format(label, json.dumps(shown, ensure_ascii=False)))
        except Exception as error:
            emit('{}: 읽지 못함 ({})'.format(label, describe(error)))
    if os.name == 'nt':
        emit('')
        emit('■ 네트워크 드라이브 (net use)')
        emit(command_output(['net', 'use']))
        emit('')
        emit('■ 서버 연결 방식 (Get-SmbConnection)')
        emit(command_output(['powershell', '-NoProfile', '-Command',
                             'Get-SmbConnection | Format-Table ServerName,ShareName,Dialect,Signed,Encrypted,NumOpens -AutoSize | Out-String -Width 200'], 25))
        emit('')
        emit('■ 서버까지 응답 (ping)')
        host = ROOT.lstrip('\\').split('\\')[0]
        emit('\n'.join(command_output(['ping', '-n', '4', host], 20).splitlines()[-3:]))


def real_data(emit):
    """지후니우스가 실제로 읽는 파일을 읽기만 해 봅니다."""
    emit('')
    emit('■ 지후니우스 자료 읽기 (읽기만 함)')
    emit(measure('저장 폴더가 있는지 확인', lambda index: os.stat(ROOT)))
    today = date.today().isoformat()
    wash = os.path.join(ROOT, '세척일보')
    files = [('세척일보 저장정보', os.path.join(wash, '저장정보.json')), ('세척일보 공구대', os.path.join(wash, '공구대.json')),
             ('세척일보 부서메모', os.path.join(wash, '부서메모.json')),
             ('세척일보 오늘 일보', os.path.join(wash, '세척일보', today[:4] + '년', today[5:7] + '월', today + '.json'))]
    for label, path in files:
        try:
            size = len(read_bytes(path))
        except Exception as error:
            emit('{:<34} 읽지 못함: {}'.format(label, describe(error)))
            continue
        emit(measure('{} ({:,}바이트)'.format(label, size), lambda index, path=path: read_bytes(path), 10))
    for label, parts in (('세척일보 폴더', ('세척일보',)), ('세척일보 오늘 백업', ('세척일보', '백업', '세척일보', today)),
                         ('인수인계 폴더', ('인수인계',)), ('돌출량 표 폴더', ('돌출량 표',)), ('특수 돌출량 폴더', ('특수 돌출량',)),
                         ('소재 사용량 조사 폴더', ('소재 사용량 조사',)), ('저장 폴더 맨 위', ())):
        path = os.path.join(ROOT, *parts)
        started = time.perf_counter()
        try:
            names = os.listdir(path)
        except Exception as error:
            emit('{:<34} 열지 못함: {}'.format(label, describe(error)))
            continue
        spent = (time.perf_counter() - started) * 1000
        emit('{:<34} 항목 {:>5}개 · 목록 읽기 {:>7.1f} ms · {}'.format(
            label, len(names), spent, ', '.join(sorted(names)[:12]) + (' …' if len(names) > 12 else '')))


def alone(emit, folder):
    """이 PC 혼자서: 쓰기·저장 확정·바꿔 넣기·읽기·지우기·잠금이 각각 얼마나 걸리는지."""
    emit('')
    emit('■ 서버에 쓰고 읽는 시간 (서버점검 폴더 안에서만)')
    os.makedirs(folder, exist_ok=True)
    data = json.dumps({'점검': 'x' * 2000}, ensure_ascii=False).encode('utf-8')
    name = lambda index, kind: os.path.join(folder, '{}-{}.json'.format(kind, index))
    emit(measure('새 파일 쓰기', lambda index: write_file(name(index, 'a'), data, False)))
    emit(measure('새 파일 쓰기 + 저장 확정(fsync)', lambda index: write_file(name(index, 'b'), data, True)))
    target = os.path.join(folder, '바꿔넣기.json')
    write_file(target, data, False)
    emit(measure('제자리 바꿔 넣기(fsync 없이)', lambda index: replace_into(target, data, False)))
    emit(measure('제자리 바꿔 넣기(지후니우스 방식)', lambda index: replace_into(target, data, True)))
    emit(measure('파일 읽기', lambda index: read_bytes(target)))
    emit(measure('파일 정보 보기(stat)', lambda index: os.stat(target)))
    emit(measure('폴더 목록 보기', lambda index: os.listdir(folder)))
    lock = os.path.join(folder, '잠금.lock')

    def lock_once(index):
        waited, release = byte_lock(lock)
        release()
    emit(measure('잠금 걸고 풀기(세척일보 방식)', lock_once))
    if os.name == 'nt':
        emit(measure('혼자 열기(돌출량 표 방식)', lambda index: exclusive_open(lock)))
    emit(measure('파일 지우기', lambda index: os.unlink(name(index, 'a'))))
    for index in range(REPEAT):
        for kind in ('a', 'b'):
            try:
                os.unlink(name(index, kind))
            except OSError:
                pass
    for leftover in (target, lock):
        try:
            os.unlink(leftover)
        except OSError:
            pass
    try:
        os.rmdir(folder)
    except OSError:
        pass


def together(emit, folder, seconds, progress=lambda text: None):
    """두 PC가 같은 폴더에서 지후니우스처럼(잠금 → 바꿔 넣기 → 읽기) 1초마다 주고받습니다.

    다른 PC가 쓴 것이 이 PC에 얼마 만에 보이는지, 잠금을 얼마나 기다리는지, 무엇이 실패하는지를 셉니다.
    """
    emit('')
    emit('■ 두 PC가 함께 쓸 때 ({:.0f}초 동안, 지후니우스와 같은 방식)'.format(seconds))
    os.makedirs(folder, exist_ok=True)
    me = pc_name()
    mine, lock = os.path.join(folder, me + '.json'), os.path.join(folder, '함께.lock')
    cycles, waits, errors, seen, counter = [], [], {}, {}, 0
    ended = time.monotonic() + seconds
    while time.monotonic() < ended:
        started = time.perf_counter()
        counter += 1
        try:
            waited, release = byte_lock(lock)
            waits.append(waited * 1000)
            try:
                replace_into(mine, json.dumps({'pc': me, 'n': counter, 't': time.time()}).encode('utf-8'))
                for entry in os.listdir(folder):
                    if not entry.endswith('.json') or entry == me + '.json':
                        continue
                    value = json.loads(read_bytes(os.path.join(folder, entry)).decode('utf-8'))
                    record = seen.setdefault(value['pc'], {'n': None, 'at': None, 'gaps': [], 'lags': [], 'first': value['n']})
                    if value['n'] != record['n']:
                        now = time.monotonic()
                        if record['at'] is not None:
                            record['gaps'].append((now - record['at']) / max(1, value['n'] - record['n']))
                            record['steps'] = record.get('steps', 0) + (value['n'] - record['n'])
                        record['lags'].append(time.time() - value['t'])
                        record['n'], record['at'] = value['n'], now
            finally:
                release()
        except Exception as error:
            key = describe(error)
            errors[key] = errors.get(key, 0) + 1
        cycles.append((time.perf_counter() - started) * 1000)
        progress('두 PC 함께 쓰기 시험 중… {:.0f}초 남음'.format(max(0, ended - time.monotonic())))
        time.sleep(max(0.0, 1.0 - (time.perf_counter() - started)))
    emit('이 PC가 한 번 주고받는 데(잠금+저장+읽기): 중간 {:.0f} ms · 최대 {:.0f} ms · {}번'.format(
        middle(cycles), max(cycles) if cycles else 0, len(cycles)))
    if waits:
        emit('잠금을 기다린 시간: 중간 {:.0f} ms · 최대 {:.0f} ms'.format(middle(waits), max(waits)))
    if not seen:
        emit('다른 PC가 같은 때에 실행되지 않았습니다(이 PC 혼자 잰 값입니다).')
    for other, record in sorted(seen.items()):
        if record['gaps']:
            lags = record['lags']
            emit('{} 가 쓴 것이 이 PC에 보이는 간격: 중간 {:.1f}초 · 최대 {:.1f}초 (1초마다 쓰므로 1초쯤이 정상) · '
                 '쓴 시각과 본 시각의 차이 {:.1f}~{:.1f}초(두 PC 시계 차이 포함)'.format(
                     other, middle(record['gaps']), max(record['gaps']), min(lags), max(lags)))
        else:
            emit('{} 의 파일은 보였지만 {}초 동안 한 번도 바뀌지 않았습니다(그 PC의 점검이 끝났거나 이 PC에 새 내용이 안 보임).'.format(
                other, int(seconds)))
    for text, count in sorted(errors.items(), key=lambda item: -item[1]):
        emit('실패 {}번: {}'.format(count, text))
    if not errors:
        emit('실패 없음')
    try:
        os.unlink(mine)
    except OSError:
        pass


def run(emit, progress=lambda text: None):
    lines = []

    def note(text=''):
        lines.append(text)
        emit(text)
    note('지후니우스 서버 점검 결과 — 이 글을 그대로 보내 주세요.')
    note('')
    for step, label in ((lambda: environment(note), 'PC 정보 확인 중…'), (lambda: real_data(note), '지후니우스 자료 읽는 중…'),
                        (lambda: alone(note, os.path.join(ROOT, PROBE_NAME, pc_name())), '서버에 쓰고 읽는 시간 재는 중…'),
                        (lambda: together(note, os.path.join(ROOT, PROBE_NAME, '함께'), TOGETHER_SECONDS, progress),
                         '두 PC 함께 쓰기 시험 중…')):
        progress(label)
        try:
            step()
        except Exception as error:
            note('이 단계를 끝내지 못했습니다: ' + describe(error))
    note('')
    note('— 끝 —')
    text = '\n'.join(lines)
    saved = []
    for folder in (os.path.join(ROOT, PROBE_NAME), os.path.join(os.path.expanduser('~'), 'Desktop')):
        try:
            path = os.path.join(folder, '지후니우스_서버점검_결과_{}.txt'.format(pc_name()))
            with open(path, 'w', encoding='utf-8-sig') as stream:
                stream.write(text)
            saved.append(path)
        except OSError:
            pass
    return text, saved


def main():
    import tkinter as tk
    root = tk.Tk()
    root.title('지후니우스 서버 점검')
    root.geometry('900x640')
    status = tk.StringVar(value='점검을 시작합니다. 1분쯤 걸립니다. 다른 PC에서도 지금 같이 실행해 주세요.')
    tk.Label(root, textvariable=status, anchor='w', font=('맑은 고딕', 11, 'bold'), fg='#0b3d91').pack(fill='x', padx=10, pady=(10, 4))
    box = tk.Text(root, font=('맑은 고딕', 9), wrap='none')
    box.pack(fill='both', expand=True, padx=10, pady=4)
    events, result = queue.Queue(), {}

    def copy():
        root.clipboard_clear()
        root.clipboard_append(result.get('text') or box.get('1.0', 'end-1c'))
        status.set('복사했습니다. Claude 대화창에 붙여 넣어 보내 주세요.')
    button = tk.Button(root, text='결과 복사', command=copy, state='disabled', font=('맑은 고딕', 11, 'bold'), padx=18, pady=6)
    button.pack(pady=(4, 10))

    def work():
        try:
            text, saved = run(lambda line: events.put(('line', line)), lambda line: events.put(('status', line)))
            events.put(('done', (text, saved)))
        except Exception as error:
            events.put(('line', '점검을 끝내지 못했습니다: ' + describe(error)))
            events.put(('done', (None, [])))

    def drain():
        try:
            while True:
                kind, value = events.get_nowait()
                if kind == 'line':
                    box.insert('end', value + '\n')
                    box.see('end')
                elif kind == 'status':
                    status.set(value)
                else:
                    result['text'] = value[0]
                    button.configure(state='normal')
                    status.set('끝났습니다. [결과 복사]를 눌러 Claude 대화창에 붙여 넣어 주세요.'
                               + (' (바탕 화면에도 저장됨)' if value[1] else ''))
        except queue.Empty:
            pass
        root.after(150, drain)
    threading.Thread(target=work, daemon=True).start()
    root.after(150, drain)
    root.mainloop()


if __name__ == '__main__':
    if '--text' in sys.argv:
        print(run(lambda line: None)[0])
    else:
        main()
