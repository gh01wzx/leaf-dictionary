// Leaf has one window: a new one takes over what the one before showed, and that one closes itself.
import assert from 'node:assert/strict';
import {sleep, startBrowser, startLeaf} from './browser.mjs';
const leaf = await startLeaf(), browser = await startBrowser();
let failed = 0; const pages = [];
const window = async () => { const page = await browser.page(leaf.url, 1100, 800, {own: true}); pages.push(page); return page; };
const closed = async page => { for (let i = 0; i < 60; i++, await sleep(50)) if (!await page.there()) return true; return false; };
async function check(name, work) {
  try { await work(); for (const page of pages) assert.deepEqual(page.errors.splice(0), [], 'errors on the page'); console.log('ok   ' + name); }
  catch (error) { failed++; console.log('FAIL ' + name + '\n     ' + String(error.message).split('\n').slice(0, 8).join('\n     ')); }
}
const text = Array.from({length: 80}, (_, i) => `Paragraph ${i + 1}. The old keeper told his stories every evening while the children listened beside the quiet harbour.`).join('\n\n');
let one, two, three, id;
await check('Leaf opens for looking a word up, with the keyboard in the field', async () => {
  one = await window(); await one.until(`document.activeElement.id === 'query'`);
  assert.deepEqual(await one.js(`[currentView, location.hash, document.querySelector('#view-lookup').checkVisibility(), document.querySelector('#view-read').checkVisibility()]`), ['lookup', '#lookup', true, false]);
});
await check('its own way back: the views, the book, the side button of a mouse', async () => {
  id = await one.js(`api('book-text', {title: 'Harbour', text: ${JSON.stringify(text)}}).then(d => d.id)`);
  await one.js(`navigate('library').then(() => navigate('read')).then(() => Reader.open('${id}'))`); await sleep(400);
  assert.equal(await one.js(`history.length`), 1, 'or the window could not close itself');
  await one.js(`LeafWindow.back()`); assert.deepEqual(await one.js(`[Reader.isOpen, currentView]`), [false, 'read'], 'the book closes');
  await one.click(600, 780, {button: 'back'}); await one.until(`currentView === 'library'`);
  await one.key('[', 'Meta'); await one.key('ArrowLeft', 'Alt'); await one.until(`currentView === 'lookup'`);
  await one.js(`navigate('read').then(() => Reader.open('${id}'))`); await sleep(300); await one.js(`document.querySelector('#reader-back').click()`);
  await one.until(`!Reader.isOpen && currentView === 'read'`); assert.equal(await one.js(`history.length`), 1);
});
await check('a second window goes on with the book at its place, the first one is gone', async () => {
  await one.js(`Reader.open('${id}')`); await sleep(400);
  for (let i = 0; i < 4; i++) { await one.key('d'); await sleep(150); }
  const at = await one.js(`document.querySelector('#paper').scrollLeft`); assert.ok(at > 0);
  two = await window(); assert.ok(await closed(one), 'the first window closes');
  await two.until(`Reader.isOpen`); await sleep(500);
  assert.equal(await two.js(`document.querySelector('#paper').scrollLeft`), at);
});
await check('a word looked up comes along; a hand on the new window comes first', async () => {
  await two.js(`navigate('lookup').then(() => searchWord('harbour'))`); three = await window(); assert.ok(await closed(two));
  await three.until(`document.querySelector('#search-result .headword')?.textContent === 'harbour'`);
  const quick = await window(); await quick.key('a'); assert.ok(await closed(three)); three = quick;
});
await check('a window with something being written stays until that is saved', async () => {
  await three.js(`navigate('lookup').then(() => { document.querySelector('#context-toggle').click(); document.querySelector('#context').value = 'A sentence I am writing.'; })`);
  const next = await window(); await three.until(`document.querySelector('#toast').checkVisibility()`); await sleep(600);
  assert.ok(await three.there()); assert.equal(await three.js(`document.querySelector('#context').value`), 'A sentence I am writing.');
  await three.js(`document.querySelector('#context').value = ''`); assert.ok(await closed(three)); three = next;
});
await check('the older of two windows goes, also when it was loaded again later; a tab of the browser is left alone', async () => {
  const tab = await browser.page(leaf.url); pages.push(tab);
  await three.js(`(LeafWindow.only = () => {}, 1)`);
  const next = await window(); await three.there() && await three.js(`location.reload()`).catch(() => {});
  assert.ok(await closed(three)); await sleep(300); assert.ok(await next.there() && await tab.there());
});
await check('a window from before this rule cannot close itself: it says so, and Leaf goes on in the new one', async () => {
  const old = await window(); await old.js(`(history.pushState(null, '', '#library'), sessionStorage.setItem('leaf-window', '1'), LeafWindow.only = () => {}, 1)`);
  const next = await window(); await sleep(300); await old.js(`location.reload()`).catch(() => {}); await old.until(`document.querySelector('.farewell')`);
  assert.match(await old.js(`document.title + document.body.innerText`), /已在另一个窗口打开[\s\S]*可以关掉/); assert.ok(await next.js(`currentView === 'library' && !document.querySelector('.farewell')`), 'the new one goes on with it');
});
await browser.close(); await leaf.stop();
process.exit(failed ? 1 : 0);
