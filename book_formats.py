"""Turn book files into Leaf's own plain pages.

Every format ends up as the same thing: a list of documents, each a list of blocks
(headings, paragraphs, pictures, tables) with escaped text and a few inline tags written
here. Nothing of a book's own markup, styles or scripts reaches the page.

    read(path, kind)  ->  {title, author, docs, toc, cover, images}

A document is {'path', 'blocks', 'anchors'}. A link inside a block points to 'path#anchor'
and becomes a place in the book when books.py puts the chapters together.
"""
from html import escape
from html.parser import HTMLParser
import json
from pathlib import PurePosixPath
import posixpath
import re
from urllib.parse import unquote
from xml.etree import ElementTree
import zipfile

PART_LIMIT = 24 * 1024 * 1024      # one chapter or picture after unpacking
TEXT_CHUNK = 30_000                # characters in a chapter of a text without chapter headings
IMAGES = {'.jpg':'image/jpeg', '.jpeg':'image/jpeg', '.png':'image/png', '.gif':'image/gif', '.webp':'image/webp', '.svg':'image/svg+xml'}
TXT_HEADING = re.compile(r'^\s*((chapter|part|book)\s+([ivxlcdm]+|\d+|one|two|three|four|five|six|seven|eight|nine|ten|'
                         r'eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty[a-z-]*)\b.{0,80}'
                         r'|(prologue|epilogue|preface|introduction)\.?|第\s*[0-9零一二三四五六七八九十百千]+\s*[章回卷节部].{0,40})\s*$', re.I)
KINDS = {'.epub':'epub', '.txt':'txt', '.text':'txt', '.mobi':'mobi', '.azw':'mobi', '.azw3':'mobi', '.prc':'mobi', '.fb2':'fb2',
         '.docx':'docx', '.html':'html', '.htm':'html', '.xhtml':'html', '.md':'md', '.markdown':'md', '.pdf':'pdf'}


# ------------------------------------------------------------------ styles

class Styles:
    """The few style rules that carry meaning: italics, bold, centring, large type, hidden parts."""
    RULE = re.compile(r'([^{}]+)\{([^{}]*)\}')
    SIZES = {'xx-small':.6, 'x-small':.75, 'small':.89, 'medium':1, 'large':1.2, 'x-large':1.5, 'xx-large':2, 'smaller':.83, 'larger':1.2}

    def __init__(self, sheets=()):
        self.rules = {}
        for sheet in sheets:
            for selectors, body in self.RULE.findall(re.sub(r'/\*.*?\*/', '', sheet[:2_000_000], flags=re.S)):
                found = self.declarations(body)
                if not found:
                    continue
                for selector in selectors.split(','):
                    selector = selector.strip()
                    if re.fullmatch(r'[a-zA-Z][\w-]*|([a-zA-Z][\w-]*)?\.[\w-]+', selector):
                        self.rules.setdefault(selector if '.' in selector else selector.lower(), {}).update(found)

    @classmethod
    def declarations(cls, body):
        found = {}
        for name, value in re.findall(r'([\w-]+)\s*:\s*([^;]+)', body):
            name, value = name.lower(), value.replace('!important', '').strip().lower()
            if name == 'font-style':
                found['italic'] = value in ('italic', 'oblique')
            elif name == 'font-weight':
                found['bold'] = value in ('bold', 'bolder') or value.isdigit() and int(value) >= 600
            elif name == 'text-align':
                found['center'] = value == 'center'
            elif name == 'display':
                found['hidden'] = value == 'none'
            elif name == 'font-size':
                match = re.fullmatch(r'([\d.]+)(em|rem|%)', value)
                if match:
                    try:
                        found['size'] = float(match[1]) / (100 if match[2] == '%' else 1)
                    except ValueError:
                        pass
                elif value in cls.SIZES:
                    found['size'] = cls.SIZES[value]
        return found

    def of(self, tag, attributes):
        found = dict(self.rules.get(tag, {}))
        for name in (attributes.get('class') or '').split():
            found.update(self.rules.get('.' + name, {}))
            found.update(self.rules.get(f'{tag}.{name}', {}))
        if attributes.get('style'):
            found.update(self.declarations(attributes['style']))
        return found


# ------------------------------------------------------------------ markup

