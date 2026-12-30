"""Leaf starts with the computer: one value in the registry on Windows, one LaunchAgent on a Mac.

Only the current user is affected, and both systems also list the entry in their own settings.
"""
from pathlib import Path
import plistlib
import re
import sys

AVAILABLE = sys.platform in ('win32', 'darwin')
RUN_KEY, RUN_NAME = r'Software\Microsoft\Windows\CurrentVersion\Run', 'Leaf'
LABEL = 'local.leaf.dictionary'


def agent_file():
    return Path.home() / 'Library' / 'LaunchAgents' / (LABEL + '.plist')


def command_line(command):
    return ' '.join(part if part.startswith('--') else f'"{part}"' for part in command)


def command():
    """What starts at sign-in now: the program and its arguments, [] when nothing does."""
    if sys.platform == 'darwin':
        try:
            return [str(part) for part in plistlib.loads(agent_file().read_bytes())['ProgramArguments']]
        except (OSError, ValueError, KeyError, TypeError, plistlib.InvalidFileException):
            return []
    if sys.platform != 'win32':
        return []
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return [quoted or plain for quoted, plain in re.findall(r'"([^"]*)"|(\S+)', str(winreg.QueryValueEx(key, RUN_NAME)[0]))]
    except OSError:
        return []


def set_command(command):
    """Start this at every sign-in from the next one on; [] stops doing so."""
    if sys.platform == 'darwin':
        file = agent_file()
        if not command:
            return file.unlink(missing_ok=True)
        file.parent.mkdir(parents=True, exist_ok=True)
        # No KeepAlive: 退出 Leaf really ends it.
        return file.write_bytes(plistlib.dumps({'Label':LABEL, 'ProgramArguments':list(command), 'RunAtLoad':True, 'ProcessType':'Interactive'}))
    if sys.platform != 'win32':
        return None
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if command:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command_line(command))
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass
    return None
