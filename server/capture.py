"""Collect words while reading.

One small service answers every place a word can be met: the browser extension, the
hotkey window, the reader and the WeRead highlights. Each asks for a card (look up), and
collects the word with one button, together with the sentence and where it was read.
"""
import re
import threading


SENTENCE_LIMIT = 600
LINK = re.compile(r'(https?://[^\s"<>]+|leaf:book/[0-9a-f]{16}/\d+/\d+)')
TRACKING = re.compile(r'(utm_[a-z]+|fbclid|gclid|spm|igshid|mc_cid|mc_eid)=[^&]*(&|$)')


def clean_passage(text):
    """One line of plain text: rejoin words a PDF broke at a line end, squeeze the spaces."""
    text = re.sub(r'(?<=[a-z])[-\u00ad]\s*\r?\n\s*(?=[a-z])', '', text.replace('\u00a0', ' '))
    return re.sub(r'\s+', ' ', re.sub('[\u00ad\u200b-\u200d\u2060\ufeff]', '', text)).strip()


def clean_link(url):
    """The address of the page without its fragment and tracking parameters, or ''."""
    if not isinstance(url, str) or len(url) > 2000 or not LINK.fullmatch(url):
        return ''
    if url.startswith('leaf:'):
        return url
    page, mark, query = url.split('#', 1)[0].partition('?')
    query = TRACKING.sub('', query).rstrip('&')
    return page + (mark + query if query else '')


def initialize(db):
    # Additive: a source (book · chapter, or a page title) and the address it was last read at.
    db.execute('CREATE TABLE IF NOT EXISTS source_links(source TEXT PRIMARY KEY, url TEXT NOT NULL)')


def links(db):
    return [dict(row) for row in db.execute('SELECT source,url FROM source_links ORDER BY source')]


def validate_links(rows):
    if not isinstance(rows, list) or len(rows) > 500_000 or not all(
            isinstance(row, dict) and isinstance(row.get('source'), str) and 0 < len(row['source']) <= 200
            and clean_link(row.get('url')) for row in rows):
        raise ValueError('备份中的出处链接无效。')


def merge_links(db, rows):
    db.executemany('INSERT OR IGNORE INTO source_links(source,url) VALUES(?,?)',
                   [(row['source'], clean_link(row['url'])) for row in rows])


class CaptureService:
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()

    # ------------------------------------------------------------- look up

    def lookup(self, data):
        """The card for a word met while reading. Looking a collected word up counts as a lookup."""
        asked = self.app.text_field(data, 'word', 120)
        result, form = self.entry(asked, data.get('exact') is True)
        if not result['found']:
            return {'found':False, 'word':result['query'], 'asked':asked}
        self.app.study_service.expose({'word':result['query']})
        meaning, base = result['explanation'], result.get('base_form')
        return {
            'found':True, 'asked':asked, 'word':result['query'], 'form':form, 'can_save':bool(result.get('can_save')),
            'phonetic':result.get('phonetic') or '', 'gist':meaning.get('gist') or '',
            'senses':[{'pos':line['pos'], 'text':line['meaning']} for _, line in
                      self.app.study_service.targets({'word':result['query'], 'meaning':meaning['core_meaning']})],
            # A word that has its own meaning still points to the word it comes from (gently -> gentle).
            'base':{'word':base['word'], 'label':base['label']} if base else None,
            'saved':self.saved(result['saved_card']),
        }

    def entry(self, asked, exact=False):
        """possessions -> the entry of possession, unless that very form is collected or asked for."""
        word = self.app.normalize(asked)
        result = self.app.dictionary_explain({'query':word})
        if not result['found'] and re.search(r"'s?$", word):
            word = re.sub(r"'s?$", '', word)
            result = self.app.dictionary_explain({'query':word})
        base = result.get('base_form') if result['found'] else None
        if exact or not base or result['saved_card'] or not base['primary'] or base['kind'] == 'derivation':
            return result, ''
        shown = self.app.dictionary_explain({'query':base['word']})
        return (shown, f"{word}：{base['label']}") if shown['found'] else (result, '')

    def saved(self, card):
        if not card:
            return None
        with self.app.connect() as db:
            sentences = [row[0] for row in db.execute("SELECT context FROM encounters WHERE card_id=? AND context!=''", (card['id'],))]
        return {'id':card['id'], 'paused':bool(card['paused']), 'sentences':sentences}

    # ---------------------------------------------------------------- save

    def save(self, data):
        """Collect the word with its sentence, or add the sentence to a word already collected.

        Nothing is asked while reading: the reviews go by the core meaning, and the word's sheet
        is where one sense and its sentence can be chosen. A word being learned keeps its schedule."""
        app = self.app
        word = app.normalize(app.text_field(data, 'word', 120))
        sentence = clean_passage(app.text_field(data, 'sentence', 6000))[:SENTENCE_LIMIT]
        source = clean_passage(app.text_field(data, 'source', 2000))[:200].strip()
        # One save at a time: a double click must not collect a word twice.
        with self.lock:
            result = app.dictionary_explain({'query':word, 'context':sentence, 'source':source, 'save':True})
            card = result.get('saved_card')
            if not card:
                raise ValueError('这个词没有中文解释，暂时不能加入生词本。')
            url = clean_link(data.get('url', ''))
            if source and url:
                with app.connect() as db:
                    db.execute('INSERT INTO source_links VALUES(?,?) ON CONFLICT(source) DO UPDATE SET url=excluded.url', (source, url))
        fresh = bool(result.get('newly_collected'))
        return {'word':card['word'], 'new':fresh, 'restored':bool(result.get('restored')), 'saved':self.saved(card),
                'undo':{'id':card['id'], 'created':card['created'], 'version':card['card_json']} if fresh else None}