BLOCK_TAGS = {'p', 'div', 'section', 'article', 'aside', 'header', 'footer', 'main', 'nav', 'blockquote', 'ul', 'ol', 'li', 'dl', 'dt', 'dd',
              'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th', 'caption', 'figure', 'figcaption', 'pre', 'hr', 'body', 'center', 'address',
              'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'details', 'summary'}
VOID_TAGS = {'br', 'hr', 'img', 'image', 'meta', 'link', 'input', 'col', 'wbr', 'area', 'base', 'source', 'track', 'embed', 'param'}


class Blocks(HTMLParser):
    """XHTML of one chapter -> a flat list of blocks with escaped text."""
    SKIP = {'head', 'script', 'style', 'title', 'rt', 'rp', 'template', 'noscript', 'iframe', 'object', 'math'}
    INLINE = {'i':'em', 'em':'em', 'cite':'em', 'dfn':'em', 'b':'strong', 'strong':'strong', 'sup':'sup', 'sub':'sub'}

    def __init__(self, folder='', styles=None, picture=None):
        super().__init__(convert_charrefs=True)
        self.folder, self.styles, self.picture = folder, styles or Styles(), picture
        self.blocks, self.anchors = [], {}
        self.stack, self.skipping, self.runs = [], 0, []
        self.table = None

    # -- walking

    def style(self):
        return self.stack[-1][1] if self.stack else {}

    def handle_starttag(self, tag, attributes):
        tag = tag.rsplit(':', 1)[-1]
        if self.skipping:
            self.skipping += tag not in VOID_TAGS
            return
        attributes = {name:value or '' for name, value in attributes}
        own = self.styles.of(tag, attributes)
        if tag in self.SKIP or own.get('hidden') and tag not in VOID_TAGS or 'pagebreak' in attributes.get('epub:type', ''):
            self.skipping += tag not in VOID_TAGS
            self.anchor(attributes, tag)
            return
        if tag in BLOCK_TAGS and not self.table:
            self.flush()
        self.anchor(attributes, tag)
        if tag == 'table' and not self.table:
            self.table = {'rows':[], 'cell':None}
        elif self.table is not None:
            self.table_tag(tag)
        if tag == 'br':
            self.runs.append(('\n', ()))
        elif tag == 'hr':
            self.blocks.append({'k':'hr'})
        elif tag in ('img', 'image'):
            self.image(attributes)
        if tag in VOID_TAGS:
            return
        inherited = self.style()
        style = {name:own.get(name, inherited.get(name)) for name in ('italic', 'bold', 'center')}
        style['size'] = inherited.get('size', 1) * own.get('size', 1) if tag not in ('sup', 'sub') else 1
        if tag == 'center':
            style['center'] = True
        if tag == 'a':
            style['link'] = self.link(attributes)
        elif 'link' in inherited:
            style['link'] = inherited['link']
        if tag == 'ol':
            style['count'] = 0
        self.stack.append((tag, style))

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        if tag.rsplit(':', 1)[-1] not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.rsplit(':', 1)[-1]
        if self.skipping:
            self.skipping -= tag not in VOID_TAGS
            return
        if tag in VOID_TAGS:
            return
        if self.table is not None:
            if tag == 'table':
                self.finish_table()
        elif tag in BLOCK_TAGS:
            self.flush()
        if any(name == tag for name, _ in self.stack):
            while self.stack.pop()[0] != tag:
                pass

    def handle_data(self, data):
        if self.skipping or not data:
            return
        style = self.style()
        tags = [self.INLINE[name] for name, _ in self.stack if name in self.INLINE]
        if style.get('italic'):
            tags.append('em')
        if style.get('bold') and self.heading() is None:
            tags.append('strong')
        if style.get('link'):
            tags.append(style['link'])
        self.runs.append((data, tuple(dict.fromkeys(tags))))

    # -- pieces

    def anchor(self, attributes, tag):
        for name in ('id', 'name'):
            if attributes.get(name) and (name == 'id' or tag == 'a'):
                self.anchors.setdefault(attributes[name], len(self.blocks))

    def link(self, attributes):
        target = (attributes.get('href') or attributes.get('xlink:href') or '').strip()
        if re.match(r'https?://', target, re.I):
            return ('out', target[:2000])
        if target.startswith('#'):
            return ('in', target)
        path = resolve(self.folder, target)
        if path:
            return ('in', path + ('#' + unquote(target.split('#', 1)[1]) if '#' in target else ''))
        return None

    def image(self, attributes):
        source = attributes.get('src') or attributes.get('xlink:href') or attributes.get('href') or ''
        path = self.picture(attributes) if self.picture else resolve(self.folder, source)
        if path and PurePosixPath(path).suffix.lower() in IMAGES:
            self.runs.append((path, ('img', attributes.get('alt', '')[:200])))

    def table_tag(self, tag):
        if tag == 'tr':
            self.finish_cell()
            self.table['rows'].append([])
        elif tag in ('td', 'th'):
            self.finish_cell()
            if not self.table['rows']:
                self.table['rows'].append([])
            self.table['cell'] = tag
        elif tag in BLOCK_TAGS and self.runs:
            self.runs.append(('\n', ()))

    def finish_cell(self):
        runs, self.runs = self.runs, []
        cell, self.table['cell'] = self.table['cell'], None
        if cell:
            self.table['rows'][-1].append((cell, self.inline([run for run in runs if run[1][:1] != ('img',)])))
        self.pictures(runs)

    def finish_table(self):
        self.finish_cell()
        rows, self.table = [row for row in self.table['rows'] if any(plain(html).strip() for _, html in row)], None
        if not rows:
            return
        if max(len(row) for row in rows) == 1 or len(rows) == 1:    # a table used only to place things
            self.blocks += [{'k':'p', 'h':html} for row in rows for _, html in row if plain(html).strip()]
            return
        self.blocks.append({'k':'table', 'h':''.join('<tr>' + ''.join(f'<{cell}>{html}</{cell}>' for cell, html in row) + '</tr>' for row in rows)})

    def heading(self):
        return next((tag for tag, _ in reversed(self.stack) if re.fullmatch('h[1-6]', tag)), None)

    def kind(self):
        found = self.heading()
        if found:
            return found
        for tag, _ in reversed(self.stack):
            if tag in ('li', 'pre', 'blockquote', 'figcaption', 'caption'):
                return {'blockquote':'quote', 'figcaption':'cap', 'caption':'cap'}.get(tag, tag)
        return 'p'

    def pictures(self, runs):
        self.blocks += [{'k':'img', 'src':text, 'alt':styles[1]} for text, styles in runs if styles[:1] == ('img',)]

    def inline(self, runs, pre=False):
        parts, gap = [], True    # gap: the text so far ends in a space
        for text, styles in runs:
            if styles[:1] == ('img',):
                parts.append(f'<img data-src="{escape(text)}" alt="{escape(styles[1])}">')
                gap = False
                continue
            if text != '\n' or styles:
                text = text if pre else re.sub(r'[ \t\r\n\f]+', ' ', text)
                if not pre and gap:
                    text = text.lstrip(' ')
            if not text:
                continue
            gap = text[-1] in ' \n'
            html = escape(text, quote=False).replace('\n', '<br>')
            for style in styles:
                if isinstance(style, tuple):
                    where, target = style
                    html = f'<a href="{escape(target)}">{html}</a>' if where == 'out' else f'<a data-to="{escape(target)}">{html}</a>'
                else:
                    html = f'<{style}>{html}</{style}>'
            parts.append(html)
        html = ''.join(parts)
        for tag in ('em', 'strong', 'a'):      # <em>one</em><em> two</em> -> one element
            if tag != 'a':
                html = html.replace(f'</{tag}><{tag}>', '')
        return re.sub(r'^(<br>| )+|(<br>| )+$', '', html)

    def flush(self):
        runs, self.runs = self.runs, []
        if not runs or self.table is not None:
            return
        kind, style = self.kind(), self.style()
        if not any(text.strip() for text, styles in runs if styles[:1] != ('img',)):
            self.pictures(runs)
            return
        html = self.inline(runs, kind == 'pre')
        text = plain(html).strip('\u00a0 \n')
        if not text:
            return
        if kind == 'p' and len(text) <= 120 and not text.endswith((',', ';')):
            # Converted books often mark chapter titles only by large type.
            size = style.get('size', 1)
            if size >= 1.4:
                kind = 'h2'
            elif size >= 1.15 and style.get('bold'):
                kind = 'h3'
        block = {'k':kind, 'h':html}
        if style.get('center') and kind == 'p' and len(text) < 300:
            block['c'] = 1
        if kind == 'li':
            self.number(block)
        self.blocks.append(block)

    def number(self, block):
        """1. 2. 3. for the items of an ordered list; only the first paragraph of an item gets one."""
        at = max(i for i, (tag, _) in enumerate(self.stack) if tag == 'li')
        item, parent = self.stack[at][1], next((style for tag, style in reversed(self.stack[:at]) if tag in ('ol', 'ul')), {})
        if item.get('numbered'):
            block['n'] = ''
        elif 'count' in parent:
            parent['count'] += 1
            block['n'] = f"{parent['count']}."
        item['numbered'] = True

    def close(self):
        super().close()
        if self.table is not None:
            self.finish_table()
        self.flush()


def plain(html):
    return re.sub('<[^>]+>', '', html)


def resolve(folder, reference):
    """A path inside the archive for a reference found in a file of `folder`."""
    reference = unquote(reference.split('#', 1)[0].split('?', 1)[0])
    if not reference or re.match('[a-z]+:', reference, re.I):
        return ''
    return posixpath.normpath(posixpath.join(folder, reference)).lstrip('/')


def decode_markup(raw):
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return raw.decode('utf-16', 'replace')
    declared = re.search(rb'''(?:encoding|charset)\s*=\s*["']?([A-Za-z0-9._-]+)''', raw[:2048])
    try:
        return raw.decode(declared[1].decode('ascii') if declared else 'utf-8-sig', 'replace').lstrip('\ufeff')
    except LookupError:
        return raw.decode('utf-8', 'replace')


def parse(markup, path='', styles=None, picture=None):
    parser = Blocks(posixpath.dirname(path), styles, picture)
    parser.feed(markup)
    parser.close()
    return {'path':path, 'blocks':parser.blocks, 'anchors':parser.anchors}


def local(element):
    return element.tag.rsplit('}', 1)[-1] if isinstance(element.tag, str) else ''


def children(element, name):
    return [child for child in element.iter() if local(child) == name]


def first_text(element, name):
    return next((' '.join(''.join(child.itertext()).split()) for child in children(element, name) if ''.join(child.itertext()).strip()), '')


# -------------------------------------------------------------------- EPUB

class Archive:
    """Parts of a ZIP file (EPUB, DOCX), read with a limit on their size."""

    def __init__(self, path):
        try:
            self.zip = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as error:
            raise ValueError('这个文件不完整，可能没有下载完。') from error
        self.names = set(self.zip.namelist())

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.zip.close()

    def read(self, name):
        try:
            info = self.zip.getinfo(name)
            if info.file_size > PART_LIMIT:
                raise ValueError('书里有一个文件太大，Leaf 打不开。')
            with self.zip.open(info) as stream:
                raw = stream.read(PART_LIMIT + 1)
        except (KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError) as error:
            raise ValueError('书里缺少内容，或者文件已损坏。') from error
        if len(raw) > PART_LIMIT:
            raise ValueError('书里有一个文件太大，Leaf 打不开。')
        return raw

    def xml(self, name):
        try:
            return ElementTree.fromstring(self.read(name))
        except ElementTree.ParseError as error:
            raise ValueError('这本书的目录文件有错误，Leaf 打不开。') from error


def read_epub(path):
    with Archive(path) as book:
        if 'META-INF/container.xml' not in book.names:
            raise ValueError('这个文件不是 EPUB。')
        package = next((item.get('full-path') for item in children(book.xml('META-INF/container.xml'), 'rootfile')), '')
        document = book.xml(package)
        folder = posixpath.dirname(package)
        items = {item.get('id'):{'path':resolve(folder, item.get('href') or ''), 'type':item.get('media-type') or '',
                                 'properties':(item.get('properties') or '').split()} for item in children(document, 'item')}
        spine = [items[ref.get('idref')]['path'] for ref in children(document, 'itemref') if ref.get('idref') in items]
        if 'META-INF/encryption.xml' in book.names:
            locked = {unquote(ref.get('URI') or '') for ref in children(book.xml('META-INF/encryption.xml'), 'CipherReference')}
            if locked & set(spine):   # fonts may be scrambled in books without protection
                raise ValueError('这本书有版权保护（DRM），只能在购买它的软件里打开。')
        sheets = {}

        def styles_of(markup, part):
            """The style sheets this page links to, each read once."""
            wanted = []
            for link in re.findall(r'<link\b[^>]*>', markup[:20_000], re.I):
                target = re.search(r'''href\s*=\s*["']([^"']+)''', link)
                name = resolve(posixpath.dirname(part), target[1]) if target else ''
                if name.lower().endswith('.css') and name in book.names:
                    if name not in sheets:
                        sheets[name] = book.read(name).decode('utf-8', 'replace')
                    wanted.append(name)
            inline = tuple(re.findall(r'<style[^>]*>(.*?)</style>', markup[:200_000], re.S | re.I))
            if (*wanted, inline) not in cache:
                cache[(*wanted, inline)] = Styles([sheets[name] for name in wanted] + list(inline))
            return cache[(*wanted, inline)]
        cache, docs = {}, []
        for part in dict.fromkeys(spine):
            if part in book.names:
                markup = decode_markup(book.read(part))
                docs.append(parse(markup, part, styles_of(markup, part)))
        return {'title':first_text(document, 'title'), 'author':'、'.join(authors(document)), 'docs':docs,
                'toc':epub_contents(book, items), 'cover':epub_cover(book, document, items, docs), 'images':{}}


def authors(document):
    names = [' '.join(''.join(item.itertext()).split()) for item in children(document, 'creator')]
    return [name for name in dict.fromkeys(names) if name][:3]


def epub_cover(book, document, items, docs):
    """The cover picture: declared, or named like one, or the first picture of the first pages."""
    pictures = {item['path'] for item in items.values() if item['type'].startswith('image/') and item['path'] in book.names}
    declared = [item['path'] for item in items.values() if 'cover-image' in item['properties']]
    declared += [items[meta.get('content')]['path'] for meta in children(document, 'meta') if meta.get('name') == 'cover' and meta.get('content') in items]
    named = sorted((path for path in pictures if 'cover' in PurePosixPath(path).name.lower()), key=len)
    leading = [block['src'] for doc in docs[:3] for block in doc['blocks'][:3] if block['k'] == 'img']
    return next((path for path in (*declared, *named, *leading) if path in pictures and PurePosixPath(path).suffix.lower() in IMAGES), '')


def epub_contents(book, items):
    """Table of contents as (title, 'path#anchor', depth), from the EPUB 3 nav or the older NCX."""
    found = []

    def add(title, folder, reference, depth):
        title, path = ' '.join(title.split()), resolve(folder, reference or '')
        if title and path and len(found) < 3000:
            found.append((title[:160], path + ('#' + unquote(reference.split('#', 1)[1]) if '#' in reference else ''), min(depth, 3)))

    def walk_ncx(element, folder, depth):
        for point in element:
            if local(point) == 'navPoint':
                target = next((child for child in point if local(child) == 'content'), None)
                label = next((child for child in point if local(child) == 'navLabel'), None)
                if target is not None and label is not None:
                    add(''.join(label.itertext()), folder, target.get('src') or '', depth)
                walk_ncx(point, folder, depth + 1)

    def walk_nav(element, folder, depth):
        for child in element:
            if local(child) == 'a':
                add(''.join(child.itertext()), folder, child.get('href') or '', depth)
            else:
                walk_nav(child, folder, depth + (local(child) == 'ol'))
    try:
        nav = next((item['path'] for item in items.values() if 'nav' in item['properties']), '')
        if nav in book.names:
            for element in children(book.xml(nav), 'nav'):
                if any(name.endswith('type') and value == 'toc' for name, value in element.attrib.items()):
                    walk_nav(element, posixpath.dirname(nav), -1)
        ncx = next((item['path'] for item in items.values() if item['type'] == 'application/x-dtbncx+xml'), '')
        if not found and ncx in book.names:
            for element in children(book.xml(ncx), 'navMap'):
                walk_ncx(element, posixpath.dirname(ncx), 0)
    except ValueError:
        pass    # a book without a usable table of contents can still be read in order
    return found


# ---------------------------------------------------------------------- TXT

def decode_text(raw):
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return raw.decode('utf-16', 'replace')
    for encoding in ('utf-8-sig', 'gb18030', 'cp1252'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode('latin-1')


def text_chapters(text):
    """[(title, blocks)]: paragraphs, with hard-wrapped lines joined again."""
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').replace('\r', '\n').split('\n')]
    filled = sorted(len(line) for line in lines if line.strip())
    # Lines cut at about the same width, with blank lines between paragraphs (Project Gutenberg).
    wrapped = bool(filled) and len(lines) - len(filled) >= len(filled) / 12 and 40 <= filled[len(filled) * 3 // 4] <= 100
    paragraphs, current = [], []

    def finish():
        if current:
            text = re.sub(r'(?<=[a-z])-\s(?=[a-z])', '-', ' '.join(line.strip() for line in current))
            paragraphs.append(text)
            current.clear()
    for line in lines:
        if not line.strip():
            finish()
        elif TXT_HEADING.match(line):
            finish()
            paragraphs.append(('heading', line.strip()))
        else:
            current.append(line)
            if not wrapped:
                finish()
    finish()
    chapters, size = [('', [])], 0
    for paragraph in paragraphs:
        heading = isinstance(paragraph, tuple)
        title = paragraph[1] if heading else ''
        if chapters[-1][1] and (heading or size > TEXT_CHUNK):
            chapters.append((title, []))
            size = 0
        elif heading and not chapters[-1][1]:
            chapters[-1] = (title, [])
        text = title or paragraph
        chapters[-1][1].append({'k':'h2' if heading else 'p', 'h':escape(text, quote=False)})
        size += len(text)
    return [chapter for chapter in chapters if chapter[1]]


def read_txt(path):
    return plain_book(text_chapters(decode_text(path.read_bytes())))


def plain_book(chapters, title='', author=''):
    """Chapters that are already blocks, without links or pictures of their own."""
    docs = [{'path':str(n), 'blocks':blocks, 'anchors':{}} for n, (_, blocks) in enumerate(chapters)]
    toc = [(name or f'第 {n + 1} 部分', str(n), 0) for n, (name, _) in enumerate(chapters)] if len(chapters) > 1 else []
    return {'title':title, 'author':author, 'docs':docs, 'toc':toc, 'cover':'', 'images':{}}


# ---------------------------------------------------------------- Markdown

def read_md(path):
    text = re.sub(r'\A---\n.*?\n---\n', '', decode_text(path.read_bytes()).replace('\r\n', '\n'), flags=re.S)

    def inline(line):
        line = escape(line, quote=False)
        line = re.sub(r'!\[([^\]]*)\]\([^)]*\)', r'\1', line)
        line = re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)[^)]*\)', lambda m: f'<a href="{escape(m[2])}">{m[1]}</a>', line)
        line = re.sub(r'\*\*(.+?)\*\*|__(.+?)__', lambda m: f'<strong>{m[1] or m[2]}</strong>', line)
        return re.sub(r'(?<![\w*])\*([^*\s][^*]*)\*|(?<!\w)_([^_\s][^_]*)_(?!\w)', lambda m: f'<em>{m[1] or m[2]}</em>', line).replace('`', '')
    chapters, fence, current = [('', [])], None, []

    def finish(kind='p', **more):
        if current:
            chapters[-1][1].append({'k':kind, 'h':inline(' '.join(current)), **more})
            current.clear()
    for line in [*text.split('\n'), '']:
        if line.lstrip().startswith('```'):
            finish()
            if fence is not None:
                chapters[-1][1].append({'k':'pre', 'h':escape('\n'.join(fence), quote=False).replace('\n', '<br>')})
            fence = [] if fence is None else None
            continue
        if fence is not None:
            fence.append(line)
            continue
        heading, item, quote = re.match(r'(#{1,6})\s+(.+?)\s*#*$', line), re.match(r'\s*(?:([-*+])|(\d+)[.)])\s+(.+)', line), re.match(r'\s*>\s?(.*)', line)
        if not line.strip():
            finish()
        elif re.fullmatch(r'\s*([-*_])(\s*\1){2,}\s*', line):
            finish()
            chapters[-1][1].append({'k':'hr'})
        elif heading:
            finish()
            if len(heading[1]) <= 2 and chapters[-1][1]:
                chapters.append((heading[2], []))
            elif not chapters[-1][1]:
                chapters[-1] = (heading[2], [])
            chapters[-1][1].append({'k':f'h{len(heading[1])}', 'h':inline(heading[2])})
        elif item:
            finish()
            chapters[-1][1].append({'k':'li', 'h':inline(item[3]), **({'n':item[2] + '.'} if item[2] else {})})
        elif quote:
            finish()
            if quote[1].strip():
                chapters[-1][1].append({'k':'quote', 'h':inline(quote[1])})
        else:
            current.append(line.strip())
    chapters = [chapter for chapter in chapters if chapter[1]]
    title = plain(chapters[0][1][0]['h']) if chapters and chapters[0][1][0]['k'] == 'h1' else ''
    return plain_book(chapters, title)


