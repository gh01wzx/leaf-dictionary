"""Where Leaf finds its files, in source form and as a packaged program (Windows and macOS)."""
from pathlib import Path
import sys

FROZEN = bool(getattr(sys, 'frozen', False))
# Files bundled inside the program (web assets, licences) or the source tree.
BUNDLE = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))


def program_folder():
    """The folder the user sees: next to Leaf.exe, next to Leaf.app, or the project folder."""
    if not FROZEN:
        return Path(__file__).resolve().parent
    executable = Path(sys.executable).resolve()
    # macOS: <folder>/Leaf.app/Contents/MacOS/Leaf -> <folder>
    if sys.platform == 'darwin' and executable.parent.name == 'MacOS' and executable.parents[1].name == 'Contents':
        return executable.parents[3]
    return executable.parent


HOME = program_folder()


def documents_folder():
    """The user's Documents folder (on Windows the real one, even when it was moved)."""
    if sys.platform == 'win32':
        try:
            import ctypes
            from ctypes import wintypes
            import uuid

            class GUID(ctypes.Structure):
                _fields_ = [('Data1', wintypes.DWORD), ('Data2', wintypes.WORD),
                            ('Data3', wintypes.WORD), ('Data4', ctypes.c_ubyte * 8)]

            known = uuid.UUID('FDD39AD0-238F-46AF-ADB4-6C85480369C7')  # FOLDERID_Documents
            guid = GUID(known.fields[0], known.fields[1], known.fields[2], (ctypes.c_ubyte * 8)(*known.bytes[8:]))
            found = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(found)) == 0:
                try:
                    if found.value:
                        return Path(found.value)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(found)
        except (OSError, AttributeError, ValueError):
            pass
    return Path.home() / 'Documents'


# Personal learning data (collection, reviews, settings, backups) lives apart from the
# program, so a rebuild, a fresh clone or a Mac copy of Leaf all use the same place:
# Documents/tools data/Leaf, created on first launch and reused afterwards.
DEFAULT_DATA_DIR = documents_folder() / 'tools data' / 'Leaf'
# Before 1.6 the data lived in user_data next to the program; it is copied over once.
LEGACY_DATA_DIR = HOME / 'user_data'


def data_file(name):
    """Large read-only dictionaries live next to the program, not inside it.

    Keeping ~180 MB of SQLite out of the one-file executable avoids unpacking
    it to a temporary folder on every launch. The bundled copy remains a
    fallback so an older build layout still works.
    """
    beside = HOME / 'data' / name
    return beside if beside.exists() else BUNDLE / 'data' / name
