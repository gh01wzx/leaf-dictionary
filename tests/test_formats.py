"""Every book format is read into the same plain blocks. The books here are written by the tests themselves."""
import io
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from helpers import TempData, app
import book_formats
import books
import kindle

PNG = b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' + struct.pack('>II', 320, 200) + b'\x08\x02\0\0\0' + b'\0' * 200
B32 = '0123456789ABCDEFGHIJKLMNOPQRSTUV'


def base32(value, width):
    text = ''
    while value or len(text) < width:
        value, rest = divmod(value, 32)
        text = B32[rest] + text
    return text


# ---------------------------------------------------------------- a small Kindle writer

def palmdoc(data):
    """Compress a little, so that literals, copies, spaces and escapes all occur."""
    out, i = bytearray(), 0
    while i < len(data):
        window = data[max(0, i - 2047):i]
        size = next((size for size in range(10, 2, -1) if len(data) - i >= size and data[i:i + size] in window), 0)
        if size:
            distance = len(window) - window.rfind(data[i:i + size])
            out += struct.pack('>H', 0x8000 | distance << 3 | size - 3)
            i += size
        elif data[i] == 0x20 and i + 1 < len(data) and 0x40 <= data[i + 1] < 0x80:
            out.append(data[i + 1] | 0x80)
            i += 2
        elif data[i] >= 0x80 or 0 < data[i] < 9:
            out += bytes([1, data[i]])
            i += 1
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def huffman(data):
    """Records of a HUFF/CDIC dictionary of single bytes (8-bit codes) and one word made of other codes."""
    entries = [bytes([n]) for n in range(255)] + [bytes([255 - ord(c) for c in 'the '])]      # entry 255 is itself compressed
    short = b''.join(struct.pack('>I', 255 << 8 | 0x80 | 8) for _ in range(256))
    huff = b'HUFF' + struct.pack('>IIIII', 24, 24, 24 + 1024, 0, 0) + short + b'\0' * 256
    table, body = b'', b''
    for n, entry in enumerate(entries):
        table += struct.pack('>H', 512 + len(body))
        body += struct.pack('>H', len(entry) | (0x8000 if n < 255 else 0)) + entry
    cdic = b'CDIC' + struct.pack('>III', 16, 256, 8) + table + body
    out, i = bytearray(), 0
    while i < len(data):
        if data[i:i + 4] == b'the ':
            out.append(0)
            i += 4
        else:
            out.append(255 - data[i])
            i += 1
    return [huff, cdic], bytes(out)


def varint(value):
    out = [value & 0x7F | 0x80]
    while value > 0x7F:
        value >>= 7
        out.insert(0, value & 0x7F)
    return bytes(out)


def index(rows, tags, texts=()):
    """INDX records: header with TAGX, one record of rows, one of texts. rows: [(name, {tag: values})]"""
    tagx = b''.join(struct.pack('>BBBB', tag, width, 1 << i, 0) for i, (tag, width) in enumerate(tags)) + b'\0\0\0\1'
    head = b'INDX' + struct.pack('>IIIIIIIIIIIII', 192, 0, 0, 0, 0, 1, 65001, 0, len(rows), 0, 0, 0, 1 if texts else 0)
    head = head.ljust(192, b'\0') + b'TAGX' + struct.pack('>II', 12 + len(tagx), 1) + tagx
    body, places = b'', []
    for name, values in rows:
        places.append(192 + len(body))
        control = sum(1 << i for i, (tag, _) in enumerate(tags) if tag in values)
        body += bytes([len(name)]) + name.encode() + bytes([control]) + b''.join(varint(v) for tag, _ in tags for v in values.get(tag, ()))
    data = b'INDX' + struct.pack('>IIIIIII', 192, 0, 0, 0, 192 + len(body), len(rows), 65001)
    data = data.ljust(192, b'\0') + body + b'IDXT' + b''.join(struct.pack('>H', place) for place in places)
    text = b''.join(varint(len(item.encode())) + item.encode() for item in texts)
    return [head, data, *([text] if texts else [])]