# --------------------------------------------------------------------- FB2

def read_fb2(path):
    raw = path.read_bytes()
    if raw[:2] == b'PK':
        with Archive(path) as archive:
            name = next((name for name in archive.names if name.lower().endswith('.fb2')), None)
            if not name:
                raise ValueError('这个压缩包里没有能打开的书。')
            raw = archive.read(name)
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise ValueError('这个 FB2 文件有错误，Leaf 打不开。') from error
    import base64
    images = {}
    for item in children(root, 'binary'):
        kind = {'image/jpeg':'.jpg', 'image/jpg':'.jpg', 'image/png':'.png', 'image/gif':'.gif'}.get((item.get('content-type') or '').lower())
        if kind and item.get('id'):
            try:
                images[item.get('id')] = (re.sub(r'[^\w.-]', '_', item.get('id')) + ('' if item.get('id').lower().endswith(kind) else kind), base64.b64decode(item.text or ''))
            except ValueError:
                pass
    href = lambda element: next((value for name, value in element.attrib.items() if name.endswith('href')), '').lstrip('#')  # noqa: E731
    picture = lambda element: images.get(href(element), ('', b''))[0]  # noqa: E731

    def inline(element):
        parts = [escape(element.text or '', quote=False)]
        for child in element:
            name, inner = local(child), inline(child)
            tag = {'emphasis':'em', 'strong':'strong', 'sup':'sup', 'sub':'sub'}.get(name)
            if name == 'a':
                target = href(child)
                inner = f'<a href="{escape(target)}">{inner}</a>' if target.startswith('http') else f'<a data-to="{escape("#" + target)}">{inner}</a>'
            elif name == 'image' and picture(child):
                inner = f'<img data-src="{escape(picture(child))}" alt="">'
            parts += [f'<{tag}>{inner}</{tag}>' if tag else inner, escape(child.tail or '', quote=False)]
        return re.sub(r'\s+', ' ', ''.join(parts))
    docs, toc = [], []

    def walk(element, doc, depth, kind='p'):
        for child in element:
            name = local(child)
            if child.get('id'):
                doc['anchors'][child.get('id')] = len(doc['blocks'])
            if name == 'section':
                target = doc
                if depth < 2 and (doc['blocks'] or depth == 0):
                    target = {'path':str(len(docs)), 'blocks':[], 'anchors':{}}
                    docs.append(target)
                if child.get('id'):
                    target['anchors'][child.get('id')] = len(target['blocks'])
                title = next((' '.join(''.join(item.itertext()).split()) for item in child if local(item) == 'title'), '')
                if title:
                    key = f'leaf-{len(toc)}'
                    target['anchors'][key] = len(target['blocks'])
                    toc.append((title[:160], f"{target['path']}#{key}", min(depth, 3)))
                walk(child, target, depth + 1)
            elif name in ('title', 'subtitle'):
                text = '<br>'.join(filter(None, (inline(item).strip() for item in child if local(item) == 'p'))) or inline(child).strip()
                if text:
                    doc['blocks'].append({'k':'h2' if name == 'title' and depth < 3 else 'h3', 'h':text})
            elif name in ('epigraph', 'cite', 'poem', 'stanza', 'annotation'):
                walk(child, doc, depth, 'quote')
            elif name == 'image':
                if picture(child):
                    doc['blocks'].append({'k':'img', 'src':picture(child), 'alt':''})
            elif name in ('p', 'v', 'text-author', 'td'):
                text = inline(child).strip()
                if plain(text).strip():
                    doc['blocks'].append({'k':kind, 'h':text})
            else:
                walk(child, doc, depth, kind)
    for body in [element for element in root if local(element) == 'body']:
        first = {'path':str(len(docs)), 'blocks':[], 'anchors':{}}
        docs.append(first)
        walk(body, first, 0)
    info = next(iter(children(root, 'title-info')), root)
    author = next(iter(children(info, 'author')), None)
    cover = next((picture(image) for page in children(info, 'coverpage') for image in page if picture(image)), '')
    anchors = {name:doc['path'] for doc in docs for name in doc['anchors']}
    for doc in docs:
        for block in doc['blocks']:
            if 'data-to="#' in block.get('h', ''):
                block['h'] = re.sub(r'data-to="#([^"]+)"', lambda m: f'data-to="{anchors.get(m[1], "")}#{m[1]}"', block['h'])
    return {'title':first_text(info, 'book-title'), 'author':' '.join(' '.join(author.itertext()).split()) if author is not None else '',
            'docs':docs, 'toc':toc, 'cover':cover, 'images':dict(images.values())}


