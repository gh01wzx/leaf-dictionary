"""Shared fixtures: every test runs against a disposable data folder."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app  # noqa: E402
import connections  # noqa: E402

# What a test puts into the keychain of a Mac stays in memory: the owner's own keychain is not touched.
_keys = {}


def _keychain(command, *arguments):
    account = arguments[arguments.index('-a') + 1]
    if command == 'add-generic-password':
        _keys[account] = arguments[arguments.index('-w') + 1]
    return _keys.pop(account, '') if command == 'delete-generic-password' else _keys.get(account, '')


connections.use_keychain = connections._keychain        # the real one, for the test that brings a keychain of its own
connections._keychain = _keychain

# No test may reach the owner's real data (Documents/tools data/Leaf) or migrate user_data.
_SESSION = tempfile.TemporaryDirectory(prefix='leaf-tests-')
app.DATA_DIR = app.DEFAULT_DATA_DIR = Path(_SESSION.name) / 'default'
app.LEGACY_DATA_DIR = Path(_SESSION.name) / 'legacy'


class TempData:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_dir = app.DATA_DIR
        app.DATA_DIR = Path(self.temp.name)
        app.initialize()

    def tearDown(self):
        app.DATA_DIR = self.original_dir
        self.temp.cleanup()


def collect(word, context='', source='', **_ignored):
    """Look a word up and add it to the collection, as the page's save button does."""
    result = app.dictionary_explain({'query':word, 'context':context, 'source':source, 'save':True})
    assert result.get('saved_card'), f'{word} could not be collected'
    return result['saved_card']


def full_row(card_id):
    """The complete stored card, including the explanation snapshot."""
    with app.connect() as db:
        return dict(db.execute('SELECT * FROM cards WHERE id=?', (card_id,)).fetchone())
