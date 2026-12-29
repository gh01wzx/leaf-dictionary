"""The shelf: books, articles and pasted text, read inside Leaf.

A chosen file is copied to books/ in the data folder and kept as it is. book_formats.py turns
it into plain blocks once; the result (chapters, contents, pictures) is stored beside it as
<id>.pack, so opening a book later costs nothing. PDF pages are drawn by the page itself.

Highlights, places and looked-up words hang on the id of a book, which comes from its content:
the same file added again, also on another computer, finds them.
"""
import base64
from contextlib import contextmanager
from datetime import timedelta
from functools import lru_cache
import gzip
import hashlib
from html import unescape
import io
import json
from pathlib import Path, PurePosixPath
import re
import secrets
import threading
import urllib.error
import urllib.request
import zipfile

import book_formats
from book_formats import IMAGES, plain
import learning

FILE_LIMIT = 300 * 1024 * 1024
PAGE_LIMIT = 12 * 1024 * 1024      # a web page
PARSER = 1                         # raise it when books must be read again by a better parser
LONG = 90_000                      # characters: a longer part of a book is cut into several
SPEED = 700                        # characters a minute, until Leaf has seen this reader read
HARD = 3000                        # frequency rank from which a word may get a hint in the text
WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
IDENT = re.compile('[0-9a-f]{16}')
KINDS = {*book_formats.KINDS.values(), 'web', 'note'}
COLORS = ('blue', 'purple', 'pink', 'yellow', 'green')     # the last two look like words (looked up, collected): kept for older highlights, no longer offered
TABLES = {
    'books':('id', 'title', 'author', 'kind', 'meta', 'added', 'opened', 'chapter', 'block', 'share'),
    'book_marks':('id', 'book', 'n', 'block', 'start', 'last', 'stop', 'text', 'note', 'color', 'created'),
    'book_titles':('book', 'title', 'author'),
    'book_lookups':('book', 'word', 'form', 'n', 'block', 'sentence', 'times', 'created'),
    'book_days':('day', 'book', 'seconds', 'characters'),
}