# -------------------------------------------------------------------- DOCX

def read_docx(path):
    with Archive(path) as book:
        root = book.xml('word/document.xml')
        links = {}
        if 'word/_rels/document.xml.rels' in book.names:
            for item in book.xml('word/_rels/document.xml.rels'):
                target = item.get('Target') or ''
                links[item.get('Id')] = target if item.get('TargetMode') == 'External' else resolve('word', target)
        names = {}
        if 'word/styles.xml' in book.names:
            for style in children(book.xml('word/styles.xml'), 'style'):
                name = next((value for child in style if local(child) == 'name' for value in child.attrib.values()), '')
                names[next((value for key, value in style.attrib.items() if key.endswith('styleId')), '')] = name.lower()
        title = author = ''
        if 'docProps/core.xml' in book.names:
            core = book.xml('docProps/core.xml')
            title, author = first_text(core, 'title'), first_text(core, 'creator')
        value = lambda element: next((v for k, v in element.attrib.items() if k.endswith('}val')), None)  # noqa: E731
        parser = Blocks()

        def on(properties, name):
            found = next((child for child in properties if local(child) == name), None) if properties is not None else None
            return found is not None and value(found) not in ('0', 'false', 'none')

        def runs(paragraph, link=None):
            for child in paragraph:
                name = local(child)
                if name == 'hyperlink':
                    target = links.get(next((v for k, v in child.attrib.items() if k.endswith('}id')), ''), '')
                    yield from runs(child, ('out', target) if target.startswith('http') else None)
                elif name in ('ins', 'smartTag', 'sdt', 'sdtContent'):
                    yield from runs(child, link)
                elif name == 'r':
                    look = next((item for item in child if local(item) == 'rPr'), None)
                    lift = next((value(item) for item in look if local(item) == 'vertAlign'), '') if look is not None else ''
                    styles = tuple(filter(None, ('em' if on(look, 'i') else '', 'strong' if on(look, 'b') else '',
                                                 {'superscript':'sup', 'subscript':'sub'}.get(lift, ''), link)))
                    for item in child:
                        if local(item) == 't':
                            yield item.text or '', styles
                        elif local(item) == 'tab':
                            yield ' ', styles
                        elif local(item) == 'br':
                            yield '\n', ()
                        elif local(item) in ('drawing', 'pict'):
                            for blip in item.iter():
                                source = links.get(next((v for k, v in blip.attrib.items() if k.endswith('}embed') or k.endswith('}id')), ''), '')
                                if local(blip) in ('blip', 'imagedata') and PurePosixPath(source).suffix.lower() in IMAGES:
                                    yield source, ('img', '')

        def paragraph(element):
            look = next((item for item in element if local(item) == 'pPr'), None)
            style = next((names.get(value(item), value(item) or '') for item in look if local(item) == 'pStyle'), '') if look is not None else ''
            level = re.fullmatch(r'(?:heading|标题)\s*(\d)', style)
            kind = f'h{min(6, int(level[1]))}' if level else 'h1' if style == 'title' else 'quote' if 'quote' in style else \
                'li' if look is not None and any(local(item) == 'numPr' for item in look) else 'p'
            found = list(runs(element))
            if kind.startswith('h'):
                found = [(text, tuple(s for s in styles if s != 'strong') if styles[:1] != ('img',) else styles) for text, styles in found]
            if not any(text.strip() for text, styles in found if styles[:1] != ('img',)):
                parser.pictures(found)
                return
            html = parser.inline(found)
            if plain(html).strip():
                centred = look is not None and any(local(item) == 'jc' and value(item) == 'center' for item in look)
                parser.blocks.append({'k':kind, 'h':html, **({'c':1} if centred and kind == 'p' else {})})
        body = next((element for element in root if local(element) == 'body'), root)
        chapters = [('', parser.blocks)]
        for element in body:
            if local(element) == 'p':
                before = len(parser.blocks)
                paragraph(element)
                fresh = parser.blocks[before:]
                if fresh and fresh[0]['k'] in ('h1', 'h2') and before:
                    del parser.blocks[before:]
                    parser.blocks = fresh
                    chapters.append((plain(fresh[0]['h']), parser.blocks))
                elif fresh and fresh[0]['k'] in ('h1', 'h2'):
                    chapters[-1] = (plain(fresh[0]['h']), parser.blocks)
            elif local(element) == 'tbl':
                rows = [[('td', '<br>'.join(filter(None, (parser.inline(list(runs(p))) for p in children(cell, 'p'))))) for cell in row if local(cell) == 'tc']
                        for row in children(element, 'tr')]
                parser.blocks.append({'k':'table', 'h':''.join('<tr>' + ''.join(f'<td>{html}</td>' for _, html in row) + '</tr>' for row in rows)})
    return {**plain_book([chapter for chapter in chapters if chapter[1]], title, author)}


