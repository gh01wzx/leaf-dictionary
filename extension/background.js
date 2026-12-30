'use strict';
// Talks to Leaf on this computer. Pages never see the port or the key: content scripts send a
// message here, and this worker makes the request.
const HOST = 'com.leaf.dictionary';
const agent = navigator.userAgent, BROWSER = /\bFirefox\//.test(agent) ? 'firefox' : /\bEdg\//.test(agent) ? 'edge' : /\bOPR\//.test(agent) ? 'opera' : 'chrome';
// Brave, Vivaldi and Arc call themselves Chrome. Which one this is, Leaf's guide has told when it was installed.
const hello = async () => ({version: chrome.runtime.getManifest().version, browser: (await chrome.storage.local.get('browser')).browser || BROWSER});
const ROUTES = {lookup: 'capture-lookup', save: 'capture-save', undo: 'capture-undo', speech: 'capture-speech'};
let link = null, waking = null;

class LeafError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

// The browser starts Leaf through the native messaging host when it is not running yet.
function wake() {
  waking ||= (async () => {
    let answer;
    try { answer = await chrome.runtime.sendNativeMessage(HOST, {type: 'wake'}); }
    catch (error) {
      const missing = /not found|forbidden|no such native|permission/i.test(error.message);
      throw new LeafError(missing ? 'not_connected' : 'start_failed', missing ? '还没有和 Leaf 连接。' : 'Leaf 没有启动成功。');
    }
    if (!answer?.ok) throw new LeafError('start_failed', 'Leaf 没有启动成功。');
    link = {port: answer.port, token: answer.token};
    await chrome.storage.session.set({link});
    hello().then(data => post('capture-ping', data)).catch(() => {});   // Leaf's settings page shows that it works
    update(answer.extension);
    return link;
  })().finally(() => { waking = null; });
  return waking;
}

async function post(path, data) {
  const file = data instanceof Blob;
  const response = await fetch(`http://127.0.0.1:${link.port}/api/${path}`, {
    method: 'POST', headers: {'Content-Type': file ? 'application/octet-stream' : 'application/json', 'X-Leaf-Token': link.token}, body: file ? data : JSON.stringify(data)
  });
  if (response.status === 403) throw new LeafError('expired', '连接已过期。');
  if (response.headers.get('Content-Type') === 'audio/wav') return base64(await response.arrayBuffer());
  const answer = await response.json();
  if (!response.ok) throw new LeafError('refused', answer.error || '没有完成，请重试。');
  return answer;
}

async function call(path, data) {
  link ||= (await chrome.storage.session.get('link')).link || null;
  const known = Boolean(link);
  if (!known) await wake();
  try { return await post(path, data); }
  catch (error) {
    // Leaf was closed or restarted since the last word: wake it and ask once more.
    if (error.code === 'refused' || !known) throw error.code ? error : new LeafError('start_failed', 'Leaf 没有回应。');
    link = null;
    await wake();
    return post(path, data);
  }
}

