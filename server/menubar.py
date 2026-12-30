"""Leaf's icon in the menu bar of a Mac, for looking a word up at any time.

A click opens the small lookup window under the icon, whatever program is in front; the right button
(or Control and a click) has a menu: 打开 Leaf, 查词, 退出 Leaf. It is there while Leaf stays on without
a window, like the tray icon on Windows (hotkey.py). Only ctypes and Apple's own frameworks are used.

macOS wants all of this on the main thread, so there `loop` runs and the server gets a thread of its own.
Nothing polls: without an icon the main thread sleeps, with one it waits for the next click. The page and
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
    """The icon, with the same start and stop as the tray icon on Windows. A Mac has no hotkey: the key stays None."""
    key = None

    def __init__(self, *, page, open_leaf, quit_leaf):
        self.page, self.open_leaf, self.quit_leaf = page, open_leaf, quit_leaf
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
        """Until `end`. AppKit is loaded with the first icon, not before."""
        while not self.ended:
            self.wake.wait()
            self.wake.clear()
            if self.wanted and not self.ended and has_screen():
                return self._run()
        return None

    def _run(self):
        framework('AppKit')
        pool = send(send('NSAutoreleasePool', 'alloc'), 'init')
        self.app = send('NSApplication', 'sharedApplication')
        send(self.app, 'setActivationPolicy:', 1, types=(LONG,), result=ctypes.c_bool)      # an icon, but not in the Dock
        self._class()
        self._edit_menu()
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
        _objc.objc_registerClassPair(kind)
        self.target = send(send(kind, 'alloc'), 'init')

    @staticmethod
    def _apart(work):
        threading.Thread(target=work, daemon=True).start()

    def _menu_item(self, title, action, key='', target=None):
        item = send(send(send('NSMenuItem', 'alloc'), 'initWithTitle:action:keyEquivalent:', text(title), selector(action), text(key)), 'autorelease')
        if target:
            send(item, 'setTarget:', target, result=None)
        return item

    def _edit_menu(self):
        """Never seen, but without it ⌘C, ⌘V, ⌘A and ⌘Z do nothing in the lookup window."""
        bar, holder, edit = (send(send(send(kind, 'alloc'), 'init'), 'autorelease') for kind in ('NSMenu', 'NSMenuItem', 'NSMenu'))
        for title, action, key in (('撤销', 'undo:', 'z'), ('重做', 'redo:', 'Z'), ('剪切', 'cut:', 'x'), ('复制', 'copy:', 'c'), ('粘贴', 'paste:', 'v'), ('全选', 'selectAll:', 'a')):
            send(edit, 'addItem:', self._menu_item(title, action, key), result=None)
        send(holder, 'setSubmenu:', edit, result=None)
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
