'use strict';
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path');
const root = path.join(__dirname, '..');
require('../web/passage.js');
require('../web/card.js');
require('../web/marks.js');
const P = globalThis.LeafPassage;
const around = (text, word, from = 0) => { const at = text.indexOf(word, from); const s = P.sentenceAt(text, at, at + word.length); assert.equal(s.text.slice(s.start, s.end), P.clean(word)); return s.text; };

test('the extension carries the same card and sentence code as Leaf', () => {
  for (const name of ['passage.js', 'card.js']) assert.equal(fs.readFileSync(path.join(root, 'extension', name), 'utf8').replace(/\r/g, ''), fs.readFileSync(path.join(root, 'web', name), 'utf8').replace(/\r/g, ''), name);
});
test('sentences end where a reader would end them', () => {
  const text = 'Mr. Bennet paid $3.50 at 5 p.m. Then J. K. Rowling left.  “What?” he asked. U.S. troops, e.g. the 5th, stayed... and waited! See www.a.com now.';
  assert.equal(around(text, 'paid'), 'Mr. Bennet paid $3.50 at 5 p.m.');
  assert.equal(around(text, 'left'), 'Then J. K. Rowling left.');
  assert.equal(around(text, 'What'), '“What?” he asked.');
  assert.equal(around(text, 'troops'), 'U.S. troops, e.g. the 5th, stayed... and waited!');
  assert.equal(around(text, 'now'), 'See www.a.com now.');
  assert.equal(around('She said, "I won\'t go." He left.', 'go'), 'She said, "I won\'t go."');
});
test('an ellipsis printed with spaces belongs to its sentence', () => {
  assert.equal(around('Go on. He waited because . . . you never came. She slept.', 'waited'), 'He waited because . . . you never came.');
  assert.equal(around('Go on. He waited because . . . you never came. She slept.', 'never'), 'He waited because . . . you never came.');
  assert.equal(around('Well . . . I never knew. Good.', 'knew'), 'Well . . . I never knew.');
  assert.equal(around('He gave up. . . . Then it rained.', 'gave'), 'He gave up. . . .');
  assert.equal(around('He gave up. . . . Then it rained.', 'rained'), 'Then it rained.');
  assert.equal(around('“If only . . .” She sighed.', 'sighed'), 'She sighed.');
  assert.equal(around('He trailed off . . .', 'off'), 'He trailed off . . .');
});
test('blocks and translations are borders', () => {
  assert.equal(around(`A heading${P.BREAK}The first line\nof a poem`, 'line'), 'The first line of a poem');
  assert.equal(around('He was vexed. 他很恼火，一句话也没说。She laughed aloud', 'laughed'), 'She laughed aloud');
  assert.equal(around('A 猫 sat here.', 'sat'), 'A 猫 sat here.');
});
test('a very long sentence is cut at clauses', () => {
  const long = Array.from({length: 12}, (_, i) => `clause number ${i} goes on for a while, as they did in those days`).join('; ') + '.';
  const text = around(long, 'number 5');
  assert.ok(text.length <= 420 && text.startsWith('clause number 5') && text.endsWith('days'), text);
  assert.ok(around('word '.repeat(300), 'word', 700).length <= 420);
});
test('words and phrases', () => {
  assert.deepEqual(P.wordAt("the sisters' well-known house", 15), {text: 'well-known', start: 13, end: 23});
  assert.equal(P.wordAt('one  two', 4), null);
  assert.ok(P.isPhrase('in possession of') && P.isPhrase('naïve') && !P.isPhrase('It rained. We left') && !P.isPhrase('中文') && !P.isPhrase('1984'));
  assert.deepEqual(P.tokens('a, b').map(t => [t.text, t.word, t.at]), [['a', true, 0], [', ', false, 1], ['b', true, 3]]);
  assert.equal(P.clean('ex\u00adtra\u200b  day'), 'extra day');
});
test('the card stays inside the window and off the word', () => {
  const view = {width: 1000, height: 700}, size = {width: 380, height: 420};
  for (const anchor of [{left: 5, right: 60, top: 5, bottom: 25}, {left: 980, right: 998, top: 660, bottom: 680}, {left: 500, right: 580, top: 340, bottom: 360}, {left: 700, right: 780, top: 340, bottom: 360}]) {
    const at = globalThis.LeafCard.position(anchor, size, view), height = Math.min(size.height, at.maxHeight);
    assert.ok(at.left >= 0 && at.left + size.width <= view.width && at.top >= 0 && at.top + height <= view.height);
    assert.ok(at.top >= anchor.bottom || at.top + height <= anchor.top || at.left >= anchor.right || at.left + size.width <= anchor.left);
    assert.equal(height, size.height, 'nothing to scroll');
  }
});
test('a drag takes whole words, a slipped click only its word', () => {
  const M = globalThis.LeafMarks, text = 'He “ran” to the well-known harbour, and waited.', take = (from, to, clicks) => { const got = M.snap(text, text.indexOf(from), text.indexOf(to) + to.length, clicks); return got && [text.slice(got.start, got.stop), Boolean(got.word)]; };
  assert.deepEqual(take('o the well', 'known harb'), ['to the well-known harbour', false]);
  assert.deepEqual(take('ell-k', 'ell-k'), ['well-known', true]);                 // inside one word
  assert.deepEqual(take('harbour', 'harbour', 2), ['harbour', true]);             // double click
  assert.deepEqual(take('harbour', 'harbour', 1), ['harbour', false]);            // drawn from end to end
  assert.deepEqual(take(' to', 'the '), ['to the', false]);
  assert.deepEqual(take('“ran”', '“ran”'), ['“ran”', false]);
  assert.equal(take(', ', ', '), null);
});
test('highlights that overlap become one, neighbours stay two', () => {
  const M = globalThis.LeafMarks, at = (block, start, last, stop, n = 0) => ({n, block, start, last, stop}), a = at(1, 10, 1, 30);
  assert.ok(M.meets(a, at(1, 29, 2, 5)) && M.meets(at(0, 0, 3, 1), a));
  assert.ok(!M.meets(a, at(1, 30, 1, 40)) && !M.meets(a, at(1, 0, 1, 10)) && !M.meets(a, at(1, 10, 1, 30, 1)));
  assert.deepEqual(M.join(a, at(1, 29, 2, 5)), at(1, 10, 2, 5)); assert.deepEqual(M.join(a, at(0, 7, 1, 12)), at(0, 7, 1, 30)); assert.deepEqual(M.join(at(0, 0, 3, 1), a), at(0, 0, 3, 1));
  assert.ok(M.inside(at(1, 10, 1, 12), a) && M.inside(a, a) && !M.inside(at(1, 9, 1, 12), a) && !M.inside(at(1, 12, 2, 1), a));
});
test('highlights copy as Markdown by chapter, in the order of the book', () => {
  const M = globalThis.LeafMarks, mark = (n, text, note = '') => ({n, block: 0, start: 0, last: 0, stop: 1, text, note});
  assert.equal(M.markdown('Book', [mark(1, 'later'), mark(0, 'one\ntwo', 'mine'), mark(0, 'more')], each => ['First', 'Second'][each.n]),
    '# Book\n\n## First\n\n> one\n> two\n\nmine\n\n> more\n\n## Second\n\n> later\n');
});
test('no pen looks like a word that is looked up or collected', () => {
  const M = globalThis.LeafMarks;
  assert.deepEqual(Object.keys(M.PENS), ['blue', 'purple', 'pink']);
  const css = fs.readFileSync(path.join(root, 'web/reader.css'), 'utf8') + fs.readFileSync(path.join(root, 'web/style.css'), 'utf8');
  for (const color of M.PAINTS) assert.ok(css.includes(`::highlight(leaf-${color})`) && css.includes(`--pen-${color}:`) && css.includes(`--wash-${color}:`), color);
});
