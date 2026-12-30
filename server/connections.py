"""How this computer's Leaf is reached from other programs: browser, hotkey, WeRead.

These choices belong to one computer, so they live in connections.json in the data folder,
not in the collection and not in its backups.
"""
import base64
import json
import os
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


def protect(text):
    raw = text.encode('utf-8')
    if sys.platform == 'win32':
        return 'dpapi:' + base64.b64encode(_dpapi('CryptProtectData', raw)).decode('ascii')
    return 'plain:' + base64.b64encode(raw).decode('ascii')   # the file itself is private to the user


def reveal(stored):
    """The secret, or '' when it was stored by another account or computer."""
    try:
        kind, _, value = stored.partition(':')
        raw = base64.b64decode(value)
        return (_dpapi('CryptUnprotectData', raw) if kind == 'dpapi' else raw).decode('utf-8')
    except (OSError, ValueError, AttributeError):
        return ''
