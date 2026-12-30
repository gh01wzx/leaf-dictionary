"""Leaf's window: where it opens, what is remembered, and a second start that finds the first window."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.request import Request, urlopen

import helpers
import app
import connections
import launch

PLACE = {'x':200, 'y':-12, 'w':1100, 'h':700, 'max':False}


class WindowTests(helpers.TempData, unittest.TestCase):
    def options(self, size=None):
        with mock.patch.object(launch, 'DEFAULT_DATA_DIR', app.DATA_DIR), mock.patch.object(launch.subprocess, 'Popen') as started, \
                mock.patch.object(launch.webbrowser, 'open') as other, mock.patch.object(launch.Path, 'exists', return_value=True):
            launch.open_app('http://127.0.0.1:1', size)
        self.assertFalse(other.called)
        return started.call_args[0][0]

    def test_the_place_is_kept_and_asked_for(self):
        with mock.patch.object(launch, 'work_area', return_value=(0, 0, 2560, 1400)):
            self.assertIn('--window-size=1280,880', self.options())
            self.assertIn('--window-position=640,260', self.options(), 'the first window is in the middle')
        with mock.patch.object(launch, 'work_area', return_value=(0, 0, 1280, 700)):
            self.assertIn('--window-size=1280,700', self.options(), 'and not larger than the screen')
        with mock.patch.object(launch, 'work_area', return_value=None):
            self.assertFalse([part for part in self.options() if part.startswith('--window-position')])
        launch.remember_window(app.DATA_DIR, PLACE)
        self.assertIn('--window-size=1100,700', self.options())
        self.assertIn('--window-position=200,-12', self.options())
        launch.remember_window(app.DATA_DIR, {**PLACE, 'max':True})
        with mock.patch.object(launch, 'work_area', return_value=(0, 0, 2560, 1400)):
            self.assertIn('--window-size=2560,1400', self.options())
        self.assertIn('--window-size=460,660', self.options((460, 660)), 'the small window has its own size')

    def test_other_settings_stay_and_the_file_is_written_only_for_something_new(self):
        connections.change(app.DATA_DIR, hotkey={'on':True, 'key':'Alt+Q'})
        launch.remember_window(app.DATA_DIR, PLACE)
        self.assertEqual(connections.read(app.DATA_DIR)['hotkey'], {'on':True, 'key':'Alt+Q'})
        with mock.patch.object(connections, 'change') as change:
            launch.remember_window(app.DATA_DIR, dict(PLACE))
            for nonsense in (None, [], {'x':1}, {**PLACE, 'w':'wide'}, {**PLACE, 'x':10**9}, {**PLACE, 'h':3}, {**PLACE, 'y':True}):
                launch.remember_window(app.DATA_DIR, nonsense)
        self.assertFalse(change.called)

    def test_a_damaged_file_means_the_usual_size(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(launch, 'work_area', return_value=None).start()
        for text in ('', '{', '[]', '{"window": 5}', '{"window": {"x": "a"}}', '{"window": {"x": 1, "y": 1, "w": 5, "h": 5}}'):
            (app.DATA_DIR / 'connections.json').write_text(text, encoding='utf-8')
            self.assertIn('--window-size=1280,880', self.options(), text)


class SecondStartTests(helpers.TempData, unittest.TestCase):
    def test_the_window_that_is_open_is_named_and_shown(self):
        server = app.Server(('127.0.0.1', 0), app.Handler)
        server.presence = app.Presence(lambda: None)
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}'

        def report(**data):
            with urlopen(Request(url + '/api/presence', data=json.dumps({'client':'page', 'state':'open', **data}).encode(), headers={'X-Leaf-Token':app.TOKEN}), timeout=5) as answer:
                self.assertTrue(json.load(answer)['ok'])
        with mock.patch.object(app, '_server', server):
            app.write_instance()
        with mock.patch.object(app.hotkey, 'AVAILABLE', True), mock.patch.object(app.hotkey, 'show_window', create=True, side_effect=bool) as show:
            self.assertFalse(app.show_running(url, server.server_port), 'no window: the caller opens one')
            report(title='Leaf · 英文阅读', window=PLACE)
            self.assertTrue(app.show_running(url, server.server_port))
            report(title='A Book')
            self.assertTrue(app.show_running(url, server.server_port))
            self.assertEqual(show.call_args[0][0], ['A Book'])
            report(state='closed', title='A Book')
            self.assertFalse(app.show_running(url, server.server_port))
            self.assertFalse(app.show_running(url, 1), 'another port is another program')
        self.assertEqual(launch.window_place(app.DATA_DIR), (200, -12, 1100, 700, False))

    def test_an_icon_shows_the_open_window_and_opens_one_only_without(self):
        server = mock.Mock(server_port=5, presence=app.Presence(lambda: None))
        with mock.patch.object(app, '_server', server), mock.patch.object(app, 'open_app') as opened, \
                mock.patch.object(app.hotkey, 'AVAILABLE', True), mock.patch.object(app.hotkey, 'show_window', create=True, side_effect=bool) as show:
            app.open_leaf()
            opened.assert_called_once_with('http://127.0.0.1:5')
            server.presence.update('page', 'open', 'Leaf · 英文阅读')
            app.open_leaf()
            self.assertEqual((opened.call_count, show.call_args[0][0]), (1, ['Leaf · 英文阅读']))
            with mock.patch.object(app.hotkey, 'AVAILABLE', False):      # a Mac: the new window takes over from the old one
                app.open_leaf()
            self.assertEqual((opened.call_count, show.call_count), (2, 2))

    def test_both_icons_open_leaf_that_way(self):
        for module, there in (('menubar', 'MENU_BAR'), ('hotkey', 'AVAILABLE')):
            with mock.patch.object(app, '_desktop', None), mock.patch.object(app, '_server', mock.Mock(server_port=5)), \
                    mock.patch.object(app, 'MENU_BAR', there == 'MENU_BAR'), mock.patch.object(app.hotkey, 'AVAILABLE', True), \
                    mock.patch.object(app.hotkey, 'WINDOW_SIZE', (1, 1), create=True), \
                    mock.patch.object(getattr(app, module), 'Helper', create=True) as helper:
                app.desktop_helper()
                self.assertIs(helper.call_args[1]['open_leaf'], app.open_leaf, module)

    @unittest.skipUnless(sys.platform == 'win32', 'windows are looked for on Windows only')
    def test_a_title_nobody_has_shows_nothing(self):
        self.assertFalse(app.hotkey.show_window(['Leaf test: a window that does not exist']))


class LeftoverTests(unittest.TestCase):
    """Leaf.exe unpacks itself to a temporary folder; a killed program leaves it behind."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def folder(self, name, signed=True):
        folder = self.root / name
        (folder / 'web').mkdir(parents=True)
        (folder / 'web' / 'app.js').write_text('x', encoding='utf-8')
        if signed:
            launch.sign_folder(folder).close()
        return folder

    def test_only_folders_with_the_mark_go(self):
        mine, left, other = self.folder('_MEI1'), self.folder('_MEI2'), self.folder('_MEI3', signed=False)
        half, elsewhere = self.folder('_MEI4-leaf-old', signed=False), self.folder('Documents')
        launch.sweep_folders(mine)
        self.assertEqual([folder.exists() for folder in (mine, left, other, half, elsewhere)], [True, False, True, False, True])

    @unittest.skipUnless(sys.platform == 'win32', 'Leaf.exe is a Windows program')
    def test_a_folder_a_program_still_uses_stays_whole(self):
        mine, used = self.folder('_MEI1'), self.folder('_MEI2')
        with launch.sign_folder(used):               # what a running Leaf does
            launch.sweep_folders(mine)
            self.assertTrue((used / launch.SIGNED).is_file() and (used / 'web' / 'app.js').is_file())
        launch.sweep_folders(mine)
        self.assertFalse(used.exists())