def text_places(texts):
    places, at = [], 0
    for item in texts:
        places.append(at)
        at += len(varint(len(item.encode()))) + len(item.encode())
    return places


def database(records, name=b'sample'):
    offset = 78 + 8 * len(records) + 2
    head = name.ljust(32, b'\0') + b'\0' * 28 + b'BOOKMOBI' + b'\0' * 8 + struct.pack('>H', len(records))
    for n, record in enumerate(records):
        head += struct.pack('>II', offset, n)
        offset += len(record)
    return head + b'\0\0' + b''.join(records)


def header(version, compression, length, count, title, fields, exth, encryption=0):
    raw = bytearray(280)
    struct.pack_into('>HHIHHHH', raw, 0, compression, 0, length, count, 4096, encryption, 0)
    raw[16:20] = b'MOBI'
    extra = b''.join(struct.pack('>II', kind, 8 + len(value)) + value for kind, value in exth)
    extra = b'EXTH' + struct.pack('>II', 12 + len(extra), len(exth)) + extra
    for at, value in {20:264, 24:2, 28:65001, 36:version, 84:280 + len(extra), 88:len(title), 128:0x40, 244:0xFFFFFFFF, 192:0xFFFFFFFF, **fields}.items():
        struct.pack_into('>I', raw, at, value)
    return bytes(raw) + extra + title + b'\0\0'


def cut_text(raw, pack, flags):
    """Text records of 4096 bytes; with the trailing bytes some books carry."""
    parts = [raw[at:at + 4096] for at in range(0, len(raw), 4096)]
    return [pack(part) + (b'\0' if flags & 1 else b'') + (b'xy\x83' if flags & 2 else b'') for part in parts]


def old_book(compression=2, flags=3, encryption=0):
    pages = ['<html><head><guide></guide></head><body><h1>The Old Clock</h1><p>By A. Writer</p>',
             '<h2>Chapter 1</h2><p>He looked at the clock — <i>vexed</i>, as the rain fell. <a filepos=%010d>See note</a></p><img recindex="00001">'
             + '<p>' + 'The clock struck the hour and the house was still. ' * 150 + '</p>',
             '<h2>Chapter 2</h2><p>Note: the clock was old.</p></body></html>']
    raw = '<mbp:pagebreak/>'.join(pages)
    second = len(raw.split('<h2>Chapter 1')[0].encode())
    raw = (raw % (raw % 0).encode().index(b'<p>Note')).encode()
    third = raw.index(b'<h2>Chapter 2')
    dictionary, pack = [], palmdoc
    if compression == 17480:
        dictionary, pack = huffman(b'')[0], lambda part: huffman(part)[1]
    parts = cut_text(raw, pack, flags)
    titles = ['Chapter 1', 'Chapter 2']
    where = text_places(titles)
    contents = index([(str(n), {1:[place], 3:[where[n]], 4:[0]}) for n, place in enumerate((second, third))], [(1, 1), (3, 1), (4, 1)], titles)
    first = 1 + len(parts)
    fields = {112:first, 116:len(dictionary), 244:first + len(dictionary), 108:first + len(dictionary) + len(contents), 240:flags}
    head = header(6, compression, len(raw), len(parts), b'The Old Clock', fields, [(100, b'A. Writer'), (201, struct.pack('>I', 0))], encryption)
    return database([head, *parts, *dictionary, *contents, PNG])


def new_book(joint=False):
    skeleton = '<html><head><link rel="stylesheet" href="kindle:flow:0001?mime=text/css"/></head><body></body></html>'
    fragments = [['<h1 class="t">One</h1>', '<p>The <span class="i">meadow</span> was quiet.<img src="kindle:embed:0001?mime=image/png"/></p>'],
                 ['<h1 class="t">Two</h1><p>Go <a href="kindle:pos:fid:0001:off:%s">back</a> to the meadow.</p>' % base32(0, 10)]]
    flow, spots, rows, pages = '', [], [], []
    for page in fragments:
        start, at = len(flow), len(flow) + skeleton.index('</body>')
        pages.append((f'SKEL{len(pages):010d}', {1:[len(page)], 6:[start, len(skeleton)]}))
        flow += skeleton
        for text in page:
            rows.append((f'{at:010d}', {2:[0], 3:[len(pages) - 1], 4:[len(rows)], 6:[0, len(text)]}))
            spots.append(at)
            at += len(text)
            flow += text
    css = '.i{font-style:italic} .t{font-weight:bold}'
    raw = (flow + css).encode()
    parts = cut_text(raw, palmdoc, 0)
    titles = ['One', 'Two']
    where = text_places(titles)
    tables = [index(rows, [(2, 1), (3, 1), (4, 1), (6, 2)], ['P-//*[@aid=\'0\']']), index(pages, [(1, 1), (6, 2)]),
              index([(str(n), {3:[where[n]], 4:[0], 6:[(0, 2)[n], 0]}) for n in range(2)], [(3, 1), (4, 1), (6, 2)], titles),
              [b'FDST' + struct.pack('>IIIIII', 12, 2, 0, len(flow), len(flow), len(raw))]]
    at, places = 1 + len(parts), []
    for table in tables:
        places.append(at)
        at += len(table)
    fields = {248:places[0], 252:places[1], 244:places[2], 192:places[3], 108:at, 240:0}
    records = [header(8, 2, len(raw), len(parts), b'The Meadow', fields, [(100, b'B. Writer'), (503, b'The Meadow, Again')]), *parts, *sum(tables, [])]
    if not joint:
        return database([*records, PNG])
    old = [header(6, 1, 5, 1, b'Old', {108:2, 240:0}, [(121, struct.pack('>I', 4))]), b'<p>x</p>', PNG, b'BOUNDARY']
    return database([*old, *records])


