"""The icons of a Mac, in the Dock and in the menu bar, and the server that sleeps until somebody asks."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock
from urllib.request import urlopen

from helpers import TempData
import app
import menubar

# A program of its own: AppKit needs a main thread. It shows the icon, takes it away and brings it back, then gets Control-C.
PROGRAM = '''
import os, sys, threading, time
sys.path.insert(0, sys.argv[1])
import menubar
if not menubar.has_screen():
    print('SKIP'); raise SystemExit
helper = menubar.Helper(page='about:blank', open_leaf=lambda: None, quit_leaf=lambda: None)
def seen(wanted):
    for _ in range(100):
        if bool(helper.item) == wanted:
            return True
        time.sleep(.05)
    return False
def play():
    helper.start(); first = seen(True)
    helper.stop(); second = seen(False)
    helper.start(); third = seen(True)
    helper.end()
    print(first, second, third, flush=True)
threading.Thread(target=play).start()
helper.loop()
print('ended', helper.web is None)
'''

# The icon in the Dock: a click on it, then 退出 there. macOS ends the program itself; what is after `loop` is not reached.
DOCK = '''
import ctypes, sys, threading, time
sys.path.insert(0, sys.argv[1])
import menubar
if not menubar.has_screen():
    print('SKIP'); raise SystemExit
say = lambda *words: print(*words, flush=True)
helper = menubar.Helper(page='about:blank', open_leaf=lambda: say('open'), quit_leaf=lambda: say('stop'), put_away=lambda: say('put away'), picture=sys.argv[2])
def on_main(target, name, wait=True):
    menubar.send(target, 'performSelectorOnMainThread:withObject:waitUntilDone:', menubar.selector(name), None, wait, types=(menubar.P, menubar.P, ctypes.c_bool), result=None)
def play():
    while not helper.target or not menubar.send(helper.app, 'isRunning', result=ctypes.c_bool):
        time.sleep(.05)
    say('policy', menubar.send(helper.app, 'activationPolicy', result=menubar.LONG), 'menu bar', bool(helper.item))
    asked = menubar.send(helper.target, 'applicationShouldHandleReopen:hasVisibleWindows:', helper.app, False, types=(menubar.P, ctypes.c_bool), result=ctypes.c_bool)
    time.sleep(.3)
    on_main(helper.app, 'terminate:', wait=False)
threading.Thread(target=play, daemon=True).start()
helper.loop()
say('never')
'''


class IconTests(TempData, unittest.TestCase):
    @unittest.skipUnless(menubar.AVAILABLE, 'the Dock of a Mac')
    def test_the_dock_opens_leaf_and_ends_it_in_order(self):
        here = Path(menubar.__file__).parent
        done = subprocess.run([sys.executable, '-B', '-c', DOCK, str(here), str(here.parent / 'icons' / 'leaf.icns')], capture_output=True, text=True, timeout=30)
        if done.stdout.strip() == 'SKIP':
            self.skipTest('nobody is signed in to a desktop here')
        self.assertEqual(done.stdout.split('\n'), ['policy 0 menu bar False', 'open', 'stop', 'put away', ''], done.stderr)
        self.assertEqual(done.returncode, 0)

    @unittest.skipUnless(menubar.AVAILABLE, 'the menu bar of a Mac')
    def test_it_comes_and_goes_and_the_main_thread_returns(self):
        done = subprocess.run([sys.executable, '-B', '-c', PROGRAM, str(Path(menubar.__file__).parent)], capture_output=True, text=True, timeout=30)
        if done.stdout.strip() == 'SKIP':
            self.skipTest('nobody is signed in to a desktop here')
        self.assertEqual(done.stdout.split('\n')[:2], ['True True True', 'ended True'], done.stderr)

    def test_without_a_desktop_nothing_of_macos_is_loaded(self):
        helper = menubar.Helper(page='', open_leaf=None, quit_leaf=None)
        with mock.patch.object(menubar, 'has_screen', lambda: False, create=True), mock.patch.object(helper, '_run') as run:
            threading.Timer(.1, helper.end).start()
            helper.loop()
        self.assertFalse(run.called)

    def test_the_choice_to_stay_decides_about_the_icon(self):
        helper, server = mock.Mock(start=mock.Mock(return_value='')), mock.Mock(server_port=1)
        self.addCleanup(setattr, app, '_stay', app._stay)
        with mock.patch.object(app, '_desktop', helper), mock.patch.object(app, '_server', server), \
                mock.patch.object(app, 'MENU_BAR', True), mock.patch.object(app.hotkey, 'AVAILABLE', False):
            self.assertEqual(app.background_info()['icon'], 'menu')
            app.change_background({'stay':False})
            self.assertEqual((helper.start.call_count, helper.stop.call_count), (0, 1))
            app.change_background({'stay':True})
            helper.start.assert_called_once_with(None)


class ServerTests(TempData, unittest.TestCase):
    def server(self):
        server = app.Server(('127.0.0.1', 0), app.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        return server, thread

    def ask(self, server):
        with urlopen(f'http://127.0.0.1:{server.server_port}/api/health', timeout=5) as answer:
            return json.load(answer)['app']

    def test_it_waits_without_looking_around(self):
        server, thread = self.server()
        rounds, select = [], app.selectors.DefaultSelector.select
        def counted(self, timeout=None):
            rounds.append(timeout)
            return select(self, timeout)
        with mock.patch.object(app.selectors.DefaultSelector, 'select', counted):
            thread.start()
            self.assertEqual(self.ask(server), app.APP_ID)
            time.sleep(.6)
            self.assertLessEqual(len(rounds), 2, 'one wait for the request, one for the next')
            self.assertEqual(set(rounds), {None})
            server.shutdown()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        server.server_close()

    def test_a_shutdown_before_the_start_and_one_too_many(self):
        server, thread = self.server()
        early = threading.Thread(target=server.shutdown, daemon=True)
        early.start()
        time.sleep(.05)
        thread.start()
        thread.join(2)
        early.join(2)
        self.assertFalse(thread.is_alive() or early.is_alive())
        server.server_close()
        server.shutdown()                    # the window and 退出 may both ask

    @unittest.skipIf(sys.platform == 'win32', 'signals of macOS and Linux')
    def test_control_c_ends_it(self):
        child = subprocess.Popen([sys.executable, '-B', str(Path(app.__file__)), '--background', '--port', '49199', '--data-dir', self.temp.name],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for _ in range(100):
                try:
                    urlopen('http://127.0.0.1:49199/api/health', timeout=2).close()
                    break
                except OSError:
                    time.sleep(.1)
            time.sleep(1)                    # with the icon, where there is one
            os.kill(child.pid, signal.SIGINT)
            self.assertEqual(child.communicate(timeout=10)[0], '')
            self.assertEqual(child.returncode, 0)
            self.assertFalse((Path(self.temp.name) / 'instance.json').exists())
        finally:
            child.kill()


if __name__ == '__main__':
    unittest.main()
