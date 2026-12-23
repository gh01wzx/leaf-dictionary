"""Gists must add something the sense list does not say (definitions/GIST-REPAIR.md)."""
from collections import Counter
import contextlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

import helpers  # noqa: F401  (keeps every test away from the real data)
import app

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import definitions  # noqa: E402

LEDGER = {
    'befriend': {'text': '【常用】动词：与…交朋友；友善对待', 'batch': 't'},
    'oblige': {'text': '【常用】动词：迫使，使不得不\n动词：帮忙，施恩于', 'batch': 't'},
    'endocrinologist': {'text': '【常用】名词：内分泌科医生，内分泌学家', 'batch': 't'},
    'peer': {'text': '【常用】名词：同龄人，同辈\n动词：凝视，费力地看', 'batch': 't'},
}
TIERS = {'befriend': {'tier': 'B'}, 'oblige': {'tier': 'B'}, 'endocrinologist': {'tier': 'E'}, 'peer': {'tier': 'B', 'multi': 1}}
GOOD = '词根意思是“捆住”：被法律、规矩或情理捆住，就是不得不（be obliged to）；你帮了别人，对方就欠你人情，所以也指帮忙、成全。'


class GistQualityTests(unittest.TestCase):
    def check(self, lines):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(definitions, 'load_ledger', return_value=LEDGER), \
                patch.object(definitions, 'load_tiers', return_value=TIERS), \
                patch.object(definitions, 'INBOX', Path(folder)), \
                patch.object(definitions, 'REPAIR_INBOX', Path(folder) / 'gist-repair'):
            batch = Path(folder) / 'batch.txt'
            batch.write_text('# header\n' + '\n'.join(lines) + '\n', encoding='utf-8')
            result = definitions.parse_gists(batch)
            flags = Path(folder) / 'core-flags.txt'
            return result + (flags.read_text(encoding='utf-8') if flags.exists() else '',)

    def test_a_gist_that_restates_the_sense_list_is_refused(self):
        entries, problems, _, _ = self.check(['befriend|与……交朋友。', f'oblige|{GOOD}'])
        self.assertEqual(list(entries), ['befriend', 'oblige'])
        self.assertTrue(any(p.startswith('befriend') for p in problems))
        self.assertFalse(any(p.startswith('oblige') for p in problems))

    def test_only_low_tiers_may_be_hidden(self):
        _, problems, _, _ = self.check(['endocrinologist|-', 'befriend|-'])
        self.assertEqual([p.split('：')[0] for p in problems], ['befriend'])

    def test_sense_list_flags_are_collected(self):
        text = '名词核心是“同一层级的人”——同龄人、同行、平级的贵族；动词是眯着眼、探着头费力地看，比 look 更吃力。'
        _, problems, warnings, flags = self.check([f'peer|{text}', '!peer 缺“贵族”义项'])
        self.assertEqual((problems, warnings), ([], []))
        self.assertIn('peer 缺“贵族”义项', flags)

    def test_the_same_source_filler_is_refused(self):
        self.assertTrue(definitions.gist_problems('oblige', '同一个来源，' + GOOD, LEDGER['oblige']['text'], 'B'))

    def test_calibration_baseline_examples(self):
        self.assertEqual(definitions.gist_problems('oblige', GOOD, LEDGER['oblige']['text'], 'B'), [])
        self.assertTrue(definitions.gist_problems('befriend', '与……交朋友。', LEDGER['befriend']['text'], 'B'))

    def test_hidden_gists_never_reach_the_app(self):
        self.assertNotIn('-', app.GISTS.values())


LONG = '【常用】名词：' + '很长的释义' * 24          # more than the 80 characters the old chunk files kept
WORDS = {f'word{i:03d}': f'【常用】名词：东西{i}\n动词：做事{i}' for i in range(12)} | {'word000': LONG + '\n动词：做事'}
OLD, NEW = '旧句子{}，来自拉丁语。', '一根绳子把两头连起来：绑东西是系，绑住人是约束，比分绑在一起就是打平，第{}种。'


