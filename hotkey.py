"""A global hotkey for words in any Windows program (a PDF in WPS, an e-mail, a chat).

Pressing it copies the selection, reads it, puts the old clipboard back and shows the small
Leaf window beside the pointer. A tray icon shows that Leaf is running and can end it. Only
ctypes and the documented Win32 calls are used; on other systems nothing here runs.
"""
import ctypes
import os
import re
import struct
import sys
import threading
import time

AVAILABLE = sys.platform == 'win32'
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 1, 2, 0x4000
KEYS = {   # name: label, modifiers, virtual key
    'alt+q':('Alt + Q', MOD_ALT, 0x51), 'alt+x':('Alt + X', MOD_ALT, 0x58),
    'ctrl+alt+q':('Ctrl + Alt + Q', MOD_CONTROL | MOD_ALT, 0x51),
    'ctrl+alt+d':('Ctrl + Alt + D', MOD_CONTROL | MOD_ALT, 0x44), 'f8':('F8', 0, 0x77),
}
DEFAULT_KEY = 'alt+q'
WINDOW_TITLE = 'Leaf 查词'
WINDOW_SIZE = (460, 660)
RUN_KEY, RUN_NAME = r'Software\Microsoft\Windows\CurrentVersion\Run', 'Leaf'
# Ctrl+C there stops the running program instead of copying.
TERMINALS = {'ConsoleWindowClass', 'CASCADIA_HOSTING_WINDOW_CLASS', 'mintty', 'PuTTY', 'VirtualConsoleClass'}
PROGRAMS = re.compile(
    r'\s+[-–—|]\s+(WPS( Office| PDF| Writer)?|Adobe Acrobat.*|((个人|工作|Personal|Work|用户配置 \d+|Profile \d+)\s+-\s+)?Microsoft Edge.*|Google Chrome|Mozilla Firefox|Word|'
    r'Microsoft Word|SumatraPDF|Foxit.*|Notepad|记事本|Visual Studio Code|calibre.*|Kindle.*)$', re.I)


def clean_title(title):
    """The document's name from a window title: 'Emma.pdf - WPS Office' -> 'Emma'."""
    title = re.sub('[\u200b\u200e\u200f]', '', title or '').strip()
    previous = None
    while previous != title:
        previous, title = title, PROGRAMS.sub('', title).strip()
    return re.sub(r'\.(pdf|docx?|txt|epub|mobi|azw3|wps|md)$', '', title.lstrip('*● '), flags=re.I).strip()[:200]


