// What Leaf can do, played in a real browser on an empty collection: every screen, dialog, key and mouse move
// of the functional baseline (docs/polish-2.3/phase-1-report.md, section 3).
//   node tests/baseline.mjs                 check
//   node tests/baseline.mjs --shots DIR     and keep a picture of every screen (dark and light)
//   node tests/baseline.mjs --write         accept the controls now on the screens as the new baseline
import assert from 'node:assert/strict';
import {existsSync, mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {ROOT, sleep, startBrowser, startLeaf} from './browser.mjs';

const option = name => { const at = process.argv.indexOf(name); return at < 0 ? null : process.argv[at + 1] || true; };
const shots = option('--shots'), file = join(ROOT, 'tests', 'baseline.json');
if (shots) mkdirSync(shots, {recursive: true});
const known = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {}, seen = {};
const leaf = await startLeaf(), browser = await startBrowser();
let page, failed = 0, passed = 0;
const moving = [{name: 'prefers-reduced-motion', value: 'no-preference'}];      // whatever this computer is set to: GitHub's have no animations
const mac = process.platform === 'darwin';

async function check(name, work) {
  try {
    await work();
    const errors = page.errors.splice(0);
    assert.deepEqual(errors, [], 'errors on the page');
    passed++; console.log('ok   ' + name);
  } catch (error) {
    failed++; page?.errors.splice(0); console.log('FAIL ' + name + '\n     ' + String(error.message).split('\n').slice(0, 14).join('\n     '));
    console.log('     on the page: ' + await page?.js(`[...document.querySelectorAll('.toast, .error-text, dialog[open]')].filter(el => el.checkVisibility()).map(el => el.innerText.replace(/\\s+/g, ' ').slice(0, 160)).join(' | ')`).catch(() => ''));
  }
}
/** The controls a person can use now: kind and name, without what changes from day to day. */
const controls = scope => page.js(`(() => {
  const out = new Set();
  for (const el of document.querySelector(${JSON.stringify(scope)}).querySelectorAll('button, a[href], input, select, textarea, summary, [role=separator]')) {
    if (el.type === 'file' ? el.closest('[hidden]:not(input)') : !el.checkVisibility({visibilityProperty: true})) continue;
    const label = el.getAttribute('aria-label') || el.labels?.[0]?.textContent || el.title || el.textContent || el.placeholder || el.value;
    const name = label.replace(/\\s+/g, ' ').trim().replace(/\\d+(\\.\\d+)?/g, '#').replace('⌘', 'Ctrl+');
    out.add((el.getAttribute('role') || (el.type && el.tagName === 'INPUT' ? el.type : el.tagName.toLowerCase())) + ' ' + name.slice(0, 60));
  }
  return [...out].sort();
})()`);
async function screen(name, scope = 'body') {
  await sleep(120);
  seen[name] = await controls(scope);
  if (shots) for (const theme of ['dark', 'light']) {
    await page.js(`document.documentElement.dataset.theme = '${theme}'`); await sleep(160);
    await page.shot(join(shots, `${theme}-${name}.png`));
  }
}
const text = selector => page.js(`document.querySelector(${JSON.stringify(selector)})?.innerText.replace(/\\s+/g, ' ').trim() || ''`);
const shown = selector => page.js(`Boolean(document.querySelector(${JSON.stringify(selector)})?.checkVisibility())`);
const press = selector => page.js(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el?.checkVisibility()) throw new Error('not there: ' + ${JSON.stringify(selector)}); el.focus(); el.click(); })()`);
const view = name => page.js(`navigate('${name}').then(() => true)`);
const place = () => page.js(`document.querySelector('#paper').scrollLeft + document.querySelector('#paper').scrollTop * 1e5`);
/** The middle of a word on the page being shown, or the start and end of a run of words. */
const spot = words => page.until(`(() => {
  const box = document.querySelector('#paper').getBoundingClientRect(), walk = document.createTreeWalker(document.querySelector('#book-page'), 4);
  for (let node; node = walk.nextNode();) {
    const at = node.data.indexOf(${JSON.stringify(words)});
    if (at < 0) continue;
    const range = document.createRange(); range.setStart(node, at); range.setEnd(node, at + ${words.length});
    const all = [...range.getClientRects()], a = all[0], b = all.at(-1);
    if (a.left < box.left || b.right > box.right || a.top < box.top || b.bottom > box.bottom) continue;
    return {middle: [a.left + a.width / 2, a.top + a.height / 2], from: [a.left + 2, a.top + a.height / 2], to: [b.right - 2, b.top + b.height / 2]};
  }
})()`);
const say = Array.from({length: 90}, (_, i) => `Paragraph ${i + 1}. The old lighthouse keeper charged nothing for the stories he told, and every evening the children gathered beside the quiet harbour to listen. A gentle breeze carried the smell of salt across the wooden pier.`);

try {
  page = await browser.page(null); await page.send('Emulation.setEmulatedMedia', {features: moving});
  // An answer of the settings can be made to come late (lag, in milliseconds), as on a slow computer.
  await page.send('Page.addScriptToEvaluateOnNewDocument', {source: `{ const real = window.fetch; window.lag = 0; window.fetch = async (url, more) => { const answer = await real(url, more); if (window.lag && String(url).endsWith('/api/connections')) await new Promise(done => setTimeout(done, window.lag)); return answer; }; }`});
  await page.go(leaf.url);
  await check('F01 first start: welcome and the sample text', async () => {
    await page.until(`document.activeElement.id === 'query'`); assert.ok(await shown('#view-lookup') && !await shown('#view-read'), 'Leaf opens for looking a word up');
    await view('read'); await page.until(`document.querySelector('#view-read').checkVisibility()`); await sleep(400); await screen('read-first');
    assert.match(await text('#view-read'), /./);
  });
  await check('F01 a text is added in the dialog and opens', async () => {
    await press('#add-text'); await page.until(`document.querySelector('#add-dialog').open`); await screen('dialog-add', '#add-dialog');
    await page.js(`(() => { document.querySelector('#add-source').value = ${JSON.stringify(say.join('\n\n'))}; document.querySelector('#add-source').dispatchEvent(new Event('input', {bubbles: true})); if (document.querySelector('#add-title').checkVisibility()) document.querySelector('#add-title').value = 'The harbour'; })()`);
    await press('#add-go'); await page.until(`Reader.isOpen && !document.querySelector('#add-dialog').open`); await sleep(500);
    await page.js(`Reader.close({back: false})`); await view('read'); await page.until(`document.querySelectorAll('#book-list .book-open').length === 1 && !document.querySelector('#reader').checkVisibility()`); await screen('read');
  });
  await check('F01 the other shelves', async () => {
    for (const name of ['我的划线', '微信读书划线', '书架']) {
      await page.js(`[...document.querySelectorAll('#shelf-tabs [role=tab]')].find(t => t.textContent.includes('${name}')).click()`); await sleep(250);
      await screen('read-' + {我的划线: 'marks', 微信读书划线: 'weread', 书架: 'shelf'}[name], '#view-read');
    }
  });
  await check('F02 look a word up, by suggestion and by Enter', async () => {
    await page.key('/'); await page.until(`document.activeElement.id === 'query'`); await page.type('lighth');
    await page.until(`document.querySelectorAll('#suggestions li').length`); await screen('lookup-suggest', '#view-lookup');
    await page.key('ArrowDown'); await page.key('Enter'); await page.until(`/^light/.test(document.querySelector('#search-result .headword')?.textContent || '')`);
    await page.js(`document.querySelector('#query').value = 'charge'`); await press('#search-button'); await page.until(`document.querySelector('#search-result .headword')?.textContent === 'charge'`); await screen('lookup-word', '#view-lookup');
    assert.match(await text('#search-result'), /核心释义[\s\S]*词典解释/);
  });
  await check('F02 F16 S collects the word, the message takes it back', async () => {
    await page.js(`document.activeElement.blur()`); await page.key('s'); await page.until(`document.querySelector('#toast').checkVisibility() && document.querySelector('#toast-action').checkVisibility()`);
    assert.equal(await page.js(`api('stats').then(s => s.total)`), 1); await screen('toast', '#toast');
    await press('#toast-action'); await page.until(`api('stats').then(s => s.total === 0)`);
    for (const word of ['charge', 'harbour', 'gather', 'gentle', 'pier']) await page.js(`api('explain', {query: '${word}', save: true}).then(() => true)`);
    assert.equal(await page.js(`api('stats').then(s => s.total)`), 5);
  });
  await check('F02 a word nobody knows', async () => {
    await page.js(`document.querySelector('#query').value = 'zzqxv'`); await press('#search-button'); await page.until(`!document.querySelector('#search-result .headword') && document.querySelector('#search-result').innerText.trim()`); await screen('lookup-none', '#view-lookup');
  });
  await check('F03 F17 the review: ask, turn, rate, take back', async () => {
    await page.js(`document.activeElement.blur()`); await page.key('r'); await page.until(`currentView === 'review'`);
    if (await shown('[data-extra-new]')) await press('[data-extra-new]');
    await page.until(`document.querySelector('#reveal, #cloze-input')?.checkVisibility()`); await screen('review-ask', '#view-review');
    await page.js(`document.activeElement.blur()`); await page.key(' '); await page.until(`document.querySelectorAll('.rate').length === 3`); await screen('review-answer', '#view-review');
    const first = await text('#review-content .headword, #review-content h2');
    await page.key('3'); await page.until(`document.querySelector('#undo-review').checkVisibility()`); await sleep(500);
    await press('#undo-review'); await page.until(`document.querySelector('#toast-text').textContent.includes('撤销')`); await sleep(400);
    assert.equal(await text('#review-content .headword, #review-content h2'), first);
  });
  await check('F03 F04 all of today, to the page at the end', async () => {
    for (let i = 0; i < 60 && !await shown('.done-description'); i++) {
      if (await shown('#cloze-input')) { if (!seen['review-spell']) await screen('review-spell', '#view-review'); if (await shown('#cloze-giveup')) await press('#cloze-giveup'); await sleep(300); await page.js(`document.activeElement.blur()`); await page.key('Enter'); }
      else if (await shown('.rate')) await page.key('3');
      else { await page.js(`document.activeElement.blur()`); await page.key(' '); }
      await sleep(300);
    }
    assert.ok(await shown('.done-description'), 'the page at the end'); await screen('review-done', '#view-review');
  });
  await check('F05 the word book: filters, orders, search', async () => {
    await view('library'); await page.until(`document.querySelector('.word-row') && !libraryBusy`);
    assert.ok(await page.js(`(() => { document.querySelector('[data-filter="due"]').click(); return document.querySelectorAll('.word-row').length > 0; })()`), 'the old rows stay until the new ones are here');
    await page.until(`!libraryBusy`); await press('[data-filter="all"]'); await page.until(`!libraryBusy`);
    await view('library'); await page.until(`document.querySelectorAll('#library-list .word-row').length === 5`); await screen('library', '#view-library');
    for (const name of ['due', 'new', 'learning', 'mastered', 'struggling', 'paused', 'trash', 'all']) { await press(`[data-filter="${name}"]`); await page.until(`!libraryBusy`); await sleep(60); if (name === 'trash') { assert.match(await text('#library-list'), /回收站是空的/); await screen('library-trash', '#view-library'); } }
    assert.equal(await page.js(`document.querySelectorAll('#library-list .word-row').length`), 5);
    assert.equal(await page.js(`document.querySelector('#library-sort').options.length`), 3);
    await page.js(`(() => { const s = document.querySelector('#library-search'); s.value = 'harb'; s.dispatchEvent(new Event('input', {bubbles: true})); })()`); await page.until(`document.querySelectorAll('#library-list .word-row').length === 1`);
  });
  await check('F06 the sheet of a word: pause, bin, back, close', async () => {
    await press('#library-list .word-row'); await page.until(`document.querySelector('#card-sheet').open`); await sleep(200); await screen('sheet', '#card-sheet');
    const button = label => page.js(`[...document.querySelectorAll('#card-sheet button')].find(b => b.textContent.includes('${label}')).click()`);
    await button('暂停'); await page.until(`api('library?status=paused&q=&sort=recent&limit=40').then(d => d.total === 1)`); await page.key('Escape'); await page.until(`!document.querySelector('#card-sheet').open`);
    const id = await page.js(`api('library?status=paused&q=&sort=recent&limit=40').then(d => d.cards[0].id)`);
    await page.js(`openCard(${id}).then(() => true)`); await page.until(`document.querySelector('#card-sheet').open`); await sleep(150); await button('回收站'); await sleep(300);
    if (await page.js(`document.querySelector('#confirm-dialog').open`)) { await screen('dialog-confirm', '#confirm-dialog'); await press('#confirm-ok'); }
    await page.until(`api('library?status=trash&q=&sort=recent&limit=40').then(d => d.total === 1)`);
    await page.js(`(document.querySelector('#card-sheet').open && document.querySelector('#card-sheet').close(), api('restore', {id: ${id}}).then(() => true))`);
  });
  await check('F07 F16 every page of the settings', async () => {
    await view('settings');
    for (const name of ['connect', 'study', 'look', 'start', 'data', 'keys', 'how']) { await press(`[data-panel="${name}"]`); await page.until(`document.querySelector('#panel-${name}').checkVisibility()`); await sleep(name === 'connect' ? 500 : 80); await screen('settings-' + name, '#panel-' + name); }
    const before = await page.js(`api('settings').then(s => s.daily_goal)`);
    await press('[data-panel="study"]'); await page.js(`(() => { const f = document.querySelector('#setting-goal'); f.value = ${before + 1}; f.dispatchEvent(new Event('change', {bubbles: true})); })()`);
    await page.until(`api('settings').then(s => s.daily_goal === ${before + 1})`);
  });
  await check('F08 F18 the reader: open, turn with every key and with the mouse', async () => {
    await view('read'); await press('#book-list .book-open'); await page.until(`Reader.isOpen`); await sleep(700); await screen('reader', '#reader');
    await page.key('Home'); await sleep(200); const start = await place();
    const moves = async (work, name, forward = true) => { const from = await place(); await work(); await sleep(420); const to = await place(); assert.ok(forward ? to > from : to < from, `${name}: ${from} to ${to}`); };
    for (const key of ['d', 'ArrowRight', 'PageDown']) await moves(() => page.key(key), key);
    for (const key of ['a', 'ArrowLeft', 'PageUp']) await moves(() => page.key(key), key, false);
    assert.equal(await place(), start);
    await moves(() => page.send('Input.dispatchMouseEvent', {type: 'mouseWheel', x: 420, y: 420, deltaX: 0, deltaY: 120}), 'wheel');
    // A push on a touchpad goes on for a second after the fingers have left it, and turns one page.
    await page.key('Home'); await sleep(200); const first = await place(); await page.key('d'); await sleep(300); const one = await place() - first; await page.key('a'); await sleep(300);
    await page.js(`new Promise(done => { const el = document.querySelector('#book-page'), start = performance.now(), roll = () => { const t = performance.now() - start, size = t < 100 ? t * .4 : 40 * Math.exp((100 - t) / 325);
      if (t > 100 && size < 1) return done(true); el.dispatchEvent(new WheelEvent('wheel', {deltaX: size, bubbles: true, cancelable: true})); setTimeout(roll, 16); }; roll(); })`);
    await sleep(300); assert.equal(await place() - first, one, 'one push, one page'); await page.key('Home'); await sleep(200);
    await moves(() => page.drag([600, 430], [260, 434], {button: 'right'}), 'right button drawn to the left');
    await moves(() => page.drag([300, 430], [660, 434], {button: 'right'}), 'right button drawn to the right', false);
    await moves(() => press('#page-after'), 'button for the next page');
    await moves(() => press('#page-before'), 'button for the page before', false);
    await moves(() => page.key('End'), 'End'); await moves(() => page.key('Home'), 'Home', false);
  });
  await check('F18 Space turns the page as soon as a book is open, by mouse or by keyboard', async () => {
    for (const by of ['mouse', 'keyboard']) {
      await page.js(`Reader.close()`); await sleep(500);
      if (by === 'mouse') { const [x, y] = await page.js(`(() => { const r = document.querySelector('#book-list .book-open').getBoundingClientRect(); return [r.x + r.width / 2, r.y + 40]; })()`); await page.click(x, y); }
      else { await page.js(`document.querySelector('#book-list .book-open').focus()`); await page.key('Enter'); }
      await page.until('Reader.isOpen'); await sleep(700); await page.key('Home'); await sleep(250);
      const from = await place(); await page.key(' '); await sleep(300); const next = await place(); assert.ok(next > from, `Space after opening by ${by}`);
      await page.key(' ', 'Shift'); await sleep(300); assert.equal(await place(), from, 'Shift+Space turns back');
    }
  });
  await check('F08 behind an open book nothing can be reached; closing goes back to its cover', async () => {
    const outside = new Set();
    for (let i = 0; i < 40; i++) { await page.key('Tab'); const at = await page.js(`(() => { const e = document.activeElement; return e === document.body || e.closest('#reader, #toast') ? '' : e.id || e.textContent.trim().slice(0, 20); })()`); if (at) outside.add(at); }
    assert.deepEqual([...outside], []);
    await page.js(`Reader.close()`); 
    await page.until(`document.activeElement.matches('.book-open, #now-book button')`);
    assert.equal(await page.js(`document.querySelectorAll('[inert]').length`), 0);
    await page.key('Enter'); await page.until('Reader.isOpen'); await sleep(600);
  });
  await check('F10 a click looks a word up, S keeps it, Esc and the right button put it away', async () => {
    const [x, y] = (await spot('stories')).middle;
    await page.click(x, y); await page.until(`document.querySelector('#bubble').checkVisibility() && /故事/.test(document.querySelector('#bubble').innerText)`); await sleep(300); await screen('reader-word', '#reader');
    await page.key('Escape'); await page.until(`!document.querySelector('#bubble').checkVisibility()`);
    await page.click(x, y); await page.until(`document.querySelector('#bubble').checkVisibility()`); await page.click(500, 780, {button: 'right'}); await page.until(`!document.querySelector('#bubble').checkVisibility()`); assert.ok(await page.js('Reader.isOpen'));
    const [u, v] = (await spot('evening')).middle; await page.click(u, v); await page.until(`document.querySelector('#bubble').checkVisibility()`); await sleep(250); await page.key('s'); await page.until(`api('library?q=evening&status=all&sort=recent&limit=40').then(d => d.total === 1)`);
  });
  await check('F11 a drag marks a passage: pens, note, away again', async () => {
    await page.key('Escape'); await sleep(200); const {from, to} = await spot('children gathered beside the quiet');
    await page.drag(from, to); await page.until(`document.querySelector('#selection-bar').checkVisibility()`); await sleep(150); await screen('reader-passage', '#selection-bar');
    await page.key('s'); await page.until(`api('book-marks').then(d => JSON.stringify(d).includes('children gathered beside'))`); await sleep(250);
    await page.js(`document.querySelector('[data-side="marks"]').click()`); await page.until(`document.querySelector('#side-marks-list').innerText.includes('children gathered')`); await screen('reader-marks', '#reader');
    await press('#mark-pins button'); await page.until(`document.querySelector('#selection-bar').checkVisibility()`); await screen('reader-mark', '#selection-bar');
    await page.js(`[...document.querySelectorAll('#selection-bar button')].find(b => /删除/.test(b.textContent + b.title + b.getAttribute('aria-label'))).click()`); await page.until(`api('book-marks').then(d => !JSON.stringify(d).includes('children gathered beside'))`);
  });
  await check('F09 a change of theme or paper reaches the open word card', async () => {
    const letters = () => page.js(`getComputedStyle(document.querySelector('#reader')).color`), card = () => page.inside('leaf-word-card', 'word', 'function () { return getComputedStyle(this).color; }');
    await page.js(`document.querySelector('[data-side="word"]').click()`); const seen = new Set();
    for (const theme of ['light', 'dark']) { await page.js(`document.documentElement.dataset.theme = '${theme}'`); await sleep(60); seen.add(await letters()); assert.equal(await card(), await letters(), theme); }
    for (const paper of ['sepia', 'green', 'night', 'white']) { await page.js(`document.querySelector('#reader').dataset.paper = '${paper}'`); await sleep(60); seen.add(await letters()); assert.equal(await card(), await letters(), paper); }
    assert.equal(seen.size, 6); await page.js(`document.querySelector('#reader').dataset.paper = 'auto'`);
  });
  await check('F08 F18 contents, search in the book, the panel', async () => {
    await page.key('Escape'); await press('#reader-contents'); await page.until(`document.querySelector('#reader-drawer').checkVisibility()`); await sleep(150); await screen('reader-contents', '#reader-drawer'); await press('#drawer-close');
    await page.js(`document.activeElement.blur()`); await page.key('f', mac ? 'Meta' : 'Control'); await page.until(`document.activeElement.id === 'find-text'`); await page.type('breeze'); await page.key('Enter'); await page.until(`document.querySelectorAll('#find-hits button').length > 5`); await screen('reader-find', '#reader-drawer'); await press('#drawer-close');
    for (const name of ['words', 'marks', 'word']) { await press(`[data-side="${name}"]`); await sleep(120); assert.equal(await page.js(`document.querySelector('[data-side="${name}"]').getAttribute('aria-selected')`), 'true'); }
    await press('#reader-side'); await page.until(`!document.querySelector('#reader-panel').checkVisibility()`); await press('#reader-side'); await page.until(`document.querySelector('#reader-panel').checkVisibility()`);
    await page.js(`(() => { const d = document.querySelector('#reader-divider'); d.focus(); })()`); const wide = () => page.js(`document.querySelector('#reader-panel').offsetWidth`), was = await wide(); await page.key('ArrowLeft'); await sleep(200); assert.ok(await wide() > was, 'arrow keys move the divider');
  });
  await check('F09 every choice behind Aa changes the page', async () => {
    await press('#reader-look'); await page.until(`document.querySelector('#reader-options').checkVisibility()`); await screen('reader-options', '#reader-options');
    const count = await page.js(`document.querySelectorAll('#reader-options button, #reader-options input').length`); assert.ok(count >= 24, String(count));
    const size = () => page.js(`getComputedStyle(document.querySelector('#book-page')).fontSize`), was = await size(); await press('#reader-options [data-size="1"]'); await sleep(200); assert.notEqual(await size(), was); await press('#reader-options [data-size="-1"]');
    await page.js(`document.querySelector('[data-look="width"][data-value="wide"]').focus()`); await page.key('Enter'); await sleep(80); assert.equal(await page.js(`document.activeElement.dataset.value + document.activeElement.getAttribute('aria-checked')`), 'widetrue', 'the keyboard stays on the choice'); await page.js(`document.querySelector('[data-look="width"][data-value="normal"]').click()`);
    const desk = () => page.js(`getComputedStyle(document.querySelector('#paper')).backgroundColor + getComputedStyle(document.querySelector('#reader')).backgroundColor`), looks = new Set();
    for (const i of [1, 2, 3, 4, 0]) { await page.js(`document.querySelectorAll('.papers button')[${i}].click()`); await sleep(120); looks.add(await desk()); } assert.ok(looks.size >= 4, 'papers differ');
    await page.key('Escape'); await page.until(`!document.querySelector('#reader-options').checkVisibility()`);
  });
  await check('motion: short, never on a key that turns the page, none with reduced motion', async () => {
    // What is running just after an action: the longest time, in milliseconds.
    const longest = act => page.js(`(async () => { document.getAnimations().forEach(a => a.finish()); ${act}; document.body.offsetWidth; await new Promise(requestAnimationFrame);
      return Math.max(0, ...document.getAnimations().map(a => a.effect.getComputedTiming().endTime)); })()`);
    const open = `document.querySelector('#reader-look').click()`, choose = value => `document.querySelector('[data-look="leading"][data-value="${value}"]').click()`, contents = `document.querySelector('#reader-contents').click()`;
    const turn = `document.dispatchEvent(new KeyboardEvent('keydown', {key: 'd', bubbles: true}))`;
    assert.equal(await longest(turn), 0, 'a page turns at once');
    for (const act of [open, choose('loose'), contents, contents, open]) { const time = await longest(act); assert.ok(time > 60 && time <= 200, `${act}: ${time}`); }
    await page.send('Emulation.setEmulatedMedia', {features: [{name: 'prefers-reduced-motion', value: 'reduce'}]});
    for (const act of [open, choose('normal'), contents, contents, open]) assert.ok(await longest(act) <= 1, act);
    await page.send('Emulation.setEmulatedMedia', {features: moving});
    await page.js(`document.querySelector('#reader-options').hidden || document.querySelector('#reader-look').click()`); await sleep(250);
  });
  await check('the keyboard: arrows inside tabs and choices, and it comes back to the button', async () => {
    const at = () => page.js(`(el => el.id || el.dataset.shelf || el.dataset.panel || el.dataset.side || el.dataset.value || el.dataset.themeChoice || el.tagName)(document.activeElement)`);
    // In the book: after a click of the mouse the arrows turn the page, after Tab they go through the tabs.
    const middle = await page.js(`(() => { const r = document.querySelector('[data-side="words"]').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
    await page.click(...middle); const before = await place(); await page.key('ArrowRight'); await sleep(200); assert.notEqual(await place(), before, 'the page turns'); assert.equal(await page.js(`document.querySelector('[data-side="words"]').ariaSelected`), 'true');
    await page.key('ArrowLeft'); await sleep(200);
    await page.js(`document.querySelector('#reader-look').focus()`); await page.key('Tab'); assert.equal(await at(), 'reader-side');
    await page.js(`document.querySelector('[data-side="words"]').focus()`); const still = await place(); await page.key('ArrowRight'); assert.equal(await at(), 'marks'); await page.key('ArrowRight'); assert.equal(await at(), 'word'); assert.equal(await place(), still, 'the page stays');
    await page.js(`document.querySelector('#reader-look').focus()`); await page.key('Enter'); await sleep(200); assert.ok(await page.js(`document.querySelector('#reader-options').contains(document.activeElement)`), 'the choices have the keyboard');
    await page.key('Tab'); await page.key('Tab'); assert.equal(await at(), 'auto', 'one stop for the papers');
    await page.key('Tab'); assert.equal(await at(), 'pages'); await page.key('ArrowRight'); await sleep(300); assert.equal(await at(), 'scroll', 'the choice keeps the keyboard'); await page.key('ArrowLeft'); await sleep(300); assert.equal(await at(), 'pages');
    await page.key('Escape'); assert.equal(await at(), 'reader-look');
    await page.js(`document.querySelector('#reader-contents').focus()`); await page.key('Enter'); await sleep(250); await page.js(`document.querySelector('#drawer-close').focus()`); await page.key('Enter'); assert.equal(await at(), 'reader-contents');
    await page.js(`document.querySelector('#paper').focus()`); await page.click(...middle); await press('[data-side="word"]');
  });
  await check('F08 the place is kept, Back closes the book', async () => {
    for (let i = 0; i < 3; i++) { await page.key('d'); await sleep(200); }
    const at = await place(); await press('#reader-back'); await page.until(`!Reader.isOpen`); await sleep(500); await press('#now-book button, #book-list .book-open'); await page.until(`Reader.isOpen`); await sleep(700); assert.equal(await place(), at);
    await page.js(`history.back()`); await page.until(`!Reader.isOpen`);
  });
  await check('the keyboard outside a book; the system\'s high contrast shows what is chosen', async () => {
    const at = () => page.js(`document.activeElement.dataset.shelf || document.activeElement.dataset.panel || document.activeElement.dataset.themeChoice || document.activeElement.tagName`);
    await view('read'); await page.js(`document.querySelector('[data-shelf="books"]').focus()`); await page.key('ArrowRight'); await sleep(200); assert.equal(await at(), 'marks'); assert.ok(await shown('#marks-panel')); await page.key('ArrowLeft'); await sleep(200); assert.equal(await at(), 'books');
    await view('settings'); await press('[data-panel="study"]'); await page.key('ArrowDown'); assert.equal(await at(), 'look'); assert.ok(await shown('#panel-look'));
    await page.js(`document.querySelector('#setting-theme [aria-checked="true"]').focus()`); const was = await at(); await page.key('ArrowRight'); await sleep(100); assert.notEqual(await at(), was); assert.equal(await page.js(`document.activeElement.ariaChecked`), 'true'); await page.key('ArrowLeft'); await sleep(100); assert.equal(await at(), was);
    const grounds = () => page.js(`[...document.querySelectorAll('#setting-theme button, #settings-nav button')].map(el => getComputedStyle(el).backgroundColor + ' ' + (el.ariaChecked || el.ariaSelected))`);
    await page.send('Emulation.setEmulatedMedia', {features: [{name: 'forced-colors', value: 'active'}]}); await sleep(300);
    for (const choice of await grounds()) assert.equal(/, 0\) |rgb\(255, 255, 255\) |rgb\(0, 0, 0\) /.test(choice), !choice.endsWith('true'), choice);
    await page.send('Emulation.setEmulatedMedia', {features: moving}); await press('[data-panel="study"]');
  });
  await check('Enter and Esc of a Chinese input method stay with it', async () => {
    await page.go(leaf.url); await view('review');
    await page.js(`(() => { window.sent = []; window.kept = [checkCloze, review.card]; checkCloze = () => sent.push(document.querySelector('#cloze-input').value);
      const field = Object.assign(document.createElement('input'), {id: 'cloze-input'}); document.querySelector('#view-review').append(field); review.card = {mode: 'cloze'}; field.focus(); })()`);
    await page.send('Input.imeSetComposition', {text: 're luc tant', selectionStart: 11, selectionEnd: 11}); await page.key('Enter'); await sleep(60);
    assert.deepEqual(await page.js('sent'), [], 'Enter takes the letters over, it does not answer');
    await page.send('Input.imeSetComposition', {text: '', selectionStart: 0, selectionEnd: 0}); await page.type('reluctant'); await page.key('Enter'); await sleep(60);
    assert.deepEqual(await page.js('sent'), ['reluctant']);
    await page.js(`document.querySelector('#cloze-input').remove(); [checkCloze, review.card] = kept`);
    await view('read'); await press('#now-book button, #book-list .book-open'); await page.until('Reader.isOpen'); await sleep(500); await press('#reader-find'); await page.until(`document.activeElement.id === 'find-text'`);
    await page.send('Input.imeSetComposition', {text: 'gu', selectionStart: 2, selectionEnd: 2}); await page.key('Escape'); await sleep(60); assert.equal(await page.js('document.activeElement.id'), 'find-text');
    await page.send('Input.imeSetComposition', {text: '', selectionStart: 0, selectionEnd: 0}); await page.js(`Reader.close({back: false})`); await view('read');
  });
  await check('F13 the small window and the guide', async () => {
    await page.go(leaf.url + '/capture'); await screen('capture');
    await page.go(leaf.url + '/capture?in=menu'); assert.equal(await page.js(`document.activeElement.id + document.querySelector('#hint').textContent`), 'word', 'under the menu bar icon it is ready to type, with no word about a hotkey');
    await page.go(leaf.url + '/install?in=edge'); await screen('install'); await page.go(leaf.url);
  });
  await check('F13 the small window says so when a word cannot be heard', async () => {
    await page.go(leaf.url + '/capture'); await page.js(`(() => { const real = fetch; window.fetch = (to, more) => String(to).includes('/api/speech') ? Promise.resolve(new Response('{"error": "这台电脑没有英语声音。"}', {status: 503})) : real(to, more); document.querySelector('#word').value = 'harbour'; document.querySelector('#ask').requestSubmit(); })()`);
    await page.until(`document.querySelector('#card').firstElementChild`); await sleep(500); await page.key('p'); await page.until(`document.querySelector('#hint').textContent.includes('没有英语声音')`); await page.go(leaf.url);
  });
  await check('a Mac shows the names of its own keys', async () => {
    await page.send('Emulation.setUserAgentOverride', {userAgent: await page.js('navigator.userAgent'), platform: 'MacIntel'}); await page.go(leaf.url); await view('settings'); await press('[data-panel="keys"]');
    const keys = await text('#panel-keys'); assert.match(keys, /⌘\s*\+\s*Z/); assert.match(keys, /⌥\s*\+\s*P/); assert.match(await page.js(`document.querySelector('#reader-find').title`), /⌘F/);
    await page.go(leaf.url + '/install?in=chrome'); assert.match(await page.js(`document.body.textContent`), /⌘ T[^]*⇧ ⌘ G[^]*按住 ⌥ 再点[^]*⌥ ⇧ L/);
    await page.send('Emulation.setUserAgentOverride', {userAgent: await page.js('navigator.userAgent'), platform: 'Win32'}); await page.go(leaf.url); await view('settings'); await press('[data-panel="study"]');
  });
  await check('F20 a backup goes out and comes back', async () => {
    const answer = await page.js(`(async () => { const file = await (await fetch('/api/export?format=leafbackup')).blob(); const sent = await fetch('/api/import-file', {method: 'POST', headers: {'Content-Type': 'application/octet-stream', 'X-Leaf-Token': token}, body: file}); return [file.size, sent.status, Object.keys(await sent.json())]; })()`);
    assert.ok(answer[0] > 500); assert.equal(answer[1], 200); assert.ok(answer[2].includes('token'));
  });
  await check('narrow windows show every screen', async () => {
    await page.send('Emulation.setDeviceMetricsOverride', {width: 400, height: 780, deviceScaleFactor: 1, mobile: false});
    for (const name of ['read', 'lookup', 'review', 'library', 'settings']) { await view(name); await sleep(250); assert.ok(await page.js(`document.documentElement.scrollWidth <= innerWidth + 1`), name + ' is wider than the window'); await screen('narrow-' + name); }
  });
  await page.send('Emulation.setDeviceMetricsOverride', {width: 1280, height: 860, deviceScaleFactor: 1, mobile: false});
  await check('F06 F12 a definition in own words and back; an own sentence', async () => {
    await view('lookup'); await page.js(`(() => { const q = document.querySelector('#query'); q.value = 'harbour'; q.form.requestSubmit(); })()`); await page.until(`document.querySelector('#search-result .headword')?.textContent === 'harbour'`);
    const edit = () => page.js(`[...document.querySelectorAll('#search-result button')].find(b => b.textContent.includes('改写')).click()`), save = words => page.js(`(() => { const box = document.querySelector('#definition-text'); box.value = ${JSON.stringify(words)}; box.dispatchEvent(new Event('input', {bubbles: true})); document.querySelector('#definition-save').click(); })()`);
    await edit(); await page.until(`document.querySelector('#definition-dialog').open && document.querySelector('#definition-text').value !== undefined`); await sleep(200); await save('【常用】名词：船停的地方'); await page.until(`!document.querySelector('#definition-dialog').open`); await page.until(`document.querySelector('#search-result').innerText.includes('船停的地方')`);
    await edit(); await page.until(`document.querySelector('#definition-restore').checkVisibility()`);
    await page.js(`(() => { document.querySelector('#definition-dialog').close(); [...document.querySelectorAll('#search-result button')].find(b => b.textContent.includes('改写')).click(); })()`); await sleep(120);      // open again before the page has heard of the closing
    await press('#definition-restore'); await page.until(`!document.querySelector('#search-result').innerText.includes('船停的地方')`);
    const id = await page.js(`api('library?status=all&q=harbour&sort=recent&limit=40').then(d => d.cards[0].id)`); await page.js(`openCard(${id}).then(() => true)`); await page.until(`document.querySelector('#sheet-sentence')`);
    await page.js(`(() => { document.querySelector('#sheet-sentence-text').value = 'We watched the boats in the harbour.'; document.querySelector('#sheet-sentence').requestSubmit(); })()`); await page.until(`document.querySelector('#sheet-contexts').innerText.includes('We watched the boats')`); await page.key('Escape');
  });
  await check('F01 F08 F12 a file dropped on the window opens; the slider; the way back', async () => {
    await view('read');
    const drop = kind => page.js(`(() => { const data = new DataTransfer(); data.items.add(new File([${JSON.stringify(say.map(line => line.replace('lighthouse', 'windmill')).join('\n\n'))}], 'The windmill.txt', {type: 'text/plain'})); dispatchEvent(new DragEvent('${kind}', {dataTransfer: data, bubbles: true, cancelable: true})); })()`);
    await drop('dragenter'); assert.ok(await shown('#drop-hint')); await drop('drop'); await page.until(`Reader.isOpen && document.querySelector('#reader-title').textContent.includes('windmill')`); await sleep(600); assert.ok(!await shown('#drop-hint'));
    const start = await place(); await page.js(`(() => { const s = document.querySelector('#reader-slider'); s.value = 600; s.dispatchEvent(new Event('input', {bubbles: true})); s.dispatchEvent(new Event('change', {bubbles: true})); })()`); await sleep(600); const there = await place(); assert.notEqual(there, start);
    await press('#reader-return'); await sleep(500); assert.equal(await place(), start); await page.js(`Reader.close({back: false})`);
  });
  await check('the settings decide whether Leaf stays on and starts with the computer', async () => {
    await view('settings'); await press('[data-panel="start"]'); await page.until(`document.querySelector('#background-stay')`);
    const now = () => page.js(`['stay', 'login'].map(name => document.querySelector('#background-' + name).checked)`);
    assert.deepEqual(await now(), [true, true]);
    for (const [name, both] of [['stay', [false, true]], ['login', [false, false]], ['stay', [true, false]], ['login', [true, true]]]) { await page.js(`(() => { const box = document.querySelector('#background-${name}'); box.focus(); box.click(); })()`); await page.until(`JSON.stringify(${JSON.stringify(both)}) === JSON.stringify(['stay', 'login'].map(name => document.querySelector('#background-' + name).checked)) && document.activeElement.id === 'background-${name}' && api('connections').then(d => JSON.stringify([d.background.stay, d.background.login]) === ${JSON.stringify(JSON.stringify(both))})`); }
    // The answer to opening the settings comes after the choice: it must not turn the switch back.
    await view('read'); await page.js(`(() => { lag = 500; navigate('settings'); })()`); await sleep(150); await page.js(`document.querySelector('#background-stay').click()`); await sleep(800); assert.deepEqual(await now(), [false, true]);
    await page.js(`(() => { lag = 0; document.querySelector('#background-stay').click(); })()`); await page.until(`api('connections').then(d => d.background.stay)`);
  });
  await check('F12 the last page: Leaf ends when asked', async () => {
    await view('settings'); await press('[data-panel="start"]'); await press('#quit-button'); await page.until(`document.querySelector('#confirm-dialog').open`); await press('#confirm-ok'); await page.until(`document.querySelector('.farewell')`); assert.match(await text('.farewell'), /学习记录已保存/);
    for (let i = 0; i < 50 && leaf.child.exitCode === null; i++) await sleep(100); assert.equal(leaf.child.exitCode, 0);
  });
  if (process.argv.includes('--write')) { writeFileSync(file, JSON.stringify(seen, null, 1) + '\n'); console.log('baseline written: ' + Object.keys(seen).length + ' screens'); }
  else await check('no control has come or gone', async () => {
    const changes = [];
    for (const name of new Set([...Object.keys(known), ...Object.keys(seen)])) {
      if (name === 'settings-connect') continue;        // depends on what this computer has connected
      const was = new Set(known[name]), is = new Set(seen[name]);
      for (const c of was) if (!is.has(c)) changes.push(`${name}: gone  ${c}`);
      for (const c of is) if (!was.has(c)) changes.push(`${name}: new   ${c}`);
    }
    assert.deepEqual(changes, []);
  });
} finally { await browser.close(); await leaf.stop(); }
console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
