"""The link between the browser extension and Leaf.

The browser starts this program itself as a "native messaging host" when the extension asks
for it: that is how a card can appear without opening Leaf first. The host only makes sure a
Leaf server runs in the background and tells the extension its port and a key that opens the
word-collecting routes and nothing else. Everything stays on this computer.
"""
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time
from typing import NamedTuple
import urllib.request

from paths import BUNDLE, FROZEN, HOME

HOST_NAME = 'com.leaf.dictionary'
EXTENSION_ID = 'echggblbcaiikekeaigohpmkhpgaajge'   # fixed by "key" in extension/manifest.json
EXTENSION_ORIGIN = 'chrome-extension://' + EXTENSION_ID
EXTENSION_SOURCE = BUNDLE / 'extension'             # comes with the program
FIREFOX_ID = 'leaf@local.leaf.dictionary'            # Firefox takes the name we give it (firefox_manifest)


class Browser(NamedTuple):
    name: str
    program: str = ''        # on Windows: its file, and where that lies below Program Files or the user's programs
    place: str = ''
    registry: str = ''       # on Windows: where it looks for programs an extension may start (Chrome's relatives look at Chrome's)
    app: str = ''            # on a Mac: the program, and its folder in Application Support
    support: str = ''


CHROME_KEY = r'Software\Google\Chrome\NativeMessagingHosts'
BROWSERS = {
    'edge':Browser('Edge', 'msedge.exe', 'Microsoft/Edge/Application', r'Software\Microsoft\Edge\NativeMessagingHosts', 'Microsoft Edge.app', 'Microsoft Edge'),
    'chrome':Browser('Chrome', 'chrome.exe', 'Google/Chrome/Application', CHROME_KEY, 'Google Chrome.app', 'Google/Chrome'),
    'firefox':Browser('Firefox', 'firefox.exe', 'Mozilla Firefox', r'Software\Mozilla\NativeMessagingHosts', 'Firefox.app', 'Mozilla'),
    'brave':Browser('Brave', 'brave.exe', 'BraveSoftware/Brave-Browser/Application', CHROME_KEY, 'Brave Browser.app', 'BraveSoftware/Brave-Browser'),
    'vivaldi':Browser('Vivaldi', 'vivaldi.exe', 'Vivaldi/Application', CHROME_KEY, 'Vivaldi.app', 'Vivaldi'),
    'opera':Browser('Opera', 'opera.exe', 'Programs/Opera', CHROME_KEY, 'Opera.app', 'com.operasoftware.Opera'),
    'arc':Browser('Arc', app='Arc.app', support='Arc/User Data'),
}
NAMES = {ident:browser.name for ident, browser in BROWSERS.items()}
# Once the extension is in a browser's store it gets another ID there: add it here and it is accepted
# too, and the address of its store page makes the guide offer that page (see docs/extension-store.md).
STORE = {ident:{'id':'', 'page':''} for ident in BROWSERS}
ORIGINS = (EXTENSION_ORIGIN, *('chrome-extension://' + entry['id'] for ident, entry in STORE.items() if entry['id'] and ident != 'firefox'))
# Firefox gives an extension another address on every computer. What it may do hangs on the key it has from its host.
FIREFOX_ORIGIN = re.compile(r'moz-extension://[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}')
MESSAGE_LIMIT = 64 * 1024
START_SECONDS = 40   # the first start after an update can be slow while antivirus scans the program


# ---------------------------------------------------------- the extension's files

def extension_folder(folder):
    """Where the browser loads the extension from: a place that stays when Leaf itself is moved or replaced."""
    return folder / 'extension'


def firefox_folder(folder):
    return folder / 'extension-firefox'


def firefox_manifest(manifest):
    """The same extension for Firefox, which wants a few things said in another way."""
    changed = {key:value for key, value in manifest.items() if key not in ('key', 'minimum_chrome_version')}
    changed['background'] = {'scripts':[manifest['background']['service_worker']]}
    changed['content_security_policy'] = {'extension_pages':"script-src 'self'"}      # without it Firefox asks 127.0.0.1 for https
    changed['browser_specific_settings'] = {'gecko':{'id':FIREFOX_ID, 'strict_min_version':'128.0', 'data_collection_permissions':{'required':['none']}}}
    return changed


def extension_version(folder):
    try:
        return json.loads((extension_folder(folder) / 'manifest.json').read_text(encoding='utf-8'))['version']
    except (OSError, ValueError, KeyError):
        return ''


def install(folder):
    """Put the program's own copy of the extension in place; a loaded one then updates itself."""
    wanted = {}
    for path in sorted(EXTENSION_SOURCE.rglob('*')):
        if path.is_file():
            wanted[path.relative_to(EXTENSION_SOURCE)] = path.read_bytes()
    if Path('manifest.json') not in wanted:
        raise ValueError('这个 Leaf 里没有浏览器扩展，请重新下载 Leaf。')
    put(wanted, extension_folder(folder))
    if 'firefox' in browsers():
        manifest = firefox_manifest(json.loads(wanted[Path('manifest.json')]))
        put({**wanted, Path('manifest.json'):json.dumps(manifest, ensure_ascii=False, indent=2).encode()}, firefox_folder(folder))


