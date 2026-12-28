'use strict';
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path');
const root = path.join(__dirname, '..');
require('../web/passage.js');
require('../web/card.js');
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
