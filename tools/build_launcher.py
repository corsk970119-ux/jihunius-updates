"""지후니우스.exe 만들기 — 아이콘 하나짜리 실행 파일(사용자 요청 2026-11-25).

    python tools/build_launcher.py                       apps/jihunius/app.pyw 를 넣어 build/지후니우스.exe 로
    python tools/build_launcher.py --stable              소스·배포본·버전·해시를 대조한 뒤 정식 exe 만들기
    python tools/build_launcher.py --app releases/jihunius/2026.11.24.1/app.pyw --output 어딘가/지후니우스.exe
    python tools/build_launcher.py --review              검토용: build/지후니우스 검토용.exe 로 (아래 "검토용")

- exe 는 안에 든 .pyw 를 %LOCALAPPDATA%\\Jihunius\\app 에 풀고 탐색기의 '열기'로 실행하는 껍데기입니다
  (src/launcher/launcher.c). 업데이트는 예전처럼 .pyw 가 스스로 받으므로 배포 때마다 exe 를 새로 만들 필요는 없습니다.
- 필요한 것: mingw-w64 (Ubuntu: apt-get install gcc-mingw-w64-x86-64). Windows 에서 만들지 않아도 됩니다.
- 같은 입력이면 같은 바이트가 나옵니다(만든 시각을 넣지 않음).
- 아이콘 assets/app_icon.ico 는 assets/app_icon_*.png 로 한 번 만들어 둔 것입니다:
      convert app_icon_16.png app_icon_24.png app_icon_32.png app_icon_48.png app_icon_64.png app_icon_256.png app_icon.ico

검토용(--review, 사용자 요청 2026-12-10): 배포 전에 사용자가 받아서 해 보는 exe 입니다.
- 보통 exe 는 PC 에 깔린 프로그램 자리(…\\Jihunius\\app)에 풀려서, 검토용을 그렇게 주면 그 PC 가 그 버전으로 바뀌어 버립니다.
  검토용 exe 는 %LOCALAPPDATA%\\Jihunius\\review\\<버전-내용 해시> 에 따로 풀립니다. 원래 지후니우스의 파일·버전은 그대로이고,
  검토용을 완전 종료한 뒤 원래 exe 를 켜면 원래 버전이 뜹니다.
- 안에 넣는 .pyw 는 보통 것과 같은 파일입니다(검토용인지는 풀린 자리로 압니다 — jihunius_main.review_tag).
  그래서 검토가 끝나면 같은 번호·같은 바이트로 배포할 수 있습니다.
- 원래 지후니우스와 같이 켜지지는 않습니다(완전 종료하고 켬). 공유폴더의 자료와 이 PC 의 설정은 원래 것과 같이 씁니다.
"""
import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'src/launcher/launcher.c'
ICON = ROOT / 'assets/app_icon.ico'
COMPILER = 'x86_64-w64-mingw32-gcc'
RESOURCES = 'x86_64-w64-mingw32-windres'
PROGRAM_NAME = '지후니우스'
REVIEW_NAME = '지후니우스 검토용'
VERSION_LINE = re.compile(rb"^SUITE_APP_VERSION = '([0-9]+(?:\.[0-9]+){0,7})'", re.M)

MANIFEST = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="Jihunius.Launcher" version="{dotted}" processorArchitecture="amd64"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}}"/>
      <supportedOS Id="{{1f676c76-80e1-4239-95bb-83d0f6d0da78}}"/>
      <supportedOS Id="{{35138b9a-5d96-4fbd-8e2d-a2440225f93a}}"/>
    </application>
  </compatibility>
</assembly>
'''

RESOURCE_SCRIPT = '''#include <winver.h>
1 ICON "app_icon.ico"
1 RCDATA "app.pyw"
1 24 "launcher.manifest"
1 VERSIONINFO
FILEVERSION {commas}
PRODUCTVERSION {commas}
FILEOS VOS_NT_WINDOWS32
FILETYPE VFT_APP
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "041204B0"
    BEGIN
      VALUE "FileDescription", "{name}"
      VALUE "ProductName", "{name}"
      VALUE "InternalName", "Jihunius"
      VALUE "OriginalFilename", "{name}.exe"
      VALUE "FileVersion", "{dotted}"
      VALUE "ProductVersion", "{dotted}"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x0412, 1200
  END