def put(wanted, target):
    # The manifest goes last: its version tells the loaded extension that everything else is ready.
    for name in sorted(wanted, key=lambda name: name == Path('manifest.json')):
        place = target / name
        if not place.is_file() or place.read_bytes() != wanted[name]:
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(wanted[name])


# ---------------------------------------------------------------- the browsers

def _windows_program(name, place):
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, 'Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\' + name) as key:
                path = Path(winreg.QueryValueEx(key, None)[0].strip('"'))
                if path.is_file():
                    return path
        except OSError:
            pass
    for variable in ('ProgramFiles(x86)', 'ProgramFiles', 'LocalAppData'):
        path = Path(os.environ.get(variable) or 'C:/none') / place / name
        if path.is_file():
            return path
    return None


def browsers():
    """The browsers on this computer that can use the extension: {'edge': program, …}."""
    if sys.platform == 'win32':
        found = {ident:_windows_program(browser.program, browser.place) for ident, browser in BROWSERS.items() if browser.program}
    else:
        found = {ident:next((folder / browser.app for folder in (Path('/Applications'), Path.home() / 'Applications') if (folder / browser.app).exists()), None)
                 for ident, browser in BROWSERS.items()}
    return {name:path for name, path in found.items() if path}


def others():
    """The names of the browsers that would do as well but are not on this computer."""
    here = browsers()
    return [browser.name for ident, browser in BROWSERS.items() if ident not in here and (browser.program or sys.platform != 'win32')]


def open_page(browser, url):
    """Open an address in an ordinary tab of that browser."""
    program = browsers()[browser]
    command = [str(program), url] if sys.platform == 'win32' else ['open', '-a', str(program), url]
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show_folder(path):
    """Show the extension's folder in Explorer or Finder, selected, ready to be dragged."""
    if sys.platform == 'win32':
        subprocess.Popen(f'explorer /select,"{path}"')      # Explorer reads its own command line, quotes and all
    else:
        subprocess.Popen(['open', '-R', str(path)])


# ------------------------------------------------------------- registration

def _registry_value(path):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path + '\\' + HOST_NAME) as key:
            return winreg.QueryValueEx(key, None)[0]
    except OSError:
        return ''


def _places(wanted=BROWSERS):
    """Where these browsers look for our host: keys of the registry or files, each once, and whether that is Firefox's."""
    support = Path.home() / 'Library' / 'Application Support'
    if sys.platform == 'win32':
        return {BROWSERS[ident].registry:ident == 'firefox' for ident in wanted if BROWSERS[ident].registry}
    return {support / BROWSERS[ident].support / 'NativeMessagingHosts' / (HOST_NAME + '.json'):ident == 'firefox' for ident in wanted}


def registered(folder):
    """The program the browsers start for the extension, or '' when nothing is set up."""
    try:
        if sys.platform == 'win32':
            manifest = next((value for value in map(_registry_value, _places()) if value), '')
        else:
            manifest = next((path for path in _places() if path.exists()), '')
        return json.loads(Path(manifest).read_text(encoding='utf-8'))['path'] if manifest else ''
    except (OSError, ValueError, KeyError):
        return ''


def launcher(folder, port):
    """What the browser runs. It takes no arguments of ours, so the source version needs a script."""
    if FROZEN:
        return str(Path(sys.executable).resolve())
    program = Path(__file__).resolve().parent / 'app.py'
    if sys.platform == 'win32':
        script = folder / 'browser' / 'leaf-host.bat'
        text = f'@echo off\r\n"{sys.executable}" "{program}" --native-host --port {port} --data-dir "{folder}" %*\r\n'
        script.write_bytes(text.encode('mbcs'))
    else:
        script = folder / 'browser' / 'leaf-host.sh'
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{program}" --native-host --port {port} --data-dir "{folder}" "$@"\n',
                          encoding='utf-8')
        script.chmod(0o755)
    return str(script)


def connect(folder, port):
    """Let the browsers of this computer start Leaf for our extension. Only the current user is affected."""
    (folder / 'browser').mkdir(parents=True, exist_ok=True)
    program = launcher(folder, port)

    def text(firefox):
        allowed = {'allowed_extensions':[FIREFOX_ID]} if firefox else {'allowed_origins':[origin + '/' for origin in ORIGINS]}
        return json.dumps({'name':HOST_NAME, 'description':'Leaf', 'path':program, 'type':'stdio', **allowed}, ensure_ascii=False, indent=1)
    for place, firefox in _places({'edge':None, 'chrome':None, **browsers()}).items():
        if sys.platform == 'win32':
            import winreg
            manifest = folder / 'browser' / (HOST_NAME + ('.firefox' if firefox else '') + '.json')
            manifest.write_text(text(firefox), encoding='utf-8')
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, place + '\\' + HOST_NAME) as key:
                winreg.SetValueEx(key, None, 0, winreg.REG_SZ, str(manifest))
        else:
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_text(text(firefox), encoding='utf-8')