# ---------------------------------------------------------------- web pages

class Tree(HTMLParser):
    """A small element tree of a web page: [tag, attributes, children]."""
    CLOSES = {'p':{'p'}, 'li':{'li'}, 'tr':{'tr', 'td', 'th'}, 'td':{'td', 'th'}, 'th':{'td', 'th'}, 'dt':{'dt', 'dd'}, 'dd':{'dt', 'dd'}, 'option':{'option'}}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = ['html', {}, []]
        self.stack = [self.root]

    def handle_starttag(self, tag, attributes):
        if self.stack[-1][0] in self.CLOSES.get(tag, ()):
            self.stack.pop()
        node = [tag, {name:value or '' for name, value in attributes}, []]
        self.stack[-1][2].append(node)
        if tag not in VOID_TAGS and len(self.stack) < 400:
            self.stack.append(node)

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1][2].append(data)


UNWANTED = {'script', 'style', 'noscript', 'template', 'nav', 'footer', 'aside', 'form', 'button', 'select', 'input', 'textarea', 'svg', 'iframe', 'dialog', 'menu', 'video', 'audio'}
UNLIKELY = re.compile(r'(^|[\s_-])(comments?|share|sharing|social|related|recommend\w*|promo\w*|newsletter|subscri\w+|sidebar|advert\w*|ads?|cookie\w*|consent|breadcrumbs?|'
                      r'toolbar|masthead|popup|modal|paywall|signup|outbrain|taboola|byline|tags|pagination|skip|sr-only|visually-hidden|screen-reader\w*|mw-editsection|'
                      r'navbox|toc|reflist|metadata|catlinks|hatnote|infobox|noprint)([\s_-]|$)', re.I)