class SnapshotTests(helpers.TempData, unittest.TestCase):
    def test_the_newest_ten_of_a_kind_are_kept_and_nothing_else_is_touched(self):
        helpers.collect('bank')
        folder = app.DATA_DIR / 'backups'
        folder.mkdir(exist_ok=True)
        others = ['before-import-of-mine.sqlite3', 'before-definitions-2026-11-29-r1-20261129T005446749755Z.sqlite3', 'daily-2026-01-01-20260101T000000000000Z.sqlite3',
                  *(f'before-restore-202601{day:02}T000000000000Z.sqlite3' for day in range(1, 13))]
        for name in others:
            (folder / name).write_bytes(b'x')
        made = [app.backup_learning_database('before-import').name for _ in range(13)]
        self.assertEqual(sorted(path.name for path in folder.iterdir()), sorted(others + made[-10:]))


class SearchTests(helpers.TempData, unittest.TestCase):
    def test_the_dictionaries_are_asked_once_for_a_word_without_a_curated_definition(self):
        app.known_as.cache_clear(); app.learned_as.cache_clear()
        helpers.collect('bank')
        with mock.patch.dict(app.CORE_DEFINITIONS, clear=True), mock.patch.object(app, 'lookup', wraps=app.lookup) as asked:
            app.known_as.cache_clear()
            first = app.library_page('银行')
            once = asked.call_count
            self.assertEqual(app.library_page('银行'), first)
        self.assertEqual([card['word'] for card in first['cards']], ['bank'])
        self.assertEqual(asked.call_count, once)


if __name__ == '__main__':
    unittest.main()
