"""How this computer's Leaf is reached from other programs: browser, hotkey, WeRead.

These choices belong to one computer, so they live in connections.json in the data folder,
not in the collection and not in its backups.
"""
import base64
import json
import os
import secrets
import subprocess
import sys
import threading
import time

_lock = threading.RLock()


def settings_file(folder):
    return folder / 'connections.json'


def _patiently(work):
    """Windows refuses a file for the moment somebody else has it open: another window, or the browser's host."""
    for pause in (.01, .02, .05, .1, .2):
        try:
            return work()
        except PermissionError:
            time.sleep(pause)
    return work()


def _load(folder):
    try:
        data = json.loads(_patiently(lambda: settings_file(folder).read_text(encoding='utf-8')))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read(folder):
    with _lock:
        try:
            return _load(folder)
        except OSError:
            return {}


def change(folder, **values):
    """Store some values; None removes one. A file that cannot be read stays as it is: the other values are in it."""
    with _lock:
        data = {key:value for key, value in {**_load(folder), **values}.items() if value is not None}
        target = settings_file(folder)
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        if os.name == 'posix':
            temporary.chmod(0o600)
        _patiently(lambda: temporary.replace(target))
        return data


# ------------------------------------------------------------------ secrets

def _dpapi(name, raw):
    """Windows encrypts for the signed-in Windows account; a copied file is useless elsewhere."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(raw, len(raw))
    source, result = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    call = getattr(ctypes.WinDLL('crypt32', use_last_error=True), name)
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):   # 1: never show a prompt
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel = ctypes.WinDLL('kernel32')
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


KEYCHAIN = ()                                 # the user's own; the tests name one of theirs
SERVICE = 'Leaf'


def _keychain(command, *arguments):
    """macOS encrypts what is in the keychain. Commands go in as text: arguments of a program can be read by others.
    Everything in them is letters, digits and +/=, so nothing needs quoting but a keychain's own path."""
    line = ' '.join((command, '-s', SERVICE, *arguments, *(f'"{path}"' for path in KEYCHAIN)))
    try:
        return subprocess.run(['/usr/bin/security', '-i'], input=line + '\n', capture_output=True, text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ''


def protect(text):
    """What to keep in connections.json for this secret: encrypted on Windows, on a Mac the name of its place in the keychain."""
    raw = text.encode('utf-8')
    if sys.platform == 'win32':
        return 'dpapi:' + base64.b64encode(_dpapi('CryptProtectData', raw)).decode('ascii')
    if sys.platform == 'darwin':
        stored = 'keychain:' + secrets.token_hex(8)
        _keychain('add-generic-password', '-a', stored.partition(':')[2], '-w', base64.b64encode(raw).decode('ascii'))
        if reveal(stored) != text:
            raise ValueError('没能存进 Mac 的钥匙串。请确认“登录”钥匙串没有锁住，再试一次。')
        return stored
    return 'plain:' + base64.b64encode(raw).decode('ascii')   # the file itself is private to the user


def forget(stored):
    """Remove what `protect` left outside connections.json."""
    kind, _, value = (stored or '').partition(':')
    if kind == 'keychain' and sys.platform == 'darwin' and value.isalnum():
        _keychain('delete-generic-password', '-a', value)


def reveal(stored):
    """The secret, or '' when it was stored by another account or computer."""
    try:
        kind, _, value = stored.partition(':')
        if kind == 'keychain':
            if sys.platform != 'darwin' or not value.isalnum():
                return ''
            value = _keychain('find-generic-password', '-a', value, '-w')
        raw = base64.b64decode(value)
        return (_dpapi('CryptUnprotectData', raw) if kind == 'dpapi' else raw).decode('utf-8')
    except (OSError, ValueError, AttributeError):
        return ''