def node_text(node):
    return node if isinstance(node, str) else ''.join(node_text(child) for child in node[2])


def link_text(node):
    if isinstance(node, str):
        return 0
    return len(node_text(node).strip()) if node[0] == 'a' else sum(link_text(child) for child in node[2])


def pruned(node, keep=False):
    """The page without menus, forms, sharing buttons and hidden parts."""
    kept = []
    for child in node[2]:
        if isinstance(child, str):
            kept.append(child)
            continue
        tag, attributes, _ = child
        name = f"{attributes.get('class', '')} {attributes.get('id', '')}"
        hidden = 'hidden' in attributes or attributes.get('aria-hidden') == 'true' or re.search(r'display:\s*none', attributes.get('style', ''))
        if tag in UNWANTED or hidden or attributes.get('role') in ('navigation', 'complementary', 'dialog', 'search') or \
                (UNLIKELY.search(name) and tag not in ('body', 'main', 'article', 'html') and len(node_text(child)) < 6000):
            continue
        kept.append(pruned(child))
    return [node[0], node[1], kept]


def main_part(tree):
    """The element that holds the article: the one whose own paragraphs carry the most text."""
    scores, nodes = {}, {}

    def visit(node, parents):
        if isinstance(node, str):
            return
        text = node_text(node).strip() if node[0] in ('p', 'pre', 'blockquote', 'td') else ''
        if len(text) >= 25:
            weight = (1 + min(4, len(text) // 100) + text.count(',') * .5) * (1 - link_text(node) / len(text))
            for parent, share in zip(reversed(parents), (1, .5, .25)):
                scores[id(parent)] = scores.get(id(parent), 0) + weight * share
                nodes[id(parent)] = parent
        for child in node[2]:
            visit(child, [*parents, node])
    visit(tree, [])
    if not scores:
        return tree
    best = max(scores, key=scores.get)
    return nodes[best]


def read_article(markup, url=''):
    """The readable part of a web page as a one-chapter book."""
    parser = Tree()
    parser.feed(markup)
    parser.close()
    head = {}

    def look(node):
        if isinstance(node, str):
            return
        tag, attributes, inside = node
        if tag == 'meta':
            head.setdefault((attributes.get('property') or attributes.get('name') or attributes.get('itemprop') or '').lower(), attributes.get('content', '').strip())
        elif tag in ('title', 'h1'):
            head.setdefault(tag, ' '.join(node_text(node).split()))
        elif tag == 'script' and 'ld+json' in attributes.get('type', '') and 'body' not in head:
            found = structured(node_text(node))
            if found:
                head['body'] = found
        for child in inside:
            look(child)
    look(parser.root)
    tree = pruned(parser.root)
    blocks = Blocks()

    def walk(node):
        if isinstance(node, str):
            return blocks.handle_data(node)
        if node[0] in ('img', 'image', 'figure', 'picture'):
            return None
        attributes = {name:value for name, value in node[1].items() if name in ('href', 'id')}
        if 'href' in attributes and not attributes['href'].startswith('http'):
            attributes = {}
        blocks.handle_starttag(node[0], attributes.items())
        for child in node[2]:
            walk(child)
        if node[0] not in VOID_TAGS:
            blocks.handle_endtag(node[0])
        return None
    walk(main_part(tree))
    blocks.close()
    found = [block for block in blocks.blocks if block['k'] != 'hr' or len(blocks.blocks) > 4]
    size = sum(len(plain(block.get('h', ''))) for block in found)
    if head.get('body') and len(head['body']) > size * 1.5:      # the page carries its text for search engines
        found = [block for _, part in text_chapters(head['body']) for block in part]
        size = len(head['body'])
    if size < 200:
        raise ValueError('没有在这个网页里找到文章正文。可以把文章全文复制过来，用“粘贴文字”。')
    title = head.get('og:title') or head.get('h1') or head.get('title') or '网页文章'
    if found and found[0]['k'] in ('h1', 'h2') and same_title(plain(found[0]['h']), title):
        found = found[1:]
    author = head.get('author') or head.get('article:author') or ''
    book = plain_book([('', [{'k':'h1', 'h':escape(title, quote=False)}, *found])], title[:160], '' if author.startswith('http') else author[:80])
    return {**book, 'site':head.get('og:site_name', '')[:60], 'date':(head.get('article:published_time') or head.get('date') or '')[:10]}


def same_title(a, b):
    a, b = (re.sub(r'\W+', '', text).lower() for text in (a, b))
    return bool(a) and (a in b or b in a)


def structured(text):
    """articleBody from a page's structured data."""
    try:
        data = json.loads(text)
    except ValueError:
        return ''
    queue = [data]
    while queue:
        item = queue.pop()
        if isinstance(item, dict):
            if isinstance(item.get('articleBody'), str):
                body = re.sub(r'<[^>]+>', ' ', item['articleBody'])
                return body if '\n' in body else re.sub(r'(?<=[.!?”"])\s{2,}', '\n\n', body)
            queue += item.values()
        elif isinstance(item, list):
            queue += item
    return ''


def read_html(path):
    markup = decode_markup(path.read_bytes())
    try:
        return read_article(markup)
    except ValueError:
        doc = parse(markup, '0', Styles(re.findall(r'<style[^>]*>(.*?)</style>', markup, re.S | re.I)))
        title = re.search(r'<title[^>]*>(.*?)</title>', markup, re.S | re.I)
        doc['blocks'] = [block for block in doc['blocks'] if block['k'] != 'img']
        return {'title':' '.join(re.sub('<[^>]+>', '', title[1]).split()) if title else '', 'author':'', 'docs':[doc], 'toc':[], 'cover':'', 'images':{}}


# ------------------------------------------------------------------- which

def kind_of(start, name):
    """The kind of a file from its first bytes, then from its name."""
    ending = PurePosixPath(name).suffix.lower()
    if start[:4] == b'PK\x03\x04':
        return {'.docx':'docx', '.fb2':'fb2'}.get(ending, 'fb2' if name.lower().endswith('.fb2.zip') else 'epub')
    if start[:5] == b'%PDF-':
        return 'pdf'
    if start[60:68] in (b'BOOKMOBI', b'TEXtREAd'):
        return 'mobi'
    if start[:4] == b'CONT' or ending in ('.kfx', '.azw8'):
        raise ValueError('这是 Kindle 新的 KFX 格式，Leaf 打不开。请找 EPUB 或 AZW3 版本。')
    if ending in ('.doc', '.rtf', '.cbz', '.cbr', '.djvu', '.caj'):
        raise ValueError(f'打不开 {ending[1:].upper()}。能打开的有 EPUB、PDF、MOBI、AZW3、FB2、DOCX、TXT、HTML 和 Markdown。')
    found = KINDS.get(ending)
    if found in ('epub', 'docx', 'mobi', 'pdf'):
        raise ValueError(f'这个文件不是完整的 {ending[1:].upper()}，可能没有下载完。')
    if not found and re.search(rb'<html|<!doctype html', start[:2048], re.I):
        return 'html'
    if not found:
        raise ValueError('能打开的有 EPUB、PDF、MOBI、AZW3、FB2、DOCX、TXT、HTML 和 Markdown。')
    return found


def read(path, kind, url=''):
    if kind == 'mobi':
        import kindle
        return kindle.read_mobi(path)
    if kind == 'web':
        return read_article(decode_markup(path.read_bytes()), url)
    return {'epub':read_epub, 'txt':read_txt, 'note':read_txt, 'md':read_md, 'fb2':read_fb2, 'docx':read_docx, 'html':read_html}[kind](path)
