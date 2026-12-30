"""Leaf's two icons on a Mac: the program in the Dock, and a leaf in the menu bar for looking a word up at any time.

The one in the Dock is there as long as Leaf runs, with or without a window; a click brings the window back.
Its name and picture come from build/Leaf.app, the folder ./start runs Leaf from (scripts/mac_app.sh).

The one in the menu bar opens the small lookup window under it, whatever program is in front; the right button
(or Control and a click) has a menu: 打开 Leaf, 查词, 退出 Leaf. It is there while Leaf stays on without
a window, like the tray icon on Windows (hotkey.py). Only ctypes and Apple's own frameworks are used.

macOS wants all of this on the main thread, so there `loop` runs and the server gets a thread of its own.
Nothing polls: the main thread sleeps until the next click. The page of the lookup window and
the processes WebKit starts for it are given back REST seconds after the window was closed.
"""
import ctypes
import sys
import threading

AVAILABLE = sys.platform == 'darwin'
SIZE = (400, 560)
REST = 120.0

P, LONG, DOUBLE = ctypes.c_void_p, ctypes.c_long, ctypes.c_double


class Point(ctypes.Structure):
    _fields_ = [('x', DOUBLE), ('y', DOUBLE)]


class Size(ctypes.Structure):
    _fields_ = [('width', DOUBLE), ('height', DOUBLE)]


class Rect(ctypes.Structure):
    _fields_ = [('origin', Point), ('size', Size)]


if AVAILABLE:
    _objc = ctypes.CDLL('/usr/lib/libobjc.dylib')
    for _name, _result, *_arguments in (
            ('objc_getClass', P, ctypes.c_char_p), ('sel_registerName', P, ctypes.c_char_p),
            ('objc_allocateClassPair', P, P, ctypes.c_char_p, ctypes.c_size_t), ('objc_registerClassPair', None, P),
            ('class_addMethod', ctypes.c_bool, P, P, P, ctypes.c_char_p)):
        getattr(_objc, _name).restype, getattr(_objc, _name).argtypes = _result, _arguments

    def framework(name):
        ctypes.CDLL(f'/System/Library/Frameworks/{name}.framework/{name}')

    def send(receiver, selector, *arguments, types=(), result=P):
        """[receiver selector:arguments…]. `types` are the C types of the arguments, objects when left out.

        Never ask for a structure as the result: Intel Macs return those through another function."""
        if isinstance(receiver, str):
            receiver = _objc.objc_getClass(receiver.encode())
        types = types or (P,) * len(arguments)
        return ctypes.CFUNCTYPE(result, P, P, *types)(('objc_msgSend', _objc))(receiver, _objc.sel_registerName(selector.encode()), *arguments)

    def text(value):
        return send('NSString', 'stringWithUTF8String:', value.encode('utf-8'), types=(ctypes.c_char_p,))

    def selector(name):
        return _objc.sel_registerName(name.encode())

    def has_screen():
        """False over ssh and wherever else nobody is signed in to a desktop: AppKit would end the program there."""
        graphics = ctypes.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
        graphics.CGSessionCopyCurrentDictionary.restype = P
        session = graphics.CGSessionCopyCurrentDictionary()
        if session:
            send(session, 'release', result=None)
        return bool(session)