if AVAILABLE:
    from ctypes import wintypes

    user32 = ctypes.WinDLL('user32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    shell32 = ctypes.WinDLL('shell32', use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                    ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):   # only here to give the union its real size
        _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                    ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

    class INPUTUNION(ctypes.Union):
        _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [('type', wintypes.DWORD), ('u', INPUTUNION)]

    class WNDCLASS(ctypes.Structure):
        _fields_ = [('style', wintypes.UINT), ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int),
                    ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE), ('hIcon', wintypes.HICON),
                    ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
                    ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR)]

    class NOTIFYICONDATA(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND), ('uID', wintypes.UINT), ('uFlags', wintypes.UINT),
                    ('uCallbackMessage', wintypes.UINT), ('hIcon', wintypes.HICON), ('szTip', wintypes.WCHAR * 128),
                    ('dwState', wintypes.DWORD), ('dwStateMask', wintypes.DWORD), ('szInfo', wintypes.WCHAR * 256),
                    ('uVersion', wintypes.UINT), ('szInfoTitle', wintypes.WCHAR * 64), ('dwInfoFlags', wintypes.DWORD),
                    ('guidItem', ctypes.c_byte * 16), ('hBalloonIcon', wintypes.HICON)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT), ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]

    def declare(library, name, result, *arguments):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments

    H, U, B, P = wintypes.HANDLE, wintypes.UINT, wintypes.BOOL, ctypes.c_void_p
    for library, name, result, *arguments in (
            (user32, 'OpenClipboard', B, H), (user32, 'CloseClipboard', B), (user32, 'EmptyClipboard', B),
            (user32, 'GetClipboardData', H, U), (user32, 'SetClipboardData', H, U, H), (user32, 'EnumClipboardFormats', U, U),
            (user32, 'IsClipboardFormatAvailable', B, U), (user32, 'GetClipboardSequenceNumber', wintypes.DWORD),
            (user32, 'RegisterClipboardFormatW', U, wintypes.LPCWSTR), (user32, 'RegisterWindowMessageW', U, wintypes.LPCWSTR),
            (kernel32, 'GlobalAlloc', H, U, ctypes.c_size_t), (kernel32, 'GlobalLock', P, H), (kernel32, 'GlobalUnlock', B, H),
            (kernel32, 'GlobalSize', ctypes.c_size_t, H), (kernel32, 'GlobalFree', H, H),
            (kernel32, 'GetModuleHandleW', wintypes.HMODULE, wintypes.LPCWSTR),
            (user32, 'SendInput', U, U, P, ctypes.c_int), (user32, 'GetAsyncKeyState', ctypes.c_short, ctypes.c_int),
            (user32, 'GetForegroundWindow', H), (user32, 'SetForegroundWindow', B, H), (user32, 'AllowSetForegroundWindow', B, wintypes.DWORD),
            (user32, 'GetWindowTextW', ctypes.c_int, H, wintypes.LPWSTR, ctypes.c_int),
            (user32, 'GetClassNameW', ctypes.c_int, H, wintypes.LPWSTR, ctypes.c_int),
            (user32, 'EnumWindows', B, WNDENUMPROC, wintypes.LPARAM), (user32, 'IsWindowVisible', B, H), (user32, 'IsIconic', B, H),
            (user32, 'ShowWindow', B, H, ctypes.c_int), (user32, 'GetCursorPos', B, P), (user32, 'GetDpiForWindow', U, H),
            (user32, 'SetWindowPos', B, H, H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, U),
            (user32, 'MonitorFromPoint', H, wintypes.POINT, wintypes.DWORD), (user32, 'GetMonitorInfoW', B, H, P),
            (user32, 'RegisterHotKey', B, H, ctypes.c_int, U, U), (user32, 'UnregisterHotKey', B, H, ctypes.c_int),
            (user32, 'RegisterClassW', wintypes.ATOM, P), (user32, 'UnregisterClassW', B, wintypes.LPCWSTR, H),
            (user32, 'CreateWindowExW', H, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, H, H, P),
            (user32, 'DestroyWindow', B, H), (user32, 'DefWindowProcW', LRESULT, H, U, wintypes.WPARAM, wintypes.LPARAM),
            (user32, 'PostMessageW', B, H, U, wintypes.WPARAM, wintypes.LPARAM), (user32, 'PostQuitMessage', None, ctypes.c_int),
            (user32, 'GetMessageW', ctypes.c_int, P, H, U, U), (user32, 'DispatchMessageW', LRESULT, P),
            (user32, 'CreateIconFromResourceEx', H, P, wintypes.DWORD, B, wintypes.DWORD, ctypes.c_int, ctypes.c_int, U),
            (user32, 'DestroyIcon', B, H), (user32, 'CreatePopupMenu', H), (user32, 'DestroyMenu', B, H),
            (user32, 'AppendMenuW', B, H, U, ctypes.c_size_t, wintypes.LPCWSTR),
            (user32, 'TrackPopupMenu', ctypes.c_int, H, U, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, P),
            (shell32, 'Shell_NotifyIconW', B, wintypes.DWORD, P)):
        declare(library, name, result, *arguments)

    # ------------------------------------------------------------ clipboard

    CF_UNICODETEXT = 13
    # Handles that are not plain memory (bitmaps, metafiles, palettes) and private ones. Windows
    # makes a bitmap again from the DIB beside it.
    UNCOPIABLE = {2, 3, 9, 14, *range(0x80, 0x90), *range(0x200, 0x400)}
    CLIPBOARD_LIMIT = 128 * 1024 * 1024

    class Clipboard:
        """Open for the length of a with block; other programs hold it for moments at a time."""
        def __init__(self, owner=None):
            self.owner = owner

        def __enter__(self):
            for _ in range(40):
                if user32.OpenClipboard(self.owner):
                    return self
                time.sleep(.02)
            raise OSError('The clipboard is busy.')

        def __exit__(self, *_):
            user32.CloseClipboard()

        def formats(self):
            found, current = [], user32.EnumClipboardFormats(0)
            while current:
                found.append(current)
                current = user32.EnumClipboardFormats(current)
            return found

        def data(self, kind):
            handle = user32.GetClipboardData(kind)
            pointer = kernel32.GlobalLock(handle) if handle else None
            if not pointer:
                return None
            try:
                return ctypes.string_at(pointer, kernel32.GlobalSize(handle))
            finally:
                kernel32.GlobalUnlock(handle)

        def text(self):
            raw = self.data(CF_UNICODETEXT)
            return raw.decode('utf-16-le', 'replace').split('\0', 1)[0] if raw else ''

        def put(self, kind, raw):
            handle = kernel32.GlobalAlloc(2, max(1, len(raw)))   # 2: movable, as the clipboard needs
            pointer = kernel32.GlobalLock(handle) if handle else None
            if not pointer:
                return
            ctypes.memmove(pointer, raw, len(raw))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(kind, handle):
                kernel32.GlobalFree(handle)

    def save_clipboard():
        """Everything on the clipboard that can be put back, in its order."""
        kept, size = [], 0
        with Clipboard() as board:
            for kind in board.formats():
                raw = None if kind in UNCOPIABLE else board.data(kind)
                if raw is not None and size + len(raw) <= CLIPBOARD_LIMIT:
                    kept.append((kind, raw))
                    size += len(raw)
        return kept

    def restore_clipboard(kept, owner=None):
        with Clipboard(owner) as board:
            user32.EmptyClipboard()
            for kind, raw in kept:
                board.put(kind, raw)
            if kept:   # not a new copy: keep it out of the clipboard history
                board.put(user32.RegisterClipboardFormatW('ExcludeClipboardContentFromMonitorProcessing'), b'\0\0\0\0')

    # ------------------------------------------------------------- keyboard

    KEY_UP, MASK_KEY, VK_CONTROL, VK_MENU, VK_SHIFT = 2, 0xE8, 0x11, 0x12, 0x10
    HELD = (VK_MENU, VK_CONTROL, VK_SHIFT, 0x5B, 0x5C)

    def press(*keys):
        """keys: (virtual key, flags) in order."""
        events = (INPUT * len(keys))()
        for event, (key, flags) in zip(events, keys):
            event.type = 1
            event.u.ki = KEYBDINPUT(key, 0, flags, 0, 0)
        user32.SendInput(len(keys), events, ctypes.sizeof(INPUT))

    def let_go(limit=1.0):
        """Wait until the hotkey's own keys are up, so that Ctrl+C is not read as Ctrl+Alt+C.

        Alt pressed and released alone opens a program's menu bar; an unassigned key in between
        prevents that."""
        press((MASK_KEY, 0), (MASK_KEY, KEY_UP))
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline and any(user32.GetAsyncKeyState(key) & 0x8000 for key in HELD):
            time.sleep(.01)
        press(*((key, KEY_UP) for key in HELD if user32.GetAsyncKeyState(key) & 0x8000) or [(MASK_KEY, KEY_UP)])

    def window_text(window, read=user32.GetWindowTextW):
        buffer = ctypes.create_unicode_buffer(512)
        read(window, buffer, 512)
        return buffer.value

    def selected_text(owner=None):
        """The text selected in the program in front, and that window's title."""
        window = user32.GetForegroundWindow()
        title = window_text(window)
        if window_text(window, user32.GetClassNameW) in TERMINALS:
            return '', title
        let_go()
        try:
            kept = save_clipboard()
        except OSError:
            return '', title
        before = user32.GetClipboardSequenceNumber()
        press((VK_CONTROL, 0), (0x43, 0), (0x43, KEY_UP), (VK_CONTROL, KEY_UP))
        deadline = time.monotonic() + .9
        while user32.GetClipboardSequenceNumber() == before:
            if time.monotonic() > deadline:
                return '', title   # nothing was selected; the clipboard was not touched
            time.sleep(.01)
        text, settled = '', user32.GetClipboardSequenceNumber()
        for _ in range(12):   # some programs fill the clipboard in several steps
            time.sleep(.04)
            try:
                with Clipboard() as board:
                    text = board.text()
            except OSError:
                pass
            latest = user32.GetClipboardSequenceNumber()
            if text and latest == settled:
                break
            settled = latest
        try:
            restore_clipboard(kept, owner)
        except OSError:
            pass
        return text, title

    # -------------------------------------------------------------- windows

    def find_window(title):
        found = []

        def visit(window, _):
            if user32.IsWindowVisible(window) and window_text(window) == title and \
                    window_text(window, user32.GetClassNameW).startswith('Chrome_WidgetWin'):
                found.append(window)
            return True
        user32.EnumWindows(WNDENUMPROC(visit), 0)
        return found[0] if found else None

    def show_window(titles):
        """Bring the first window with one of these titles to the front, as it is."""
        window = next(filter(None, map(find_window, titles)), None)
        if not window:
            return False
        if user32.IsIconic(window):
            user32.ShowWindow(window, 9)
        if not user32.SetForegroundWindow(window):
            press((MASK_KEY, 0), (MASK_KEY, KEY_UP))   # the program that made the last input may
            user32.SetForegroundWindow(window)
        return True

    def place(area, pointer, size, gap=18):
        """Beside the pointer, inside the screen: right of it, else left; never over it when it fits."""
        left, top, right, bottom = area
        width, height = min(size[0], right - left), min(size[1], bottom - top)
        x = pointer[0] + gap if pointer[0] + gap + width <= right else pointer[0] - gap - width
        x = max(left, min(x, right - width))
        y = max(top, min(pointer[1] - height // 3, bottom - height))
        return x, y, width, height

    def bring_forward(window, pointer):
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        point = wintypes.POINT(*pointer)
        user32.GetMonitorInfoW(user32.MonitorFromPoint(point, 2), ctypes.byref(info))
        work = info.rcWork
        scale = (user32.GetDpiForWindow(window) or 96) / 96
        x, y, width, height = place((work.left, work.top, work.right, work.bottom), pointer,
                                    [round(side * scale) for side in WINDOW_SIZE])
        if user32.IsIconic(window):
            user32.ShowWindow(window, 9)
        user32.SetWindowPos(window, None, x, y, width, height, 0x0004)   # keep the z-order, then go in front
        if not user32.SetForegroundWindow(window):
            press((MASK_KEY, 0), (MASK_KEY, KEY_UP))   # the program that made the last input may
            user32.SetForegroundWindow(window)


def icon_picture(ico, side):
    """The picture of an .ico file made for this many pixels, or the next larger one."""
    count = struct.unpack_from('<HHH', ico)[2]
    sizes = [struct.unpack_from('<BBBBHHII', ico, 6 + 16 * at) for at in range(count)]
    *_, length, offset = min(sizes, key=lambda entry: ((entry[0] or 256) < side, abs((entry[0] or 256) - side)))
    return ico[offset:offset + length]


def small_icon(window):
    """Pixels of an icon beside the clock: 16 at 100 %, 24 at 150 %."""
    try:
        return user32.GetSystemMetricsForDpi(49, user32.GetDpiForWindow(window)) or 32       # SM_CXSMICON
    except AttributeError:                       # Windows before 10
        return 32


class Helper:
    """The background thread that owns the hotkey and the tray icon."""
    WM_DESTROY, WM_CLOSE, WM_HOTKEY, WM_TRAY = 0x0002, 0x0010, 0x0312, 0x8001
    MENU_OPEN, MENU_LOOKUP, MENU_QUIT = 1, 2, 3

    def __init__(self, *, icon, on_text, open_card, open_leaf, quit_leaf):
        self.icon_bytes, self.on_text, self.open_card = icon, on_text, open_card
        self.open_leaf, self.quit_leaf = open_leaf, quit_leaf
        self.lock, self.busy = threading.RLock(), threading.Lock()
        self.window = self.thread = self.key = None
        self.error = ''

    def start(self, key):
        """Listen for this key; returns '' or why it cannot be used."""
        with self.lock:
            self.stop()
            ready = threading.Event()
            self.error = ''
            self.thread = threading.Thread(target=self._run, args=(key, ready), daemon=True, name='leaf-hotkey')
            self.thread.start()
            ready.wait(5)
            if self.error:
                self.thread.join(2)
                self.thread = None
            else:
                self.key = key
            return self.error

    def stop(self):
        with self.lock:
            if self.window:
                user32.PostMessageW(self.window, self.WM_CLOSE, 0, 0)
            if self.thread and self.thread is not threading.current_thread():
                self.thread.join(3)
            self.thread = self.key = None

    def _run(self, key, ready):
        label, modifiers, code = KEYS[key]
        try:   # real pixels, so that the window lands beside the pointer on scaled screens
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass
        name = f'LeafHotkey{os.getpid()}-{threading.get_ident()}'
        instance = kernel32.GetModuleHandleW(None)
        self._procedure = WNDPROC(self._message)   # kept: Windows calls it after this line
        window_class = WNDCLASS(lpfnWndProc=self._procedure, hInstance=instance, lpszClassName=name)
        user32.RegisterClassW(ctypes.byref(window_class))
        window = user32.CreateWindowExW(0, name, 'Leaf', 0, 0, 0, 0, 0, None, None, instance, None)
        if not window or not user32.RegisterHotKey(window, 1, modifiers | MOD_NOREPEAT, code):
            self.error = f'{label} 已被其他程序占用，请换一个。' if window else '无法在后台运行快捷键。'
            if window:
                user32.DestroyWindow(window)
            user32.UnregisterClassW(name, instance)
            ready.set()
            return
        side = small_icon(window)
        picture = icon_picture(self.icon_bytes, side)
        self.icon = user32.CreateIconFromResourceEx(picture, len(picture), True, 0x00030000, side, side, 0)
        self.tip = f'Leaf · {label} 查选中的词'
        self.restarted = user32.RegisterWindowMessageW('TaskbarCreated')
        self.window = window
        self._tray(0)
        ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(message))
        user32.UnregisterClassW(name, instance)

    def _tray(self, action):
        data = NOTIFYICONDATA(cbSize=ctypes.sizeof(NOTIFYICONDATA), hWnd=self.window, uID=1, uFlags=1 | 2 | 4,
                              uCallbackMessage=self.WM_TRAY, hIcon=self.icon, szTip=self.tip)
        shell32.Shell_NotifyIconW(action, ctypes.byref(data))

    def _message(self, window, message, wide, low):
        if message == self.WM_HOTKEY:
            threading.Thread(target=self.capture, daemon=True).start()
            return 0
        if message == self.WM_TRAY:
            if low == 0x0203:      # double click
                threading.Thread(target=self.open_leaf, daemon=True).start()
            elif low == 0x0205:    # right button up
                self._menu(window)
            return 0
        if self.window and message == self.restarted:
            self._tray(0)
            return 0
        if message == self.WM_CLOSE:
            user32.UnregisterHotKey(window, 1)
            self._tray(2)
            user32.DestroyIcon(self.icon)
            self.window = None
            user32.DestroyWindow(window)
            return 0
        if message == self.WM_DESTROY:
            if not self.error:
                user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(window, message, wide, low)

    def _menu(self, window):
        menu = user32.CreatePopupMenu()
        for ident, text in ((self.MENU_OPEN, '打开 Leaf'), (self.MENU_LOOKUP, '打开查词小窗'), (self.MENU_QUIT, '退出 Leaf')):
            user32.AppendMenuW(menu, 0, ident, text)
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(window)   # otherwise the menu stays open after a click elsewhere
        choice = user32.TrackPopupMenu(menu, 0x0100 | 0x0002, point.x, point.y, 0, window, None)
        user32.DestroyMenu(menu)
        action = {self.MENU_OPEN:self.open_leaf, self.MENU_LOOKUP:lambda: self.show('', ''), self.MENU_QUIT:self.quit_leaf}.get(choice)
        if action:
            threading.Thread(target=action, daemon=True).start()

    def capture(self):
        if not self.busy.acquire(blocking=False):
            return   # still busy with the last press
        try:
            text, title = selected_text(self.window)
            self._show(text, clean_title(title) if text else '')
        finally:
            self.busy.release()

    def show(self, text, source):
        if self.busy.acquire(blocking=False):
            try:
                self._show(text, source)
            finally:
                self.busy.release()

    def _show(self, text, source):
        """Hand the text to the small window and put that window beside the pointer."""
        try:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        self.on_text(text, source)
        window = find_window(WINDOW_TITLE)
        if not window:
            user32.AllowSetForegroundWindow(0xFFFFFFFF)   # the browser that opens the window
            self.open_card()
            deadline = time.monotonic() + 8
            while not window and time.monotonic() < deadline:
                time.sleep(.05)
                window = find_window(WINDOW_TITLE)
        if window:
            bring_forward(window, (point.x, point.y))


# ------------------------------------------------------------ start at login

def login_command(program, arguments):
    return ' '.join(f'"{part}"' for part in (*program, )) + ''.join(' ' + part for part in arguments)


def starts_at_login():
    if not AVAILABLE:
        return ''
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0]
    except OSError:
        return ''


def set_login(command):
    """Start Leaf in the background when this Windows user signs in; '' stops doing so."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if command:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass
