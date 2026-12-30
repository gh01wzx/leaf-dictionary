"""Kindle books: MOBI (KF7) and AZW3 (KF8), without protection.

A Kindle file is a small database of records. The text is one long compressed stream; KF8
cuts it into page skeletons with fragments that have to be put back, and keeps tables of
positions for the contents and links. The result is handed to book_formats as ordinary markup.
"""
import re

import book_formats

NONE = 0xFFFFFFFF


def number(raw, at, size=4):
    return int.from_bytes(raw[at:at + size], 'big')


# -------------------------------------------------------------- compression

def unpack_palmdoc(raw):
    out, i, size = bytearray(), 0, len(raw)
    while i < size:
        byte = raw[i]
        i += 1
        if 1 <= byte <= 8:
            out += raw[i:i + byte]
            i += byte
        elif byte < 0x80:
            out.append(byte)
        elif byte >= 0xC0:
            out.append(0x20)
            out.append(byte ^ 0x80)
        elif i < size:
            pair = byte << 8 | raw[i]
            i += 1
            distance, length = pair >> 3 & 0x7FF, (pair & 7) + 3
            if not distance or distance > len(out):
                raise ValueError('这本书的文字已损坏。')
            if distance >= length:
                start = len(out) - distance
                out += out[start:start + length]
            else:
                for _ in range(length):
                    out.append(out[-distance])
    return bytes(out)


class Huffman:
    """The HUFF/CDIC compression of larger Kindle books."""

    def __init__(self, records):
        table = records[0]
        if table[:4] != b'HUFF':
            raise ValueError('这本书的文字已损坏。')
        first, second = number(table, 8), number(table, 12)
        self.short = []
        for i in range(256):
            value = number(table, first + i * 4)
            self.short.append((value & 0x80, value & 0x1F, value >> 8))
        self.long = [(0, 0)] + [(number(table, second + i * 8), number(table, second + i * 8 + 4)) for i in range(32)]
        self.words = []
        for record in records[1:]:
            head, total, bits = number(record, 4), number(record, 8), number(record, 12)
            body = record[head:]
            for i in range(min(1 << bits, total - len(self.words))):
                at = number(body, i * 2, 2)
                size = number(body, at, 2)
                self.words.append((body[at + 2:at + 2 + (size & 0x7FFF)], bool(size & 0x8000)))

    def unpack(self, raw, depth=0):
        if depth > 32:
            raise ValueError('这本书的文字已损坏。')
        out, bits, value, at = bytearray(), len(raw) * 8, int.from_bytes(raw + b'\0\0\0\0', 'big'), 0
        width = bits + 32
        while at < bits:
            window = value >> width - at - 32 & 0xFFFFFFFF
            found, length, top = self.short[window >> 24]
            if not found:
                while length < 32 and window >> 32 - length < self.long[length][0]:
                    length += 1
                top = self.long[length][1]
            at += length
            if at > bits or not length:
                break
            code = top - (window >> 32 - length)
            if not 0 <= code < len(self.words):
                raise ValueError('这本书的文字已损坏。')
            word, ready = self.words[code]
            if not ready:
                word = self.unpack(word, depth + 1)
                self.words[code] = (word, True)
            out += word
        return bytes(out)


def trailing_size(raw):
    value = 0
    for byte in raw[-4:]:
        if byte & 0x80:
            value = 0
        value = value << 7 | byte & 0x7F
    return value


# -------------------------------------------------------------------- file

