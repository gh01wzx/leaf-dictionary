"""Base forms, the curated-definitions workflow and window presence."""
from pathlib import Path
import json
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import helpers
import app  # noqa: E402  (helpers puts the project on sys.path)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import definitions  # noqa: E402


class BaseFormTests(helpers.TempData, unittest.TestCase):
    def test_inflections_derivations_and_phrases(self):
        cases = {
            'frenzies':('frenzy', 'inflection', True), 'went':('go', 'inflection', True),
            'ceded':('cede', 'inflection', True), 'purring':('purr', 'inflection', True),
            'ostentatiously':('ostentatious', 'derivation', True), 'gently':('gentle', 'derivation', True),
            'happiness':('happy', 'derivation', True), 'caught wind of':('catch wind of', 'phrase', True),
            'bore':('bear', 'inflection', False), 'running':('run', 'inflection', False),
        }
        for word, (base, kind, primary) in cases.items():
            found = app.base_form(word)
            self.assertEqual((found['word'], found['kind'], found['primary']), (base, kind, primary), word)

    def test_no_false_bases(self):
        for word in ('frenzy', 'run', 'scarcely', 'business', 'garment', 'dossier', 'felt hat', 'fasces', 'jagged', 'doldrums'):
            self.assertIsNone(app.base_form(word), word)

    def test_lookup_offers_base_and_can_collect_it(self):
        result = app.dictionary_explain({'query':'frenzies', 'context':'The crowd fell into frenzies.'})
        self.assertEqual(result['base_form']['word'], 'frenzy')
        self.assertIsNone(result['base_form']['saved_id'])
        saved = app.dictionary_explain({'query':'frenzy', 'context':'The crowd fell into frenzies.', 'save':True})['saved_card']
        self.assertEqual(saved['word'], 'frenzy')
        again = app.dictionary_explain({'query':'frenzies'})
        self.assertEqual(again['base_form']['saved_id'], saved['id'])


