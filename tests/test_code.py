"""Mistakes Python accepts silently."""
import ast
from collections import Counter
from pathlib import Path
import re
import unittest

import helpers  # noqa: F401  (sys.path)
import app

ROOT = Path(__file__).resolve().parents[1]


class CodeTests(helpers.TempData, unittest.TestCase):
    def test_no_name_is_defined_twice_in_one_scope(self):
        """A second definition replaces the first one for every caller, without an error."""
        for path in [*ROOT.glob('server/*.py'), *ROOT.glob('scripts/*.py'), *ROOT.glob('tests/*.py')]:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
                names = Counter(n.name for n in scope.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)))
                names += Counter(t.id for n in scope.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name))
                repeated = [name for name, count in names.items() if count > 1]
                self.assertEqual(repeated, [], f'{path.name}: {getattr(scope, "name", "module")}')

    def test_no_function_is_declared_twice_in_the_page(self):
        for path in ROOT.glob('web/*.js'):
            names = Counter(re.findall(r'^(?:async )?function (\w+)', path.read_text(encoding='utf-8'), re.M))
            self.assertEqual([n for n, count in names.items() if count > 1], [], path.name)

    def test_inflected_phrases_lead_to_their_base_form(self):
        for form, base in (('kicked up a stink', 'kick up a stink'), ('clamping down on', 'clamp down on'),
                ('won by a landslide', 'win by a landslide'), ('gone out with a bang', 'go out with a bang')):
            self.assertEqual((app.base_form(form) or {}).get('word'), base)
            self.assertTrue(app.dictionary_explain({'query':form})['found'], form)
        self.assertEqual(app.base_form('red-eyes')['word'], 'red-eye')
        self.assertIsNone(app.base_form('felt hat'), 'a hat made of felt')


if __name__ == '__main__':
    unittest.main()
