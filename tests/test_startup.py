"""Leaf stays on without a window and starts with the computer: the two choices, and what they write."""
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import threading
import unittest
from unittest import mock

from helpers import TempData
import app
import browser_link
import connections
import startup


class EntryTests(unittest.TestCase):
    def test_a_mac_gets_one_launch_agent(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(Path, 'home', return_value=Path(temp)), \
                mock.patch.object(startup.sys, 'platform', 'darwin'):
            self.assertEqual(startup.command(), [])
            command = ['/Users/a b/dictionary/build/python/bin/python3', '/Users/a b/dictionary/server/app.py', '--login']
            startup.set_command(command)
            entry = plistlib.loads((Path(temp) / 'Library/LaunchAgents/local.leaf.dictionary.plist').read_bytes())
            self.assertEqual((entry['ProgramArguments'], entry['RunAtLoad'], entry.get('KeepAlive')), (command, True, None))
            self.assertEqual(startup.command(), command)
            startup.set_command([])
            startup.set_command([])
            self.assertEqual(startup.command(), [])
            startup.agent_file().write_text('not a property list')
            self.assertEqual(startup.command(), [])

    @unittest.skipUnless(sys.platform == 'win32', 'the registry')
    def test_windows_gets_one_value(self):
        import winreg
        place = rf'Software\LeafTest-{os.getpid()}'
        self.addCleanup(lambda: winreg.DeleteKey(winreg.HKEY_CURRENT_USER, place))
        with mock.patch.object(startup, 'RUN_KEY', place):
            self.assertEqual(startup.command(), [])
            startup.set_command([r'C:\A folder\Leaf.exe', '--login'])
            self.assertEqual(startup.command(), [r'C:\A folder\Leaf.exe', '--login'])
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, place) as key:
                self.assertEqual(winreg.QueryValueEx(key, 'Leaf')[0], r'"C:\A folder\Leaf.exe" --login')
            startup.set_command([])
            startup.set_command([])
            self.assertEqual(startup.command(), [])


class ChoiceTests(TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.entry = []                                   # what the system would start; the real one is not touched
        def keep(command):
            self.entry = list(command)
        for name, value in (('command', lambda: self.entry), ('set_command', keep)):
            patch = mock.patch.object(startup, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(setattr, app, '_stay', app._stay)
        patch = mock.patch.object(app, 'DEFAULT_DATA_DIR', app.DATA_DIR)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_first_start_switches_it_on_and_a_no_is_kept(self):
        app.keep_login()
        self.assertEqual(self.entry, app.program_command('--login'))
        self.assertEqual(app.background_info(), {'available':True, 'stay':True, 'login':True,
                                                 'icon':{'win32':'tray', 'darwin':'menu'}.get(sys.platform, '')})
        self.assertFalse(app.change_background({'login':False})['background']['login'])
        app.keep_login()
        self.assertEqual(self.entry, [])
        self.assertTrue(app.change_background({'login':True})['background']['login'])

    def test_the_entry_follows_a_program_that_moved(self):
        connections.change(app.DATA_DIR, login=True)
        self.entry = ['/gone/python3', '/gone/app.py', '--login']
        app.keep_login()
        self.assertEqual(self.entry, app.program_command('--login'))
        other = [sys.executable, __file__, '--login']     # another Leaf that is still there keeps its place
        self.entry = list(other)
        app.keep_login()
        self.assertEqual(self.entry, other)

    def test_leaf_in_the_dock_takes_the_place_of_the_same_leaf_without_it(self):
        connections.change(app.DATA_DIR, login=True)
        python, dock = app.program_command('--login'), ['/leaf/build/Leaf.app/Contents/MacOS/Leaf', *app.program_command('--login')[1:]]
        self.entry = list(python)
        with mock.patch.object(app, 'program_command', return_value=dock):
            app.keep_login()
        self.assertEqual(self.entry, dock)
        with mock.patch.object(app.Path, 'exists', return_value=True):
            app.keep_login()                              # started by Python itself, for a test: the entry stays
        self.assertEqual(self.entry, dock)

    def test_another_folder_never_changes_the_computer(self):
        with mock.patch.object(app, 'DEFAULT_DATA_DIR', Path('elsewhere')):
            self.assertFalse(app.change_background({'login':False})['background']['login'])
            self.assertTrue(app.change_background({'login':True})['background']['login'])
        self.assertEqual(self.entry, [])

    def test_staying_is_kept_and_followed_at_once(self):
        self.assertFalse(app.change_background({'stay':False})['background']['stay'])
        self.assertFalse(app._stay)
        self.assertIs(connections.read(app.DATA_DIR)['stay'], False)
        self.assertTrue(app.change_background({'stay':True})['background']['stay'])
        self.assertTrue(app._stay)

    def test_after_a_sign_in_it_waits_for_its_first_window(self):
        stopped = threading.Event()
        with mock.patch.object(app.Presence, 'GRACE', .1), mock.patch.object(app.Presence, 'FIRST_PAGE', 0):
            presence = app.Presence(stopped.set)
            presence.hold(float('inf'))
            presence.hold()                               # a card of the extension does not shorten it
            presence._stop_if_unused()
            self.assertFalse(stopped.is_set())
            presence.update('a', 'open')
            presence.update('a', 'closed')
            self.assertTrue(stopped.wait(2))

    def test_the_browser_finds_leaf_again_after_its_folder_changed(self):
        folder = app.DATA_DIR
        (folder / 'browser').mkdir()
        script = Path(browser_link.launcher(folder, 49183))
        now = script.read_bytes()
        script.write_bytes(b'an older place')
        with mock.patch.object(browser_link, 'registered', lambda _: str(script)), \
                mock.patch.object(browser_link, 'connect', lambda folder, port: browser_link.launcher(folder, port)):
            browser_link.refresh(folder, 49183)
        self.assertEqual(script.read_bytes(), now)


if __name__ == '__main__':
    unittest.main()