def disconnect(folder):
    if sys.platform == 'win32':
        import winreg
        for path in _places():
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path + '\\' + HOST_NAME)
            except OSError:
                pass
    else:
        for manifest in _places():
            manifest.unlink(missing_ok=True)


def refresh(folder, port):
    """At launch: point an existing link at the place Leaf runs from now, and bring the extension up to date."""
    current = registered(folder)
    if not current:
        return
    if Path(current) != Path(sys.executable).resolve() if FROZEN else Path(current).parent == folder / 'browser':
        connect(folder, port)             # from source: its script names the place of app.py and of Python
    install(folder)


# --------------------------------------------------------------------- host

def is_host_call(arguments):
    """Browsers start a host with the extension's address as an argument, Firefox with its name."""
    return '--native-host' in arguments or FIREFOX_ID in arguments or any(arg.startswith('chrome-extension://') for arg in arguments)


def from_extension(origin):
    return origin in ORIGINS or bool(FIREFOX_ORIGIN.fullmatch(origin or ''))


def _pipes():
    """Binary standard input and output. The windowed program has none in sys, only the handles."""
    if sys.stdin is not None and sys.stdout is not None:
        source, target = sys.stdin.buffer, sys.stdout.buffer
        if sys.platform == 'win32':
            import msvcrt
            msvcrt.setmode(source.fileno(), os.O_BINARY)
            msvcrt.setmode(target.fileno(), os.O_BINARY)
        return source, target
    import ctypes
    import msvcrt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetStdHandle.restype = ctypes.c_void_p
    files = []
    for number, flags, mode in ((-10, os.O_RDONLY, 'rb'), (-11, 0, 'wb')):
        handle = kernel.GetStdHandle(number)
        if not handle or handle == ctypes.c_void_p(-1).value:
            raise OSError('The browser gave no pipe.')
        files.append(os.fdopen(msvcrt.open_osfhandle(handle, flags | os.O_BINARY), mode, buffering=0))
    return files


def read_message(source):
    head = source.read(4)
    if len(head) < 4:
        return None
    size = struct.unpack('=I', head)[0]
    if size > MESSAGE_LIMIT:
        raise ValueError('The message is too long.')
    raw = b''
    while len(raw) < size:
        part = source.read(size - len(raw))
        if not part:
            return None
        raw += part
    return json.loads(raw)


def write_message(target, payload):
    raw = json.dumps(payload).encode('utf-8')
    target.write(struct.pack('=I', len(raw)) + raw)
    target.flush()


def running(folder):
    """The recorded instance when it answers, else None."""
    try:
        info = json.loads((folder / 'instance.json').read_text(encoding='utf-8'))
        with urllib.request.urlopen(f"http://127.0.0.1:{int(info['port'])}/api/health", timeout=2) as response:
            return info if json.load(response).get('app') == 'leaf-offline-dictionary-v1' else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def start_in_background(arguments):
    program = [sys.executable] if FROZEN else [sys.executable, str(Path(__file__).resolve().parent / 'app.py')]
    # A one-file program unpacks to a temporary folder that goes away with it. Without this the
    # server would share the host's folder and lose it when the host exits.
    environment = {**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT':'1'}
    options = {'stdin':subprocess.DEVNULL, 'stdout':subprocess.DEVNULL, 'stderr':subprocess.DEVNULL,
               'close_fds':True, 'env':environment, 'cwd':str(HOME)}
    command = [*program, '--background', *arguments]
    if sys.platform != 'win32':
        return subprocess.Popen(command, start_new_session=True, **options)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:   # outlive the browser even when it keeps its children in a job
        return subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
    except OSError:
        return subprocess.Popen(command, creationflags=flags, **options)


def wake(folder, port, extra=()):
    """Port and key of a Leaf server for the extension, started now if none is running."""
    info = running(folder)
    if not info or not info.get('capture_token'):   # none, or a version from before the extension
        start_in_background(['--port', str(port), *extra])
        deadline = time.monotonic() + START_SECONDS
        while time.monotonic() < deadline:
            time.sleep(.15)
            info = running(folder)
            if info and info.get('capture_token'):
                break
        else:
            return {'ok':False, 'error':'start_failed'}
    return {'ok':True, 'port':info['port'], 'token':info['capture_token'], 'version':info.get('version', ''),
            'extension':extension_version(folder)}


def serve_host(folder, port, extra=()):
    """Answer the browser until it closes the pipe."""
    source, target = _pipes()
    while True:
        message = read_message(source)
        if message is None:
            return
        if isinstance(message, dict) and message.get('type') == 'wake':
            write_message(target, wake(folder, port, extra))
        else:
            write_message(target, {'ok':False, 'error':'unknown_message'})


VERSION_PATTERN = re.compile(r'\d+(\.\d+){1,3}')


def clean_version(value):
    return value if isinstance(value, str) and VERSION_PATTERN.fullmatch(value) else ''
