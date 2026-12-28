'use strict';
// Double-click a word on any page: its Leaf card opens beside it. A selected phrase gets a small
// Leaf button first, because selecting text usually means something else.
(() => {
  if (document.querySelector('meta[name="leaf-token"]')) return;     // Leaf's own pages have their own card
  if (document.querySelector('meta[name="leaf-guide"]')) document.documentElement.dataset.leafExtension = chrome.runtime.getManifest().version;     // Leaf's guide sees that it worked
  const P = LeafPassage, WEREAD = location.hostname === 'weread.qq.com';
  const settings = {on: true, off: []};
  // After an update the new script takes over; this one, cut off from its extension, stays quiet.
  const active = () => Boolean(chrome.runtime?.id) && settings.on && !settings.off.includes(location.hostname);
  const apply = stored => { for (const key of ['on', 'off']) if (stored[key] !== undefined) settings[key] = stored[key]; if (!active()) { card.close(); hideButton(); } };

  async function call(name, data) {
    let answer;
    try { answer = await chrome.runtime.sendMessage({type: 'leaf', name, data}); }
    catch { throw Object.assign(new Error('Leaf 扩展刚刚更新过，请刷新这个页面。'), {code: 'stale'}); }
    if (!answer?.ok) throw Object.assign(new Error(answer?.message || '没有完成，请重试。'), {code: answer?.code});
    return answer.value;
  }
  let audio = null, playing = null;
  async function speak(word) {
    try {
      audio ||= new AudioContext();
      const raw = Uint8Array.from(atob(await call('speech', {word, slow: false})), ch => ch.charCodeAt(0));
      const buffer = await audio.decodeAudioData(raw.buffer);
      playing?.stop();
      playing = audio.createBufferSource();
      playing.buffer = buffer; playing.connect(audio.destination); playing.start();
    } catch { /* no English voice on this computer: the card itself still helps */ }
  }
  function failure(error, el) {
    const note = text => el('p', {class: 'note', text});
    if (error.code === 'not_connected') return [note('浏览器还没有和 Leaf 连接。'), note('打开 Leaf，在“设置 → 网页与收词”里连接浏览器，再回来点重试。')];
    if (error.code === 'start_failed') return [note('Leaf 没有启动成功。请双击 Leaf 打开一次，再点重试。')];
    return null;
  }
  const card = LeafCard.create({call, speak, failure, onClose: () => unmark()});

  // ------------------------------------------------------------- ordinary text
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEXTAREA', 'SELECT', 'BUTTON', 'SVG', 'svg', 'MATH', 'math', 'LEAF-WORD-CARD', 'LEAF-WORD-BUTTON']);
  const inline = style => /^(inline|contents|ruby)/.test(style.display);
  function blockOf(node) {
    let el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    while (el && el !== document.body && inline(getComputedStyle(el))) el = el.parentElement;
    return el || document.body;
  }
  // The text of the block a range is in, with the range's place in it.
  function around(range) {
    let text = '', start = -1, end = -1;
    const visit = node => {
      if (node.nodeType === Node.TEXT_NODE) {
        if (node === range.startContainer) start = text.length + range.startOffset;
        if (node === range.endContainer) end = text.length + range.endOffset;
        text += node.data.replace(/\s/g, ' ');
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE || SKIP.has(node.tagName) && !node.contains(range.startContainer)) return;
      if (node === range.endContainer && end < 0 && range.endOffset === 0) end = text.length;
      if (node.tagName === 'BR') { text += '\n'; return; }
      if (node.tagName === 'SUP' && /^\s*[[(]?(\d+|[a-z*†‡]|note \d+|citation needed)[\])]?\s*$/i.test(node.textContent)) return;
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility === 'hidden') return;
      const block = node !== root && !inline(style);
      if (block) text += P.BREAK;
      for (const child of node.childNodes) visit(child);
      if (block) text += P.BREAK;
    };
    const root = blockOf(range.startContainer);
    visit(root);
    if (start >= 0 && end < start) end = start + range.toString().length;
    return start < 0 ? null : {text, start, end};
  }
  const editable = node => { const el = node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement; return Boolean(el?.closest('input,textarea,select,[contenteditable=""],[contenteditable="true"],[role="textbox"]')); };

  function source() {
    if (WEREAD) {   // "Book - Chapter - Author - 微信读书"
      const parts = document.title.replace(/\s*-\s*微信读书$/, '').split(' - ').map(P.clean).filter(Boolean);
      return (parts.length > 2 ? parts.slice(0, -1) : parts).join(' · ').slice(0, 200);
    }
    const meta = name => P.clean(document.querySelector(`meta[property="${name}"]`)?.content);
    const title = meta('og:title') || P.clean(document.title) || location.hostname, site = meta('og:site_name') || location.hostname.replace(/^www\./, '');
    return (title.toLowerCase().includes(site.toLowerCase()) ? title : `${title.slice(0, 200 - site.length - 3)} · ${site}`).slice(0, 200);
  }
  function open(found, rect) {
    // Trim to whole words: a double click may take the space after a word along.
    let {text, start, end} = found;
    while (start < end && /\s/.test(text[start])) start++;
    while (end > start && /[\s.,;:!?"“”'‘’()[\]]/.test(text[end - 1])) end--;
    const first = P.wordAt(text, start), last = P.wordAt(text, end);
    if (first && first.start < start) start = first.start;
    if (last && last.end > end && last.start < end) end = last.end;
    const word = P.clean(text.slice(start, end));
    if (!P.isPhrase(word)) return false;
    let sentence = P.sentenceAt(text, start, end);
    if (P.words(sentence.text) <= P.words(word)) sentence = null;     // a headline word or a list item alone
    card.show({word, sentence: sentence?.text || '', at: sentence, source: source(), url: location.href}, rect);
    return true;
  }
  function selected() {
    const selection = getSelection();
    if (!selection?.rangeCount || selection.isCollapsed) return null;
    const range = selection.getRangeAt(0);
    if (editable(range.startContainer) || !P.isPhrase(range.toString())) return null;
    const rects = [...range.getClientRects()].filter(r => r.width > 0);
    return rects.length ? {range, first: rects[0], last: rects[rects.length - 1]} : null;
  }

  // ------------------------------------------------------------------- WeRead
  function weread(question) {
    let found = null;
    const take = event => { try { found = JSON.parse(event.detail); } catch { found = null; } };
    document.addEventListener('leaf-weread-answer', take, {once: true});
    document.dispatchEvent(new CustomEvent('leaf-weread-ask', {detail: JSON.stringify(question)}));
    document.removeEventListener('leaf-weread-answer', take);
    return found;
  }
  function wereadWord(x, y) {
    const found = weread({x, y});
    const word = found && P.wordAt(found.text, found.start);
    return word ? {...found, start: word.start, end: word.end} : null;
  }
  // The page shows no selection for our word, so mark it while its card is open.
  let marker = null;
  const unmark = () => { marker?.remove(); marker = null; };
  function mark(rect) {
    unmark();
    marker = document.createElement('leaf-word-mark');
    for (const [name, value] of [['all', 'initial'], ['position', 'fixed'], ['pointer-events', 'none'], ['z-index', '2147483645'], ['border-radius', '4px'], ['background', 'rgba(255,196,0,.42)'],
      ['left', rect.left - 2 + 'px'], ['top', rect.top + 'px'], ['width', rect.right - rect.left + 4 + 'px'], ['height', rect.bottom - rect.top + 'px']]) marker.style.setProperty(name, value, 'important');
    document.documentElement.append(marker);
  }
  function wereadSelection() {
    const rects = [...document.querySelectorAll('.wr_selection')].map(el => el.getBoundingClientRect()).filter(r => r.width > 0)
      .map(({left, top, right, bottom}) => ({left, top, right, bottom}));
    return rects.length ? weread({rects}) : null;
  }

  // -------------------------------------------------------------- the button
  let button = null, wanted = null;
  function hideButton() { button?.remove(); button = null; wanted = null; }
  function showButton(rect, action) {
    hideButton();
    wanted = action;
    button = document.createElement('leaf-word-button');
    const root = button.attachShadow({mode: 'closed'}), inner = document.createElement('button');
    inner.type = 'button'; inner.title = '用 Leaf 查这个短语'; inner.setAttribute('aria-label', inner.title);
    inner.innerHTML = '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 19c0-8 5-14 15-14 0 10-6 15-14 15"/><path d="M5 19c3-4 6-7 10-9"/></svg>';
    const styles = {width: '30px', height: '30px', display: 'grid', 'place-items': 'center', border: '1px solid rgba(20,28,40,.14)', 'border-radius': '50%', background: '#fdfdfb', color: '#157a4a', cursor: 'pointer', 'box-shadow': '0 4px 14px rgba(15,23,42,.22)', padding: '0'};
    for (const [name, value] of Object.entries(styles)) inner.style.setProperty(name, value);
    inner.addEventListener('click', () => { const run = wanted; hideButton(); run?.(); });
    root.append(inner);
    const left = Math.min(innerWidth - 38, Math.max(8, rect.right + 4)), top = rect.bottom + 38 > innerHeight ? rect.top - 36 : rect.bottom + 6;
    for (const [name, value] of [['all', 'initial'], ['position', 'fixed'], ['z-index', '2147483646'], ['left', left + 'px'], ['top', Math.max(8, top) + 'px']]) button.style.setProperty(name, value, 'important');
    document.documentElement.append(button);
  }

  // Alt and a click: the word under the pointer, also where a plain click would open a link.
  function wordAt(x, y, target) {
    const inside = rect => x > rect.left - 3 && x < rect.right + 3 && y > rect.top - 3 && y < rect.bottom + 3;
    const rangeOf = (node, word) => { const range = document.createRange(); range.setStart(node, word.start); range.setEnd(node, word.end); return range; };
    const hit = (node, word) => { const range = rangeOf(node, word), rect = [...range.getClientRects()].find(inside); return rect ? {range, rect} : null; };
    const caret = document.caretPositionFromPoint?.(x, y), old = caret ? null : document.caretRangeFromPoint?.(x, y);
    const node = caret?.offsetNode || old?.startContainer;
    const word = node?.nodeType === Node.TEXT_NODE && P.wordAt(node.data, caret ? caret.offset : old.startOffset), found = word && hit(node, word);
    if (found) return found;
    // Text that cannot be selected, on buttons for example, has no caret: look through the letters under the pointer.
    const walker = document.createTreeWalker(target, NodeFilter.SHOW_TEXT);
    for (let i = 0, next = walker.nextNode(); next && i < 200; i++, next = walker.nextNode()) {
      const whole = document.createRange(); whole.selectNodeContents(next);
      if (![...whole.getClientRects()].some(inside)) continue;
      for (const part of P.tokens(next.data)) { const one = part.word && hit(next, {start: part.at, end: part.at + part.text.length}); if (one) return one; }
    }
    return null;
  }

  // ------------------------------------------------------------ a short notice
  let notice = null, noticeTimer = null;
  function say(text, bad) {
    clearTimeout(noticeTimer); notice?.remove(); notice = null;
    if (!text) return;
    notice = document.createElement('leaf-word-notice');
    const line = document.createElement('div');
    line.textContent = text; line.setAttribute('role', bad ? 'alert' : 'status');
    for (const [name, value] of Object.entries({padding: '10px 16px', 'border-radius': '10px', background: '#1d2420', color: '#fff', font: '14px/1.5 "Segoe UI","Microsoft YaHei UI","PingFang SC",sans-serif', 'box-shadow': '0 8px 30px rgba(0,0,0,.28)', 'max-width': '360px'})) line.style.setProperty(name, value);
    notice.attachShadow({mode: 'closed'}).append(line);
    for (const [name, value] of [['all', 'initial'], ['position', 'fixed'], ['z-index', '2147483647'], ['right', '18px'], ['top', '18px']]) notice.style.setProperty(name, value, 'important');
    document.documentElement.append(notice);
    noticeTimer = setTimeout(() => say(''), bad ? 7000 : 30000);
  }

  // -------------------------------------------------------------- page events
  const ours = event => event.target === card.host || event.target === button;
  addEventListener('mousedown', event => { if (!ours(event)) { card.close(); hideButton(); } }, true);
  addEventListener('dblclick', event => {
    if (!active() || ours(event) || event.button !== 0 || editable(event.target)) return;
    hideButton();
    const choice = selected();
    if (choice) { const found = around(choice.range); if (found) open(found, choice.first); return; }
    if (WEREAD) { const found = wereadWord(event.clientX, event.clientY); if (found && open(found, found.rect)) { event.stopImmediatePropagation(); mark(found.rect); } }
  }, true);
  addEventListener('click', event => {
    if (!event.altKey || event.button !== 0 || !active() || ours(event) || editable(event.target)) return;
    const hit = wordAt(event.clientX, event.clientY, event.target), found = hit && around(hit.range);
    if (found && open(found, hit.rect)) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);
  addEventListener('mouseup', event => {
    if (!active() || ours(event) || event.button !== 0 || event.detail > 1) return;
    setTimeout(() => {
      if (card.open) return;
      const choice = selected();
      if (choice) {
        const found = P.words(choice.range.toString()) && around(choice.range);
        if (found) showButton(choice.last, () => open(found, choice.first));
        return;
      }
      const found = WEREAD && wereadSelection();
      if (found && P.isPhrase(found.text.slice(found.start, found.end))) showButton(found.rect, () => open(found, found.rect));
    }, WEREAD ? 160 : 20);
  }, true);
  addEventListener('keydown', event => {
    if (!card.open || (editable(event.target) && event.key !== 'Escape')) return;
    if (card.key(event)) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);
  // A double click also opens WeRead's own dictionary panel. On an English word, Leaf answers instead.
  if (WEREAD) for (const name of ['mousedown', 'mouseup', 'click']) addEventListener(name, event => {
    if (event.detail >= 2 && event.button === 0 && active() && !ours(event) && !editable(event.target) && wereadWord(event.clientX, event.clientY)) event.stopImmediatePropagation();
  }, true);
  addEventListener('scroll', () => { hideButton(); unmark(); }, {capture: true, passive: true});
  addEventListener('resize', () => card.redraw());

  chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (sender.id !== chrome.runtime.id) return;
    if (message?.type === 'site') reply(location.hostname);
    if (message?.type === 'notice') say(message.text, message.bad);
    if (message?.type === 'look') {
      const choice = selected(), found = choice && around(choice.range);
      hideButton();
      if (!found || !open(found, choice.first)) say('选中一个词或一个短语再查。', true);
    }
  });
  chrome.storage.local.get(['on', 'off']).then(apply, () => {});
  chrome.storage.onChanged.addListener((changes, area) => { if (area === 'local') apply(Object.fromEntries(Object.entries(changes).map(([key, change]) => [key, change.newValue]))); });
})();