class Kindle:
    def __init__(self, raw):
        self.raw = raw
        count = number(raw, 76, 2)
        offsets = [number(raw, 78 + i * 8) for i in range(count)]
        if not count or offsets != sorted(offsets) or offsets[-1] > len(raw):
            raise ValueError('这个文件不完整，可能没有下载完。')
        self.offsets = [*offsets, len(raw)]
        self.start = 0
        self.head = self.record(0)
        self.read_headers()
        self.resources = number(self.head, 108) if self.mobi else count
        boundary = self.extra.get(121)
        if self.version < 8 and boundary and number(boundary, 0) < count:
            # Both kinds in one file: the newer part has the better text.
            old = self.head, self.extra, self.start
            self.start = number(boundary, 0)
            self.head = self.record(0)
            if self.head[16:20] == b'MOBI':
                extra = self.extra
                self.read_headers()
                self.extra = {**extra, **self.extra}
            else:
                self.head, self.extra, self.start = old
                self.read_headers()

    def record(self, n):
        n += self.start
        if not 0 <= n < len(self.offsets) - 1:
            raise ValueError('这本书的内容不完整。')
        return self.raw[self.offsets[n]:self.offsets[n + 1]]

    def read_headers(self):
        head = self.head
        if number(head, 12, 2):
            raise ValueError('这本书有版权保护（DRM），只能在 Kindle 里打开。')
        self.mobi = head[16:20] == b'MOBI'
        self.version = number(head, 36) if self.mobi else 1
        self.encoding = 'utf-8' if self.mobi and number(head, 28) == 65001 else 'cp1252'
        self.extra = {}
        size = number(head, 20) if self.mobi else 0
        if self.mobi and number(head, 128) & 0x40:
            at = 16 + size
            if head[at:at + 4] == b'EXTH':
                position = at + 12
                for _ in range(number(head, at + 8)):
                    kind, length = number(head, position), number(head, position + 4)
                    if length < 8:
                        break
                    self.extra.setdefault(kind, head[position + 8:position + length])
                    position += length
        self.flags = number(head, 240) if size >= 0xE4 and len(head) >= 244 else 0

    def says(self, kind):
        return self.extra.get(kind, b'').decode(self.encoding, 'replace').strip()

    def title(self):
        at, size = number(self.head, 84), number(self.head, 88)
        name = self.head[at:at + size].decode(self.encoding, 'replace') if self.mobi else ''
        return self.says(503) or name.strip() or self.raw[:32].split(b'\0')[0].decode('cp1252', 'replace').replace('_', ' ')

    def text(self):
        compression, count = number(self.head, 0, 2), number(self.head, 8, 2)
        if compression == 17480:
            first, records = number(self.head, 112), number(self.head, 116)
            unpack = Huffman([self.record(first + i) for i in range(records)]).unpack
        elif compression in (1, 2):
            unpack = unpack_palmdoc if compression == 2 else bytes
        else:
            raise ValueError('这本书的压缩方式不支持。')
        entries, parts = bin(self.flags >> 1).count('1'), []
        for n in range(1, count + 1):
            part = self.record(n)
            for _ in range(entries):
                size = trailing_size(part)
                part = part[:-size] if size else part
            if self.flags & 1 and part:
                part = part[:-((part[-1] & 3) + 1)]
            parts.append(unpack(part))
        return b''.join(parts)

    def picture(self, n):
        """Resource n (from 1) as (name, bytes), or None when it is not a picture."""
        try:
            at = self.resources + n - 1
            raw = self.raw[self.offsets[at]:self.offsets[at + 1]] if at >= 0 else b''
        except IndexError:
            return None
        kind = next((ending for start, ending in ((b'\xff\xd8\xff', '.jpg'), (b'\x89PNG', '.png'), (b'GIF8', '.gif')) if raw.startswith(start)), None)
        return (f'{n}{kind}', raw) if kind else None

    # -- index tables: contents, page skeletons, fragments

    def index(self, n):
        """[(name, {tag: values})] and the table of texts it refers to."""
        record = self.record(n)
        if record[:4] != b'INDX':
            raise ValueError('这本书的目录已损坏。')
        head, records, texts_count = number(record, 4), number(record, 24), number(record, 52)
        encoding = 'utf-8' if number(record, 28) == 65001 else 'cp1252'
        tagx = record[head:]
        if tagx[:4] != b'TAGX':
            raise ValueError('这本书的目录已损坏。')
        length, controls = number(tagx, 4), number(tagx, 8)
        table = [tuple(tagx[at:at + 4]) for at in range(12, length, 4)]
        texts = {}
        for i in range(texts_count):
            raw, at = self.record(n + records + 1 + i), 0
            while at < len(raw) and raw[at]:
                size, used = forward(raw, at)
                texts[i * 0x10000 + at] = raw[at + used:at + used + size].decode(encoding, 'replace')
                at += used + size
        rows = []
        for i in range(records):
            raw = self.record(n + 1 + i)
            places = number(raw, 20)
            for j in range(number(raw, 24)):
                at = number(raw, places + 4 + 2 * j, 2)
                size = raw[at]
                rows.append((raw[at + 1:at + 1 + size].decode('latin-1'), tags(raw, at + 1 + size, table, controls)))
        return rows, texts


def forward(raw, at):
    """A number of 1 to 4 bytes; the last byte has its top bit set. Returns (value, bytes used)."""
    value = used = 0
    for byte in raw[at:at + 4]:
        used += 1
        value = value << 7 | byte & 0x7F
        if byte & 0x80:
            break
    return value, max(1, used)


def tags(raw, start, table, controls):
    at, control, wanted = start + controls, 0, []
    for tag, width, mask, end in table:
        if end & 1:
            control += 1
            continue
        value = raw[start + control] & mask
        if value == mask and bin(mask).count('1') > 1:
            size, used = forward(raw, at)
            at += used
            wanted.append((tag, None, size, width))
        elif value:
            wanted.append((tag, value >> (mask & -mask).bit_length() - 1, None, width))
    found = {}
    for tag, count, size, width in wanted:
        values, stop = [], at + size if size is not None else None
        while at < stop if stop is not None else len(values) < count * width:
            value, used = forward(raw, at)
            at += used
            values.append(value)
        found[tag] = values
    return found


# ------------------------------------------------------------------- books

def with_marks(raw, places):
    """Insert an anchor at each byte position; a position inside a tag moves to its start."""
    for place in sorted(places, reverse=True):
        at = min(place, len(raw))
        opened, closed = raw.rfind(b'<', 0, at), raw.rfind(b'>', 0, at)
        if opened > closed:
            at = opened
        raw = raw[:at] + b'<a id="at%d"></a>' % place + raw[at:]
    return raw


