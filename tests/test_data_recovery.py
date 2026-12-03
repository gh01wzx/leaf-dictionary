from datetime import timedelta
import gzip
import json
import sqlite3
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import helpers
import app


def populate_history(db, cards, days):
    current = app.now()
    created = (current - timedelta(days=days + 1)).isoformat()
    for index in range(1, cards + 1):
        state = app.Card(card_id=index, due=current)
        db.execute('''INSERT INTO cards(id,word,sense_key,meaning,card_json,due,created,updated)
            VALUES(?,?,?,?,?,?,?,?)''',
            (index, f'auditleaf{index}', f'audit:{index}', '测试释义', state.to_json(), current.isoformat(), created, created))
        for age in range(days, 0, -1):
            moment = (current - timedelta(days=age)).isoformat()
            log = json.dumps({'card_id':index, 'review_datetime':moment, 'rating':3, 'review_duration':1234,
                              'fixture':'simulated-review'})
            db.execute('''INSERT INTO reviews(card_id,rating,created,mode,log_json,prev_card_json,prev_due)
                VALUES(?,?,?,'recognize',?,?,?)''', (index, 3, moment, log, state.to_json(), current.isoformat()))


class DataRecoveryTests(helpers.TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        server = app.Server(('127.0.0.1', 0), app.Handler)
        self.base = f'http://127.0.0.1:{server.server_port}/api/'
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval':0.02}, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)

    def tearDown(self):
        for handler in app.request_logger(app.DATA_DIR).handlers:
            handler.close()
        app.request_logger.cache_clear()
        super().tearDown()

    def request(self, path, data=None, *, compressed=False):
        raw = json.dumps(data).encode() if isinstance(data, dict) else data
        with urlopen(Request(self.base + path, data=raw, headers={'X-Leaf-Token':app.TOKEN}), timeout=30) as response:
            return response.read() if compressed else json.load(response)

    def test_trash_preserves_schedule_history_and_rejects_stale_question(self):
        saved = helpers.collect('run', 'I run each day.')
        old = app.review_next()['card']
        app.rate({'id':saved['id'], 'rating':1, 'version':old['card_json']})
        question = app.review_next()['card']
        before = helpers.full_row(saved['id'])
        self.request('delete', {'id':saved['id']})
        self.assertEqual(app.stats()['total'], 0)
        self.assertEqual(app.stats()['goal']['done'], 1)
        self.assertEqual(app.library_page(status='trash')['total'], 1)
        self.assertIsNone(app.review_next()['card'])
        self.assertFalse(app.dictionary_explain({'query':'run'})['saved_card'])
        self.request('restore', {'id':saved['id']})
        self.assertEqual(app.library_page(status='trash')['total'], 0)
        with self.assertRaises(app.ReviewConflict):
            app.rate({'id':saved['id'], 'rating':3, 'version':question['card_json'], 'state_version':question['state_version']})
        after = helpers.full_row(saved['id'])
        self.assertEqual((after['due'], after['card_json']), (before['due'], before['card_json']))
        self.assertEqual(len(app.card_detail(saved['id'])['history']), 1)
        self.request('delete', {'id':saved['id']})
        result = app.dictionary_explain({'query':'run', 'save':True})
        self.assertTrue(result['restored'])
        self.assertEqual(result['saved_card']['id'], saved['id'])

    def test_schema_backup_and_repeat_start(self):
        saved = helpers.collect('bank', 'We sat on the bank.')
        app.rate({'id':saved['id'], 'rating':3, 'version':saved['card_json']})
        before = app.export_backup()
        with app.connect() as db:
            db.execute('PRAGMA user_version=0')
            db.execute('ALTER TABLE cards DROP COLUMN deleted_at')
            db.execute('ALTER TABLE cards DROP COLUMN state_version')
            db.execute('ALTER TABLE reviews DROP COLUMN archived')
        app.initialize()
        app.initialize()
        snapshots = list((app.DATA_DIR / 'backups').glob('before-schema-upgrade-*.sqlite3'))
        self.assertEqual(len(snapshots), 1)
        with sqlite3.connect(snapshots[0], factory=app.ClosingConnection) as snapshot:
            self.assertEqual(snapshot.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        after = app.export_backup()
        for key in ('encounters', 'reviews', 'definition_overrides'):
            self.assertEqual(before[key], after[key])
        for key in ('due', 'card_json', 'meaning'):
            self.assertEqual(before['cards'][0][key], after['cards'][0][key])

    def test_failed_daily_backup_keeps_rating_unwritten(self):
        saved = helpers.collect('bank')
        before = helpers.full_row(saved['id'])
        with patch('app.backup_learning_database', side_effect=OSError('private sentinel')):
            with self.assertRaises(HTTPError) as failure:
                self.request('rate', {'id':saved['id'], 'rating':3, 'version':saved['card_json']})
        self.assertEqual(failure.exception.code, 503)
        with failure.exception as response:
            error = json.load(response)
        self.assertEqual(error['code'], 'backup_failed')
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0], 0)
        self.assertEqual(before, helpers.full_row(saved['id']))
        log = (app.DATA_DIR / 'logs' / 'requests.log').read_text(encoding='utf-8')
        self.assertIn(error['request_id'], log)
        self.assertNotIn('private sentinel', log)

    def test_interrupted_upgrade_leaves_a_usable_previous_snapshot(self):
        saved = helpers.collect('bank')
        with app.connect() as db:
            db.execute('PRAGMA user_version=2')
            db.execute('ALTER TABLE definition_overrides DROP COLUMN origin')
        with patch('app.learning.initialize',side_effect=sqlite3.DatabaseError('interrupted')):
            with self.assertRaises(sqlite3.DatabaseError):
                app.initialize()
        with app.connect() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],2)
            self.assertNotIn('origin',{row['name'] for row in db.execute('PRAGMA table_info(definition_overrides)')})
        snapshot = next((app.DATA_DIR/'backups').glob('before-schema-upgrade-*.sqlite3'))
        with sqlite3.connect(snapshot,factory=app.ClosingConnection) as db:
            self.assertEqual(db.execute('SELECT card_json FROM cards WHERE id=?',(saved['id'],)).fetchone()[0],saved['card_json'])
        app.initialize()
        self.assertEqual(app.library()[0]['id'],saved['id'])

    def test_large_legacy_upload_and_compressed_restore(self):
        app.update_settings({'daily_goal':73, 'retention':0.95, 'typing':False})
        with app.connect() as db:
            populate_history(db, 1000, 30)
        payload = app.export_backup()
        raw = json.dumps(payload, ensure_ascii=False).encode()
        self.assertGreater(len(raw), 16_500_000)
        preview = self.request('import-file', raw)
        self.assertEqual((preview['cards'], preview['reviews']), (1000, 30_000))
        compressed = self.request('export?format=leafbackup', compressed=True)
        self.assertEqual(json.loads(gzip.decompress(compressed))['version'], 2)
        self.request('apply-backup', {'token':preview['token'], 'restore':False})
        app.update_settings({'daily_goal':30, 'retention':0.90, 'typing':True})
        with app.connect() as db:
            db.execute('DELETE FROM cards')
        preview = self.request('import-file', compressed)
        self.assertEqual(preview['changed_settings'], 3)
        result = self.request('apply-backup', {'token':preview['token'], 'restore':True})
        self.assertEqual(result['imported'], 1000)
        restored = app.export_backup(2)
        original = json.loads(gzip.decompress(compressed))
        for table in (*app.BACKUP_TABLES, 'settings'):
            self.assertEqual(restored[table], original[table])

    def test_bad_or_stale_backup_is_rejected(self):
        helpers.collect('bank')
        question = app.review_next()['card']
        raw = self.request('export?format=leafbackup', compressed=True)
        preview = self.request('import-file', raw)
        helpers.collect('field')
        with self.assertRaises(HTTPError) as failure:
            self.request('apply-backup', {'token':preview['token'], 'restore':True})
        self.assertEqual(failure.exception.code, 409)
        failure.exception.close()
        bad = json.loads(gzip.decompress(raw))
        bad['encounters'] = [{'id':1, 'card_id':999, 'context':'broken', 'source':'', 'created':app.now().isoformat()}]
        for invalid in (gzip.compress(json.dumps(bad).encode()), raw[:-10], b'{"broken":NaN}'):
            with self.assertRaises(HTTPError) as failure:
                self.request('import-file', invalid)
            self.assertEqual(failure.exception.code, 400)
            failure.exception.close()
        self.assertEqual(app.stats()['total'], 2)
        preview = self.request('import-file', raw)
        self.request('apply-backup', {'token':preview['token'], 'restore':True})
        self.assertEqual(app.stats()['total'], 1)
        with self.assertRaises(app.ReviewConflict):
            app.rate({'id':question['id'], 'rating':3, 'version':question['card_json'], 'collection_epoch':question['collection_epoch']})

    def test_lookup_lists_and_search_agree_on_curated_and_personal_meaning(self):
        with patch.dict(app.CORE_DEFINITIONS, {'run':'【常用】动词：用完（run out）'}):
            saved = helpers.collect('run')
            expected = app.dictionary_explain({'query':'run'})['explanation']['core_meaning']
            page = app.library_page(q='用完')
            self.assertEqual(page['total'], 1)
            self.assertEqual(page['cards'][0]['meaning'], expected)
            self.assertEqual(app.stats()['recent'][0]['meaning'], expected)
            self.assertEqual(app.review_next()['card']['meaning'], expected)
            self.assertIn('用完', app.suggest('run')[0]['gloss'])
            edited = app.edit_definition({'word':'run', 'meaning':'我的释义', 'expected':''})
            self.assertEqual(app.library_page(q='用完')['total'], 0)
            self.assertEqual(app.library_page(q='我的释义')['cards'][0]['id'], saved['id'])
            self.assertEqual(app.dictionary_explain({'query':'run'})['explanation']['definition_origin'], 'personal')
            app.edit_definition({'word':'run', 'meaning':None, 'expected':edited['updated']})
            self.assertEqual(app.library_page(q='用完')['total'], 1)

    def test_merge_preserves_local_state_and_keeps_external_history_once(self):
        saved = helpers.collect('bank')
        app.rate({'id':saved['id'], 'rating':3, 'version':saved['card_json']})
        before = helpers.full_row(saved['id'])
        payload = app.export_backup(2)
        payload['settings']['daily_goal'] = 73
        external = dict(payload['reviews'][0], id=99, rating=1,
                        created=(app.now() - timedelta(days=1)).isoformat())
        payload['reviews'] = [external]
        raw = gzip.compress(json.dumps(payload).encode())
        for _ in range(2):
            preview = self.request('import-file', raw)
            self.request('apply-backup', {'token':preview['token'], 'restore':False})
        self.assertEqual(helpers.full_row(saved['id']), before)
        self.assertEqual(app.get_settings()['daily_goal'], 30)
        self.assertEqual([row['archived'] for row in app.card_detail(saved['id'])['history']], [1, 0])
        self.assertEqual(app.card_detail(saved['id'])['card']['progress']['reviews'], 1)
