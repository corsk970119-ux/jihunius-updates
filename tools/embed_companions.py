"""Rebuild the embedded companion manager and applications from reviewed sources."""
import ast
import base64
import hashlib
from pathlib import Path
import zlib

ROOT = Path(__file__).resolve().parents[1]


# 세척일보(wash_log.py)는 기준본과 같아야 하므로 본문은 건드리지 않고 여기서 덧댑니다.
# - 저장 위치를 옮긴 PC에서는 기본 폴더 이름을 새 위치로 바꿔 답니다.
# - 세척일보는 지후니우스 기본 경로만 씁니다(사용자 요청 2026-12-07: "지후니우스 기본 경로로만 사용하게").
#   PC마다 폴더를 고를 수 있던 때, 서버를 옮긴 뒤 PC마다 다른 폴더(한 단계 안쪽 폴더 등)가 잡혀 그 안에 일보가 따로 생기고
#   한 PC에서 적은 것이 다른 PC에서 보이지 않았습니다. 그래서 이 PC가 기억하던 폴더가 무엇이든 기본 폴더로 고치고,
#   연결은 늘 기본 폴더로만 하며, 경로설정의 폴더 고르기 단추(폴더 선택 · 연결 / 이 PC에 적용)는 감춥니다.
#   다른 폴더에 적어 둔 일보는 그 폴더에 그대로 남습니다(옮기지도 지우지도 않음).
# - 일보를 읽기 직전에, 읽을 파일들에 대해 이 PC가 붙잡고 있던 예전 내용을 놓습니다(_storage_fresh_reads, 2026-12-07).
#   새 서버에서 다른 PC가 저장한 것이 "연결됨"인 채로 보이지 않던 문제 — 까닭은 storage_location.release_other_readers 에 있습니다.
#   저장하는 쪽에서도 놓게 하지만(install_fresh_replace), 아직 업데이트하지 않은 PC가 저장한 것도 보이도록 읽는 쪽에서도 합니다.
WASH_LOG_STORAGE = '''
if _storage_module.moved():
    DEFAULT_PARENT = _storage_module.NEW_ROOT
    DEFAULT_FOLDER = _storage_module.folder('wash')
def _storage_forget_other_folder():
    try:
        saved = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    if isinstance(saved, dict) and 'folder' in saved and saved['folder'] != DEFAULT_FOLDER:
        saved['folder'] = DEFAULT_FOLDER
        atomic_json(CONFIG_FILE, saved)
try:
    _storage_forget_other_folder()
except Exception:
    pass
def _storage_default_folder_only():
    original_init, original_connect = App.__init__, App.connect
    hidden = ('폴더 선택', '연결 / 이 PC에 적용')
    stale = ('테스트 폴더', '전용 데이터 파일', 'PC별 경로 설정')
    def connect(self, folder):
        return original_connect(self, DEFAULT_FOLDER)
    def __init__(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        if 'folder' in self.cfg:
            self.cfg['folder'] = DEFAULT_FOLDER
        self.pathvar.set(DEFAULT_FOLDER)
        for widget in self.settings.winfo_children():
            if isinstance(widget, tk.Entry):
                widget.configure(state='readonly')
            elif isinstance(widget, tk.Label) and not str(widget.cget('textvariable')):
                text = str(widget.cget('text'))
                if text.startswith('각 PC에서 같은 실제 폴더'):
                    widget.configure(text='모든 PC가 지후니우스 기본 경로를 씁니다. 다른 폴더는 고를 수 없습니다.')
                elif any(word in text for word in stale):
                    widget.configure(text='\\n'.join(line for line in text.split('\\n')
                                                    if not any(word in line for word in stale)))
            for button in widget.winfo_children():
                if isinstance(button, RoundedButton) and button.options.get('text') in hidden:
                    button.pack_forget()
    App.connect, App.__init__ = connect, __init__
_storage_default_folder_only()
def _storage_fresh_reads():
    original = Store._read
    def _read(self, day=None, catalog=True):
        paths = [self.meta, self.scope_path('tools'), self.scope_path('notes')]
        try:
            if day: paths.append(self.day_path(day))
        except (TypeError, ValueError):
            pass
        for path in paths:
            try:
                _storage_module.release_other_readers(str(path))
            except Exception:
                pass
        return original(self, day, catalog=catalog)
    Store._read = _read
_storage_fresh_reads()
'''


