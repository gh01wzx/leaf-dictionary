"""The learning data lives in Documents/tools data/Leaf; pre-1.6 user_data is copied there once."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import helpers  # also keeps every test away from the real data
import app
import paths


def make_collection(folder, words):
    folder.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(folder / 'learning.sqlite3') as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, word TEXT)')
        db.executemany('INSERT INTO cards(word) VALUES (?)', [(w,) for w in words])
    db.close()


def words_in(folder):
    with sqlite3.connect(folder / 'learning.sqlite3') as db:
        rows = [row[0] for row in db.execute('SELECT word FROM cards ORDER BY id')]
    db.close()
    return rows


class DataLocationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.legacy, self.target = self.root / 'user_data', self.root / 'tools data' / 'Leaf'

    def tearDown(self):
        self.temp.cleanup()

    def test_default_folder_is_documents_tools_data_leaf(self):
        self.assertEqual(paths.DEFAULT_DATA_DIR.parts[-3:], (paths.documents_folder().name, 'tools data', 'Leaf'))
        self.assertEqual(paths.LEGACY_DATA_DIR, paths.HOME / 'user_data')

    def test_legacy_data_is_copied_once_and_the_old_folder_is_kept(self):
        make_collection(self.legacy, ['contend', 'parching'])
        (self.legacy / 'backups').mkdir()
        (self.legacy / 'backups' / 'daily-2026-12-19-x.sqlite3').write_bytes(b'snapshot')
        (self.legacy / 'instance.json').write_text('{"port": 1}', encoding='utf-8')
        before = (self.legacy / 'learning.sqlite3').read_bytes()
        self.assertTrue(app.migrate_legacy_data(self.legacy, self.target))
        self.assertEqual(words_in(self.target), ['contend', 'parching'])
        self.assertEqual((self.target / 'backups' / 'daily-2026-12-19-x.sqlite3').read_bytes(), b'snapshot')
        self.assertFalse((self.target / 'instance.json').exists())
        self.assertFalse((self.target / 'learning.sqlite3.migrating').exists())
        self.assertEqual(words_in(self.legacy), ['contend', 'parching'])
        self.assertEqual((self.legacy / 'learning.sqlite3').read_bytes(), before)
        self.assertIn(str(self.target), (self.legacy / app.MOVED_NOTE).read_text(encoding='utf-8'))
        # A second launch finds the new collection and copies nothing again.
        make_collection(self.legacy, ['later'])
        self.assertFalse(app.migrate_legacy_data(self.legacy, self.target))
        self.assertEqual(words_in(self.target), ['contend', 'parching'])

    def test_existing_new_data_is_never_overwritten(self):
        make_collection(self.legacy, ['old'])
        make_collection(self.target, ['new'])
        self.assertFalse(app.migrate_legacy_data(self.legacy, self.target))
        self.assertEqual(words_in(self.target), ['new'])

    def test_an_interrupted_copy_is_redone(self):
        make_collection(self.legacy, ['field'])
        self.target.mkdir(parents=True)
        (self.target / 'backups').mkdir()
        self.assertTrue(app.migrate_legacy_data(self.legacy, self.target))
        self.assertEqual(words_in(self.target), ['field'])

    def test_nothing_to_move_on_a_fresh_install(self):
        self.assertFalse(app.migrate_legacy_data(self.legacy, self.target))
        self.assertFalse(self.target.exists())

    def test_initialize_moves_the_legacy_collection_into_the_default_folder(self):
        legacy, default = self.root / 'program' / 'user_data', self.root / 'Documents' / 'tools data' / 'Leaf'
        source = Path(tempfile.mkdtemp(dir=self.root))
        with patch.object(app, 'DATA_DIR', source):
            app.initialize()
            helpers.collect('contend')
        legacy.parent.mkdir(parents=True)
        source.rename(legacy)
        with patch.object(app, 'DATA_DIR', default), patch.object(app, 'DEFAULT_DATA_DIR', default), \
                patch.object(app, 'LEGACY_DATA_DIR', legacy):
            app.initialize()
            with app.connect() as db:
                self.assertEqual([r[0] for r in db.execute('SELECT word FROM cards')], ['contend'])
            self.assertIn(legacy / 'instance.json', app.running_instances())
        self.assertTrue((legacy / 'learning.sqlite3').exists())

    def test_an_explicit_data_dir_never_migrates(self):
        make_collection(self.legacy, ['old'])
        other = self.root / 'chosen'
        with patch.object(app, 'DATA_DIR', other), patch.object(app, 'LEGACY_DATA_DIR', self.legacy):
            app.initialize()
        self.assertFalse((self.legacy / app.MOVED_NOTE).exists())


if __name__ == '__main__':
    unittest.main()