def initialize(db):
    # Additive: older versions of Leaf ignore these tables.
    db.execute('''CREATE TABLE IF NOT EXISTS books(id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL,
        kind TEXT NOT NULL, meta TEXT NOT NULL, added TEXT NOT NULL, opened TEXT NOT NULL,
        chapter INTEGER NOT NULL DEFAULT 0, block INTEGER NOT NULL DEFAULT 0, share REAL NOT NULL DEFAULT 0)''')
    # A highlight runs from character `start` of `block` to character `stop` of block `last`, in chapter n.
    db.execute('''CREATE TABLE IF NOT EXISTS book_marks(id TEXT PRIMARY KEY, book TEXT NOT NULL, n INTEGER NOT NULL,
        block INTEGER NOT NULL, start INTEGER NOT NULL, last INTEGER NOT NULL, stop INTEGER NOT NULL,
        text TEXT NOT NULL, note TEXT NOT NULL, color TEXT NOT NULL, created TEXT NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS book_marks_book ON book_marks(book)')
    # The names of books taken off the shelf whose highlights stay.
    db.execute('CREATE TABLE IF NOT EXISTS book_titles(book TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL)')
    db.execute('''CREATE TABLE IF NOT EXISTS book_lookups(book TEXT NOT NULL, word TEXT NOT NULL, form TEXT NOT NULL,
        n INTEGER NOT NULL, block INTEGER NOT NULL, sentence TEXT NOT NULL, times INTEGER NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(book, word))''')
    db.execute('''CREATE TABLE IF NOT EXISTS book_days(day TEXT NOT NULL, book TEXT NOT NULL,
        seconds INTEGER NOT NULL, characters INTEGER NOT NULL, PRIMARY KEY(day, book))''')


# ------------------------------------------------------------------ backups

def export(db):
    """Everything about the reading except the files themselves."""
    return {table:[dict(row) for row in db.execute(f"SELECT {','.join(columns)} FROM {table}")] for table, columns in TABLES.items()}


def validate(data):
    if data is None:
        return
    good = isinstance(data, dict)
    for table, columns in TABLES.items():
        rows = data.get(table, []) if good else []
        good = good and isinstance(rows, list) and len(rows) <= 200_000 and all(
            isinstance(row, dict) and all(type(row.get(column)) in (str, int, float) for column in columns)
            and IDENT.fullmatch(str(row['id' if table == 'books' else 'book'])) for row in rows)
    if not good or not all(row['kind'] in KINDS and isinstance(json.loads(row['meta']).get('sizes'), list) for row in data.get('books', [])):
        raise ValueError('备份中的阅读记录无效。')


def merge(db, data):
    for table, columns in TABLES.items():
        db.executemany(f"INSERT OR IGNORE INTO {table}({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
                       [tuple(row[column] for column in columns) for row in (data or {}).get(table, [])])


# -------------------------------------------------------------------- packs

def text_of(html):
    """The characters of a block as the reader counts them: a line break is one, a picture none."""
    return unescape(plain(html.replace('<br>', '\n')))


def picture_size(raw):
    """(width, height) from the first bytes of a picture, or None."""
    if raw[:8] == b'\x89PNG\r\n\x1a\n':
        return int.from_bytes(raw[16:20], 'big'), int.from_bytes(raw[20:24], 'big')
    if raw[:3] == b'GIF':
        return int.from_bytes(raw[6:8], 'little'), int.from_bytes(raw[8:10], 'little')
    if raw[:2] == b'\xff\xd8':
        at = 2
        while at + 9 < len(raw) and raw[at] == 0xFF:
            marker, size = raw[at + 1], int.from_bytes(raw[at + 2:at + 4], 'big')
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(raw[at + 7:at + 9], 'big'), int.from_bytes(raw[at + 5:at + 7], 'big')
            at += 2 + size
    if raw[:4] == b'RIFF' and raw[12:16] == b'VP8X':
        return int.from_bytes(raw[24:27], 'little') + 1, int.from_bytes(raw[27:30], 'little') + 1
    return None


def cut(doc, spots):
    """One part of a book as pieces of a readable length: [(first block, blocks)]."""
    blocks, pieces, start, size = doc['blocks'], [], 0, 0
    if sum(len(block.get('h', '')) for block in blocks) <= LONG:
        return [(0, blocks)]
    for i, block in enumerate(blocks):
        natural = i in spots or block['k'] in ('h1', 'h2')
        if i > start and (natural and size > 2500 or size > LONG):
            pieces.append((start, blocks[start:i]))
            start, size = i, 0
        size += len(block.get('h', ''))
    return [*pieces, (start, blocks[start:])]


def titular(block):
    """A picture, a rule, or a short line that is not a sentence."""
    text = text_of(block.get('h', '')).strip()
    return len(text) <= 120 and (not text.endswith(('.', '!', '?', '。')) or bool(book_formats.TXT_HEADING.match(text)))


def arrange(book, picture):
    """Chapters whose links and contents point to (chapter, block). `picture(path)` gives the first bytes of one."""
    spots = {}
    for _, target, _ in book['toc']:
        path, _, anchor = target.partition('#')
        spots.setdefault(path, set()).add(anchor)
    chapters, pieces, anchors, title_page = [], {}, {}, False
    for doc in book['docs']:
        anchors[doc['path']] = doc['anchors']
        starts = {doc['anchors'].get(anchor, 0) for anchor in spots.get(doc['path'], ())}
        found = pieces.setdefault(doc['path'], [])
        for start, blocks in cut(doc, starts):
            if not any(block['k'] != 'hr' for block in blocks):
                found.append((start, len(chapters), 0))      # an empty part leads to the next one
                continue
            listed = any(start <= at < start + len(blocks) for at in starts)
            if title_page and not listed:      # "Chapter One" on a page of its own belongs to the text after it
                found.append((start, len(chapters) - 1, len(chapters[-1])))
                chapters[-1] = chapters[-1] + blocks
            else:
                found.append((start, len(chapters), 0))
                chapters.append(blocks)
            title_page = (listed or title_page) and len(chapters[-1]) < 8 and all(titular(block) for block in chapters[-1])

    def locate(target):
        path, _, anchor = target.partition('#')
        if path not in pieces:
            return None
        block = anchors[path].get(anchor, 0)
        start, n, before = next(piece for piece in reversed(pieces[path]) if piece[0] <= block)
        return (n, max(0, min(before + block - start, len(chapters[n]) - 1))) if n < len(chapters) else None
    sizes = {}

    def size_of(path):
        if path not in sizes:
            sizes[path] = picture_size(picture(path) or b'')
        return sizes[path]

    def link(match):
        place = locate(unescape(match[1]))
        return f'<a data-to="{place[0]}:{place[1]}">' if place else '<a>'

    def inline_picture(match):
        size = size_of(unescape(match[1]))
        return match[0] + (f' width="{size[0]}" height="{size[1]}"' if size else '')
    for blocks in chapters:
        for block in blocks:
            if block['k'] == 'img':
                size = size_of(block['src'])
                if size:
                    block['w'], block['t'] = size
            elif '<' in block.get('h', ''):
                block['h'] = re.sub(r'<a data-to="([^"]*)">', link, block['h'])
                block['h'] = re.sub(r'<img data-src="([^"]*)"', inline_picture, block['h'])
    toc = []
    for title, target, depth in book['toc']:
        place = locate(target)
        if place:
            toc.append({'title':title, 'n':place[0], 'block':place[1], 'depth':depth})
            head = chapters[place[0]][place[1]]
            words = text_of(head.get('h', '')).strip()
            if head['k'] == 'p' and 0 < len(words) <= 90 and (book_formats.TXT_HEADING.match(words) or book_formats.same_title(words, title)):
                head['k'] = 'h2'
    if toc:
        shallow = min(entry['depth'] for entry in toc)
        for entry in toc:
            entry['depth'] -= shallow
    else:      # no contents in the file: use the headings
        toc = [{'title':text_of(block['h'])[:160], 'n':n, 'block':i, 'depth':0} for n, blocks in enumerate(chapters)
               for i, block in enumerate(blocks) if block['k'] in ('h1', 'h2')][:2000]
    return chapters, toc


def tidy_name(name):
    """A title from a file name: without the ending and the marks of download sites."""
    name = re.sub(r'\.(fb2\.zip|[A-Za-z0-9]{2,8})$', '', name)
    name = re.sub(r'[\[(（]\s*(z-?lib(rary)?|libgen|anna.?s archive|ebook|epub|retail|1lib)[^\])）]*[\])）]', '', name, flags=re.I)
    return ' '.join(name.replace('_', ' ').split()).strip(' -') or '未命名'


# ---------------------------------------------------------------- web pages

def web_address(value):
    url = value.strip() if isinstance(value, str) else ''
    if re.match(r'[\w-]+(\.[\w-]+)+(/|$)', url):
        url = 'https://' + url
    if len(url) > 2000 or not re.match(r'https?://[^\s/]+\.[^\s/]+', url, re.I):
        raise ValueError('请粘贴完整的网址，以 http 或 https 开头。')
    return url


def fetch_page(url):
    """One page from the web, only when the learner asks for it."""
    request = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0 (compatible; LeafReader)', 'Accept':'text/html,application/xhtml+xml',
                                                   'Accept-Language':'en', 'Accept-Encoding':'gzip'})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            if not answer.geturl().lower().startswith(('http://', 'https://')):
                raise ValueError('这个网址打不开。')
            kind, raw = answer.headers.get('Content-Type', ''), answer.read(PAGE_LIMIT + 1)
            if answer.headers.get('Content-Encoding') == 'gzip':
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                    raw = stream.read(PAGE_LIMIT + 1)
    except urllib.error.HTTPError as error:
        reason = '这个网站要登录，或不让程序打开' if error.code in (401, 402, 403, 406, 429, 451) else f'网站返回错误 {error.code}'
        raise ValueError(f'{reason}。可以在浏览器里打开它，用 Leaf 扩展的“在 Leaf 里读”。') from error
    except (OSError, EOFError) as error:
        raise ValueError('没有连上这个网站，请检查网络或网址。') from error
    if 'pdf' in kind or raw[:5] == b'%PDF-':
        raise ValueError('这是一个 PDF 文件。请先下载，再添加文件。')
    if len(raw) > PAGE_LIMIT or kind and not re.search('html|xml|text', kind):
        raise ValueError('这个网址不是可以阅读的网页。')
    declared = re.search(r'charset=([\w-]+)', kind)
    if declared and not re.search(rb'charset', raw[:2048], re.I):
        raw = f'<meta charset="{declared[1]}">'.encode() + raw
    return raw


# -------------------------------------------------------------------- shelf

class Bookshelf:
    def __init__(self, app):
        self.app = app
        self.building = threading.Lock()

    # -- files

    def folder(self):
        folder = self.app.DATA_DIR / 'books'
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def file(self, row):
        return self.folder() / f"{row['id']}.{row['kind']}"

    def pack(self, ident):
        return self.folder() / f'{ident}.pack'

    @contextmanager
    def temporary(self):
        path = self.folder() / f'{secrets.token_hex(8)}.part'
        try:
            yield path
        finally:
            path.unlink(missing_ok=True)

    def row(self, ident):
        with self.app.connect() as db:
            row = db.execute('SELECT * FROM books WHERE id=?', (str(ident),)).fetchone()
        if not row:
            raise ValueError('书架上没有这本书了。')
        return dict(row)

    # -- adding

    def add(self, stream, size, name):
        """Copy an uploaded file to the shelf. The same file again only opens the book it already is."""
        name = PurePosixPath(name.replace('\\', '/')).name
        with self.temporary() as temporary:
            digest, left = hashlib.sha256(), size
            with temporary.open('wb') as target:
                while left:
                    part = stream.read(min(left, 1 << 20))
                    if not part:
                        raise ValueError('文件没有传完，请重试。')
                    digest.update(part)
                    target.write(part)
                    left -= len(part)
            with temporary.open('rb') as start:
                kind = book_formats.kind_of(start.read(4096), name)
            return self.keep(digest.hexdigest()[:16], kind, temporary, tidy_name(name))

    def add_text(self, data):
        text = self.app.text_field(data, 'text', 5_000_000).strip()
        if len(text) < 20:
            raise ValueError('请粘贴要读的英文。')
        title = ' '.join(self.app.text_field(data, 'title', 200).split())
        if not title:
            first = next(line.strip() for line in text.split('\n') if line.strip())
            title = first if len(first) <= 80 else first[:60].rsplit(' ', 1)[0] + '…'
        raw = text.encode()
        with self.temporary() as temporary:
            temporary.write_bytes(raw)
            return self.keep(hashlib.sha256(raw).hexdigest()[:16], 'note', temporary, title)

    def add_url(self, data):
        url = web_address(data.get('url'))
        return self.add_page({'url':url, 'html':fetch_page(url)})

    def add_page(self, data):
        """A web page: fetched by Leaf, or sent by the browser extension as the reader sees it."""
        url, raw = web_address(data.get('url')).split('#', 1)[0], data.get('html')
        if isinstance(raw, str):
            raw = b'<meta charset="utf-8">' + raw.encode('utf-8', 'replace')
        if not isinstance(raw, bytes) or not raw or len(raw) > PAGE_LIMIT + 100:
            raise ValueError('这个网页太大，打不开。')
        with self.temporary() as temporary:
            temporary.write_bytes(raw)
            return self.keep(hashlib.sha256(url.encode()).hexdigest()[:16], 'web', temporary, '网页文章', url)

    def keep(self, ident, kind, temporary, title, url=''):
        """Put a checked file on the shelf."""
        stamp, author = self.app.now().isoformat(), ''
        with self.app.connect() as db:
            old = db.execute('SELECT * FROM books WHERE id=?', (ident,)).fetchone()
        before = json.loads(old['meta']) if old else {}
        if kind == 'pdf':
            meta = {'parser':PARSER, 'sizes':[], 'words':0, **before}
        else:
            with self.temporary() as pack:
                book, meta = self.build(temporary, pack, kind, url)
                title, author = book['title'] or title, book['author']
                if old and kind == 'web' and self.file(old).exists() and meta['words'] < before.get('words', 0) * 1.2:
                    meta = None      # the article is here already; only a clearly longer copy replaces it
                else:
                    pack.replace(self.pack(ident))
        if meta is not None:
            temporary.replace(self.folder() / f'{ident}.{kind}')
        with self.app.connect() as db:
            if not old:
                db.execute('INSERT INTO books(id,title,author,kind,meta,added,opened) VALUES(?,?,?,?,?,?,?)',
                           (ident, title[:160], author[:160], kind, json.dumps(meta, ensure_ascii=False), stamp, stamp))
            else:
                db.execute('UPDATE books SET meta=?,opened=? WHERE id=?', (json.dumps(meta or before, ensure_ascii=False), stamp, ident))
        return {'id':ident, 'title':old['title'] if old else title[:160], 'kind':kind, 'new':not old}

    def build(self, path, pack, kind, url=''):
        """Read a file and write its pack; returns the book and what the shelf keeps about it."""
        book = book_formats.read(path, kind, url)
        archive = zipfile.ZipFile(path) if kind in ('epub', 'docx') else None

        def picture(name):
            if name in book['images']:
                return book['images'][name][:1 << 17]
            try:
                with archive.open(name) as part:
                    return part.read(1 << 17)
            except (AttributeError, KeyError, RuntimeError, OSError, zipfile.BadZipFile):
                return b''
        try:
            chapters, toc = arrange(book, picture)
        finally:
            if archive:
                archive.close()
        texts = [[text_of(block['h']) for block in blocks if 'h' in block] for blocks in chapters]
        sizes = [sum(map(len, text)) for text in texts]
        if not sum(sizes):
            raise ValueError('这本书里没有文字，可能全是图片。')
        meta = {'parser':PARSER, 'sizes':sizes, 'words':sum(len(WORD.findall(line)) for text in texts for line in text), 'cover':book['cover']}
        meta.update({key:value for key, value in (('url', url), ('site', book.get('site')), ('date', book.get('date'))) if value})
        with zipfile.ZipFile(pack, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as target:
            target.writestr('book.json', json.dumps({'toc':toc}, ensure_ascii=False))
            for n, blocks in enumerate(chapters):
                target.writestr(f'c/{n}.json', json.dumps(blocks, ensure_ascii=False, separators=(',', ':')))
            for name, raw in book['images'].items():
                target.writestr('i/' + name, raw, zipfile.ZIP_STORED)
        return book, meta

    def ready(self, row):
        """The book as the current parser reads it: books added by an older Leaf are read again once."""
        meta = json.loads(row['meta'])
        if row['kind'] == 'pdf' or meta.get('parser') == PARSER and self.pack(row['id']).exists():
            return row, meta
        if not self.file(row).exists():
            raise ValueError('书的文件不在这台电脑上。重新添加同一个文件，就能接着读。')
        with self.building:
            row = self.row(row['id'])
            old = json.loads(row['meta'])
            if old.get('parser') == PARSER and self.pack(row['id']).exists():
                return row, old
            with self.temporary() as pack:
                _, meta = self.build(self.file(row), pack, row['kind'], old.get('url', ''))
                pack.replace(self.pack(row['id']))
            if len(old.get('sizes', [])) != len(meta['sizes']):      # keep the place by how far into the book it was
                at, n = self.share(row, old) * sum(meta['sizes']), 0
                while n < len(meta['sizes']) - 1 and at > meta['sizes'][n]:
                    at -= meta['sizes'][n]
                    n += 1
                row.update(chapter=n, block=0, share=min(1, at / max(1, meta['sizes'][n])))
            row['meta'] = json.dumps(meta, ensure_ascii=False)
            with self.app.connect() as db:
                db.execute('UPDATE books SET meta=?,chapter=?,block=?,share=? WHERE id=?', (row['meta'], row['chapter'], row['block'], row['share'], row['id']))
        return row, meta

    # -- the shelf

    def share(self, row, meta):
        """How far into the book the reading place is, 0 to 1."""
        if row['kind'] == 'pdf':
            pages = meta.get('pages') or 0
            return round(min(1, (row['chapter'] + row['share']) / pages), 4) if pages else 0
        sizes = meta['sizes']
        inside = sizes[row['chapter']] * row['share'] if row['chapter'] < len(sizes) else 0
        return round(min(1, (sum(sizes[:row['chapter']]) + inside) / max(1, sum(sizes))), 4)

    def shelf(self):
        with self.app.connect() as db:
            rows = [dict(row) for row in db.execute('SELECT * FROM books ORDER BY opened DESC')]
            seconds = dict(db.execute('SELECT book,SUM(seconds) FROM book_days GROUP BY book'))
            days, speed, met = self.days(db), self.speed(db), self.met_today(db)
            marks = db.execute('SELECT COUNT(*) FROM book_marks').fetchone()[0]
        books = []
        for row in rows:
            meta = json.loads(row['meta'])
            share, total = self.share(row, meta), sum(meta['sizes'])
            books.append({'id':row['id'], 'title':row['title'], 'author':row['author'], 'kind':row['kind'], 'opened':row['opened'],
                          'added':row['added'], 'share':share, 'words':meta.get('words', 0), 'pages':meta.get('pages', 0),
                          'cover':bool(meta.get('cover')), 'url':meta.get('url', ''), 'site':meta.get('site', ''),
                          'minutes':round(seconds.get(row['id'], 0) / 60), 'left':round(total * (1 - share) / speed) if total else 0,
                          'started':bool(row['chapter'] or row['share'] or row['block']), 'missing':not self.file(row).exists()})
        return {'books':books, 'days':days, 'met':met, 'marks':marks}

    def met_today(self, db):
        """Words looked up in books today and not collected, to pick from when the reading is over; the book is the last one."""
        rows = db.execute('''SELECT l.book,COUNT(DISTINCT l.word) FROM book_lookups l JOIN books b ON b.id=l.book
            LEFT JOIN cards c ON c.word=l.word AND c.deleted_at IS NULL WHERE l.created>=? AND c.id IS NULL
            GROUP BY l.book ORDER BY MAX(l.created) DESC''', (self.app.day_start(self.app.study_day(self.app.now())).isoformat(),)).fetchall()
        return {'book':rows[0][0], 'count':rows[0][1]} if rows else None

    def days(self, db):
        """Minutes read on each of the last seven days, today last."""
        today = self.app.study_day(self.app.now())
        found = dict(db.execute('SELECT day,SUM(seconds) FROM book_days GROUP BY day ORDER BY day DESC LIMIT 14'))
        week = [(today - timedelta(days=back)).isoformat() for back in range(6, -1, -1)]
        return [{'day':day, 'minutes':round(found.get(day, 0) / 60)} for day in week]

    def speed(self, db, ident=None):
        """Characters a minute, from what this reader has read; a book has its own once there is enough of it."""
        for book in ((ident, '%') if ident else ('%',)):
            seconds, characters = db.execute('''SELECT COALESCE(SUM(seconds),0),COALESCE(SUM(characters),0) FROM book_days
                WHERE characters>0 AND book LIKE ?''', (book,)).fetchone()
            if seconds >= 900 and characters > 5000:
                return max(150, min(2500, characters * 60 / seconds))
        return SPEED

    # -- reading

    def open(self, ident):
        """Everything the reader needs once: contents, the place, highlights."""
        row = self.row(ident)
        if not self.file(row).exists():
            raise ValueError('书的文件不在这台电脑上。重新添加同一个文件，就能接着读。')
        row, meta = self.ready(row)
        toc = meta.get('toc', []) if row['kind'] == 'pdf' else json.loads(self.part(row['id'], 'book.json'))['toc']
        with self.app.connect() as db:
            db.execute('UPDATE books SET opened=? WHERE id=?', (self.app.now().isoformat(), row['id']))
            speed = self.speed(db, row['id'])
        return {'id':row['id'], 'title':row['title'], 'author':row['author'], 'kind':row['kind'], 'url':meta.get('url', ''), 'site':meta.get('site', ''),
                'date':meta.get('date', ''), 'sizes':meta['sizes'], 'pages':meta.get('pages', 0), 'toc':toc, 'speed':round(speed),
                'place':{'n':row['chapter'], 'block':row['block'], 'share':row['share']}, 'marks':self.marks(row['id'])}

    def part(self, ident, name):
        try:
            with zipfile.ZipFile(self.pack(ident)) as pack:
                return pack.read(name)
        except (KeyError, OSError, zipfile.BadZipFile) as error:
            raise ValueError('这本书的内容打不开了，请重新添加。') from error

    def chapter(self, ident, n):
        row, meta = self.ready(self.row(ident))
        n = max(0, min(n, len(meta['sizes']) - 1))
        return {'n':n, 'blocks':json.loads(self.part(row['id'], f'c/{n}.json'))}

    def image(self, ident, path):
        """(bytes, type) of a picture in the book."""
        row = self.row(ident)
        mime = IMAGES.get(PurePosixPath(path).suffix.lower())
        if not mime:
            raise ValueError('这张图片打不开。')
        if row['kind'] in ('epub', 'docx'):
            with book_formats.Archive(self.file(row)) as book:
                return book.read(path), mime
        return self.part(row['id'], 'i/' + path), mime

    def cover(self, ident):
        row, meta = self.ready(self.row(ident))
        if not meta.get('cover'):
            raise ValueError('这本书没有封面。')
        if row['kind'] == 'pdf':
            return (self.folder() / f"{row['id']}.jpg").read_bytes(), 'image/jpeg'
        return self.image(ident, meta['cover'])

    def place(self, data):
        """Remember where reading stopped, and how long and how much was read since the last time."""
        n, block, share = data.get('n'), data.get('block'), data.get('share')
        if type(n) is not int or type(block) is not int or type(share) not in (int, float) or not 0 <= n < 100_000 or not 0 <= block < 1_000_000:
            raise ValueError('阅读位置格式不正确。')
        seconds, characters = (max(0, min(limit, int(data.get(key) or 0))) for key, limit in (('seconds', 900), ('characters', 60_000)))
        ident = str(data.get('id'))
        with self.app.connect() as db:
            changed = db.execute('UPDATE books SET chapter=?,block=?,share=? WHERE id=?', (n, block, max(0, min(1, float(share))), ident)).rowcount
            if changed and seconds:
                db.execute('''INSERT INTO book_days VALUES(?,?,?,?) ON CONFLICT(day,book) DO UPDATE SET
                    seconds=seconds+excluded.seconds, characters=characters+excluded.characters''',
                           (self.app.study_day(self.app.now()).isoformat(), ident, seconds, characters))
        return {'ok':True}

    def details(self, data):
        """A new title or author, or what the page learned from a PDF: pages, contents, cover."""
        row = self.row(data.get('id'))
        meta = json.loads(row['meta'])
        title = ' '.join(self.app.text_field(data, 'title', 400).split())[:160]
        author = ' '.join(self.app.text_field(data, 'author', 400).split())[:160]
        if row['kind'] == 'pdf' and 'pages' in data:
            if type(data['pages']) is not int or not 0 < data['pages'] < 100_000:
                raise ValueError('页数不正确。')
            meta['pages'] = data['pages']
            meta['toc'] = [{'title':str(entry['title'])[:160], 'n':int(entry['n']), 'block':0, 'depth':max(0, min(3, int(entry['depth'])))}
                           for entry in list(data.get('toc') or [])[:3000] if 0 <= int(entry['n']) < meta['pages']]
            if data.get('cover'):
                raw = base64.b64decode(str(data['cover'])[:2_000_000])
                if raw[:3] == b'\xff\xd8\xff':
                    (self.folder() / f"{row['id']}.jpg").write_bytes(raw)
                    meta['cover'] = 'jpg'
        with self.app.connect() as db:
            db.execute('UPDATE books SET title=?,author=?,meta=? WHERE id=?',
                       (title or row['title'], author if 'author' in data else row['author'], json.dumps(meta, ensure_ascii=False), row['id']))
        return {'ok':True, 'title':title or row['title']}

    def delete(self, data):
        """Take Leaf's copy off the shelf. Collected words, sentences and highlights stay."""
        row = self.row(data.get('id'))
        with self.app.connect() as db:
            if db.execute('SELECT 1 FROM book_marks WHERE book=?', (row['id'],)).fetchone():
                db.execute('INSERT OR REPLACE INTO book_titles VALUES(?,?,?)', (row['id'], row['title'], row['author']))
            db.execute('DELETE FROM books WHERE id=?', (row['id'],))
        for path in (self.file(row), self.pack(row['id']), self.folder() / f"{row['id']}.jpg"):
            path.unlink(missing_ok=True)
        return self.shelf()

    # -- finding text

    def search(self, ident, query):
        row, meta = self.ready(self.row(ident))
        wanted = re.sub(r'\s+', ' ', query.replace('’', "'")).strip()
        if len(wanted) < 2 or row['kind'] == 'pdf':
            return {'hits':[], 'more':False}
        spelled = r'\s+'.join(re.escape(part).replace("'", "['’]") for part in wanted.split(' '))
        pattern = re.compile((r'(?<![A-Za-z])' if wanted[0].isalpha() else '') + spelled, re.I)
        pack, hits = self.pack(row['id']), []
        for n, blocks in enumerate(read_texts(pack, pack.stat().st_mtime_ns, len(meta['sizes']))):
            for i, text in enumerate(blocks):
                for match in pattern.finditer(text):
                    if len(hits) == 200:
                        return {'hits':hits, 'more':True}
                    left = max(0, match.start() - 50)
                    left = text.find(' ', left, match.start()) + 1 if left else 0
                    hits.append({'n':n, 'block':i, 'start':match.start(), 'stop':match.end(), 'before':('…' if left else '') + text[left:match.start()],
                                 'hit':match[0], 'after':text[match.end():match.end() + 90]})
        return {'hits':hits, 'more':False}

    # -- highlights

    def marks(self, ident):
        with self.app.connect() as db:
            return [dict(row) for row in db.execute('''SELECT id,n,block,start,last,stop,text,note,color,created FROM book_marks
                WHERE book=? ORDER BY n,block,start''', (ident,))]

    def all_marks(self):
        """Every highlight, book by book, the book marked last first. Books no longer on the shelf keep their name."""
        with self.app.connect() as db:
            marks = [dict(row) for row in db.execute('SELECT id,book,n,block,start,last,stop,text,note,color,created FROM book_marks ORDER BY n,block,start')]
            names = {row['book']:{'title':row['title'], 'author':row['author'], 'kind':''} for row in db.execute('SELECT * FROM book_titles')}
            rows = {row['id']:dict(row) for row in db.execute('SELECT * FROM books')}
        found = {}
        for mark in marks:
            found.setdefault(mark.pop('book'), []).append(mark)
        books = []
        for ident, mine in found.items():
            row, contents = rows.get(ident), []
            here = bool(row) and self.file(row).exists()
            if here:
                try:
                    contents = json.loads(row['meta']).get('toc', []) if row['kind'] == 'pdf' else json.loads(self.part(ident, 'book.json'))['toc']
                except ValueError:
                    pass                          # the contents are made again when the book is opened
            for mark in mine:
                at = (mark['n'], mark['block'])
                mark['chapter'] = next((entry['title'] for entry in reversed(contents) if (entry['n'], entry['block']) <= at), '')
            name = row or names.get(ident) or {'title':'已从书架移除的书', 'author':'', 'kind':''}
            books.append({'id':ident, 'title':name['title'], 'author':name['author'], 'kind':name['kind'], 'here':here, 'marks':mine})
        return {'books':sorted(books, key=lambda book: max(mark['created'] for mark in book['marks']), reverse=True)}

    def mark(self, data):
        """Add a highlight, change its note or colour, or take it away. A new one may take the place of those it covers (`replaces`)."""
        ident = str(data.get('id') or '')
        color, note = data.get('color') or COLORS[0], self.app.text_field(data, 'note', 5000)
        if color not in COLORS:
            raise ValueError('没有这种颜色。')
        with self.app.connect() as db:
            if data.get('delete') is True:
                db.execute('DELETE FROM book_marks WHERE id=?', (ident,))
            elif ident:
                if not db.execute('UPDATE book_marks SET note=?,color=? WHERE id=?', (note, color, ident)).rowcount:
                    raise ValueError('这条划线已经删除了。')
            else:
                numbers = [data.get(key) for key in ('n', 'block', 'start', 'last', 'stop')]
                text = self.app.text_field(data, 'text', 20_000)
                if not all(type(value) is int and 0 <= value < 10_000_000 for value in numbers) or not text or not IDENT.fullmatch(str(data.get('book'))):
                    raise ValueError('这段文字不能划线。')
                replaces = data.get('replaces') or []
                if not isinstance(replaces, list) or len(replaces) > 1000 or not all(isinstance(each, str) for each in replaces):
                    raise ValueError('这段文字不能划线。')
                db.executemany('DELETE FROM book_marks WHERE id=? AND book=?', [(each, data['book']) for each in replaces])
                ident = secrets.token_hex(8)
                db.execute('INSERT INTO book_marks VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                           (ident, data['book'], *numbers, text, note, color, self.app.now().isoformat()))
        return {'ok':True, 'id':ident}

    # -- words

    def looked_up(self, data):
        """Remember a word looked up in a book, to pick from after reading; or take one off that list."""
        book, word = str(data.get('book')), self.app.text_field(data, 'word', 120)
        n, block = data.get('n'), data.get('block')
        with self.app.connect() as db:
            if data.get('forget') is True:
                db.execute('DELETE FROM book_lookups WHERE book=? AND word=?', (book, word))
                return {'times':0}
            if not IDENT.fullmatch(book) or not word or type(n) is not int or type(block) is not int:
                raise ValueError('查词记录格式不正确。')
            db.execute('''INSERT INTO book_lookups VALUES(?,?,?,?,?,?,1,?) ON CONFLICT(book,word) DO UPDATE SET form=excluded.form, n=excluded.n,
                block=excluded.block, sentence=excluded.sentence, times=times+1, created=excluded.created''',
                       (book, word, self.app.text_field(data, 'form', 120), n, block, self.app.text_field(data, 'sentence', 1000), self.app.now().isoformat()))
            return {'times':db.execute('SELECT times FROM book_lookups WHERE book=? AND word=?', (book, word)).fetchone()[0]}

    def words(self, ident):
        """Words met in this book: collected ones, and ones only looked up."""
        row = self.row(ident)
        with self.app.connect() as db:
            self.app.register_definition_resolver(db)
            saved = [dict(item) for item in db.execute('''SELECT c.id, c.word, leaf_definition(c.word,d.meaning,c.meaning) AS gloss,
                    MAX(e.id) AS last, e.context AS sentence, l.url
                FROM source_links l JOIN encounters e ON e.source=l.source JOIN cards c ON c.id=e.card_id AND c.deleted_at IS NULL
                LEFT JOIN definition_overrides d ON d.word=c.word WHERE l.url LIKE ? GROUP BY c.id ORDER BY last DESC''', (f"leaf:book/{row['id']}/%",))]
            collected = {item[0] for item in db.execute('SELECT word FROM cards WHERE deleted_at IS NULL')}
            looked = [dict(item) for item in db.execute('''SELECT word,form,n,block,sentence,times,created FROM book_lookups
                WHERE book=? ORDER BY created DESC LIMIT 500''', (row['id'],)) if item['word'] not in collected]
        for item in saved:
            item['n'], item['block'] = map(int, item.pop('url').rsplit('/', 2)[1:])
            item['gloss'] = short_gloss(item['gloss'])
        for item in looked:
            item['gloss'] = short_gloss(self.app.plain_meaning(item['word']))
        return {'saved':saved, 'looked':looked}

    def text_words(self, data):
        """For the words of a page: which are collected, and a short meaning for the harder ones."""
        asked = data.get('words')
        if not isinstance(asked, list) or len(asked) > 20_000 or not all(isinstance(word, str) and len(word) <= 60 for word in asked):
            raise ValueError('词表格式不正确。')
        asked = list(dict.fromkeys(self.app.normalize(word) for word in asked))
        with self.app.connect() as db:
            typing = self.app.get_settings(db).get('typing')
            cards = {word:(ident, bool(known)) for word, ident, known in db.execute(f'''SELECT c.word,c.id,{learning.LEARNED_SQL}
                FROM cards c LEFT JOIN study_state s ON s.card_id=c.id WHERE c.deleted_at IS NULL''', {'typing':int(bool(typing))})}
        bases, ranks = {word:{word} for word in asked}, {}
        lexicon = self.app.lexicon()
        for form, word in some(lexicon, 'SELECT lower(form),lower(word) FROM forms WHERE form IN (?)', asked):
            bases[form].add(word)
        for form, exchange in some(lexicon, "SELECT lower(word),exchange FROM words WHERE word IN (?) AND exchange LIKE '%0:%'", asked):
            bases[form].update(part[2:] for part in exchange.split('/') if part[:2] == '0:' and len(part) > 2)
        for word, rank in some(lexicon, 'SELECT lower(word),MIN(rank) FROM words WHERE word IN (?) GROUP BY lower(word)', sorted(set().union(*bases.values()))) if asked else ():
            ranks[word] = rank or 999_999
        saved, hints = {}, {}
        for form, words in bases.items():
            mine = next((word for word in sorted(words, key=lambda word: word != form) if word in cards), None)
            if mine:
                saved[form] = [cards[mine][0], mine, int(cards[mine][1])]
            rank = min((ranks.get(word, 999_999) for word in words), default=999_999)
            if HARD <= rank < 200_000 and not (mine and cards[mine][1]):
                best = min(words, key=lambda word: (ranks.get(word, 999_999), word != form))
                hint = tiny_gloss(self.app.plain_meaning(best))
                if hint:
                    hints[form] = [hint, rank]
        return {'saved':saved, 'hints':hints}


def some(db, query, values, size=500):
    """Rows for a long list of values, asked in portions."""
    for at in range(0, len(values), size):
        part = values[at:at + size]
        yield from map(tuple, db.execute(query.replace('(?)', f"({','.join('?' * len(part))})"), part))


def short_gloss(meaning, limit=44):
    """The common senses of a definition on one line."""
    lines = [line.strip() for line in str(meaning or '').splitlines() if line.strip()]
    common = [line.replace('【常用】', '') for line in lines if '【常用】' in line] or lines
    text = '；'.join(re.sub(r'^[^：]{1,4}：', '', line) for line in common)
    return text if len(text) <= limit else text[:limit - 1] + '…'


def tiny_gloss(meaning):
    """The first meaning in a few characters, to stand above a word."""
    text = re.sub(r'（[^）]*）|\([^)]*\)|\[[^\]]*\]|<[^>]*>', '', short_gloss(meaning, 200))
    text = re.sub(r'^\s*[a-z]{1,6}\.\s*', '', text)
    first = next((part.strip() for part in re.split(r'[；;，,、。/\s]+', text) if re.search('[\u4e00-\u9fff]', part)), '')
    return first if len(first) <= 8 else ''


@lru_cache(maxsize=2)
def read_texts(path, _stamp, count):
    """[[text of each block] of each chapter], kept for the last books searched."""
    with zipfile.ZipFile(path) as pack:
        return [[text_of(block.get('h', '')) for block in json.loads(pack.read(f'c/{n}.json'))] for n in range(count)]
