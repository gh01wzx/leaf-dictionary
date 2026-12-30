'use strict';
// Settings of this computer: browser extension, hotkey, WeRead key; staying in the background and starting with the computer.
const Connect = (() => {
  let info = null, timer = null, error = '', opened = null;
  let turn = 0;       // an answer that was asked for before the latest change is out of date when it arrives
  const row = (title, note, control) => `<div class="setting"><div><strong>${title}</strong>${note}</div>${control}</div>`;
  const small = text => `<p class="muted small">${text}</p>`;
  const toggle = (id, label, on, disabled = false) => `<label class="switch"><input type="checkbox" id="${id}"${on ? ' checked' : ''}${disabled ? ' disabled' : ''}><span></span><span class="sr-only">${label}</span></label>`;

  function browserHTML({browser, background}) {
    const seen = browser.program && browser.seen, at = seen?.in || {}, names = browser.browsers.map(each => each.name).join('、');
    const note = small('在网页上双击一个词，旁边就是 Leaf 的释义，想记住就点“加入生词本”，原句一起存下。看到长文章，点一下就送进 Leaf 的阅读器。不用先打开 Leaf。');
    const others = browser.others.length ? small(`${browser.browsers.length ? '也' : '这台电脑上没有找到能装的浏览器。'}支持 ${browser.others.join('、')}，电脑上装了哪个，这里就会出现哪个。`) : '';
    const safari = /Mac/.test(navigator.platform) ? row('Safari', small(`还装不了：Safari 只长期保留苹果付费开发者签过名的扩展。${background.icon === 'menu' ? '在 Safari 里查词和收词，先用屏幕右上角的叶子图标。' : ''}想读整篇文章，把网址粘贴到“阅读”页里。`), '') : '';
    if (!browser.browsers.length) return row('浏览器扩展', note + others, '') + safari;
    const rows = browser.browsers.map(({id, name, store}) => {
      const here = at[id] || (seen && !Object.keys(at).length && browser.browsers.length === 1 ? seen.version : '');
      const again = id === 'firefox' && !store;        // Firefox forgets an extension without Mozilla's signature when it ends
      if (here && again && opened !== id) return row(name, small('装过。退出 Firefox 后要再装一次，因为它只长期保留 Mozilla 签过名的扩展。'), `<button class="button secondary" data-connect="install" data-browser="${id}">再装一次</button>`);
      if (here && !again) return row(name, small('已连上。点地址栏右边的 Leaf 图标，可以把整页送进 Leaf，或关掉某个网站。'), '<span class="pill ok">已连上</span>');
      return row(name, opened === id ? small(`${store ? '商店页面已经在浏览器里打开，点那里的安装按钮。' : '说明已经在浏览器里打开，照着做三步就好。'}装好后这里会自己变成“已连上”。`) : small(again ? '大约一分钟。退出 Firefox 后要再装一次，因为它只长期保留 Mozilla 签过名的扩展。' : '大约一分钟，只要装一次。以后 Leaf 更新，扩展会跟着更新。'),
        `<button class="button ${opened === id ? 'secondary' : 'primary'}" data-connect="install" data-browser="${id}">${opened === id ? store ? '再打开一次' : '再打开一次说明' : `装到 ${name}`}</button>`);
    });
    return row('浏览器扩展', note + others, seen ? '<button class="link-button" data-connect="browser-off">断开</button>' : '') + rows.join('') + safari;
  }
  function hotkeyHTML({hotkey}) {
    if (!hotkey.available) return row('全局快捷键', small('目前只支持 Windows。'), '');
    const choices = `<select class="select" id="hotkey-key" aria-label="快捷键">${hotkey.choices.map(c => `<option value="${c.id}"${c.id === hotkey.key ? ' selected' : ''}>${escapeHTML(c.label)}</option>`).join('')}</select>`;
    const label = hotkey.choices.find(c => c.id === hotkey.key)?.label || '';
    const problem = error || (hotkey.on && !hotkey.active ? hotkey.error || '快捷键没有生效。' : '');
    return row('全局快捷键', small(hotkey.on ? `在任何软件里（比如 WPS 的 PDF）选中一个词或一整句，按 ${escapeHTML(label)}。Leaf 会留在后台，托盘里有它的图标，右键可以退出。` : '在 WPS 的 PDF 或别的软件里选中一个词或一整句，按快捷键就弹出查词小窗。打开后，关掉窗口 Leaf 也会留在后台。') +
        (problem ? `<p class="error-text">${escapeHTML(problem)}</p>` : ''), `<span class="control-row">${choices}${toggle('hotkey-on', '全局快捷键', hotkey.on)}</span>`);
  }
  function backgroundHTML({background, hotkey}) {
    if (!background.available) return row('留在后台和开机启动', small('从 Leaf.app 打开时不支持，关掉窗口就会退出。在终端用 ./start 启动时可以用。'), '');
    const back = {tray: '任务栏右下角有它的图标，双击打开，右键退出。', menu: '程序坞里有它的图标，点一下就回到窗口。屏幕右上角的叶子图标是查词小窗，在哪个软件里都能用。'}[background.icon] || '再启动一次 Leaf，窗口就会回来。';
    return row('关闭窗口后留在后台', small(background.stay ? back : hotkey.on ? '全局快捷键开着时，Leaf 仍然会留在后台。' : '现在关掉最后一个窗口，Leaf 就会退出。'), toggle('background-stay', '关闭窗口后留在后台', background.stay)) +
      row('开机时自动启动', small('登录电脑后在后台准备好，不打开窗口。'), toggle('background-login', '开机时自动启动', background.login));
  }
  function wereadHTML({weread}) {
    if (weread.key) return row('微信读书划线', small('Key 已保存在这台电脑上。在“阅读 → 微信读书划线”里查，只在你打开那一页时联网。'), '<button class="link-button" data-connect="weread-off">删除 Key</button>');
    return row('微信读书划线', small(`从手机上划的线里挑生词。需要你自己的微信读书 Key（以 wrk- 开头），填写时会联网确认一次。Key ${/Mac/.test(navigator.platform) ? '存进这台 Mac 的钥匙串' : '加密保存在这台电脑'}，不进备份。`), '') +
      `<form class="inline-field" id="weread-form"><label class="sr-only" for="weread-key">微信读书 Key</label><input id="weread-key" type="password" autocomplete="off" spellcheck="false" placeholder="wrk-…" maxlength="300"><button class="button secondary" type="submit">保存</button></form>`;
  }
  function render() {
    const typed = $('#weread-key')?.value, at = document.activeElement?.id;
    $('#connections').innerHTML = browserHTML(info) + hotkeyHTML(info) + wereadHTML(info);
    $('#background').innerHTML = backgroundHTML(info);
    if (typed && $('#weread-key')) $('#weread-key').value = typed;
    if (at && document.activeElement.id !== at) document.getElementById(at)?.focus({preventScroll: true});      // a switch drawn anew keeps the keyboard
  }
  async function load() {
    const mine = ++turn, latest = await api('connections');
    if (mine !== turn) return;
    info = latest; render(); wait();
  }
  // While the extension is being installed, notice by itself when it says hello.
  function wait() {
    clearTimeout(timer);
    const known = Object.keys(info.browser.seen?.in || {}).length;
    if (!info.browser.program || !opened && info.browser.seen) return;
    timer = setTimeout(async () => {
      if (currentView !== 'settings') return;
      if (document.hidden || $('#panel-connect').hidden) return wait();       // nobody is looking at the row this is for
      const mine = turn;
      try {
        const latest = await api('connections');
        if (mine !== turn) return;
        if (Object.keys(latest.browser.seen?.in || {}).length > known) { info = latest; opened = null; render(); toast('浏览器已连上'); return; }
      } catch {}
      wait();
    }, 2500);
  }
  async function change(path, data, done) {
    const mine = ++turn; let latest;
    error = '';
    try { latest = await api(path, data); if (done) toast(done); }
    catch (problem) { error = path === 'hotkey' ? problem.message : ''; if (!error) toast(problem.message, true); latest = await api('connections'); }
    if (mine !== turn) return;
    info = latest; render(); wait();
  }
  function start() {
    const root = $('#connections');
    root.addEventListener('click', async event => {
      const action = event.target.closest('[data-connect]')?.dataset.connect;
      if (action === 'install') { opened = event.target.closest('button').dataset.browser; change('browser-link', {on: true, browser: opened}); }
      if (action === 'browser-off') { opened = null; change('browser-link', {on: false}, '已断开浏览器'); }
      if (action === 'weread-off' && await confirmAction('删除微信读书 Key？', '以后要用时需要重新填写。生词本里的词不受影响。', '删除', true)) { try { await api('weread', {action: 'forget-key'}); await load(); toast('已删除 Key'); } catch (problem) { toast(problem.message, true); } }
    });
    root.addEventListener('change', event => {
      if (event.target.id === 'hotkey-on') change('hotkey', {on: event.target.checked}, event.target.checked ? '' : '快捷键已关闭');
      if (event.target.id === 'hotkey-key') change('hotkey', {key: event.target.value});
    });
    $('#background').addEventListener('change', event => {
      const name = {'background-stay': 'stay', 'background-login': 'login'}[event.target.id];
      if (name) change('background', {[name]: event.target.checked}, '已保存');
    });
    root.addEventListener('submit', async event => {
      event.preventDefault();
      const field = $('#weread-key'), button = event.target.querySelector('button');
      if (!field.value.trim()) return field.focus();
      button.disabled = true; button.textContent = '正在确认…';
      try { await api('weread', {action: 'save-key', key: field.value.trim()}); field.value = ''; await load(); toast('Key 可以用，已保存'); }
      catch (problem) { toast(problem.message, true); button.disabled = false; button.textContent = '保存'; }
    });
  }
  return {start, load};
})();
