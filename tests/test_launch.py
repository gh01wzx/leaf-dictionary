"""Leaf's window: where it opens, what is remembered, and a second start that finds the first window."""
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import subprocess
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
        connections.change(app.DATA_DIR, window=PLACE)            # from a window before 2.6, which the browser finds no more
        self.assertIn('--window-size=1100,700', self.options())
        self.assertIn('--window-position=200,-12', self.options())
        connections.change(app.DATA_DIR, window={**PLACE, 'max':True})
        with mock.patch.object(launch, 'work_area', return_value=(0, 0, 2560, 1400)):
            self.assertIn('--window-size=2560,1400', self.options())
        self.assertIn('--window-size=460,660', self.options((460, 660)), 'the small window has its own size')

    def test_a_browser_that_knows_the_place_is_not_told_one(self):
        """It would keep it as long as it runs: for the owner's own windows, and for Leaf's after it was moved."""
        connections.change(app.DATA_DIR, window=PLACE)
        launch.remember_window(app.DATA_DIR, PLACE)               # the same place, but now the browser has it, too
        self.assertFalse([part for part in self.options() if part.startswith('--window-')])
        self.assertIn('--window-size=460,660', self.options((460, 660)))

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


class NameTests(helpers.TempData, unittest.TestCase):
    """A browser remembers the place of a window by its address, but never finds one with dots again."""

    def test_the_window_is_opened_by_a_name_and_the_page_has_one_address(self):
        with mock.patch.object(launch.subprocess, 'Popen') as started, mock.patch.object(launch.Path, 'exists', return_value=True):
            launch.open_app('http://127.0.0.1:49183/capture', (460, 660))
        self.assertIn('--app=http://localhost:49183/capture', started.call_args[0][0])
        server = app.Server(('127.0.0.1', 0), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_port

        def get(path, name):
            line = HTTPConnection('127.0.0.1', port, timeout=5)
            self.addCleanup(line.close)
            line.request('GET', path, headers={'Host':f'{name}:{port}'})
            answer = line.getresponse()
            return answer.status, answer.headers['Location']
        for path in ('/', '/capture', '/install?in=edge', '/?book=5'):
            self.assertEqual(get(path, 'localhost'), (302, f'http://127.0.0.1:{port}{path}'))
            self.assertEqual(get(path, '127.0.0.1'), (200, None))
        self.assertEqual(get('/api/health', 'localhost'), (200, None))
        self.assertEqual(get('/', 'example.com')[0], 403)


class SecondStartTests(helpers.TempData, unittest.TestCase):
    def test_the_window_that_is_open_is_named_and_shown(self):
        server = app.Server(('127.0.0.1', 0), app.Handler)
        server.presence = app.Presence(lambda: None)
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url, files = f'http://127.0.0.1:{server.server_port}', [app.instance_file()]

        def report(**data):
            with urlopen(Request(url + '/api/presence', data=json.dumps({'client':'page', 'state':'open', **data}).encode(), headers={'X-Leaf-Token':app.TOKEN}), timeout=5) as answer:
                self.assertTrue(json.load(answer)['ok'])
        with mock.patch.object(app, '_server', server):
            app.write_instance()
        with mock.patch.object(app.hotkey, 'AVAILABLE', True), mock.patch.object(app.hotkey, 'show_window', create=True, side_effect=bool) as show:
            self.assertFalse(launch.show_running(server.server_port, files), 'no window: the caller opens one')
            report(title='Leaf · 英文阅读', window=PLACE)
            self.assertTrue(launch.show_running(server.server_port, files))
            report(title='A Book')
            self.assertTrue(launch.show_running(server.server_port, files))
            self.assertEqual(show.call_args[0][0], ['A Book'])
            report(state='closed', title='A Book')
            self.assertFalse(launch.show_running(server.server_port, files))
            self.assertFalse(launch.show_running(1, files), 'another port is another program')
        self.assertEqual(launch.window_place(app.DATA_DIR), (200, -12, 1100, 700, False))

    def start_again(self, server, *changes):
        """A second ordinary start, as a program of its own. Answers its exit code, the windows it opened and the modules it loaded."""
        script = ("import json,runpy,sys\nsys.path.insert(0,sys.argv[1])\nimport launch,hotkey\nopened=[]\n"
                  "launch.open_app=opened.append\nhotkey.show_window=lambda titles: bool(titles)\n" + '\n'.join(changes) +
                  "\nprogram=sys.argv[1]; sys.argv=['app.py',*sys.argv[2:]]\n"
                  "try: runpy.run_path(program+'/app.py',run_name='__main__')\n"
                  "except SystemExit as end: print(json.dumps([end.code, opened, sorted(set(sys.modules) & {'sqlite3','http.server','fsrs','books'})]))")
        folder = Path(app.__file__).resolve().parent
        result = subprocess.run([sys.executable, '-c', script, str(folder), '--port', str(server.server_port), '--data-dir', str(app.DATA_DIR)],
                                capture_output=True, text=True, timeout=60)
        self.assertTrue(result.stdout, result.stderr)
        return json.loads(result.stdout)

    def test_a_second_start_is_over_before_anything_slow_is_loaded(self):
        server = app.Server(('127.0.0.1', 0), app.Handler)
        server.presence = app.Presence(lambda: None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with mock.patch.object(app, '_server', server):
            app.write_instance()
        url = f'http://127.0.0.1:{server.server_port}'
        self.assertEqual(self.start_again(server), [None, [url], []], 'no window yet: it opens one')
        if app.hotkey.AVAILABLE:
            server.presence.update('page', 'open', 'Leaf')
            self.assertEqual(self.start_again(server), [None, [], []], 'the window that is open comes forward')
        # Another build: the way through main(), which replaces the older one. It is stopped here where it would do so.
        code, opened, loaded = self.start_again(server, "launch.program_mark=lambda: 'other'", "launch.show_running=lambda *_: sys.exit(7)",
                                                "import urllib.request; urllib.request.urlopen=lambda *a, **k: sys.exit(8)")
        self.assertEqual((code, opened), (8, []))
        self.assertIn('books', loaded)

    def test_a_stranger_on_the_port_is_not_taken_for_leaf(self):
        for answer in (b'', b'HTTP/1.0 200 OK\r\n\r\n[]', b'HTTP/1.0 200 OK\r\n\r\n{"app": "other", "build": "1"}', b'HTTP/1.0 404 No\r\n\r\n{}', b'\xff' * 40):
            with socket.create_server(('127.0.0.1', 0)) as other, mock.patch.object(launch, 'open_app') as opened:
                def reply():
                    line = other.accept()[0]
                    with line:
                        line.recv(4096)
                        line.sendall(answer)
                threading.Thread(target=reply, daemon=True).start()
                self.assertFalse(launch.hand_over(other.getsockname()[1], app.DATA_DIR), answer)
                self.assertFalse(opened.called)

    def test_only_a_start_without_other_options_opens_the_window_at_once(self):
        self.assertEqual(launch.ordinary([]), (launch.PORT, launch.DEFAULT_DATA_DIR))
        self.assertEqual(launch.ordinary(['-psn_0_1']), (launch.PORT, launch.DEFAULT_DATA_DIR))
        self.assertEqual(launch.ordinary(['--port', '5', '--data-dir', str(app.DATA_DIR)]), (5, app.DATA_DIR.resolve()))
        for arguments in (['--no-browser'], ['--login'], ['--help'], ['--port', 'x'], ['--port'], ['chrome-extension://a/']):
            self.assertIsNone(launch.ordinary(arguments), arguments)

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
    """The files of earlier builds of Leaf.exe, beside it or, before 2.6, in the temporary folder."""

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
        mine, left, other = self.folder('program-1'), self.folder('program-2'), self.folder('program-3', signed=False)
        half, elsewhere = self.folder('program-4-leaf-old', signed=False), self.folder('Documents')
        launch.sweep_folders(mine, self.root.glob('program-*'))
        self.assertEqual([folder.exists() for folder in (mine, left, other, half, elsewhere)], [True, False, True, False, True])

    @unittest.skipUnless(sys.platform == 'win32', 'Leaf.exe is a Windows program')
    def test_a_folder_a_program_still_uses_stays_whole(self):
        mine, used = self.folder('program-1'), self.folder('program-2')
        with launch.sign_folder(used):               # what a running Leaf does
            launch.sweep_folders(mine, self.root.glob('program-*'))
            self.assertTrue((used / launch.SIGNED).is_file() and (used / 'web' / 'app.js').is_file())
        launch.sweep_folders(mine, self.root.glob('program-*'))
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