def contents(book, spot):
    """The table of contents, as (title, target, depth)."""
    at = number(book.head, 244) if book.mobi and len(book.head) >= 248 else NONE
    if at in (0, NONE):
        return []
    try:
        rows, texts = book.index(at)
    except (ValueError, IndexError):
        return []
    found = []
    for _, values in rows:
        title, target = texts.get((values.get(3) or [None])[0], ''), spot(values)
        if title.strip() and target:
            found.append((' '.join(title.split())[:160], target, min(3, (values.get(4) or [0])[0])))
    return found


def read_mobi(path):
    book = Kindle(path.read_bytes())
    images = {}

    def keep(n):
        picture = book.picture(n)
        if not picture:
            return ''
        images[picture[0]] = picture[1]
        return picture[0]
    docs, toc = (read_new if book.version >= 8 else read_old)(book, keep)
    cover = keep(number(book.extra[201], 0) + 1) if len(book.extra.get(201, b'')) == 4 else ''
    return {'title':book.title(), 'author':book.says(100), 'docs':docs, 'toc':toc, 'cover':cover, 'images':images}


def read_old(book, keep):
    """KF7: one HTML stream; links and contents are byte positions in it."""
    raw = book.text()
    toc = contents(book, lambda values: (values.get(1) or [None])[0])
    places = {int(place) for place in re.findall(rb'filepos=["\']?0*(\d+)', raw)} | {place for _, place, _ in toc}
    places = {place for place in places if place <= len(raw)}
    raw = with_marks(raw, places)
    raw = re.sub(rb'filepos=["\']?0*(\d+)["\']?', rb'href="#at\1"', raw)
    parts = [part for part in re.split(rb'<(?:mbp:)?pagebreak\s*/?>(?:\s*</(?:mbp:)?pagebreak>)?', raw, flags=re.I) if part.strip()]
    picture = lambda attributes: keep(int(attributes['recindex'])) if attributes.get('recindex', '').isdigit() else ''  # noqa: E731
    docs = [book_formats.parse(part.decode(book.encoding, 'replace'), str(n), picture=picture) for n, part in enumerate(parts)]
    home = {name:doc['path'] for doc in docs for name in doc['anchors']}
    for doc in docs:
        for block in doc['blocks']:
            if 'data-to="#' in block.get('h', ''):
                block['h'] = re.sub(r'data-to="#(at\d+)"', lambda m: f'data-to="{home.get(m[1], "")}#{m[1]}"', block['h'])
    return docs, [(title, f'{home[f"at{place}"]}#at{place}', depth) for title, place, depth in toc if f'at{place}' in home]


def read_new(book, keep):
    """KF8: skeletons and fragments make the pages; links name a fragment and an offset."""
    raw, flows = book.text(), []
    at = number(book.head, 192)
    if at not in (0, NONE):
        table = book.record(at)
        if table[:4] == b'FDST':
            flows = [(number(table, 12 + i * 8), number(table, 16 + i * 8)) for i in range(number(table, 8))]
    skeletons, _ = book.index(number(book.head, 252))
    fragments, _ = book.index(number(book.head, 248))
    pages, spots, done = [], [], 0
    for _, values in skeletons:
        start, length = values[6][0], values[6][1]
        page, cursor = raw[start:start + length], start + length
        for name, fragment in fragments[done:done + values[1][0]]:
            insert, size = int(name) - start, fragment[6][1]
            page = page[:insert] + raw[cursor:cursor + size] + page[insert:]
            spots.append((len(pages), insert))
            cursor += size
        done += values[1][0]
        pages.append(page)

    def spot(fragment, offset):
        """(page, byte position) of an offset in a fragment."""
        return (spots[fragment][0], spots[fragment][1] + offset) if fragment < len(spots) else None
    base32 = lambda text: int(text, 32)  # noqa: E731
    link = re.compile(rb'kindle:pos:fid:([0-9A-V]+):off:([0-9A-V]+)')
    toc = contents(book, lambda values: spot(*values[6][:2]) if len(values.get(6) or []) >= 2 else None)
    wanted = {place for _, place, _ in toc} | {spot(base32(a), base32(b)) for page in pages for a, b in link.findall(page)}
    marks = {}
    for place in filter(None, wanted):
        marks.setdefault(place[0], set()).add(place[1])

    def target(match):
        place = spot(base32(match[1]), base32(match[2]))
        return b'part%d#at%d' % place if place else b''
    styles = book_formats.Styles([raw[start:end].decode(book.encoding, 'replace') for start, end in flows[1:] if b'{' in raw[start:min(end, start + 4000)]])

    def picture(attributes):
        found = re.match(r'kindle:embed:([0-9A-V]+)', attributes.get('src') or attributes.get('xlink:href') or '')
        return keep(base32(found[1])) if found else ''
    docs = []
    for n, page in enumerate(pages):
        page = link.sub(target, with_marks(page, marks.get(n, ())))
        docs.append(book_formats.parse(page.decode(book.encoding, 'replace'), f'part{n}', styles, picture))
    return docs, [(title, 'part%d#at%d' % place, depth) for title, place, depth in toc]