class ReworkTests(unittest.TestCase):
    """The review loop of definitions/GIST-REWORK.md on a small ledger; the plan and the answer key are the real ones."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = root = Path(folder.name)
        paths = {'LEDGER': 'core.json', 'GIST': 'gist.json', 'TIERS_FILE': 'gist-tiers.json', 'LOG': 'LOG.md', 'INBOX': 'inbox', 'REPAIR_INBOX': 'inbox/gist-repair',
                 'QUEUES': 'queues.tsv', 'HARD': 'hard.txt', 'VERDICTS': 'gist-review.tsv', 'BATCHES': 'gist-batches', 'SOURCE': 'inbox/source.json', 'REVIEW_INBOX': 'inbox/review'}
        for name, path in paths.items():
            patcher = patch.object(definitions, name, root / path)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ('inbox/review', 'gist-batches'):
            (root / name).mkdir(parents=True)
        self.dump('core.json', {w: {'text': t, 'batch': 't'} for w, t in WORDS.items()})
        self.dump('gist.json', {w: {'text': OLD.format(i), 'batch': 't'} for i, w in enumerate(WORDS)})
        self.dump('gist-tiers.json', {w: {'tier': 'B', 'rank': i} for i, w in enumerate(WORDS)})
        source = lambda *texts: {'ety': [{'id': f'e{i}', 'pos': [], 'text': t} for i, t in enumerate(texts)], 'note': [], 'hook': ['联想内容'],   # noqa: E731
                                 'groups': [{'id': f'e{i}', 'proper': False, 'priority': ['core']} for i in range(len(texts))]}
        controls = ('seal', 'grave', 'clip', 'peer', 'hooker', 'salary', 'crap', 'parka')
        self.dump('inbox/source.json', {'word001': source('From Latin one'), 'word002': source('From A', 'From B')} | {w: source('From X', 'From Y') for w in controls})
        (root / 'queues.tsv').write_text(''.join(f'{w}\tQ3\t{i}\n' for i, w in enumerate(WORDS, 1)), encoding='utf-8')

    def dump(self, name, data):
        (self.root / name).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    def run_tool(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            definitions.main(list(argv))
        return out.getvalue()

    def key(self, name):
        return json.loads((self.root / f'inbox/review/keys/{name}.key.json').read_text(encoding='utf-8'))

    def answer(self, name, fail=(), change=None):
        """A perfect reviewer: knows every control, fails the listed words; `change` spoils the lines."""
        lines = []
        for number, row in enumerate(self.key(name)['rows'], 1):
            bad = row['answer'] != 'P' if 'answer' in row else row['word'] in fail
            lines.append(f'{number} L 缺“做事”' if bad else f'{number} P')
        lines = change(lines) if change else lines
        (self.root / f'inbox/review/{name}.out.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    def batch(self, number, texts):
        path = self.root / f'gist-batches/rework2-Q3-{number:03d}.txt'
        path.write_text('\n'.join(f'{w}|核:一根绳子|{t}' for w, t in texts.items()) + '\n', encoding='utf-8')
        return str(path)

    def states(self):
        gists, verdicts, hard = definitions.load_gists(), definitions.load_verdicts(), definitions.load_hard()
        return {w: definitions.state_of(w, gists, verdicts, hard) for w in gists}

    def test_review_file_shows_everything_the_reviewer_needs_and_no_hint_of_the_controls(self):
        self.run_tool('gist-review', '--queue', 'Q3')
        text = (self.root / 'inbox/review/Q3-001.txt').read_text(encoding='utf-8')
        body = text.split('=' * 20)[1]
        self.assertEqual(len(body.split('\n')) - 2, len(WORDS) + 10)
        self.assertIn('★' + LONG.removeprefix('【常用】'), body)
        self.assertIn('词源1：From Latin one', body)
        self.assertIn('⚑多个来源', body)
        self.assertIn('（词典没有收录来历）', body)
        for hint in ('对照', 'controls', '联想', '已知答案', '生词本'):
            self.assertNotIn(hint, text)

    def test_a_new_collection_word_needs_an_independent_pass_before_it_shows(self):
        ledger = json.loads((self.root / 'core.json').read_text(encoding='utf-8'))
        self.dump('core.json', ledger | {'newword': {'text': '【常用】名词：绳子\n动词：做事', 'batch': 't'}})
        with patch.object(definitions, 'use_data_dir'), patch.object(definitions.app, 'connect', lambda: contextlib.nullcontext()), \
                patch.object(definitions, 'collection', lambda db: {'newword': {}, 'word001': {}, 'bareword': {}}):
            pending = lambda: self.run_tool('gist-pending', '--scope', 'collection')   # noqa: E731
            said = pending()
            self.assertIn('1 个词待写', said)
            self.assertIn('bareword', said)         # no core definition yet: that comes first
            chunk = (self.root / 'inbox/gist-repair/rework2-QN-001.txt').read_text(encoding='utf-8')
            self.assertIn('词|抓手|一句话', chunk)
            self.assertIn('一问：事实对吗', chunk)
            self.assertIn('newword|★名词：绳子｜动词：做事|旧：（原来没有）|毛病：新词，还没写|资料：无', chunk.replace(' ｜ ', '｜'))

            path = self.root / 'gist-batches/rework2-QN-001.txt'
            path.write_text(f'newword|核:一根绳子|{NEW.format("七")}\n', encoding='utf-8')
            self.assertIn('还没审 1 条', self.run_tool('gist-progress'))
            self.assertIn('0 个词待写', pending())
            self.run_tool('gist-apply', str(path))
            self.assertNotIn('newword', definitions.load_gists())
            self.run_tool('gist-review', '--batch-file', str(path))
            self.assertTrue(self.key('batch-QN-001-001')['ask_n'])      # the rules of Q1
            self.answer('batch-QN-001-001', fail=('newword',))
            self.run_tool('gist-verdict', 'batch-QN-001-001')
            self.assertIn('1 个词待写', pending())      # refused: it comes back with the reason
            self.assertIn('没过：L 缺“做事”', (self.root / 'inbox/gist-repair/rework2-QN-002.txt').read_text(encoding='utf-8'))

        path = self.root / 'gist-batches/rework2-QN-002.txt'
        path.write_text(f'newword|核:一根绳子|{NEW.format("八")}\n', encoding='utf-8')
        self.run_tool('gist-review', '--batch-file', str(path))
        self.answer('batch-QN-002-001')
        self.run_tool('gist-verdict', 'batch-QN-002-001')
        self.assertIn('gist-apply', self.run_tool('gist-progress'))
        self.run_tool('gist-apply', str(path))
        self.assertEqual(definitions.load_gists()['newword']['text'], NEW.format('八'))
        self.assertIn('还没审 0 条（冻结队列以后加的 1 条，合格 1）', self.run_tool('gist-progress'))

    def test_a_batch_that_nobody_reviewed_cannot_be_applied(self):
        path = self.root / 'gist-batches/new-words.txt'
        path.write_text('word001|' + NEW.format('九') + '\n', encoding='utf-8')
        with self.assertRaises(SystemExit):
            self.run_tool('gist-apply', str(path))
        self.assertEqual(definitions.load_gists()['word001']['text'], OLD.format(1))

    def test_review_of_a_word_list_and_a_sample_of_what_nobody_has_read(self):
        listed = self.root / 'pick.txt'
        listed.write_text('# note\nword001\nword002\n', encoding='utf-8')
        self.run_tool('gist-review', '--queue', 'Q3', '--words', str(listed))
        self.assertEqual({r['word'] for r in self.key('Q3-001')['rows'] if 'answer' not in r}, {'word001', 'word002'})
        self.run_tool('gist-review', '--sample', 'Q3:50', '--seed', '3', '--unreviewed')
        self.assertEqual({r['word'] for r in self.key('sample-Q3-s3-001')['rows'] if 'answer' not in r}, set(WORDS) - {'word001', 'word002'})

    def test_a_group_that_missed_its_sample_is_read_again_once(self):
        self.run_tool('gist-review', '--queue', 'Q3')
        self.answer('Q3-001')
        self.run_tool('gist-verdict', 'Q3-001')
        self.assertIn('没有需要送审', self.run_tool('gist-review', '--queue', 'Q3'))
        self.run_tool('gist-review', '--queue', 'Q3', '--again')
        self.assertEqual(sum('answer' not in r for r in self.key('again-Q3-001')['rows']), len(WORDS))
        self.answer('again-Q3-001', fail=('word002',))
        self.run_tool('gist-verdict', 'again-Q3-001')
        self.assertEqual({w for w, s in self.states().items() if s == '待重写'}, {'word002'})
        self.assertIn('没有需要送审', self.run_tool('gist-review', '--queue', 'Q3', '--again'))

    def test_the_cards_never_give_away_a_control(self):
        controls = definitions.load_controls()
        cards = definitions.plan_card('判定') + definitions.plan_card('分拣') + definitions.REVIEW_FORMAT
        shown = {c['word'] for group in controls.values() for c in group if re.search(rf"(?<![A-Za-z]){re.escape(c['word'])}(?![A-Za-z])", cards)}
        self.assertEqual(shown, set())

    def test_every_fact_error_control_comes_with_its_source(self):
        controls = [c for c in definitions.load_controls()['审查'] if c['answer'] == 'F']
        self.assertEqual(len(controls), 8)
        definitions.write_review('x-001', [], 'exam', controls=controls)
        rows = (self.root / 'inbox/review/x-001.txt').read_text(encoding='utf-8').split('=' * 20)[1].strip().splitlines()
        self.assertTrue(all('词源1' in row for row in rows))

    def test_faulty_or_careless_reviews_are_void_and_leave_no_trace(self):
        self.run_tool('gist-review', '--queue', 'Q3')
        rows = self.key('Q3-001')['rows']
        good = [i for i, r in enumerate(rows) if r.get('answer') == 'P']
        bad = [i for i, r in enumerate(rows) if r.get('answer', 'P') != 'P']
        put = lambda places, text: lambda lines: [f'{i + 1} {text}' if i in places else l for i, l in enumerate(lines)]   # noqa: E731
        cases = {'missing': lambda l: l[:-1], 'extra': lambda l: l + ['99 P'], 'twice': lambda l: l + ['1 P'], 'unknown code': put([0], 'X 不好'),
                 'N outside Q1': put([0], 'N hot'), 'L without a reason': put(bad[:1], 'L'),
                 'caught only 3': put(bad[:2], 'P'), 'failed 2 good ones': put(good[:2], 'R 复述')}
        for name, change in cases.items():
            with self.subTest(name):
                self.answer('Q3-001', change=change)
                with self.assertRaises(SystemExit):
                    self.run_tool('gist-verdict', 'Q3-001')
                self.assertFalse(definitions.VERDICTS.exists())
        self.assertEqual(self.key('Q3-001')['voids'], len(cases))
        self.answer('Q3-001', change=lambda l: put(bad[:1], 'P')(put(good[:1], 'R 复述')(l)))      # one slip of each kind is allowed
        self.run_tool('gist-verdict', 'Q3-001')
        self.assertEqual(set(self.states().values()), {'合格'})
        with self.assertRaises(SystemExit):
            self.run_tool('gist-verdict', 'Q3-001')

    def test_a_pass_only_counts_for_the_exact_wording(self):
        self.run_tool('gist-review', '--queue', 'Q3')
        self.answer('Q3-001', fail=['word003'])
        self.run_tool('gist-verdict', 'Q3-001')
        self.assertEqual(Counter(self.states().values()), {'合格': 11, '待重写': 1})
        gists = definitions.load_gists()
        gists['word005']['text'] += '改'
        definitions.save_gists(gists)
        self.assertEqual(self.states()['word005'], '未审')

    def refuse(self, fail=('word003',)):
        self.run_tool('gist-review', '--queue', 'Q3')
        self.answer('Q3-001', fail=fail)
        self.run_tool('gist-verdict', 'Q3-001')

    def test_rewrites_are_reviewed_in_their_new_wording_and_applied_only_when_passed(self):
        self.refuse(['word003', 'word004'])
        self.assertIn('gist-repair --failed --queue Q3', self.run_tool('gist-progress'))
        self.run_tool('gist-repair', '--failed', '--queue', 'Q3')
        chunk = self.root / 'inbox/gist-repair/rework2-Q3-001.txt'
        self.assertIn('毛病：L 缺“做事”', chunk.read_text(encoding='utf-8'))
        path = self.batch(1, {'word003': NEW.format('三')})
        with self.assertRaises(SystemExit):                       # word004 is missing
            self.run_tool('gist-check', path, '--chunk', str(chunk))
        path = self.batch(1, {'word003': NEW.format('三'), 'word004': NEW.format('四')})
        self.run_tool('gist-check', path, '--chunk', str(chunk))
        self.assertIn('--batch-file', self.run_tool('gist-progress'))
        self.run_tool('gist-review', '--batch-file', path)
        self.assertIn(NEW.format('三'), (self.root / 'inbox/review/batch-Q3-001-001.txt').read_text(encoding='utf-8'))
        self.answer('batch-Q3-001-001', fail=['word004'])
        self.run_tool('gist-verdict', 'batch-Q3-001-001')
        self.assertIn('gist-apply', self.run_tool('gist-progress'))
        self.run_tool('gist-apply', path)
        gists = definitions.load_gists()
        self.assertEqual(gists['word003'], {'text': NEW.format('三'), 'batch': 'rework2-Q3-001'})
        self.assertEqual(gists['word004']['text'], OLD.format(4))
        self.assertEqual((self.states()['word003'], self.states()['word004']), ('合格', '待重写'))
        with self.assertRaises(SystemExit):                       # the refused wording may not be handed in again
            self.run_tool('gist-check', self.batch(2, {'word004': NEW.format('四')}))

    def test_a_second_review_settles_a_dispute_and_three_refusals_make_a_hard_word(self):
        self.refuse()
        for number in (1, 2, 3):
            path = self.batch(number, {'word003': NEW.format(number)})
            self.run_tool('gist-review', '--batch-file', path)
            self.answer(f'batch-Q3-00{number}-001', fail=['word003'])
            self.run_tool('gist-verdict', f'batch-Q3-00{number}-001')
        self.assertEqual(self.states()['word003'], '难词')
        dispute = Path(path).with_suffix('.dispute.txt')
        dispute.write_text('word003|已经讲通了\n', encoding='utf-8')
        self.run_tool('gist-review', '--dispute', str(dispute))
        text = (self.root / 'inbox/review/mix-Q3-003-001.txt').read_text(encoding='utf-8')
        self.assertIn(NEW.format(3), text)
        self.assertNotIn('已经讲通了', text)
        self.answer('mix-Q3-003-001')
        self.run_tool('gist-verdict', 'mix-Q3-003-001')
        self.run_tool('gist-apply', path)
        self.assertEqual(self.states()['word003'], '合格')
        with self.assertRaises(SystemExit):
            self.run_tool('gist-review', '--dispute', str(dispute))

    def test_hidden_entries_are_triaged_and_may_stay_hidden(self):
        gists = definitions.load_gists()
        gists.update({w: {'text': '-', 'batch': 'cleanup'} for w in ('word001', 'word002')})
        definitions.save_gists(gists)
        definitions.QUEUES.write_text(definitions.QUEUES.read_text(encoding='utf-8').replace('word001\tQ3', 'word001\tQ4').replace('word002\tQ3', 'word002\tQ4'), encoding='utf-8')
        self.dump('gist-tiers.json', {w: {'tier': 'E', 'rank': 1} for w in WORDS})
        self.run_tool('gist-review', '--triage')
        numbers = [str(n) for n, r in enumerate(self.key('triage-001')['rows'], 1) if r.get('answer', 'Y' if r['word'] == 'word001' else 'N') == 'Y']
        out = self.root / 'inbox/review/triage-001.out.txt'
        out.write_text('\n'.join(numbers + ['共 5 条']), encoding='utf-8')
        with self.assertRaises(SystemExit):                       # the count does not match
            self.run_tool('gist-verdict', 'triage-001')
        out.write_text('\n'.join(numbers + [f'共 {len(numbers)} 条']), encoding='utf-8')
        self.run_tool('gist-verdict', 'triage-001')
        self.assertEqual((self.states()['word001'], self.states()['word002']), ('待重写', '合格'))
        path = self.root / 'gist-batches/rework2-Q4-001.txt'
        path.write_text('word001|-\n', encoding='utf-8')
        self.assertIn('gist-apply', self.run_tool('gist-progress'))
        self.run_tool('gist-apply', str(path))
        self.assertEqual(self.states()['word001'], '合格')

    def test_word_controls_of_the_triage_are_settled_and_never_sent(self):
        controls = {c['word']: c['answer'] for c in definitions.load_controls()['分拣-单词']}
        yes, no = next(w for w in controls if controls[w] == 'Y'), next(w for w in controls if controls[w] == 'N')
        self.dump('core.json', {w: {'text': t, 'batch': 't'} for w, t in WORDS.items()} | {w: {'text': '【常用】名词：东西', 'batch': 't'} for w in (yes, no)})
        definitions.save_gists(definitions.load_gists() | {w: {'text': '-', 'batch': 'cleanup'} for w in (yes, no, 'word001')})
        (self.root / 'queues.tsv').write_text(f'{yes}\tQ4\t1\n{no}\tQ4\t2\nword001\tQ4\t3\n', encoding='utf-8')
        self.assertEqual((self.states()[yes], self.states()[no], self.states()['word001']), ('待重写', '合格', '未审'))
        self.run_tool('gist-review', '--triage')
        self.assertEqual([r['word'] for r in self.key('triage-001')['rows'] if 'answer' not in r], ['word001'])

    def test_a_sample_counts_only_failures_a_second_reviewer_confirms(self):
        definitions.QUEUES.write_text(definitions.QUEUES.read_text(encoding='utf-8').replace('Q3', 'Q6D'), encoding='utf-8')
        self.run_tool('gist-review', '--sample', 'Q6D:12', '--seed', '7')
        self.answer('sample-Q6D-s7-001', fail=['word003', 'word004'])
        self.run_tool('gist-verdict', 'sample-Q6D-s7-001')
        self.assertEqual(definitions.gate_of('Q6D', definitions.load_verdicts()), (12, 2, 0))
        self.run_tool('gist-review', '--dispute', str(self.root / 'inbox/review/sample-Q6D-s7-001.fails.txt'))
        name = definitions.open_reviews()[0][0]
        self.answer(name, fail=['word004'])
        self.run_tool('gist-verdict', name)
        self.assertEqual(definitions.gate_of('Q6D', definitions.load_verdicts()), (12, 0, 1))
        self.assertEqual((self.states()['word003'], self.states()['word004']), ('合格', '待重写'))

    def test_hooks_must_be_carried_by_the_sentence(self):
        check = lambda hook, text, senses='名词：甲', multi=False: definitions.hook_problems('peer', hook, text, senses, multi)   # noqa: E731
        two = '名词：甲\n动词：乙'
        self.assertEqual(check('核:平视', '核心是“平视”', two), [])
        self.assertTrue(check('核:平视', '核心是“平等”', two))
        self.assertTrue(check('画:平视', '平视的画面', two))
        self.assertTrue(check('源:甲/乙', '甲和乙', two))
        self.assertEqual(check('源:甲/乙', '两回事：甲和乙', two, True), [])
        self.assertTrue(all(p.startswith('提示') for p in check('核:平视', '平视', two, True)))
        self.assertTrue(check('拆:pee+er', '只有 pee'))
        self.assertTrue(check('随便写', '随便写'))


class PlanExampleTests(unittest.TestCase):
    def test_every_example_in_the_plan_passes_the_check(self):
        lines = [re.sub(r'\s+（[^（）]*）$', '', l) for l in definitions.plan_card('范例').strip('`\n').splitlines()]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rework2-examples.txt'
            path.write_text('\n'.join(lines), encoding='utf-8')
            entries, problems, _ = definitions.parse_gists(path)
        self.assertEqual((len(entries), problems), (20, []))


if __name__ == '__main__':
    unittest.main()