function base64(buffer) {
  const bytes = new Uint8Array(buffer); let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

// The files beside Leaf.exe are newer than what the browser has loaded: load them, once per version.
async function update(onDisk) {
  const own = chrome.runtime.getManifest().version;
  const newer = (a, b) => { const x = a.split('.').map(Number), y = b.split('.').map(Number); for (let i = 0; i < 4; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); return false; };
  if (!onDisk || !newer(onDisk, own)) return;
  const {tried} = await chrome.storage.local.get('tried');
  if (tried === onDisk) return;
  await chrome.storage.local.set({tried: onDisk});
  setTimeout(() => chrome.runtime.reload(), 4000);   // after the card in progress has its answer
}

// ------------------------------------------------------------- a whole page to read in Leaf
async function read(tab) {
  const url = tab?.url || '';
  if (!/^https?:/.test(url)) throw new LeafError('refused', '这个页面不能送进 Leaf。');
  if (new URL(url).hostname === 'weread.qq.com') throw new LeafError('refused', '微信读书的正文不能送过来。直接在这里双击单词就能查。');
  let page = null, book;
  // The page as the reader sees it, signed in or not. The browser's own PDF view cannot be read this way.
  try { [{result: page}] = await chrome.scripting.executeScript({target: {tabId: tab.id}, func: () => ({type: document.contentType, url: location.href, html: document.documentElement.outerHTML})}); } catch { /* fetched below */ }
  if (page && page.type !== 'application/pdf') book = await call('capture-page', {url: page.url, html: page.html});
  else {
    const answer = await fetch(url), file = await answer.blob();
    if (!answer.ok || !/pdf|epub/.test(file.type)) throw new LeafError('refused', '这个页面不能送进 Leaf。');
    const last = decodeURIComponent(new URL(url).pathname.split('/').pop() || '') || 'document', ending = file.type.includes('epub') ? '.epub' : '.pdf';
    book = await call('capture-file?name=' + encodeURIComponent(last.toLowerCase().endsWith(ending) ? last : last + ending), file);
  }
  await chrome.tabs.create({url: `http://127.0.0.1:${link.port}/?book=${book.id}`, index: tab.index + 1, openerTabId: tab.id});
}
const tell = (tab, message) => chrome.tabs.sendMessage(tab.id, message).catch(() => {});
async function readAloud(tab) {              // from the menu or the keyboard: the page itself shows how it goes
  tell(tab, {type: 'notice', text: '正在送进 Leaf…'});
  try { await read(tab); tell(tab, {type: 'notice', text: ''}); }
  catch (error) { tell(tab, {type: 'notice', text: error.code === 'not_connected' ? '浏览器还没有和 Leaf 连接。打开 Leaf，在“设置 → 网页与收词”里连接。' : error.message || '没有送成，请重试。', bad: true}); }
}
chrome.contextMenus.onClicked.addListener((info, tab) => { info.menuItemId === 'look' ? tell(tab, {type: 'look'}) : readAloud(tab); });
chrome.commands.onCommand.addListener((name, tab) => { if (name === 'read' && tab) readAloud(tab); });

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id) return false;
  const fail = error => reply({ok: false, code: error.code || 'failed', message: error.message});
  if (message?.type === 'leaf' && Object.hasOwn(ROUTES, message.name)) {
    call(ROUTES[message.name], message.data).then(value => reply({ok: true, value}), fail);
    return true;
  }
  if (!sender.url?.startsWith(chrome.runtime.getURL(''))) return false;      // the rest is for the popup, not for scripts in pages
  if (message?.type === 'status') {
    hello().then(data => call('capture-ping', data)).then(value => reply({ok: true, value: {...value, port: link.port}}), fail);
    return true;
  }
  if (message?.type === 'read') {
    chrome.tabs.get(message.tab).then(read).then(() => reply({ok: true}), fail);
    return true;
  }
  return false;
});

// Say hello after installing, so that Leaf's settings page can show that the link works.
chrome.runtime.onInstalled.addListener(async () => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({id: 'look', title: '用 Leaf 查“%s”', contexts: ['selection']});
    chrome.contextMenus.create({id: 'read', title: '在 Leaf 里读这一页', contexts: ['page', 'selection'], documentUrlPatterns: ['http://*/*', 'https://*/*']});
  });
  const tabs = await chrome.tabs.query({url: ['http://*/*', 'https://*/*'], discarded: false});
  const guide = tabs.find(tab => /^http:\/\/127\.0\.0\.1:\d+\/install\b/.test(tab.url)), browser = guide && new URL(guide.url).searchParams.get('in');
  if (browser) await chrome.storage.local.set({browser});
  hello().then(data => call('capture-ping', data)).catch(() => {});
  // Pages that were open already get the card too, without a reload.
  const scripts = chrome.runtime.getManifest().content_scripts;
  for (const tab of tabs) chrome.scripting.executeScript({target: {tabId: tab.id, allFrames: false}, files: scripts[1].js}).catch(() => {});
  // The guide in Leaf's own words: come back to it, it says what to try first.
  if (guide) chrome.tabs.update(guide.id, {active: true}).catch(() => {});
});
