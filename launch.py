"""The first moments of a launch: take Leaf's port and open its window before the dictionaries are loaded.

The browser needs about as long to show a window as Python needs to load the rest, so both start at once;
the page's first request waits in the port's queue until the service answers.
"""
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import webbrowser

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


def open_app(url, size=(1280, 880)):
    """Open Leaf in its own app window (Edge or Chrome app mode), else in the default browser."""
    window = ['--app=' + url, '--window-size={},{}'.format(*size), '--no-first-run']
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