class Helper:
    """Both icons. The one in the menu bar has the same start and stop as the tray icon on Windows. A Mac has no hotkey: the key stays None.

    `quit_leaf` stops the server and waits for it; `put_away` is what remains when macOS itself ends the program."""
    key = None

    def __init__(self, *, page, open_leaf, quit_leaf, put_away=lambda: None, picture=None):
        self.page, self.open_leaf, self.quit_leaf, self.put_away, self.picture = page, open_leaf, quit_leaf, put_away, picture
        self.error = ''
        self.wanted = self.ended = False
        self.wake = threading.Event()
        self.target = self.app = self.item = self.popover = self.web = None
        self._kept = []                       # what Objective-C calls later must not be collected

    # ------------------------------------------------ from any thread

    def start(self, _key=None):
        self.wanted = True
        self._changed()
        return ''

    def stop(self):
        self.wanted = False
        self._changed()

    def end(self):
        """The server has stopped: `loop` returns."""
        self.ended = True
        self._changed()

    def _changed(self):
        self.wake.set()
        if self.target:
            send(self.target, 'performSelectorOnMainThread:withObject:waitUntilDone:', selector('leafSync:'), None, False,
                 types=(P, P, ctypes.c_bool), result=None)

    # ------------------------------------------------ on the main thread

    def loop(self):
        """Until `end`. Where nobody is signed in to a desktop there is nothing to show, and it only waits."""
        if not self.ended and has_screen():
            return self._run()
        while not self.ended:
            self.wake.wait()
            self.wake.clear()
        return None

    def _run(self):
        framework('AppKit')
        pool = send(send('NSAutoreleasePool', 'alloc'), 'init')
        self.app = send('NSApplication', 'sharedApplication')
        if self.picture and not send(send('NSBundle', 'mainBundle'), 'bundleIdentifier'):   # run by Python itself: the Dock would show Python's
            picture = send(send('NSImage', 'alloc'), 'initWithContentsOfFile:', text(str(self.picture)))
            if picture:
                send(self.app, 'setApplicationIconImage:', picture, result=None)
        send(self.app, 'setActivationPolicy:', 0, types=(LONG,), result=ctypes.c_bool)      # a program of the Dock
        self._class()
        send(self.app, 'setDelegate:', self.target, result=None)
        self._menus()
        # The browser asks this program for words: macOS must not put it to sleep like an app nobody sees.
        reason = text('Leaf answers its pages')
        self.awake = send(send('NSProcessInfo', 'processInfo'), 'beginActivityWithOptions:reason:', 0x00EFFFFF, reason, types=(ctypes.c_uint64, P))
        send(self.awake, 'retain')
        self._sync()
        if not self.ended:
            send(self.app, 'run', result=None)
        self.target = None
        send(pool, 'drain', result=None)

    def _class(self):
        """One object of ours that AppKit talks to: clicks, menu items, the closing of the window."""
        kind = _objc.objc_allocateClassPair(_objc.objc_getClass(b'NSObject'), b'LeafMenuBar', 0)
        method = ctypes.CFUNCTYPE(None, P, P, P)
        for name, work in (('leafSync:', self._sync), ('leafClick:', self._clicked), ('leafLookup:', self.show), ('leafRest:', self._rest),
                           ('leafOpen:', lambda: self._apart(self.open_leaf)), ('leafQuit:', lambda: self._apart(self.quit_leaf)),
                           ('popoverDidClose:', self._closed), ('webViewDidClose:', self.hide)):
            call = method(lambda _self, _selector, _object, work=work: work())
            self._kept.append(call)
            _objc.class_addMethod(kind, selector(name), ctypes.cast(call, P), b'v@:@')
        # What macOS asks the program itself: its icon in the Dock was clicked; it is to end.
        reopen = ctypes.CFUNCTYPE(ctypes.c_bool, P, P, P, ctypes.c_bool)(lambda _self, _selector, _app, _windows: self._reopened())
        ending = ctypes.CFUNCTYPE(ctypes.c_ulong, P, P, P)(lambda _self, _selector, _app: self._ending())
        self._kept += [reopen, ending]
        _objc.class_addMethod(kind, selector('applicationShouldHandleReopen:hasVisibleWindows:'), ctypes.cast(reopen, P), b'B@:@B')
        _objc.class_addMethod(kind, selector('applicationShouldTerminate:'), ctypes.cast(ending, P), b'Q@:@')
        _objc.objc_registerClassPair(kind)
        self.target = send(send(kind, 'alloc'), 'init')

    def _reopened(self):
        self._apart(self.open_leaf)
        return False                         # there is no window of AppKit's to bring back

    def _ending(self):
        """退出 in the Dock, or the Mac is being switched off. After this macOS ends the process without coming back to Python."""
        self.quit_leaf()
        self.put_away()
        return 1

    @staticmethod
    def _apart(work):
        threading.Thread(target=work, daemon=True).start()

    def _menu_item(self, title, action, key='', target=None):
        item = send(send(send('NSMenuItem', 'alloc'), 'initWithTitle:action:keyEquivalent:', text(title), selector(action), text(key)), 'autorelease')
        if target:
            send(item, 'setTarget:', target, result=None)
        return item

    def _menus(self):
        """At the top of the screen while Leaf is in front. Without the second one ⌘C, ⌘V, ⌘A and ⌘Z do nothing in the lookup window."""
        bar = send(send(send('NSMenu', 'alloc'), 'init'), 'autorelease')
        for title, entries in (
                ('Leaf', (('打开 Leaf', 'leafOpen:', 'n', self.target), ('退出 Leaf', 'leafQuit:', 'q', self.target))),
                ('编辑', (('撤销', 'undo:', 'z'), ('重做', 'redo:', 'Z'), ('剪切', 'cut:', 'x'), ('复制', 'copy:', 'c'), ('粘贴', 'paste:', 'v'), ('全选', 'selectAll:', 'a')))):
            holder = send(send(send('NSMenuItem', 'alloc'), 'init'), 'autorelease')
            menu = send(send(send('NSMenu', 'alloc'), 'initWithTitle:', text(title)), 'autorelease')
            for entry in entries:
                send(menu, 'addItem:', self._menu_item(*entry), result=None)
            send(holder, 'setSubmenu:', menu, result=None)
            send(bar, 'addItem:', holder, result=None)
        send(self.app, 'setMainMenu:', bar, result=None)

    def _sync(self):
        """Make the menu bar look as the other threads asked."""
        if self.ended:
            self._remove()
            send(self.app, 'stop:', None, result=None)
            # `run` looks at that only after its next event.
            event = send('NSEvent', 'otherEventWithType:location:modifierFlags:timestamp:windowNumber:context:subtype:data1:data2:',
                         15, Point(0, 0), 0, 0.0, 0, None, 0, 0, 0,
                         types=(ctypes.c_ulong, Point, ctypes.c_ulong, DOUBLE, LONG, P, ctypes.c_short, LONG, LONG))
            send(self.app, 'postEvent:atStart:', event, True, types=(P, ctypes.c_bool), result=None)
        elif self.wanted and not self.item:
            self._add()
        elif not self.wanted and self.item:
            self._remove()

    def _add(self):
        self.item = send(send(send('NSStatusBar', 'systemStatusBar'), 'statusItemWithLength:', -2.0, types=(DOUBLE,)), 'retain')
        button = send(self.item, 'button')
        picture = send('NSImage', 'imageWithSystemSymbolName:accessibilityDescription:', text('leaf'), text('Leaf'))
        if picture:
            send(button, 'setImage:', picture, result=None)
        else:
            send(button, 'setTitle:', text('Leaf'), result=None)
        send(button, 'setToolTip:', text('Leaf：点一下查词，右键有菜单'), result=None)
        send(button, 'setTarget:', self.target, result=None)
        send(button, 'setAction:', selector('leafClick:'), result=None)
        send(button, 'sendActionOn:', 1 << 2 | 1 << 4, types=(ctypes.c_ulong,), result=LONG)      # either button, when it comes up

    def _remove(self):
        self.hide()
        self._rest()
        if self.item:
            send(send('NSStatusBar', 'systemStatusBar'), 'removeStatusItem:', self.item, result=None)
            send(self.item, 'release', result=None)
            self.item = None

    def _clicked(self):
        event = send(self.app, 'currentEvent')
        kind = send(event, 'type', result=ctypes.c_ulong) if event else 0
        held = send(event, 'modifierFlags', result=ctypes.c_ulong) if event else 0
        if kind == 4 or held & 1 << 18:
            self._show_menu()
        elif self.popover and send(self.popover, 'isShown', result=ctypes.c_bool):
            self.hide()
        else:
            self.show()

    def _show_menu(self):
        self.hide()
        menu = send(send(send('NSMenu', 'alloc'), 'init'), 'autorelease')
        for title, action in (('打开 Leaf', 'leafOpen:'), ('查词', 'leafLookup:'), ('退出 Leaf', 'leafQuit:')):
            send(menu, 'addItem:', self._menu_item(title, action, target=self.target), result=None)
        # With a menu of its own the icon would open it on every click, so it has one only for this one.
        send(self.item, 'setMenu:', menu, result=None)
        send(send(self.item, 'button'), 'performClick:', None, result=None)
        send(self.item, 'setMenu:', None, result=None)

    # ------------------------------------------------ the lookup window

    def _build(self):
        framework('WebKit')
        settings = send(send(send('WKWebViewConfiguration', 'alloc'), 'init'), 'autorelease')
        send(settings, 'setWebsiteDataStore:', send('WKWebsiteDataStore', 'nonPersistentDataStore'), result=None)      # nothing of it on the disk
        frame = Rect(Point(0, 0), Size(*SIZE))
        self.web = send(send('WKWebView', 'alloc'), 'initWithFrame:configuration:', frame, settings, types=(Rect, P))
        send(self.web, 'setUIDelegate:', self.target, result=None)
        address = send('NSURL', 'URLWithString:', text(self.page))
        send(self.web, 'loadRequest:', send('NSURLRequest', 'requestWithURL:', address))
        holder = send(send(send('NSViewController', 'alloc'), 'init'), 'autorelease')
        send(holder, 'setView:', self.web, result=None)
        self.popover = send(send('NSPopover', 'alloc'), 'init')
        send(self.popover, 'setBehavior:', 1, types=(LONG,), result=None)                      # a click elsewhere closes it
        send(self.popover, 'setContentSize:', Size(*SIZE), types=(Size,), result=None)
        send(self.popover, 'setContentViewController:', holder, result=None)
        send(self.popover, 'setDelegate:', self.target, result=None)

    def show(self):
        if not self.item:
            return
        send('NSObject', 'cancelPreviousPerformRequestsWithTarget:selector:object:', self.target, selector('leafRest:'), None, result=None)
        if not self.popover:
            self._build()
        button = send(self.item, 'button')
        send(self.app, 'activateIgnoringOtherApps:', True, types=(ctypes.c_bool,), result=None)      # so that typing goes to it
        send(self.popover, 'showRelativeToRect:ofView:preferredEdge:', Rect(), button, 1, types=(Rect, P, ctypes.c_ulong), result=None)
        window = send(self.web, 'window')
        if window:
            send(window, 'makeKeyWindow', result=None)
            send(window, 'makeFirstResponder:', self.web, result=ctypes.c_bool)

    def hide(self):
        if self.popover and send(self.popover, 'isShown', result=ctypes.c_bool):
            send(self.popover, 'close', result=None)

    def _closed(self):
        send(self.target, 'performSelector:withObject:afterDelay:', selector('leafRest:'), None, REST, types=(P, P, DOUBLE), result=None)

    def _rest(self):
        """Give the page and WebKit's processes back."""
        if not self.popover or send(self.popover, 'isShown', result=ctypes.c_bool):
            return
        send(self.web, 'setUIDelegate:', None, result=None)
        send(self.popover, 'setDelegate:', None, result=None)
        send(self.popover, 'setContentViewController:', None, result=None)
        send(self.popover, 'release', result=None)
        send(self.web, 'release', result=None)
        self.popover = self.web = None
