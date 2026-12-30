// Leaf stops behind an open window and starts again: nothing read is lost, nothing written is thrown away.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {join} from 'node:path';
import {ROOT, sleep, startBrowser, startLeaf} from './browser.mjs';
const leaf = await startLeaf(), browser = await startBrowser(), port = new URL(leaf.url).port;
let again, status = 0; const pages = [];
try {
  const page = await browser.page(leaf.url), other = await browser.page(leaf.url);
  pages.push(page, other);
  const text = Array.from({length: 80}, (_, i) => `Paragraph ${i + 1}. The old keeper told his stories every evening while the children listened beside the quiet harbour.`).join('\n\n');
  const id = await page.js(`api('book-text', {title: 'Harbour', text: ${JSON.stringify(text)}}).then(d => d.id)`);
  await page.js(`Reader.open('${id}')`); await sleep(500);
  await other.js(`navigate('lookup').then(() => { document.querySelector('#context-toggle').click(); document.querySelector('#context').value = 'A sentence I am writing.'; })`);
  await page.key('d'); await sleep(1100);
  const saved = await page.js(`api('books').then(d => d.books.find(b => b.id === '${id}').share)`);
  leaf.child.kill(); await sleep(400);
  for (let i = 0; i < 3; i++) { await page.key('d'); await sleep(250); }
  await page.until(`document.querySelector('#toast').checkVisibility() && document.querySelector('#toast-text').textContent.includes('自动补存')`);
  const reached = await page.js(`Object.values(JSON.parse(localStorage.getItem('leaf-waiting-places')))[0].share`);
  assert.ok(reached > saved, `${reached} is further than ${saved}`);
  again = spawn(process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3'), [join(ROOT, 'server', 'app.py'), '--no-browser', '--port', port, '--data-dir', leaf.data], {cwd: ROOT, stdio: 'ignore'});
  for (let i = 0; i < 100; i++) { try { if ((await fetch(leaf.url + '/api/health')).ok) break; } catch {} await sleep(100); }
  await page.js(`(reportPresence('open'), 1)`); await other.js(`(reportPresence('open'), 1)`);      // the next heartbeat, without waiting 20 seconds
  await page.until(`localStorage.getItem('leaf-waiting-places') === null && api('books').then(d => d.books.find(b => b.id === '${id}').share >= ${reached} - .01)`);
  await sleep(900); assert.ok(await page.js(`Reader.isOpen && api('books').then(d => d.books.find(b => b.id === '${id}').share >= ${reached} - .01)`), 'the book is open again at that place');
  console.log('ok   the place reached without Leaf is saved when Leaf is back');
  await other.until(`document.querySelector('#toast-action').textContent === '刷新' && document.querySelector('#toast').checkVisibility()`);
  assert.equal(await other.js(`document.querySelector('#context').value`), 'A sentence I am writing.');
  console.log('ok   a window with something being written asks before it starts again');
} catch (error) { status = 1; console.log('FAIL', error.message); if (process.env.WHY) for (const p of pages) console.log(await p.js(`JSON.stringify([location.href, Reader.isOpen, localStorage.getItem('leaf-waiting-places'), document.querySelector('#toast-text').textContent, sessionStorage.getItem('leaf-open-book')])`).catch(e => e.message), p.errors); }
finally { await browser.close(); again?.kill(); await sleep(300); await leaf.stop(); }
process.exit(status);