def companion_source(root, key):
    helper = (root / 'src/companion_update.py').read_text(encoding='utf-8')
    helper += '\n' + (root / 'src/window_state.py').read_text(encoding='utf-8')
    adapters = (root / 'src/companion_adapters.py').read_text(encoding='utf-8')
    filenames = {'protrusion': 'protrusion.py', 'wash-log': 'wash_log.py', 'special-table': 'special_table.py', 'material': 'material_counter.py'}
    source = (root / 'src' / filenames[key]).read_text(encoding='utf-8')
    adapter = ''
    if key not in ('special-table','material'):
        adapter_name = 'ProtrusionUpdateSave' if key == 'protrusion' else 'WashLogUpdateSave'
        adapter = next(ast.get_source_segment(adapters, node) for node in ast.parse(adapters).body
                       if isinstance(node, ast.ClassDef) and node.name == adapter_name)
    nodes = ast.parse(source).body
    entry = next(node for node in nodes if isinstance(node, ast.If) and '__name__' in ast.unparse(node.test))
    lines = source.splitlines(keepends=True)
    if key == 'material':
        adapter = "\nimport sys as _material_sys, types as _material_types\n_material_sys.modules['material_counter'] = _material_sys.modules[__name__]\n"
        for name in ('material_sync','material_client','material_quick','material_ui'):
            module_source=(root/'src'/(name+'.py')).read_text(encoding='utf-8')
            adapter += "_m = _material_types.ModuleType("+repr(name)+")\n_material_sys.modules["+repr(name)+"] = _m\nexec(compile("+repr(module_source)+", "+repr('<'+name+'>')+", 'exec'), _m.__dict__)\n"
        adapter += "def main():\n    return _material_sys.modules['material_ui'].boot()\n"
    visual_support = ''
    if key in ('protrusion', 'special-table'):
        visual=(root/'src/visual_theme.py').read_text(encoding='utf-8')
        visual_support=("\nimport types as _visual_types, sys as _visual_sys\n"
                    "_visual_module = _visual_types.ModuleType('visual_theme')\n"
                    "_visual_sys.modules['visual_theme'] = _visual_module\n"
                    "exec(compile("+repr(visual)+", '<visual_theme>', 'exec'), _visual_module.__dict__)\n")
    if key in ('wash-log', 'material'):
        # 얇은 스크롤바와 한글 입력 보조 함수만 공용으로 싣습니다(visual_theme 전체를 싣지 않아 용량 그대로).
        visual=(root/'src/visual_theme.py').read_text(encoding='utf-8')
        shared=('install_thin_scrollbars','commit_text_into','take_pending_ime','composition_font_pixels','install_korean_input',
                'install_dark_titlebars')
        found={node.name:ast.get_source_segment(visual, node) for node in ast.parse(visual).body
               if isinstance(node, ast.FunctionDef) and node.name in shared}
        if set(found)!=set(shared):raise SystemExit('visual_theme.py에서 공용 함수를 찾지 못했습니다: '+', '.join(sorted(set(shared)-set(found))))
        scroll='\n\n\n'.join(found[name] for name in shared)
        visual_support=("\nimport types as _scroll_types, sys as _scroll_sys\n"
                    "_scroll_module = _scroll_types.ModuleType('jihunius_scrollbars')\n"
                    "_scroll_sys.modules['jihunius_scrollbars'] = _scroll_module\n"
                    "exec(compile("+repr(scroll)+", '<jihunius_scrollbars>', 'exec'), _scroll_module.__dict__)\n")
    # 공유 저장 위치 모듈. 보조창은 이 PC에 기억된 것만 봅니다(네트워크 확인은 메인 프로그램만).
    storage=(root/'src/storage_location.py').read_text(encoding='utf-8')
    storage_support=("\nimport types as _storage_types, sys as _storage_sys\n"
        "_storage_module = _storage_types.ModuleType('jihunius_storage')\n"
        "_storage_sys.modules['jihunius_storage'] = _storage_module\n"
        "exec(compile("+repr(storage)+", '<jihunius_storage>', 'exec'), _storage_module.__dict__)\n"
        # 공유폴더의 파일을 바꿔 넣기 전에 다른 PC가 붙잡은 예전 내용을 놓게 합니다(storage_location.install_fresh_replace).
        # 보조창이 따로 띄우는 저장 프로세스(세척일보)도 이 줄을 다시 지나갑니다.
        "_storage_module.install_fresh_replace()\n")
    if key == 'wash-log':
        storage_support += WASH_LOG_STORAGE
    lines[entry.lineno - 1:entry.lineno - 1] = ['\n' + helper + '\n' + adapter + visual_support + storage_support + '\n\n']
    result = ''.join(lines)
    compile(result, key, 'exec')
    return result.encode('utf-8')


