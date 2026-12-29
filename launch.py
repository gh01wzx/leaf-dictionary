"""The first moments of a launch: take Leaf's port and open its window before the dictionaries are loaded.

The browser needs about as long to show a window as Python needs to load the rest, so both start at once;
the page's first request waits in the port's queue until the service answers.
"""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser

from paths import DEFAULT_DATA_DIR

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
    """Leaf.exe unpacks itself to a folder of its own and removes it when it ends. A program that is killed cannot:
    with this mark a later start knows the folder as Leaf's. The caller keeps the open file as long as it runs.
    Windows lets a folder be renamed under a running program, but not around an open file."""
    try:
        return open(Path(folder) / SIGNED, 'w', encoding='utf-8')
    except OSError:
        return None


def sweep_folders(mine):
    """Remove what killed programs left: only folders with the mark, and only when no program holds it."""
    mine = Path(mine)
    for folder in mine.parent.glob('_MEI*'):
        if folder == mine:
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


def remember_window(folder, place):
    """Keep what the page says about its window (window.js), when it is new."""
    if not isinstance(place, dict) or not all(type(place.get(key)) in (int, float) and abs(place[key]) < 50_000 for key in 'xywh'):
        return
    kept = {**{key:round(place[key]) for key in 'xywh'}, 'max':place.get('max') is True}
    if min(kept['w'], kept['h']) < 200 or window_place(folder) == (*(kept[key] for key in 'xywh'), kept['max']):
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


def open_app(url, size=None):
    """Open Leaf in its own app window (Edge or Chrome app mode), else in the default browser.

    Without a size it is the main window, which comes back where it was left. A browser that is running
    already ignores these options; the page then sees to it (window.js)."""
    place = None if size else window_place(DEFAULT_DATA_DIR)
    x, y, width, height, filled = place or (None, None, *(size or (1280, 880)), False)
    area = None if size else work_area()
    if area and filled:
        x, y, width, height = area
    elif area and not place:                                   # the first window: in the middle
        width, height = min(width, area[2]), min(height, area[3])
        x, y = area[0] + (area[2] - width) // 2, area[1] + (area[3] - height) // 2
    window = ['--app=' + url, f'--window-size={width},{height}', '--no-first-run']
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


def head_start(arguments):
    """An ordinary start on a free port: the listening socket, with the window already on its way. Else None."""
    if any(not argument.startswith('-psn_') for argument in arguments):
        return None                       # with options, main() decides
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        claim(sock)
        sock.bind(('127.0.0.1', PORT))
        sock.listen(QUEUE)
    except OSError:                       # Leaf is running already, or something else is there: main() looks into it
        sock.close()
        return None
    threading.Thread(target=open_app, args=(f'http://127.0.0.1:{PORT}',), daemon=True).start()
    return sock
