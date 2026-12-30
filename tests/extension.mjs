// The extension in real browsers, from the guide to a saved word: node tests/extension.mjs [edge] [chrome] [firefox]
// The browser starts Leaf's own host, under a name for tests only (com.leaf.test), so the owner's connection is left alone.
// Firefox is played through geckodriver (GECKOWEBDRIVER, or in PATH); it needs no packages either.
import assert from 'node:assert/strict';
import {execFileSync, spawn} from 'node:child_process';
import {copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {createServer} from 'node:http';
import {join} from 'node:path';
import {PYTHON, ROOT, sleep, startBrowser, startLeaf} from './browser.mjs';

const mac = process.platform === 'darwin', HOST = 'com.leaf.test', UUID = '0a1b2c3d-1111-4222-8333-0123456789ab';
const PROGRAMS = mac
  ? {edge: ['/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'], chrome: ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'], firefox: ['/Applications/Firefox.app/Contents/MacOS/firefox']}
  : {edge: ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Microsoft/Edge/Application/msedge.exe'], chrome: ['C:/Program Files/Google/Chrome/Application/chrome.exe'], firefox: ['C:/Program Files/Mozilla Firefox/firefox.exe']};
const found = name => PROGRAMS[name].find(path => existsSync(path)), wanted = process.argv.slice(2);
const names = wanted.length ? wanted : Object.keys(PROGRAMS).filter(name => name !== 'firefox' && found(name));
if (!names.length || names.some(name => !PROGRAMS[name] || !found(name))) throw new Error('Not on this computer: ' + names.filter(name => !PROGRAMS[name] || !found(name)));
let failed = 0;
async function check(name, work) {
  try { await work(); console.log('ok   ' + name); }
  catch (error) { failed++; console.log('FAIL ' + name + '\n     ' + String(error.stack || error).split('\n').slice(0, 8).join('\n     ')); }
}
async function until(work, what, ms = 15000) {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(100)) { const value = await Promise.resolve().then(work).catch(() => null); if (value) return value; }
  throw new Error('Never true: ' + what);
}
const link = (folder, port, work) => execFileSync(PYTHON, ['-c', `
import sys; sys.path.insert(0, sys.argv[1])
from pathlib import Path
import browser_link as link
link.HOST_NAME, folder = '${HOST}', Path(sys.argv[2])
link.browsers = lambda: {'edge':'', 'chrome':'', 'firefox':''}
if sys.argv[4] == 'on': link.install(folder); link.connect(folder, int(sys.argv[3]))
else: link.disconnect(folder)
print(link.registered(folder))`, join(ROOT, 'server'), folder, String(port), work], {encoding: 'utf8'}).trim();
const article = `<!doctype html><html lang="en"><head><title>Harbour towns are changing</title></head><body><article><h1>Harbour towns are changing</h1>
  ${'<p>The old harbour had been neglected for decades, but a <b id="word">reluctant</b> council finally agreed to restore it.</p>'.repeat(8)}</article></body></html>`;

/** What a check needs of a browser: js, go, double (two clicks on an element), key, install, read (send a page to Leaf). */
async function chromium(name, folder) {
  process.env.LEAF_BROWSER = found(name);
  const browser = await startBrowser(['--enable-unsafe-extension-debugging']), page = await browser.page('about:blank'); let worker;
  if (mac) {        // there a profile of its own has a folder of its own for hosts
    mkdirSync(join(browser.profile, 'NativeMessagingHosts'), {recursive: true});
    copyFileSync(join(process.env.HOME, 'Library/Application Support/Google/Chrome/NativeMessagingHosts', HOST + '.json'), join(browser.profile, 'NativeMessagingHosts', HOST + '.json'));
  }
  return {
    js: page.js, go: page.go, key: page.key, close: browser.close,
    async double(selector) { const [x, y] = await page.js(`(r => [r.left + r.width / 2, r.top + r.height / 2])(document.querySelector('${selector}').getBoundingClientRect())`); await page.click(x, y, {times: 2}); },
    async install() {
      const {id} = await browser.send('Extensions.loadUnpacked', {path: join(folder, 'extension')});
      const {targetId} = await until(async () => (await browser.send('Target.getTargets')).targetInfos.find(target => target.type === 'service_worker' && target.url.includes(id)), 'the worker of the extension');
      worker = (await browser.send('Target.attachToTarget', {targetId, flatten: true})).sessionId;
    },
    async read(url) {
      const answer = await browser.send('Runtime.evaluate', {awaitPromise: true, returnByValue: true, expression: `chrome.tabs.query({}).then(tabs => read(tabs.find(tab => tab.url === '${url}'))).then(() => 'sent', error => error.message)`}, worker);
      return answer.result.value;
    },
  };
}
async function firefox(_name, folder) {
  const own = process.env.GECKOWEBDRIVER && join(process.env.GECKOWEBDRIVER, mac ? 'geckodriver' : 'geckodriver.exe');
  const driver = spawn(own && existsSync(own) ? own : 'geckodriver', ['--port', '4461'], {stdio: 'ignore'}); let session = '';
  const ask = async (path, data, method = 'POST') => {
    const response = await fetch('http://127.0.0.1:4461/session' + session + path, {method, headers: {'Content-Type': 'application/json'}, body: method === 'POST' ? JSON.stringify(data) : undefined});
    const {value} = await response.json(); if (!response.ok) throw new Error(`${path}: ${value.error} ${value.message}`); return value;
  };
  await until(async () => (await fetch('http://127.0.0.1:4461/status')).ok, 'geckodriver answers');
  session = '/' + (await ask('', {capabilities: {alwaysMatch: {browserName: 'firefox', 'moz:firefoxOptions': {binary: found('firefox'), args: ['-headless'],
    prefs: {'extensions.webextensions.uuids': JSON.stringify({'leaf@local.leaf.dictionary': UUID})}}}}})).sessionId;
  const js = script => ask('/execute/sync', {script: `return (${script})`, args: []}), go = url => ask('/url', {url});
  const act = (type, id, actions, more = {}) => ask('/actions', {actions: [{type, id, ...more, actions}]});
  return {
    js, go,
    key: key => act('key', 'keys', [{type: 'keyDown', value: key}, {type: 'keyUp', value: key}]),
    async double(selector) {
      const element = Object.values(await ask('/element', {using: 'css selector', value: selector}))[0], press = [{type: 'pointerDown', button: 0}, {type: 'pointerUp', button: 0}];
      await act('pointer', 'mouse', [{type: 'pointerMove', duration: 0, x: 0, y: 0, origin: {'element-6066-11e4-a52e-4f735466cecf': element}}, ...press, ...press], {parameters: {pointerType: 'mouse'}});
    },
    async install() { await ask('/moz/addon/install', {path: join(folder, 'extension-firefox'), temporary: true}); },
    async read(url) {                 // the popup's own page may ask for it
      const {handle} = await ask('/window/new', {type: 'tab'}), before = await ask('/window', null, 'GET');
      await ask('/window', {handle}); await go(`moz-extension://${UUID}/popup.html`);
      const answer = await ask('/execute/async', {args: [url], script: `const [url, done] = arguments, page = window.wrappedJSObject, make = value => page.JSON.parse(JSON.stringify(value));
        page.chrome.tabs.query(make({})).then(tabs => page.chrome.runtime.sendMessage(make({type: 'read', tab: tabs.find(tab => tab.url === url).id}))).then(answer => done(answer.ok ? 'sent' : answer.message), error => done(String(error)));`});
      await ask('/window', {handle: before}); return answer;
    },
    async close() { await ask('', null, 'DELETE').catch(() => {}); driver.kill(); },
  };
}

const version = JSON.parse(readFileSync(join(ROOT, 'extension/manifest.json'), 'utf8')).version;
for (const name of names) {
  const leaf = await startLeaf(), get = async path => (await fetch(leaf.url + path)).json(), {port} = new URL(leaf.url);
  const web = createServer((request, response) => { response.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'}); response.end(article); });
  await new Promise(done => web.listen(0, '127.0.0.1', done));
  const site = `http://127.0.0.1:${web.address().port}/harbour`, as = name === 'firefox' ? 'firefox' : 'vivaldi'; let browser;
  try {
    assert.match(link(leaf.data, port, 'on'), /leaf-host/);
    for (const copy of ['extension', 'extension-firefox']) {
      const file = join(leaf.data, copy, 'background.js'); writeFileSync(file, readFileSync(file, 'utf8').replace(`'com.leaf.dictionary'`, `'${HOST}'`));
    }
    browser = await (name === 'firefox' ? firefox : chromium)(name, leaf.data);
    await check(`${name}: the guide sees that the extension is there, and Leaf knows which browser it is in`, async () => {
      await browser.go(`${leaf.url}/install?in=${as}`); await browser.install();
      await until(() => browser.js(`!document.querySelector('#done').hidden`), 'the guide says it is done');
      const {seen} = await until(async () => { const {browser: info} = await get('/api/connections'); return info.seen && info; }, 'the extension says hello');
      assert.deepEqual(seen.in, {[as]: version});
    });
    await check(`${name}: a double click opens the card, S saves the word with its sentence`, async () => {
      await browser.go(site); await sleep(600); await browser.double('#word');
      await until(() => browser.js(`!!document.querySelector('leaf-word-card')`), 'the card');
      await sleep(800); await browser.key('s');
      const {cards} = await until(async () => { const page = await get('/api/library?q=reluctant'); return page.cards.length && page; }, 'the word is in the collection');
      assert.match(JSON.stringify(await get('/api/card?id=' + cards[0].id)), /neglected for decades, but a reluctant council finally agreed to restore it\./);
    });
    await check(`${name}: a page goes to the shelf`, async () => {
      assert.equal(await browser.read(site), 'sent');
      assert.match(JSON.stringify(await get('/api/books')), /Harbour towns are changing/);
    });
  } catch (error) { failed++; console.log(`FAIL ${name}\n     ` + String(error.stack || error).split('\n').slice(0, 8).join('\n     ')); }
  finally { await browser?.close(); link(leaf.data, port, 'off'); web.close(); web.closeAllConnections(); await leaf.stop(); }
}
process.exit(failed ? 1 : 0);