def _inflate(compressed):
    try:
        return zlib.decompress(base64.b64decode(compressed))
    except Exception:
        return None


def _previous_payloads(root):
    path = root / 'apps/jihunius/app.pyw'
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (OSError, SyntaxError, ValueError):
        return {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == 'SUITE_COMPANIONS'):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                return {}
            return value if isinstance(value, dict) else {}
    return {}


def companion_lines(root, titles):
    """Generated assignment lines for the companion manager, apps and shared modules."""
    payloads = {}
    previous = _previous_payloads(root)
    for key, title in titles.items():
        data = companion_source(root, key)
        digest = hashlib.sha256(data).hexdigest()
        old = previous.get(key, {})
        compressed = old.get('compressed') if old.get('sha256') == digest else None
        # zlib output differs between builds of zlib; reuse the committed blob when the
        # source is unchanged so rebuilding on another PC does not create a noisy diff.
        if compressed is None or _inflate(compressed) != data:
            compressed = base64.b64encode(zlib.compress(data, 9)).decode('ascii')
        payloads[key] = {'title': title, 'sha256': digest, 'compressed': compressed}
    manager = (root / 'src/companion_update.py').read_text(encoding='utf-8') + '\n' + (root / 'src/companions.py').read_text(encoding='utf-8')
    compile(manager, 'companions', 'exec')
    replacements = {
        'SuiteWindowState': 'SuiteWindowState = _suite_load_support("jihunius_window_state", ' + repr((root/'src/companion_update.py').read_text(encoding='utf-8') + '\n' + (root/'src/window_state.py').read_text(encoding='utf-8')) + ')\n',
        'SUITE_COMPANIONS': 'SUITE_COMPANIONS = ' + repr(payloads) + '\n',
        'SuiteCompanionManager': 'SuiteCompanionManager = _suite_load_support("jihunius_suite_companions", ' + repr(manager) + ').CompanionManager\n',
        'SuiteMaterialQuick': 'SuiteMaterialQuick = _suite_load_support("jihunius_material_quick", ' + repr((root/'src/material_quick.py').read_text(encoding='utf8')) + ')\n',
    }
    replacements['SuiteVisualTheme']='SuiteVisualTheme = _suite_load_support("jihunius_visual_theme", '+repr((root/'src/visual_theme.py').read_text(encoding='utf-8'))+')\n'
    return replacements


def embed(root=ROOT):
    """Kept for existing tools/tests: rebuild apps/jihunius/app.pyw from all sources."""
    from build_app import build
    build(root)


if __name__ == '__main__': embed()