class DefinitionsToolTests(helpers.TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        folder = Path(self.temp.name) / 'defs'
        folder.mkdir()
        self.ledger, self.log = folder / 'core.json', folder / 'LOG.md'
        self.originals = definitions.LEDGER, definitions.LOG
        definitions.LEDGER, definitions.LOG = self.ledger, self.log
        self.addCleanup(lambda: setattr(definitions, 'LEDGER', self.originals[0]))
        self.addCleanup(lambda: setattr(definitions, 'LOG', self.originals[1]))

    def batch(self, text):
        path = Path(self.temp.name) / 'batch.txt'
        path.write_text(text, encoding='utf-8')
        return path

    def test_check_rejects_bad_format(self):
        _, problems = definitions.parse_batch(self.batch(
            'Frenzy|名词：狂乱\nbore|动词：使厌烦||【常用】名词：无聊的人\nwry|\nfoo 名词：x\n'))
        joined = '\n'.join(problems)
        for expected in ('小写', '第一行', '排在其他行前面', '还没有写释义', '缺少'):
            self.assertIn(expected, joined)

    def test_real_ledger_and_batches_are_well_formed(self):
        ledger = json.loads(definitions.ROOT.joinpath('definitions', 'core.json').read_text(encoding='utf-8'))
        self.assertGreater(len(ledger), 900)
        for word, entry in ledger.items():
            self.assertEqual(definitions.check_text(entry['text']), [], word)
        for path in definitions.ROOT.joinpath('definitions', 'batches').glob('*.txt'):
            self.assertEqual(definitions.parse_batch(path)[1], [], path.name)

    def test_convert_keeps_history_and_apply_respects_hand_edits(self):
        surface = helpers.collect('ostentatiously')['id']
        base = helpers.collect('ostentatious')['id']
        frenzies = helpers.collect('frenzies')['id']
        with app.connect() as db:
            for card_id in (surface, surface, frenzies):
                db.execute('INSERT INTO reviews(card_id,rating,created,log_json) VALUES(?,?,?,?)', (card_id, 3, app.now().isoformat(), '{}'))
        plan = Path(self.temp.name) / 'plan.json'
        plan.write_text(json.dumps({'convert':{'ostentatiously':'ostentatious', 'frenzies':'frenzy'}}), encoding='utf-8')
        definitions.main(['convert', str(plan), '--data-dir', str(app.DATA_DIR)])
        with app.connect() as db:
            words = {r[0]:r[1] for r in db.execute('SELECT word,id FROM cards')}
            self.assertEqual(set(words), {'ostentatious', 'frenzy'})
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0], 3, 'no review history is lost')
            self.assertEqual(words['ostentatious'], surface, 'the card with more reviews is kept')
            self.assertNotIn(base, words.values())
        definitions.main(['apply', str(self.batch('ostentatious|【常用】形容词：炫耀的||副词：ostentatiously 炫耀地（加 -ly）\n'
            'frenzy|【常用】名词：狂乱\nwhim|【常用】名词：一时的兴致\n')), '--data-dir', str(app.DATA_DIR)])
        ledger = json.loads(self.ledger.read_text(encoding='utf-8'))
        self.assertEqual(set(ledger), {'ostentatious', 'frenzy', 'whim'})
        loaded = patch.dict(app.CORE_DEFINITIONS, {word:entry['text'] for word, entry in ledger.items()})
        loaded.start()
        self.addCleanup(loaded.stop)
        self.assertIn('frenzy', app.dictionary_explain({'query':'frenzy'})['explanation']['core_meaning'] + 'frenzy')
        self.assertEqual(app.dictionary_explain({'query':'frenzy'})['explanation']['core_meaning'], '【常用】名词：狂乱')
        # A later hand edit in the app survives the next batch unless --force.
        app.edit_definition({'word':'frenzy', 'meaning':'我自己的理解', 'expected':app.dictionary_explain({'query':'frenzy'})['explanation']['custom_updated']})
        definitions.main(['apply', str(self.batch('frenzy|【常用】名词：狂乱；一阵狂热\n')), '--data-dir', str(app.DATA_DIR)])
        self.assertEqual(app.dictionary_explain({'query':'frenzy'})['explanation']['core_meaning'], '我自己的理解')
        definitions.main(['apply', str(self.batch('frenzy|【常用】名词：狂乱；一阵狂热\n')), '--force', '--data-dir', str(app.DATA_DIR)])
        app.CORE_DEFINITIONS['frenzy'] = json.loads(self.ledger.read_text(encoding='utf-8'))['frenzy']['text']
        self.assertEqual(app.dictionary_explain({'query':'frenzy'})['explanation']['core_meaning'], '【常用】名词：狂乱；一阵狂热')
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM definition_overrides').fetchone()[0], 0)
        self.assertIn('2026', self.log.read_text(encoding='utf-8'))
        backups = list((app.DATA_DIR / 'backups').iterdir())
        self.assertGreaterEqual(len(backups), 3, 'convert and every apply back up first')


class PresenceTests(unittest.TestCase):
    def test_last_window_closing_stops_but_a_reload_does_not(self):
        stopped = threading.Event()
        original = app.Presence.GRACE
        app.Presence.GRACE = 0.3
        self.addCleanup(lambda: setattr(app.Presence, 'GRACE', original))
        presence = app.Presence(stopped.set)
        presence.update('a', 'open')
        presence.update('a', 'closed')
        presence.update('b', 'open')          # reload within the grace period
        self.assertFalse(stopped.wait(0.6))
        presence.update('c', 'open')
        presence.update('b', 'closed')
        self.assertFalse(stopped.wait(0.6), 'another window is still open')
        presence.update('c', 'closed')
        self.assertTrue(stopped.wait(2))

    def test_health_reports_build_for_handover(self):
        server = app.Server(('127.0.0.1', 0), app.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'
            found = app.probe(base)
            self.assertEqual((found['app'], found['build']), (app.APP_ID, app.BUILD_ID))
            import urllib.request
            with urllib.request.urlopen(base + '/app.js?v=' + app.BUILD_ID) as response:
                self.assertIn('immutable', response.headers['Cache-Control'], 'versioned assets are cached')
            with urllib.request.urlopen(base + '/') as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertIn(app.BUILD_ID, response.read().decode())
        finally:
            server.shutdown(); server.server_close(); thread.join()


if __name__ == '__main__':
    unittest.main()