class KindleTests(unittest.TestCase):
    def read(self, raw):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'book.mobi'
            path.write_bytes(raw)
            self.assertEqual(book_formats.kind_of(raw[:4096], 'x.bin'), 'mobi')
            return book_formats.read(path, 'mobi')

    def test_old_books(self):
        for compression, flags in ((2, 0), (2, 3), (17480, 0), (17480, 3)):
            with self.subTest(compression=compression, flags=flags):
                book = self.read(old_book(compression, flags))
                self.assertEqual((book['title'], book['author'], len(book['docs'])), ('The Old Clock', 'A. Writer', 3))
                self.assertEqual([entry[0] for entry in book['toc']], ['Chapter 1', 'Chapter 2'])
                chapters, toc = books.arrange(book, lambda name: book['images'].get(name))
                self.assertEqual(chapters[1][1]['h'], 'He looked at the clock — <em>vexed</em>, as the rain fell. <a data-to="2:1">See note</a>')
                self.assertEqual(chapters[1][2], {'k':'img', 'src':'1.png', 'alt':'', 'w':320, 't':200})
                self.assertEqual(chapters[1][3]['h'].count('The clock struck the hour'), 150)
                self.assertEqual([(entry['n'], entry['block']) for entry in toc], [(1, 0), (2, 0)])
                self.assertEqual(book['cover'], '1.png')

    def test_new_books(self):
        for joint in (False, True):
            with self.subTest(joint=joint):
                book = self.read(new_book(joint))
                self.assertEqual((book['title'], book['author']), ('The Meadow, Again', 'B. Writer'))
                chapters, toc = books.arrange(book, lambda name: book['images'].get(name))
                self.assertEqual([block['k'] for block in chapters[0]], ['h1', 'p'])
                self.assertIn('The <em>meadow</em> was quiet.', chapters[0][1]['h'])
                self.assertIn('width="320"', chapters[0][1]['h'])
                self.assertEqual(chapters[1][1]['h'], 'Go <a data-to="0:1">back</a> to the meadow.')
                self.assertEqual([(entry['title'], entry['n']) for entry in toc], [('One', 0), ('Two', 1)])

    def test_protected_and_damaged(self):
        with self.assertRaisesRegex(ValueError, 'DRM'):
            self.read(old_book(encryption=2))
        whole = old_book()
        for size in (300, len(whole) // 3, len(whole) - 300):
            with self.assertRaises(ValueError):
                book = self.read(whole[:size])
                raise ValueError(book['title'])      # a picture may be missing, but nothing else may break


class DocumentTests(unittest.TestCase):
    def read(self, name, raw):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            path.write_bytes(raw)
            return book_formats.read(path, book_formats.kind_of(raw[:4096], name))

    def test_fb2(self):
        import base64
        raw = f"""<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
            <description><title-info><author><first-name>Ann</first-name><last-name>Lee</last-name></author><book-title>Rain</book-title>
            <coverpage><image l:href="#c.png"/></coverpage></title-info></description>
            <body><section><title><p>One</p></title><p>It <emphasis>rained</emphasis>.<a l:href="#n1" type="note">1</a></p></section>
            <section><title><p>Two</p></title><p>It stopped.</p></section></body>
            <body name="notes"><section id="n1"><p>A note.</p></section></body><binary id="c.png" content-type="image/png">{base64.b64encode(PNG).decode()}</binary></FictionBook>"""
        book = self.read('rain.fb2', raw.encode())
        chapters, toc = books.arrange(book, lambda name: book['images'].get(name))
        self.assertEqual((book['title'], book['author'], book['cover']), ('Rain', 'Ann Lee', 'c.png'))
        self.assertEqual([entry['title'] for entry in toc], ['One', 'Two'])
        self.assertEqual(chapters[0][1]['h'], 'It <em>rained</em>.<a data-to="2:0">1</a>')
        self.assertEqual(chapters[2][0]['h'], 'A note.')

    def test_docx(self):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        paragraph = lambda text, style='', look='': f'<w:p><w:pPr>{f"""<w:pStyle w:val="{style}"/>""" if style else ""}</w:pPr><w:r><w:rPr>{look}</w:rPr><w:t>{text}</w:t></w:r></w:p>'  # noqa: E731
        body = (paragraph('First', 'H1') + paragraph('A quiet day.', '', '<w:i/>') + paragraph('Second', 'H1') + paragraph('Rain &amp; wind.')
                + '<w:tbl><w:tr><w:tc>' + paragraph('a') + '</w:tc><w:tc>' + paragraph('b') + '</w:tc></w:tr></w:tbl>')
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as file:
            file.writestr('word/document.xml', f'<w:document {w}><w:body>{body}</w:body></w:document>')
            file.writestr('word/styles.xml', f'<w:styles {w}><w:style w:styleId="H1"><w:name w:val="heading 1"/></w:style></w:styles>')
            file.writestr('docProps/core.xml', '<c xmlns:d="x"><d:title>Weather</d:title><d:creator>Me</d:creator></c>')
        book = self.read('w.docx', stream.getvalue())
        self.assertEqual((book['title'], book['author'], [entry[0] for entry in book['toc']]), ('Weather', 'Me', ['First', 'Second']))
        self.assertEqual(book['docs'][0]['blocks'][1], {'k':'p', 'h':'<em>A quiet day.</em>'})
        self.assertEqual(book['docs'][1]['blocks'][1:], [{'k':'p', 'h':'Rain &amp; wind.'}, {'k':'table', 'h':'<tr><td>a</td><td>b</td></tr>'}])

    def test_markdown_and_text(self):
        book = self.read('a.md', b'# Notes\n\nSome *light* rain\nand **wind**. <script>x</script>\n\n1. one\n2. two\n\n> said\n\n## Next\n\n[a link](https://a.org/b)\n')
        self.assertEqual(book['title'], 'Notes')
        self.assertEqual(book['docs'][0]['blocks'][1]['h'], 'Some <em>light</em> rain and <strong>wind</strong>. &lt;script&gt;x&lt;/script&gt;')
        self.assertEqual([(b['k'], b.get('n')) for b in book['docs'][0]['blocks'][2:]], [('li', '1.'), ('li', '2.'), ('quote', None)])
        self.assertEqual(book['docs'][1]['blocks'][1]['h'], '<a href="https://a.org/b">a link</a>')
        book = self.read('a.txt', ('CHAPTER I\n\n' + 'It was a dark night and the rain fell in torrents, except at\noccasional intervals when it was checked by a violent gust.\n\n' * 3 + 'CHAPTER II\n\nMorning came.\n').encode())
        self.assertEqual([entry[0] for entry in book['toc']], ['CHAPTER I', 'CHAPTER II'])
        self.assertIn('torrents, except at occasional', book['docs'][0]['blocks'][1]['h'])

    def test_a_web_article(self):
        words = 'The river had risen in the night, and the lower fields were under water. ' * 4
        page = f"""<html><head><title>Floods | The Paper</title><meta property="og:title" content="Floods in the valley"><meta property="og:site_name" content="The Paper"></head>
            <body><nav><a href="/">Home</a><p>{'menu, menu, menu, ' * 9}</p></nav><div id="cookie-banner"><p>{'We use cookies, really, ' * 9}</p></div>
            <main><article><h1>Floods in the valley</h1><div class="social-share"><p>Share this</p></div><p>{words}<a href="https://a.org/x">More</a></p>
            <p>{words}</p><aside><p>{'Subscribe, now, ' * 9}</p></aside><h2>After</h2><p>{words}</p><script>alert(1)</script></article></main>
            <footer><p>{'Terms, privacy, ' * 9}</p></footer></body></html>"""
        book = book_formats.read_article(page, 'https://paper.example/floods')
        self.assertEqual((book['title'], book['site']), ('Floods in the valley', 'The Paper'))
        self.assertEqual([block['k'] for block in book['docs'][0]['blocks']], ['h1', 'p', 'p', 'h2', 'p'])
        self.assertTrue(book['docs'][0]['blocks'][1]['h'].endswith('<a href="https://a.org/x">More</a>'))
        with self.assertRaisesRegex(ValueError, '没有在这个网页里找到'):
            book_formats.read_article('<html><body><p>Please sign in.</p></body></html>')

    def test_styles_carry_meaning_only(self):
        styles = book_formats.Styles(['.i, em.x { font-style: italic } .h{display:none} .big{font-size:1.6em;text-align:center} .n{font-weight:400;color:red}'])
        doc = book_formats.parse('<body><p class="big">The Title</p><p>He was <span class="i">so</span><span class="i"> vexed</span>.</p><p class="h">no</p>'
                                 '<p onclick="x()">5 &lt; 6 <a href="javascript:x()">here</a></p><ol><li><p>one</p><p>more</p></li><li>two</li></ol>'
                                 '<table><tr><td>a</td><td>b</td></tr><tr><td>c</td><td>d</td></tr></table></body>', 'a.xhtml', styles)
        self.assertEqual([(b['k'], b['h']) for b in doc['blocks'][:3]], [('h2', 'The Title'), ('p', 'He was <em>so vexed</em>.'), ('p', '5 &lt; 6 here')])
        self.assertEqual([b.get('n') for b in doc['blocks'][3:6]], ['1.', '', '2.'])
        self.assertEqual(doc['blocks'][6]['k'], 'table')

    def test_what_cannot_be_read_says_why(self):
        for name, raw, reason in (('a.kfx', b'CONT', 'KFX'), ('a.azw3', b'nothing', '下载完'), ('a.cbz', b'xx', 'CBZ'), ('a.exe', b'MZ', '能打开的有')):
            with self.assertRaisesRegex(ValueError, reason):
                book_formats.kind_of(raw, name)
        self.assertEqual(book_formats.kind_of(b'%PDF-1.7', 'x'), 'pdf')
        self.assertEqual(book_formats.kind_of(b'  <!DOCTYPE html><html>', 'saved'), 'html')


if __name__ == '__main__':
    unittest.main()
