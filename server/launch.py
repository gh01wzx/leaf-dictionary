"""The first moments of a launch, before the dictionaries are loaded.

Most of the time Leaf is running already: then its window is shown, and this start is over (`hand_over`).
Else it takes Leaf's port and opens the window. The browser needs about as long to show it as Python needs
to load the rest, so both start at once; the page's first request waits in the port's queue until the
service answers. app.py imports this module before anything else, so it loads only what these steps need.
"""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser

from paths import BUNDLE, DEFAULT_DATA_DIR, FROZEN, data_file

APP_ID = 'leaf-offline-dictionary-v1'
PORT = 49183
# Requests that may wait to be taken. A page asks for more than the usual 5 at once; those over the limit
# are refused, and Windows then waits half a second before each new try.
QUEUE = 128


def claim(sock):
    """Settings for a port that belongs to one Leaf only."""
    # HTTPServer enables SO_REUSEADDR, which on Windows lets a second Leaf bind
    # the same port instead of failing, leaving idle duplicate servers behind.
    # Claim the port exclusively so a second launch hands over to the first.
    if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    elif os.name == 'posix':
        # On macOS and Linux SO_REUSEADDR only lets a relaunch bind while old connections
        # sit in TIME_WAIT; a second live server on the port still fails, as the handover needs.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


SIGNED = 'leaf-unpacked-here'


def sign_folder(folder):
    """The files of Leaf.exe lie beside it in a folder of their own, a new one for every build (program-<time>).
    With this mark a later start knows such a folder as Leaf's. The caller keeps the open file as long as it runs.
    Windows lets a folder be renamed under a running program, but not around an open file."""
    try:
        return open(Path(folder) / SIGNED, 'w', encoding='utf-8')
    except OSError:
        return None


def sweep_folders(mine, folders):
    """Remove the files of earlier builds: only folders with the mark, and only when no program holds it."""
    for folder in folders:
        if folder == Path(mine):
            continue
        try:
            if not folder.name.endswith('-leaf-old'):
                if not (folder / SIGNED).is_file():
                    continue
                folder = folder.rename(folder.with_name(folder.name + '-leaf-old'))      # refused while a program holds the mark
            shutil.rmtree(folder)
        except OSError:
            continue


def window_place(folder):
    """Where Leaf's window was left on this computer: x, y, width, height and whether it filled the screen. Else None."""
    try:
        kept = json.loads((folder / 'connections.json').read_text(encoding='utf-8'))['window']
        place = tuple(int(kept[key]) for key in 'xywh')
    except (OSError, ValueError, TypeError, KeyError):
        return None
    sound = all(abs(number) < 50_000 for number in place) and min(place[2:]) >= 200
    return (*place, bool(kept.get('max'))) if sound else None


def browser_knows(folder):
    """A window opened by name has been there, so the browser has kept its place itself."""
    try:
        return json.loads((folder / 'connections.json').read_text(encoding='utf-8'))['window']['named'] is True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def remember_window(folder, place):
    """Keep what the page says about its window (window.js), when it is new."""
    if not isinstance(place, dict) or not all(type(place.get(key)) in (int, float) and abs(place[key]) < 50_000 for key in 'xywh'):
        return
    kept = {**{key:round(place[key]) for key in 'xywh'}, 'max':place.get('max') is True, 'named':True}
    if min(kept['w'], kept['h']) < 200 or window_place(folder) == (*(kept[key] for key in 'xywh'), kept['max']) and browser_knows(folder):
        return
    import connections
    try:
        connections.change(folder, window=kept)
    except OSError:
        pass                              # the next start uses the usual size


def work_area():
    """The main screen without the taskbar on Windows: x, y, width, height. Elsewhere None, and the page finds its place."""
    if sys.platform != 'win32':
        return None
    import ctypes
    from ctypes import wintypes
    area = wintypes.RECT()
    if not ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0):
        return None
    return area.left, area.top, area.right - area.left, area.bottom - area.top


def by_name(url):
    """The same address with a name instead of numbers. The server sends a page on to 127.0.0.1, where its settings are.

    A browser keeps the place of an app window under the host of its address, and a host with dots it files where it
    never finds it again. Such a window opened in the corner every time, and jumped once the page could move it."""
    return url.replace('//127.0.0.1:', '//localhost:', 1)


