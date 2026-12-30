'use strict';
// The guide that Leaf opens in the browser itself. The browser lets no program install an extension,
// so this page makes the three steps short, and notices by itself when they are done: the extension's
// own script marks the page (data-leaf-extension).
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="leaf-guide"]').content;
const mac = /Mac/.test(navigator.platform);
// Chrome's relatives have its page and its words, under their own address. Edge says it differently, Firefox does it differently.
const PAGES = {edge: ['Edge', 'edge://extensions'], chrome: ['Chrome', 'chrome://extensions'], brave: ['Brave', 'brave://extensions'], vivaldi: ['Vivaldi', 'vivaldi://extensions'],
  opera: ['Opera', 'opera://extensions'], arc: ['Arc', 'arc://extensions'], firefox: ['Firefox', 'about:debugging#/runtime/this-firefox']};
const asked = new URLSearchParams(location.search).get('in'), browser = Object.hasOwn(PAGES, asked) ? asked : 'edge', firefox = browser === 'firefox';
const [name, page] = PAGES[browser], steps = $(firefox ? 'steps-firefox' : 'steps');
document.title = `把 Leaf 装进 ${name}`; $('title').textContent = document.title;
$('page-name').textContent = $('page-picture').textContent = page;
$('steps').hidden = firefox; $('steps-firefox').hidden = !firefox;
if (firefox) $('lead').textContent = '三步，大约一分钟。';
if (browser !== 'edge') {
  document.querySelectorAll('.dev-name').forEach(el => { el.textContent = '开发者模式'; });
  $('dev-where').textContent = '开关在扩展页的右上角。';
  $('load-name').textContent = '加载未打包的扩展程序';
}
// The browser may well be in English.
if (!/^zh/.test(navigator.language)) {
  document.querySelectorAll('.dev-name').forEach(el => { el.textContent = 'Developer mode'; });
  $('load-name').textContent = 'Load unpacked';
  $('firefox-load').textContent = $('firefox-picture').textContent = 'Load Temporary Add-on…';
}
if (mac) $('paste').innerHTML = '在弹出的窗口里按 <kbd>⇧</kbd> <kbd>⌘</kbd> <kbd>G</kbd>，粘贴，回车，再点“选择”';
if (mac) document.querySelector('.paste').innerHTML = '在弹出的窗口里按 <kbd>⇧</kbd> <kbd>⌘</kbd> <kbd>G</kbd>，粘贴，回车';
if (mac) document.querySelectorAll('kbd, .alt').forEach(el => { el.textContent = {Ctrl: '⌘', Alt: '⌥', Shift: '⇧'}[el.textContent] || el.textContent; });

const problem = text => { $('problem').textContent = text; $('problem').hidden = !text; };
async function post(path) {
  const response = await fetch('/api/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Leaf-Token': token}, body: JSON.stringify({browser})}).catch(() => null);
  if (!response) throw new Error('Leaf 已经关闭。请打开 Leaf，在设置里重新点一次。');
  const answer = await response.json();
  if (!response.ok) throw new Error(response.status === 403 ? 'Leaf 重新启动过。请回到 Leaf 的设置里重新点一次。' : answer.error);
  return answer;
}
async function copy(button, text) {
  const before = button.innerHTML;
  try { await navigator.clipboard.writeText(text); button.textContent = '已复制'; }
  catch { problem('没有复制成功，请手动输入：' + text); return; }
  setTimeout(() => { button.innerHTML = before; }, 1800);
}
$('copy-page').addEventListener('click', event => copy(event.currentTarget, page));
$('show-folder').addEventListener('click', () => { problem(''); post('browser-folder').catch(error => problem(error.message)); });
$('copy-firefox').addEventListener('click', event => copy(event.currentTarget, page));
let folder = null;
for (const id of ['copy-folder', 'copy-manifest']) $(id).addEventListener('click', async event => {
  const button = event.currentTarget;
  try { folder ||= (await (await fetch('/api/connections')).json()).browser[firefox ? 'firefox' : 'folder']; } catch { return problem('Leaf 已经关闭。请打开 Leaf，在设置里重新点一次。'); }
  copy(button, folder);
});

function look() {
  if (!document.documentElement.dataset.leafExtension) return;
  watcher.disconnect();
  steps.hidden = $('waiting').hidden = true; $('done').hidden = false; $('lead').textContent = '扩展已经连上 Leaf。'; $('title').textContent = `Leaf 已经在 ${name} 里了`;
  problem('');
}
const watcher = new MutationObserver(look);
watcher.observe(document.documentElement, {attributes: true, attributeFilter: ['data-leaf-extension']});
look();
// Leaf stops when its last page closes; this page counts as one while the steps take their time.
const client = Math.random().toString(36).slice(2);
const present = state => fetch('/api/presence', {method: 'POST', keepalive: state === 'closed', headers: {'Content-Type': 'application/json', 'X-Leaf-Token': token}, body: JSON.stringify({client, state})}).catch(() => {});
present('open'); setInterval(() => present('open'), 20000); addEventListener('pagehide', () => present('closed'));
