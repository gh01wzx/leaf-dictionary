"""When the collection is empty, damaged, locked or newer: nothing is lost silently, and the message helps."""
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import helpers
import app
import trouble


class StartTests(helpers.TempData, unittest.TestCase):
    def damage(self, content):
        helpers.collect('bank')
        backup = app.backup_learning_database('daily-2026-12-29')
        for name in ('learning.sqlite3-wal', 'learning.sqlite3-shm'):
            (app.DATA_DIR / name).unlink(missing_ok=True)
        if content is None:
            (app.DATA_DIR / 'learning.sqlite3').unlink()
        else:
            (app.DATA_DIR / 'learning.sqlite3').write_bytes(content)
        return backup

    def failure(self):
        with self.assertRaises(Exception) as caught:
            app.initialize()
        return trouble.explain(caught.exception, app.DATA_DIR)

    def test_an_empty_or_missing_collection_with_backups_is_not_replaced_by_a_new_one(self):
        for content in (b'', None):
            with self.subTest(content=content):
                backup = self.damage(content)
                title, steps = self.failure()
                self.assertIn('备份', title + ''.join(steps))
                self.assertIn(str(backup), ''.join(steps))
                file = app.DATA_DIR / 'learning.sqlite3'
                self.assertFalse(file.exists() and file.stat().st_size, 'no new collection was made')
                # The steps lead back to the words.
                file.write_bytes(backup.read_bytes())
                app.initialize()
                self.assertEqual(app.stats()['total'], 1)

    def test_a_damaged_collection_is_named_and_left_as_it_is(self):
        backup = self.damage(b'not a database at all ' * 400)
        before = (app.DATA_DIR / 'learning.sqlite3').read_bytes()
        title, steps = self.failure()
        self.assertIn('损坏', title)
        self.assertIn(str(backup), ''.join(steps))
        self.assertIn('learning.sqlite3-wal', ''.join(steps))
        self.assertEqual((app.DATA_DIR / 'learning.sqlite3').read_bytes(), before)

    def test_the_newest_usable_backup_is_named(self):
        backup = self.damage(b'')
        (app.DATA_DIR / 'backups' / 'daily-2026-12-30-broken.sqlite3').write_bytes(b'broken')
        self.assertEqual(trouble.newest_backup(app.DATA_DIR)[0], backup)

    def test_a_first_start_still_makes_a_new_collection(self):
        (app.DATA_DIR / 'learning.sqlite3').unlink()
        for name in ('learning.sqlite3-wal', 'learning.sqlite3-shm'):
            (app.DATA_DIR / name).unlink(missing_ok=True)
        app.initialize()
        self.assertEqual(app.stats()['total'], 0)

    def test_a_collection_from_a_newer_leaf_says_so(self):
        with app.connect() as db:
            db.execute(f'PRAGMA user_version={app.SCHEMA_VERSION + 1}')
        title, steps = self.failure()
        self.assertIn('较新的 Leaf', title)
        self.assertNotIn('损坏', title + ''.join(steps))

    def test_every_cause_has_its_own_words(self):
        for error, words in ((sqlite3.OperationalError('attempt to write a readonly database'), '不能写入'),
                             (PermissionError(13, 'denied'), '不能写入'), (sqlite3.OperationalError('database is locked'), '另一个程序'),
                             (sqlite3.OperationalError('database or disk is full'), '磁盘'), (OSError(28, 'no space'), '磁盘'),
                             (sqlite3.DatabaseError('database disk image is malformed'), '损坏'), (KeyError('x'), '没有启动成功')):
            with self.subTest(error=error):
                title, steps = trouble.explain(error, app.DATA_DIR)
                self.assertIn(words, title)
                self.assertTrue(steps)

    def test_the_window_shows_the_explanation(self):
        server = app.Server(('127.0.0.1', 0), app.Handler)
        server.told, server.trouble = threading.Event(), trouble.page('学习数据已损坏', ['先看 <这里>', '再做那个'])
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval':0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        with urlopen(base + '/', timeout=5) as answer:
            page = answer.read().decode()
        self.assertIn('学习数据已损坏', page)
        self.assertIn('先看 &lt;这里&gt;', page)
        self.assertNotIn('leaf-token', page)
        with urlopen(base + '/style.css', timeout=5) as answer:
            self.assertEqual(answer.status, 200)
        for path, data in (('/api/stats', None), ('/api/settings', b'{}')):
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(base + path, data=data, headers={'X-Leaf-Token':app.TOKEN}), timeout=5)
            self.assertEqual(caught.exception.code, 503)

    def test_an_ordinary_launch_with_damaged_data_explains_itself_in_its_window(self):
        """The window is opened before the data is read. It must not be left with the browser's error page."""
        backup = self.damage(b'not a database at all ' * 400)
        with socket.socket() as free:
            free.bind(('127.0.0.1', 0))
            port = free.getsockname()[1]
        script = ("import runpy,sys\nfrom pathlib import Path\nsys.path.insert(0,sys.argv[1])\nimport launch,paths\n"
                  "launch.PORT=int(sys.argv[3]); launch.open_app=lambda url: None\n"
                  "paths.DEFAULT_DATA_DIR=Path(sys.argv[2]); paths.LEGACY_DATA_DIR=Path(sys.argv[2])/'none'\n"
                  "program=sys.argv[1]; sys.argv=['app.py']; runpy.run_path(program+'/app.py',run_name='__main__')")
        root = Path(app.__file__).resolve().parent
        child = subprocess.Popen([sys.executable, '-c', script, str(root), str(app.DATA_DIR), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(child.kill)
        for _ in range(100):
            try:
                with urlopen(f'http://127.0.0.1:{port}/', timeout=20) as answer:
                    page = answer.read().decode()
                break
            except OSError:
                threading.Event().wait(.1)
        self.assertIn('学习数据文件已损坏', page)
        self.assertIn(backup.name, page)
        self.assertEqual(child.wait(20), 1)
        self.assertTrue((app.DATA_DIR / 'leaf-error.log').is_file())


class RunningTests(helpers.TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        server = app.Server(('127.0.0.1', 0), app.Handler)
        self.base = f'http://127.0.0.1:{server.server_port}/api/'
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval':0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def tearDown(self):
        for handler in app.request_logger(app.DATA_DIR).handlers:
            handler.close()
        app.request_logger.cache_clear()
        super().tearDown()

    def refused(self, path, data=None):
        with self.assertRaises(HTTPError) as caught:
            urlopen(Request(self.base + path, data=data, headers={'X-Leaf-Token':app.TOKEN}), timeout=30)
        return caught.exception.code, json.loads(caught.exception.read())

    def test_a_locked_collection_answers_soon_and_says_nothing_was_saved(self):
        with mock.patch.object(app, 'LOCK_WAIT', .2), sqlite3.connect(app.DATA_DIR / 'write-lock.sqlite3', factory=app.ClosingConnection) as other:
            other.execute('BEGIN EXCLUSIVE')
            code, answer = self.refused('settings', b'{"daily_goal": 40}')
        self.assertEqual((code, answer['code']), (503, 'busy'))
        self.assertIn('另一个程序', answer['error'])
        self.assertIn('没有保存', answer['error'])
        self.assertLessEqual(app.LOCK_WAIT, 10)

    def test_a_full_disk_and_a_damaged_collection_are_told_apart(self):
        for text, code, words in (('database or disk is full', 'disk_full', '磁盘'), ('database disk image is malformed', 'damaged', '损坏')):
            with mock.patch('app.update_settings', side_effect=sqlite3.OperationalError(text) if 'full' in text else sqlite3.DatabaseError(text)):
                status, answer = self.refused('settings', b'{}')
            self.assertEqual((status, answer['code']), (503, code))
            self.assertIn(words, answer['error'])

    def test_an_empty_file_is_called_empty(self):
        for path in ('book-import?name=a.epub', 'import-file'):
            code, answer = self.refused(path, b'')
            self.assertEqual(code, 400)
            self.assertIn('空的', answer['error'])


class SleepTests(unittest.TestCase):
    def test_a_computer_that_slept_finds_its_window_still_open(self):
        """The watcher may wake before the page has reported again; hours asleep are not hours without a page."""
        clock, waits, stopped = [1000.0], threading.Semaphore(0), threading.Event()
        class Pause:
            def wait(self, seconds):
                waits.acquire(timeout=5)
        with mock.patch.object(app, 'monotonic', lambda: clock[0]), mock.patch.object(app.Presence, 'pause', Pause().wait):
            presence = app.Presence(stopped.set)
            presence.update('page', 'open')
            clock[0] += 30; waits.release()
            clock[0] += 8 * 3600; waits.release()           # asleep over night
            self.assertFalse(stopped.wait(.3))
            self.assertEqual(list(presence.clients), ['page'])
            # A window that really vanished is still noticed.
            for _ in range(app.Presence.STALE // 30 + 2):
                clock[0] += 30; waits.release()
                for _ in range(500):
                    if not waits._value or stopped.is_set():
                        break
                    threading.Event().wait(.001)
            self.assertTrue(stopped.wait(2))


if __name__ == '__main__':
    unittest.main()