def open_app(url, size=None):
    """Open Leaf in its own app window (Edge or Chrome app mode), else in the default browser.

    Without a size it is the main window, which comes back where it was left: the browser keeps its place (by_name).
    Only the first time it is told one. A browser that is running ignores that, and the page moves the window (window.js);
    one that Leaf starts would go on using it, for later windows of Leaf and for all the owner's own."""
    place = None if size else window_place(DEFAULT_DATA_DIR)
    x, y, width, height, filled = place or (None, None, *(size or (1280, 880)), False)
    area = None if size else work_area()
    if area and filled:
        x, y, width, height = area
    elif area and not place:                                   # the first window: in the middle
        width, height = min(width, area[2]), min(height, area[3])
        x, y = area[0] + (area[2] - width) // 2, area[1] + (area[3] - height) // 2
    window = ['--app=' + by_name(url), '--no-first-run', *os.environ.get('LEAF_BROWSER_FLAGS', '').split()]        # these for tests: a browser of their own
    if size or not browser_knows(DEFAULT_DATA_DIR):
        window.append(f'--window-size={width},{height}')
        if x is not None:
            window.append(f'--window-position={x},{y}')
    if sys.platform == 'win32':
        for edge in (Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'),
                     Path('C:/Program Files/Microsoft/Edge/Application/msedge.exe')):
            if edge.exists():
                subprocess.Popen([str(edge), *window])
                return
    elif sys.platform == 'darwin':
        for folder in (Path('/Applications'), Path.home() / 'Applications'):
            for browser in ('Google Chrome.app', 'Microsoft Edge.app', 'Brave Browser.app', 'Chromium.app'):
                if (folder / browser).exists():
                    # -n: a running browser ignores --args otherwise; the new process hands the
                    # window to the running one and exits.
                    subprocess.Popen(['open', '-na', str(folder / browser), '--args', *window],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
    webbrowser.open(url)


@lru_cache
def program_mark():
    """Identifies this exact program, so that a newer copy can replace an older one that runs."""
    if FROZEN:
        stat = Path(sys.executable).stat()
        return f'{stat.st_size}-{int(stat.st_mtime)}'
    digest = hashlib.sha1()
    definitions = BUNDLE / 'definitions'
    sources = (*(BUNDLE / 'server').glob('*.py'), *(BUNDLE / 'web').glob('*'), *(BUNDLE / 'vendor' / 'fsrs').glob('*.py'),
               definitions / 'core.json', definitions / 'variants.json', data_file('insights.json'), data_file('manifest.json'))
    for path in sorted(path for path in sources if path.is_file()):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def ask(port, path, token=None, timeout=3):
    """A question to the Leaf on this port, in the few lines it needs: urllib alone takes longer to load than all of this."""
    head = f'Host: 127.0.0.1:{port}\r\n'
    if token:
        head = f'POST {path} HTTP/1.0\r\n{head}X-Leaf-Token: {token}\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{{}}'
    else:
        head = f'GET {path} HTTP/1.0\r\n{head}\r\n'
    answer = b''
    with socket.create_connection(('127.0.0.1', port), timeout=timeout) as line:
        line.sendall(head.encode('ascii'))
        while part := line.recv(1 << 16):
            answer += part
            if len(answer) > 1 << 20:
                break
    status, _, body = answer.partition(b'\r\n\r\n')
    if b' 200 ' not in status.split(b'\r\n', 1)[0]:
        raise OSError('Not the answer of Leaf.')
    return json.loads(body)


def show_running(port, instance_files):
    """Leaf is open already: bring its window forward instead of opening a second one. False when there is none to show."""
    import hotkey
    if not hotkey.AVAILABLE:
        return False
    for recorded in instance_files:
        try:
            info = json.loads(recorded.read_text(encoding='utf-8'))
            if info.get('port') == port and info.get('token'):
                return hotkey.show_window(ask(port, '/api/windows', info['token'])['titles'])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return False


def hand_over(port, folder):
    """When the Leaf that runs is this very program, its window comes forward, or a new one opens, and this start is over: True.
    An older Leaf, or another program on the port, is for main()."""
    try:
        there = ask(port, '/api/health', timeout=6)          # it may be starting itself, at sign-in for instance
        if there['app'] != APP_ID or not there['build'].endswith('-' + program_mark()):
            return False
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    if not show_running(port, [folder / 'instance.json']):
        open_app(f'http://127.0.0.1:{port}')
    return True


def ordinary(arguments):
    """Port and data folder of a start that opens Leaf's window. None with other options: then main() decides."""
    port, folder, rest = PORT, DEFAULT_DATA_DIR, iter(arguments)
    for argument in rest:
        if argument == '--port':
            port = next(rest, '')
        elif argument == '--data-dir':
            folder = Path(next(rest, '')).resolve()
        elif not argument.startswith('-psn_'):               # older macOS adds this one
            return None
    return (int(port), folder) if str(port).isdecimal() else None


def head_start(arguments):
    """An ordinary start on a free port: the listening socket, with the window already on its way. Else None.
    Ends the program when a Leaf that runs already has taken over."""
    wanted = ordinary(arguments)
    if not wanted:
        return None
    port, folder = wanted
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        claim(sock)
        sock.bind(('127.0.0.1', port))
        sock.listen(QUEUE)
    except (OSError, OverflowError):
        sock.close()
        if hand_over(port, folder):
            raise SystemExit from None
        return None
    threading.Thread(target=open_app, args=(f'http://127.0.0.1:{port}',), daemon=True).start()
    return sock