END
'''


class BuildError(Exception):
    pass


def payload_version(data):
    """넣을 .pyw 의 버전. exe 는 줄 맨 앞의 SUITE_APP_VERSION = '...' 를 글자로 찾으므로 그 줄이 하나뿐이어야 합니다."""
    try:
        found = [node for node in ast.parse(data).body
                 if isinstance(node, ast.Assign) and len(node.targets) == 1
                 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == 'SUITE_APP_VERSION']
    except SyntaxError:
        raise BuildError('넣을 파일이 Python 프로그램이 아닙니다.') from None
    if len(found) != 1:
        raise BuildError('넣을 파일에서 SUITE_APP_VERSION 을 하나만 찾지 못했습니다.')
    version = ast.literal_eval(found[0].value)
    lines = VERSION_LINE.findall(data)
    if lines != [str(version).encode('ascii')]:
        raise BuildError('SUITE_APP_VERSION 줄을 exe 가 읽을 수 있는 꼴로 찾지 못했습니다: {}'.format(lines))
    parts = [int(part) for part in version.split('.')]
    if len(parts) != 4 or any(part > 65535 for part in parts):
        raise BuildError('버전은 2026.11.25.1 처럼 숫자 네 묶음이어야 합니다: {}'.format(version))
    return version


def review_tag(data):
    """검토용이 풀릴 폴더 이름: 버전-내용 해시 앞 8자. 내용이 한 글자라도 다르면 다른 폴더(=다른 보관함)가 됩니다."""
    return '{}-{}'.format(payload_version(data), hashlib.sha256(data).hexdigest()[:8])


def missing_tools():
    return [name for name in (COMPILER, RESOURCES) if shutil.which(name) is None]


def check_stable(root, data, version):
    """컴파일하기 전에 실제로 넣을 바이트를 배포 목록, 원본 소스, 각 배포 파일과 대조합니다."""
    from build_app import render
    item = json.loads((root / 'channels/stable.json').read_text(encoding='utf-8'))['apps']['jihunius']
    path = 'releases/jihunius/{}/app.pyw'.format(version)
    if (item['version'] != version or item['path'] != path or item['size'] != len(data)
            or item['sha256'] != hashlib.sha256(data).hexdigest()):
        raise BuildError('실행 파일에 넣을 프로그램과 channels/stable.json이 다릅니다.')
    for name in (path, 'apps/jihunius/app.pyw', 'dist/지후니우스.pyw'):
        if (root / name).read_bytes() != data:
            raise BuildError('배포본과 다른 파일: ' + name)
    if render(root) != data:
        raise BuildError('소스에서 빌드한 내용이 배포본과 다릅니다.')


def build(app, output, source=SOURCE, icon=ICON, review=False, stable=False):
    """app(.pyw) 을 넣은 exe 를 output 에 쓰고 (버전, 바이트)를 돌려줍니다. review=True 면 따로 풀리는 검토용."""
    missing = missing_tools()
    if missing:
        raise BuildError('mingw-w64 가 필요합니다(없는 것: {}). Ubuntu: apt-get install gcc-mingw-w64-x86-64'
                         .format(', '.join(missing)))
    data = Path(app).read_bytes()
    version = payload_version(data)
    if stable:
        check_stable(ROOT, data, version)
    values = {'name': REVIEW_NAME if review else PROGRAM_NAME, 'dotted': version, 'commas': version.replace('.', ',')}
    # 셸을 거치지 않고 넘기므로 따옴표째로 C 의 넓은 글자열이 됩니다. 꼴은 review_tag 가 정합니다(숫자·점·-·16진수).
    defines = ['-DJIHUNIUS_REVIEW_TAG=L"{}"'.format(review_tag(data))] if review else []
    with tempfile.TemporaryDirectory(prefix='jihunius-launcher-') as folder:
        work = Path(folder)
        (work / 'app.pyw').write_bytes(data)
        shutil.copyfile(str(icon), str(work / 'app_icon.ico'))
        shutil.copyfile(str(source), str(work / 'launcher.c'))
        (work / 'launcher.manifest').write_text(MANIFEST.format(**values), encoding='utf-8')
        (work / 'launcher.rc').write_text(RESOURCE_SCRIPT.format(**values), encoding='utf-8')
        steps = ([RESOURCES, '--codepage=65001', 'launcher.rc', '-O', 'coff', '-o', 'launcher.res.o'],
                 [COMPILER, '-O2', '-s', '-static', '-municode', '-mwindows', '-Wall', '-Wextra', '-Werror',
                  '-finput-charset=UTF-8', '-Wl,--no-insert-timestamp'] + defines + [
                  '-o', 'launcher.exe', 'launcher.c', 'launcher.res.o', '-lshell32', '-luser32', '-lkernel32'])
        for step in steps:
            done = subprocess.run(step, cwd=str(work), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if done.returncode:
                raise BuildError('{} 실패:\n{}'.format(step[0], done.stdout.decode('utf-8', 'replace')))
        built = (work / 'launcher.exe').read_bytes()
    if data not in built:
        raise BuildError('만든 exe 안에서 넣은 프로그램을 찾지 못했습니다.')
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(built)
    return version, built


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--app', type=Path, default=ROOT / 'apps/jihunius/app.pyw', help='안에 넣을 .pyw')
    parser.add_argument('--output', type=Path, default=None,
                        help='만들 exe (기본: build/지후니우스.exe, --review 면 build/지후니우스 검토용.exe)')
    parser.add_argument('--review', action='store_true',
                        help='검토용: PC 에 깔린 지후니우스를 건드리지 않고 따로 풀려 켜지는 exe')
    parser.add_argument('--stable', action='store_true', help='정식 배포 파일을 대조한 뒤 exe 만들기')
    args = parser.parse_args(argv)
    if args.stable and args.review:
        parser.error('--stable과 --review는 같이 쓸 수 없습니다.')
    output = args.output or ROOT / 'build' / ((REVIEW_NAME if args.review else PROGRAM_NAME) + '.exe')
    try:
        version, built = build(args.app, output, review=args.review, stable=args.stable)
    except (BuildError, OSError, KeyError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print('wrote {} · {} bytes · 안에 든 버전 {} · sha256 {}'.format(
        output, len(built), version, hashlib.sha256(built).hexdigest()))
    if args.review:
        print('검토용: %LOCALAPPDATA%\\Jihunius\\review\\{} 에 풀립니다'.format(review_tag(args.app.read_bytes())))
    return 0


if __name__ == '__main__':
    sys.exit(main())
