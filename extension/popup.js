'use strict';
const $ = id => document.getElementById(id);
const HELP = {
  not_connected: '还没有连接。打开 Leaf，在“设置 → 网页与收词”里连接浏览器。',
  start_failed: 'Leaf 没有启动成功。请双击 Leaf 打开一次再试。',
};
const say = text => { $('message').textContent = text; $('message').hidden = !text; };
if (/Mac/.test(navigator.platform)) $('alt').textContent = 'Option ⌥';
let port = null;
chrome.runtime.sendMessage({type: 'status'}).then(answer => {
  $('status').textContent = answer.ok ? '已连接' : '没有连上';
  $('status').className = answer.ok ? 'ok' : 'bad';
  if (!answer.ok) { say(HELP[answer.code] || answer.message); return; }
  port = answer.value.port; $('read').disabled = $('open').disabled = false;
});
(async () => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  $('read').addEventListener('click', async () => {
    say(''); $('read').disabled = true; $('read').textContent = '正在送进 Leaf…';
    const answer = await chrome.runtime.sendMessage({type: 'read', tab: tab.id});
    if (answer.ok) return window.close();
    say(HELP[answer.code] || answer.message); $('read').disabled = false; $('read').textContent = '在 Leaf 里读这一页';
  });
  $('open').addEventListener('click', () => { chrome.tabs.create({url: `http://127.0.0.1:${port}/`}); window.close(); });
  const stored = {on: true, off: [], ...await chrome.storage.local.get(['on', 'off'])};
  $('on').checked = stored.on;
  $('on').addEventListener('change', () => chrome.storage.local.set({on: $('on').checked}));
  // The site's name comes from its own content script.
  const site = tab && await chrome.tabs.sendMessage(tab.id, {type: 'site'}).catch(() => null);
  if (!site) return;
  $('site-row').hidden = false; $('site-name').textContent = site; $('site').checked = !stored.off.includes(site);
  $('site').addEventListener('change', async () => {
    const {off = []} = await chrome.storage.local.get('off');
    await chrome.storage.local.set({off: $('site').checked ? off.filter(name => name !== site) : [...new Set([...off, site])]});
  });
})();
