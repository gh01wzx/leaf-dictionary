// A real browser for the tests: Edge or Chrome without a window, a throwaway profile, no packages.
import {spawn} from 'node:child_process';
import {existsSync, mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';

export const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
export const sleep = ms => new Promise(done => setTimeout(done, ms));
const PROGRAMS = process.platform === 'win32'
  ? ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Google/Chrome/Application/chrome.exe']
  : ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge', '/usr/bin/google-chrome', '/usr/bin/chromium'];
/** The Python Leaf runs with: a Mac's own is too old for it, so there the one ./start has downloaded comes first. */
const OWN = join(ROOT, 'build', 'python', 'bin', 'python3');
export const PYTHON = process.env.PYTHON || (process.platform === 'win32' ? 'python' : existsSync(OWN) ? OWN : 'python3');
const KEYS = {Escape: 27, Enter: 13, ArrowRight: 39, ArrowLeft: 37, ArrowDown: 40, ArrowUp: 38, Tab: 9, PageUp: 33, PageDown: 34, End: 35, Home: 36, ' ': 32};
const MODIFIERS = {Alt: 1, Control: 2, Meta: 4, Shift: 8};

function clear(folder) { try { rmSync(folder, {recursive: true, force: true, maxRetries: 8, retryDelay: 250}); } catch { /* the system empties its temporary folder */ } }
const freePort = () => new Promise(done => { const server = createServer(); server.listen(0, '127.0.0.1', () => { const {port} = server.address(); server.close(() => done(port)); }); });

/** Leaf from the source, on a free port, with an empty collection of its own. */
export async function startLeaf(extra = []) {
  const data = mkdtempSync(join(tmpdir(), 'leaf-test-')), port = await freePort();
  const child = spawn(PYTHON, [join(ROOT, 'server', 'app.py'), '--no-browser', '--port', String(port), '--data-dir', data, ...extra], {cwd: ROOT, stdio: 'ignore'});
  const url = `http://127.0.0.1:${port}`;
  for (let i = 0; ; i++) {
    try { if ((await fetch(url + '/api/health')).ok) break; } catch { /* not there yet */ }
    if (i > 300 || child.exitCode !== null) throw new Error(`Leaf did not start with ${PYTHON}. It needs Python 3.11 or newer: on a Mac run ./start once, or name one in PYTHON.`);
    await sleep(100);
  }
  const ended = new Promise(done => child.on('exit', done));
  return {url, data, child, async stop() { child.kill(); await ended; clear(data); }};
}

export async function startBrowser(options = []) {
  const program = process.env.LEAF_BROWSER || PROGRAMS.find(path => existsSync(path));
  if (!program) throw new Error('No Edge or Chrome on this computer');
  const profile = mkdtempSync(join(tmpdir(), 'leaf-browser-'));
  const child = spawn(program, ['--headless=new', '--remote-debugging-pipe', '--no-first-run', '--no-default-browser-check', '--disable-sync', '--mute-audio',
    '--user-data-dir=' + profile, ...options, ...(process.env.LEAF_BROWSER_FLAGS || '').split(' ').filter(Boolean), 'about:blank'], {stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe']});
  const waiting = new Map(), listeners = []; let last = 0, buffer = '';
  child.stdio[4].on('data', part => {
    buffer += part;
    for (let end; (end = buffer.indexOf('\0')) >= 0;) {
      const message = JSON.parse(buffer.slice(0, end)); buffer = buffer.slice(end + 1);
      const request = waiting.get(message.id);
      if (!request) { listeners.forEach(listen => listen(message)); continue; }
      waiting.delete(message.id);
      message.error ? request.reject(new Error(request.method + ': ' + message.error.message)) : request.resolve(message.result);
    }
  });
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const id = ++last; waiting.set(id, {resolve, reject, method});
    child.stdio[3].write(JSON.stringify({id, method, params, sessionId}) + '\0');
    setTimeout(() => { if (waiting.delete(id)) reject(new Error('No answer to ' + method)); }, 20000).unref();
  });

  /** A tab, or with `own` Leaf's own window as `--app` opens it: it says it has no bars, and its history begins with Leaf. */
  async function page(url, width = 1280, height = 860, {own = false} = {}) {
    const {targetId} = await send('Target.createTarget', {url: 'about:blank', newWindow: true});
    const {sessionId} = await send('Target.attachToTarget', {targetId, flatten: true});
    const ask = (method, params) => send(method, params, sessionId), errors = [];
    listeners.push(message => {
      if (message.sessionId !== sessionId) return;
      if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
      if (message.method === 'Runtime.consoleAPICalled' && message.params.type === 'error') errors.push(message.params.args.map(a => a.value ?? a.description).join(' '));
    });
    await ask('Page.enable'); await ask('Runtime.enable');
    await ask('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile: false});
    if (process.env.LEAF_SLOW) await ask('Emulation.setCPUThrottlingRate', {rate: Number(process.env.LEAF_SLOW)});      // a computer that many times slower
    const js = async (expression, extra = {}) => {
      const answer = await ask('Runtime.evaluate', {expression, awaitPromise: true, returnByValue: true, ...extra});
      if (answer.exceptionDetails) throw new Error(answer.exceptionDetails.exception?.description || answer.exceptionDetails.text);
      return answer.result.value;
    };
    const mouse = (type, x, y, more = {}) => ask('Input.dispatchMouseEvent', {type, x, y, button: 'left', ...more});
    const tab = {
      errors, js, send: ask,
      async there() { return (await send('Target.getTargets')).targetInfos.some(target => target.targetId === targetId); },
      async go(to) { await ask('Page.navigate', {url: to}); await tab.until(`document.readyState === 'complete'`); await sleep(250); },
      async until(expression, ms = 8000) {
        for (const end = Date.now() + ms; Date.now() < end; await sleep(40)) { const value = await js(expression).catch(() => null); if (value) return value; }
        throw new Error('Never true: ' + expression.slice(0, 160));
      },
      async click(x, y, {button = 'left', times = 1} = {}) {
        for (let n = 1; n <= times; n++) { await mouse('mousePressed', x, y, {button, clickCount: n}); await mouse('mouseReleased', x, y, {button, clickCount: n}); }
      },
      async drag(from, to, {button = 'left', hold = false} = {}) {
        await mouse('mousePressed', ...from, {button, clickCount: 1});
        for (let i = 1; i <= 8; i++) await mouse('mouseMoved', from[0] + (to[0] - from[0]) * i / 8, from[1] + (to[1] - from[1]) * i / 8, {button, buttons: button === 'right' ? 2 : 1});
        if (!hold) await mouse('mouseReleased', ...to, {button, clickCount: 1});
      },
      async key(key, ...held) {
        const modifiers = held.reduce((sum, name) => sum + MODIFIERS[name], 0), plain = !held.some(name => name !== 'Shift');
        const event = {key, modifiers, windowsVirtualKeyCode: KEYS[key] || key.toUpperCase().charCodeAt(0), code: /^\d$/.test(key) ? 'Digit' + key : /^[a-z]$/i.test(key) ? 'Key' + key.toUpperCase() : key === ' ' ? 'Space' : key,
          text: !plain ? undefined : key === 'Enter' ? '\r' : key.length === 1 ? key : undefined};
        await ask('Input.dispatchKeyEvent', {type: event.text ? 'keyDown' : 'rawKeyDown', ...event});
        await ask('Input.dispatchKeyEvent', {type: 'keyUp', ...event, text: undefined});
      },
      async type(text) { await ask('Input.insertText', {text}); },
      /** A question to an element inside a closed shadow root: ask(host, class name, 'function () { return ... this ... }'). */
      async inside(host, name, question) {
        const {root} = await ask('DOM.getDocument', {depth: -1, pierce: true});
        const look = (node, within) => {
          const list = node.attributes || [], at = list.indexOf('class'), here = within || node.localName === host;
          if (within && at >= 0 && list[at + 1].split(' ').includes(name)) return node;
          for (const next of [...(node.shadowRoots || []), ...(node.children || [])]) { const found = look(next, here); if (found) return found; }
          return null;
        };
        const node = look(root, false); if (!node) throw new Error(`no ${name} in ${host}`);
        const {object} = await ask('DOM.resolveNode', {backendNodeId: node.backendNodeId});
        return (await ask('Runtime.callFunctionOn', {objectId: object.objectId, functionDeclaration: question, returnByValue: true})).result.value;
      },
      async shot(file) { writeFileSync(file, Buffer.from((await ask('Page.captureScreenshot', {format: 'png'})).data, 'base64')); },
    };
    if (own) {
      await ask('Page.addScriptToEvaluateOnNewDocument', {source: `{ const real = matchMedia; window.matchMedia = query => query === '(display-mode: standalone)' ? {matches: true} : real.call(window, query); }`});
      await js(`(location.replace(${JSON.stringify(url)}), 1)`); await tab.until(`document.readyState === 'complete' && typeof LeafWindow === 'object'`);
    } else if (url) await tab.go(url);
    return tab;
  }
  const gone = new Promise(done => child.on('exit', done));
  return {page, send, profile, async close() { send('Browser.close').catch(() => {}); await Promise.race([gone, sleep(4000)]); clear(profile); }};
}
