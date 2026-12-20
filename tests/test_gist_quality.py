"""Gists must add something the sense list does not say (definitions/GIST-REPAIR.md)."""
from pathlib import Path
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

    def test_multi_source_words_are_reminded_and_sense_list_flags_are_collected(self):
        text = '名词核心是“同一层级的人”——同龄人、同行、平级的贵族；动词是眯着眼、探着头费力地看，比 look 更吃力。'
        _, problems, warnings, flags = self.check([f'peer|{text}', '!peer 缺“贵族”义项'])
        self.assertEqual(problems, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn('peer 缺“贵族”义项', flags)
        _, _, warnings, _ = self.check([f'peer|两个来源：{text}'])
        self.assertEqual(warnings, [])

    def test_calibration_baseline_examples(self):
        self.assertEqual(definitions.gist_problems('oblige', GOOD, LEDGER['oblige']['text'], 'B'), [])
        self.assertTrue(definitions.gist_problems('befriend', '与……交朋友。', LEDGER['befriend']['text'], 'B'))

    def test_hidden_gists_never_reach_the_app(self):
        self.assertNotIn('-', app.GISTS.values())


if __name__ == '__main__':
    unittest.main()
