"""One set of sizes, colours and durations: named at the top of style.css, used everywhere, and readable on every page and paper."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHEETS = ('style.css', 'reader.css', 'capture.css', 'install.css')
TEXT = {name:re.sub(r'/\*.*?\*/', '', (ROOT / 'web' / name).read_text(encoding='utf-8'), flags=re.S) for name in SHEETS}
LOOKS = {'light':'light', 'dark':'dark', 'white':'light', 'sepia':'light', 'green':'light', 'night':'dark'}


def rules(text):
    """Every innermost rule: its selector and its declarations."""
    for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', text):
        yield selector.strip(), [tuple(part.strip() for part in line.split(':', 1)) for line in body.split(';') if ':' in line]


def names(look):
    found = {}
    for selector, lines in [*rules(TEXT['style.css']), *rules(TEXT['reader.css'])]:
        if selector == ':root' or f'[data-paper="{look}"]' in selector and '[data-kind' not in selector and '[data-value' not in selector and '.page' not in selector:
            found.update((name, value) for name, value in lines if name.startswith('--'))
    return found


def arguments(text):
    parts, depth, start = [], 0, 0
    for at, letter in enumerate(text):
        depth += (letter == '(') - (letter == ')')
        if letter == ',' and not depth:
            parts.append(text[start:at]); start = at + 1
    return [part.strip() for part in [*parts, text[start:]]]


def colour(text, look, table):
    """(red, green, blue, share) of a colour as the sheets write it."""
    text = text.strip()
    if text == 'transparent':
        return (0, 0, 0, 0)
    if match := re.fullmatch(r'#([0-9a-f]{3}|[0-9a-f]{6})', text):
        digits = match[1] if len(match[1]) == 6 else ''.join(letter * 2 for letter in match[1])
        return (*(int(digits[at:at + 2], 16) for at in (0, 2, 4)), 1)
    kind, inside = re.fullmatch(r'([\w-]+)\((.*)\)', text, re.S).groups()
    parts = arguments(inside)
    if kind == 'var':
        return colour(table[parts[0]], look, table)
    if kind == 'light-dark':
        return colour(parts[LOOKS[look] == 'dark'], look, table)
    if kind == 'rgba':
        return tuple(float(part) for part in parts)
    if kind == 'color-mix' and parts[2] == 'transparent':
        first, share = parts[1].rsplit(' ', 1)
        red, green, blue, whole = colour(first, look, table)
        return (red, green, blue, whole * float(share.rstrip('%')) / 100)
    raise ValueError(text)


def over(top, ground):
    share = top[3]
    return (*(top[at] * share + ground[at] * (1 - share) for at in range(3)), 1)


def contrast(text, ground):
    def light(value):
        parts = [part / 255 for part in value[:3]]
        return sum(weight * (part / 12.92 if part <= .04045 else ((part + .055) / 1.055) ** 2.4) for weight, part in zip((.2126, .7152, .0722), parts))
    high, low = sorted((light(over(text, ground)), light(ground)), reverse=True)
    return (high + .05) / (low + .05)


class NamesTests(unittest.TestCase):
    def test_sizes_colours_and_durations_have_names(self):
        """A number may stand where it is geometry; what makes the look comes from the names."""
        wrong = []
        art = re.compile(r'\.cover|\.papers|\.pdf-page|\.textLayer|\[data-kind="pdf"\]')      # drawn things, and the colours of paper itself
        for sheet, text in TEXT.items():
            for selector, lines in rules(text):
                for name, value in lines:
                    if name.startswith('--'):
                        if sheet != 'style.css' and '[data-paper' not in selector and re.search(r'#[0-9a-f]{3}|rgba\(', value) and not art.search(selector):
                            wrong.append((sheet, selector, name, value))
                        continue
                    if re.search(r'#[0-9a-f]{3,6}\b|rgba?\(', value) and not art.search(selector):
                        wrong.append((sheet, selector, 'colour', value))
                    if name in ('font', 'font-size') and re.search(r'(?<![/\w.])\d[\d.]*px', re.sub(r'max\([^)]*\)|var\(--size, 19px\)|/\d+px', '', value)):
                        wrong.append((sheet, selector, name, value))
                    if name in ('font', 'font-weight') and re.search(r'\b(?!400|500|600)\d00\b|\b\d50\b', value):
                        wrong.append((sheet, selector, name, value))
                    if name == 'border-radius' and re.search(r'\d(?!\d*%)', re.sub(r'var\([^)]*\)|\b0\b', '', value)) and value != '50%':
                        wrong.append((sheet, selector, name, value))
                    if re.match(r'(row-|column-)?gap$|(padding|margin)(-\w+)*$', name):
                        rest = re.sub(r'var\((?:[^()]|\([^()]*\))*\)|calc\((?:[^()]|\([^()]*\))*\)', '', value)
                        wrong += [(sheet, selector, name, value) for number in re.findall(r'-?\b([\d.]+)px', rest) if number not in ('0', '1') and float(number) <= 56]
                    if name in ('transition', 'animation') and re.search(r'(?<![\w.-])[\d.]+m?s\b', value) and '#waiting' not in selector:
                        wrong.append((sheet, selector, name, value))
                    if name == 'stroke-width' and not value.startswith('var(--stroke') and '.ring' not in selector:
                        wrong.append((sheet, selector, name, value))
        self.assertEqual(wrong, [], '\n' + '\n'.join(map(str, wrong)))

    def test_every_name_is_known_and_used(self):
        everything = ' '.join(TEXT.values())
        scripts = ' '.join(path.read_text(encoding='utf-8') for path in (ROOT / 'web').glob('*.js'))
        known = set(re.findall(r'(--[\w-]+):', everything)) | set(re.findall(r"'(--[\w-]+)'", scripts))
        used = set(re.findall(r'var\((--[\w-]+)', everything))
        self.assertEqual(used - known, set())
        defined = {name for selector, lines in rules(TEXT['style.css']) if selector == ':root' for name, _ in lines if name.startswith('--')}
        self.assertEqual({name for name in defined - used if name not in scripts}, set())

    def test_no_rule_without_something_to_dress(self):
        pages = ' '.join(path.read_text(encoding='utf-8') for pattern in ('*.js', '*.html') for path in (ROOT / 'web').glob(pattern)) + (ROOT / 'server' / 'trouble.py').read_text(encoding='utf-8')
        made = {'b-cap', 'b-li', 'b-pre', 'b-quote', 'd1', 'd2', 'd3', 'markedContent', *(f'tone-{number}' for number in range(6))}     # put together by a script or a book
        classes = {name for text in TEXT.values() for selector, _ in rules(text) for name in re.findall(r'\.([a-zA-Z][\w-]*)', selector)}
        self.assertEqual({name for name in classes - made if not re.search(rf'(?<![\w-]){re.escape(name)}(?![\w-])', pages)}, set())


class ColourTests(unittest.TestCase):
    PAIRS = [                                                        # letters, what lies behind them from the top down
        *[(text, ground) for text in ('--text', '--text-2', '--text-3', '--accent') for ground in ('--desk', '--bg', '--side', '--surface', '--raise')],
        *[(text, '--fill', ground) for text in ('--text', '--text-2', '--text-3') for ground in ('--bg', '--side', '--surface', '--raise')],
        *[('--accent', '--accent-soft', ground) for ground in ('--bg', '--side', '--surface', '--raise')],
        *[('--gist', '--accent-soft', ground) for ground in ('--side', '--surface', '--raise')],
        ('--on-solid', '--solid'), ('--on-solid', '--solid-hover'), ('--on-solid', '--stop'), ('--on-solid', '--stop-hover'), ('--text', '--pick'), ('--ink', '--spot'),
        *[('--text', wash, '--bg') for wash in ('--known', '--mark', '--found', '--wash-blue', '--wash-purple', '--wash-pink', '--wash-yellow', '--wash-green')],
        *[('--bad', ground) for ground in ('--bg', '--surface', '--raise')],
    ]
    OWN = [('--accent', '--current'), ('--ok', '--accent-soft', '--surface'), ('--ok', '--surface'),      # screens outside the reader
           *[(answer, ground) for answer in ('--r1', '--r2', '--r3') for ground in ('--surface', '--raise')],
           ('--warn', 'color-mix(in srgb, var(--warn) 13%, transparent)', '--surface'), ('--warn', 'color-mix(in srgb, var(--warn) 13%, transparent)', '--bg')]

    def test_all_text_can_be_read_on_every_page_and_paper(self):
        weak = []
        for look in LOOKS:
            table = names(look)
            for text, *grounds in [*self.PAIRS, *(self.OWN if look in ('light', 'dark') else [])]:
                value = lambda name: colour(name if '(' in name else table[name], look, table)
                ground = value(grounds[-1])
                for layer in reversed(grounds[:-1]):
                    ground = over(value(layer), ground)
                if (found := contrast(value(text), ground)) < 4.5:
                    weak.append(f'{look}: {text} on {" on ".join(grounds)} {found:.2f}')
        self.assertEqual(weak, [], '\n' + '\n'.join(weak))

    def test_the_card_and_the_extension_carry_the_same_colours(self):
        """They run in other pages, so they keep a copy of their own."""
        table = names('')
        pairs = {'bg':'--surface', 'text':'--text', 'mid':'--text-2', 'gist':'--gist', 'soft':'--text-3', 'line':'--hairline-strong', 'fill':'--fill', 'fill2':'--accent-soft',
                 'accent':'--accent', 'solid':'--solid', 'on':'--on-solid', 'lip':'--lip', 'spot':'--spot', 'bad':'--bad'}
        card = (ROOT / 'web/card.js').read_text(encoding='utf-8')
        for look, selector in (('light', r'\.card'), ('dark', r'\.card\.dark')):
            body = re.search(rf'^{selector}\{{(.*?)\n? width|^{selector}\{{(.*?)\}}$', card, re.S | re.M)
            own = dict(re.findall(r'--(\w+):((?:[^;()]|\((?:[^()]|\([^()]*\))*\))+)', body[1] or body[2]))
            for name, source in pairs.items():
                value = re.sub(r'^var\(--leaf-\w+,(.*)\)$', r'\1', own[name])
                self.assertEqual(colour(value, look, table), colour(table[source], look, table), f'card.js {look} --{name}')
        popup = (ROOT / 'extension/popup.css').read_text(encoding='utf-8')
        for name, source in {'text':'--text', 'soft':'--text-3', 'line':'--hairline-strong', 'green':'--accent', 'solid':'--solid', 'on':'--on-solid', 'back':'--bg', 'bad':'--bad'}.items():
            value = re.search(rf'--{name}: ((?:[^;()]|\((?:[^()]|\([^()]*\))*\))+);', popup)[1]
            for look in ('light', 'dark'):
                self.assertEqual(colour(value, look, table), colour(table[source], look, table), f'popup.css {look} --{name}')


if __name__ == '__main__':
    unittest.main()
