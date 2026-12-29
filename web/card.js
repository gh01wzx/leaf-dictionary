'use strict';
// The word card shown while reading: beside a word on a web page (browser extension), in Leaf's
// own reader and in the small capture window. extension/card.js is a copy; a test compares them.
// It lives in a shadow root so that a page's styles and Leaf's never touch each other.
globalThis.LeafCard = (() => {
  const CSS = `
:host{all:initial;color-scheme:inherit}
*{box-sizing:border-box}
.card{--bg:var(--leaf-bg,#fff);--text:var(--leaf-text,#1d1d1f);--mid:var(--leaf-mid,#3c3c43);--gist:var(--leaf-gist,#14512f);--soft:var(--leaf-soft,#606068);--line:var(--leaf-line,rgba(24,26,32,.19));--fill:var(--leaf-fill,rgba(118,118,128,.10));--fill2:var(--leaf-fill2,rgba(21,122,74,.12));--accent:var(--leaf-accent,#127043);--solid:var(--leaf-solid,#157a4a);--on:var(--leaf-on,#fff);--lip:var(--leaf-lip,rgba(255,255,255,.28));--spot:var(--leaf-spot,#ffd246);--ink:var(--leaf-ink,#221a00);--gloss:var(--leaf-gloss,linear-gradient(rgba(255,255,255,.15),rgba(255,255,255,0) 70%));--edge:rgba(255,255,255,.95);--bad:#b92a22;
 width:380px;max-width:100%;max-height:inherit;overflow:auto;scrollbar-width:thin;overscroll-behavior:contain;color:var(--text);background:var(--bg);border:1px solid var(--line);border-radius:14px;
 box-shadow:inset 0 1px 0 var(--edge),0 2px 6px rgba(22,24,32,.1),0 23px 50px -13px rgba(22,24,32,.4);
 font:400 14px/1.55 "Segoe UI Variable Text","Segoe UI",-apple-system,"PingFang SC","Microsoft YaHei UI","Microsoft YaHei",sans-serif;text-align:left;letter-spacing:normal;user-select:text}
.card.dark{--edge:rgba(255,255,255,.11);--bg:var(--leaf-bg,#26282d);--text:var(--leaf-text,#f5f5f7);--mid:var(--leaf-mid,#d1d1d6);--gist:var(--leaf-gist,#c4ecd6);--soft:var(--leaf-soft,#c0c0c7);--line:var(--leaf-line,rgba(255,255,255,.17));--fill:var(--leaf-fill,rgba(120,120,128,.20));--fill2:var(--leaf-fill2,rgba(60,207,130,.16));--accent:var(--leaf-accent,#4cd890);--solid:var(--leaf-solid,#2b7a52);--on:var(--leaf-on,#fff);--lip:var(--leaf-lip,rgba(255,255,255,.16));--gloss:var(--leaf-gloss,linear-gradient(rgba(255,255,255,.06),rgba(255,255,255,0) 70%));--spot:var(--leaf-spot,#ffcf48);--bad:#ff9d95}
.pop .card{color-scheme:light}
.pop .card.dark{color-scheme:dark}
.plain .card{width:100%;box-shadow:none;border:0;border-radius:0;background:transparent;font-size:15px}
.plain .in{padding:2px 0 12px}
.in{padding:16px 16px 12px}
.head{display:flex;align-items:center;gap:4px}
.word{font:500 28px/1.2 Georgia,Cambria,"Times New Roman",serif;letter-spacing:-.015em;margin:0 2px 0 0;overflow-wrap:anywhere;min-width:0;outline:none}
.space{flex:1}
.sub{color:var(--soft);font-size:13px;margin-top:4px;display:flex;gap:4px 10px;flex-wrap:wrap}
button{font:inherit;color:inherit;background:none;border:0;padding:0;margin:0;cursor:pointer;text-align:left}
button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.icon{width:32px;height:32px;border-radius:50%;display:grid;place-items:center;color:var(--soft);flex:none}
.icon:hover{background:var(--fill)}
.icon svg{width:17px;height:17px}
.gist{margin:12px 0 0;padding:10px 12px;border-radius:10px;background:var(--fill2);font-size:14px;line-height:1.7;color:var(--gist)}
.act{display:flex;align-items:center;flex-wrap:wrap;gap:4px 12px;margin-top:12px;min-height:32px;font-size:13px}
.add{display:inline-flex;align-items:center;gap:6px;height:32px;padding:0 12px 0 10px;border-radius:10px;background:var(--gloss),var(--solid);color:var(--on);font-weight:600;font-size:13px;white-space:nowrap;box-shadow:inset 0 1px 0 var(--lip),0 1px 2px rgba(0,0,0,.28)}
.add svg{width:16px;height:16px;stroke-width:2.2}
.add:hover{filter:brightness(1.08)}
.add,.icon{transition:background .14s,filter .14s,scale .08s}.add:active,.icon:active{scale:.965}.link:active{opacity:.6}
.add:disabled{opacity:.6;cursor:default;filter:none}
.senses{display:grid;gap:8px;margin:12px 0 0;padding:0;list-style:none;font-size:16px}
.senses li{display:grid;grid-template-columns:15px 1fr;gap:6px}
.senses li:only-child{grid-template-columns:1fr}
.senses li:first-child{font-weight:600}
.pattern{font-size:.86em;font-weight:400;color:var(--soft)}
.n{color:var(--soft);font-size:13px;font-weight:400;line-height:24px}
.senses li:only-child .n{display:none}
.pos{color:var(--soft);font-size:13px;font-weight:400;margin-right:8px}
.sentence{margin:16px 0 0;padding-left:10px;border-left:2px solid var(--line);font:400 14px/1.6 "Segoe UI Variable Text","Segoe UI",-apple-system,BlinkMacSystemFont,system-ui,sans-serif;overflow-wrap:anywhere}
.sentence mark{background:var(--spot);color:var(--ink);border-radius:5px;padding:0 2px}
.source{color:var(--soft);font-size:12px;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.foot{margin-top:12px;font-size:13px}
.link{color:var(--accent)}
.act .link{color:var(--mid)}
.link:hover{text-decoration:underline}
.link:disabled{opacity:.5;cursor:default}
.ok{color:var(--accent);font-weight:600}
.error{color:var(--bad)}
.note{color:var(--soft);margin:10px 0 0}
.wait{height:12px;border-radius:5px;background:var(--fill);margin-top:12px}
.wait:nth-child(2){width:75%}
@media (prefers-reduced-motion:no-preference){.pop{animation:in .14s ease-out}@keyframes in{from{opacity:0;transform:translateY(4px)}}}
`;
  const ICONS = {
    speaker: 'm11 5-6 4H2v6h3l6 4V5Z M15 8.5a5 5 0 0 1 0 7 M18 5.5a9 9 0 0 1 0 13',
    close: 'M6 6l12 12M18 6 6 18',
    plus: 'M12 5v14M5 12h14',
  };
  let sheet = null;
  const NS = 'http://www.w3.org/2000/svg';

  function el(tag, options = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(options)) {
      if (name === 'text') node.textContent = value;
      else if (name === 'on') node.addEventListener('click', value);
      else if (value === true) node.setAttribute(name, '');
      else if (value !== false && value != null) node.setAttribute(name, value);
    }
    node.append(...children.filter(Boolean));
    return node;
  }
  function icon(name) {
    const svg = document.createElementNS(NS, 'svg'), path = document.createElementNS(NS, 'path');
    for (const [key, value] of Object.entries({viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true'})) svg.setAttribute(key, value);
    path.setAttribute('d', ICONS[name]); svg.append(path);
    return svg;
  }

  // By the word: below it when there is room, else above, else to its side; always inside the window.
  function position(anchor, size, view, gap = 10, edge = 8) {
    const below = view.height - anchor.bottom - gap - edge, above = anchor.top - gap - edge;
    const under = below >= Math.min(size.height, 320) || below >= above;
    const room = Math.max(160, under ? below : above), height = Math.min(size.height, room);
    const tall = view.height - 2 * edge, right = anchor.right + gap, side = anchor.left - gap - size.width;
    if (size.height > room && tall > room && (right + size.width <= view.width - edge || side >= edge)) {   // whole card, no scrolling
      return {left: right + size.width <= view.width - edge ? right : side, top: Math.max(edge, Math.min(anchor.top - 60, view.height - edge - Math.min(size.height, tall))), maxHeight: tall};
    }
    const left = Math.max(edge, Math.min(anchor.left - 12, view.width - size.width - edge));
    const top = under ? Math.min(anchor.bottom + gap, view.height - edge - height) : anchor.top - gap - height;
    return {left, top: Math.max(edge, top), maxHeight: room};
  }

  // call(name, data): lookup, save, undo -> promise. speak(word): plays it, may be missing.
  // place: 'beside' floats at an anchor rectangle, 'plain' fills its parent element.
  function create({call, speak = null, place = 'beside', parent = null, theme = () => null, onClose = null, onSaved = null, onChange = null, failure = null}) {
    const host = document.createElement('leaf-word-card');
    const root = host.attachShadow({mode: 'closed'});
    if (!sheet) { sheet = new CSSStyleSheet(); sheet.replaceSync(CSS); }
    root.adoptedStyleSheets = [sheet];
    const box = el('div', {class: place === 'plain' ? 'plain' : 'pop'}), card = el('div', {class: 'card', role: 'dialog', 'aria-label': 'Leaf 释义'}), inner = el('div', {class: 'in'});
    card.append(inner); box.append(card); root.append(box);
    let request = null, data = null, state = {}, generation = 0, anchor = null;

    function style() {
      const dark = (theme() || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark';
      card.classList.toggle('dark', dark);
      if (place === 'plain') return;
      // Inline rules with priority: a page's own rules for unknown elements must not move the card.
      const put = (name, value) => host.style.setProperty(name, value, 'important'), wide = document.documentElement.clientWidth || innerWidth;     // without the scroll bar
      for (const [name, value] of [['all', 'initial'], ['position', 'fixed'], ['z-index', '2147483647'], ['display', 'block'], ['width', `min(380px, ${wide - 16}px)`]]) put(name, value);
      card.style.maxHeight = 'none';
      const size = {width: card.offsetWidth, height: card.scrollHeight + 2};
      const at = position(anchor, size, {width: wide, height: innerHeight});
      put('left', at.left + 'px'); put('top', at.top + 'px');
      card.style.maxHeight = at.maxHeight + 'px';
    }

    function show(next, rectangle) {
      request = next; anchor = rectangle || anchor; data = null; state = {};
      if (!host.isConnected) (parent || document.documentElement).append(host);
      draw();
      return look(next.word, false);
    }
    async function look(word, exact) {
      const mine = ++generation;
      state = {loading: true}; draw();
      try {
        const answer = await call('lookup', {word, exact});
        if (mine !== generation) return;
        data = answer; state = {};
      } catch (error) {
        if (mine !== generation) return;
        state = {error};
      }
      draw();
    }
    function close() {
      if (!host.isConnected) return;
      generation++; host.remove(); request = data = null; state = {};
      onClose?.();
    }

    // Looking up is only looking: the meanings are there to be read. Collecting is one button, for the
    // word with its sentence; which meaning the reviews ask for can be chosen later, in the word's sheet.
    async function save() {
      if (!data?.can_save || state.busy || state.answer || data.saved && !unkept()) return;
      const mine = generation, word = data.word, asked = request;
      state = {busy: true}; draw();
      try {
        const answer = await call('save', {word, sentence: asked.sentence || '', source: asked.source || '', url: asked.url || ''});
        onSaved?.(answer, asked);               // also when the card was closed meanwhile
        if (mine !== generation) return;
        data.saved = answer.saved;
        state = {answer};
        if (place !== 'plain') leaveSoon();
      } catch (error) { if (mine !== generation) return; state = {error}; }
      draw();
    }
    // A collected word met in a sentence that is not kept with it yet.
    const unkept = () => Boolean(data?.saved && request.sentence && !data.saved.sentences.includes(request.sentence));
    // Saved: the card beside a word leaves by itself, but never from under the pointer.
    function leaveSoon() {
      const mine = generation;
      setTimeout(() => { if (mine !== generation || !state.answer) return; if (host.matches(':hover')) leaveSoon(); else close(); }, 2500);
    }
    async function undo() {
      const mine = generation, back = state.answer.undo;
      state = {...state, busy: true}; draw();
      try { await call('undo', back); if (mine !== generation) return; data.saved = null; state = {}; onSaved?.(null, request); }
      catch (error) { if (mine !== generation) return; state = {...state, busy: false, error}; }
      draw();
    }

    function sentence() {
      if (!request.sentence) return null;
      const line = el('p', {class: 'sentence', lang: 'en'}), {text, start, end} = {text: request.sentence, ...request.at};
      if (Number.isInteger(start) && end > start) line.append(text.slice(0, start), el('mark', {text: text.slice(start, end)}), text.slice(end));
      else line.textContent = text;
      return el('div', {}, line, request.source ? el('div', {class: 'source', text: request.source, title: request.source}) : null);
    }
    // One place for the one decision: right under the word, in every card.
    function action() {
      const answer = state.answer, ok = text => el('span', {class: 'ok', role: 'status', text: '✓ ' + text});
      const link = (text, work) => el('button', {class: 'link', type: 'button', disabled: state.busy, on: work, text});
      const row = [];
      if (answer) row.push(ok(answer.new ? '已加入生词本' : answer.restored ? '已从回收站恢复' : '这句话也存好了'), answer.undo && link('撤销', undo));
      else if (!data.can_save) row.push(el('span', {class: 'note', text: '暂缺中文解释，不能加入生词本'}));
      else if (data.saved) row.push(ok(data.saved.paused ? '已在生词本（已暂停）' : '已在生词本'), unkept() && link('把这句话也存进去', save));
      else row.push(el('button', {class: 'add', type: 'button', disabled: state.busy, title: '快捷键 S', on: save}, icon('plus'), el('span', {text: '加入生词本'})));
      if (state.error) row.push(el('span', {class: 'error', role: 'alert', text: state.error.message || '没有完成，请重试。'}));
      return el('div', {class: 'act'}, ...row);
    }
    // The Chinese is what is remembered: the English patterns in brackets behind it step back.
    const meaning = text => text.split(/(（[^（）]*[A-Za-z][^（）]*）)/).map((part, i) => i % 2 ? el('span', {class: 'pattern', text: part}) : part).filter(Boolean);
    function draw() {
      const parts = [];
      const closer = place === 'plain' ? null : el('button', {class: 'icon', type: 'button', 'aria-label': '关闭', on: close}, icon('close'));
      if (data?.found) {
        parts.push(el('div', {class: 'head'}, el('h2', {class: 'word', lang: 'en', tabindex: '-1', text: data.word}),
          speak ? el('button', {class: 'icon', type: 'button', 'aria-label': '朗读', title: '朗读（P）', on: () => speak(data.word)}, icon('speaker')) : null, el('span', {class: 'space'}), closer));
        const base = data.base && data.base.word !== data.word ? el('button', {class: 'link', type: 'button', on: () => look(data.base.word, true), text: `看原形 ${data.base.word}`}) : null;
        const own = data.form ? el('button', {class: 'link', type: 'button', on: () => look(data.asked, true), text: '只看这个形式'}) : null;
        if (data.phonetic || data.form || base) parts.push(el('div', {class: 'sub'}, data.phonetic ? el('span', {text: `/${data.phonetic}/`}) : null, data.form ? el('span', {text: data.form}) : null, own, base));
        parts.push(action());
        if (data.senses.length) parts.push(el('ol', {class: 'senses'}, ...data.senses.map((sense, i) => el('li', {}, el('span', {class: 'n', text: String(i + 1)}),
          el('span', {}, sense.pos ? el('span', {class: 'pos', text: sense.pos}) : null, ...meaning(sense.text))))));
        if (data.gist) parts.push(el('p', {class: 'gist', text: data.gist}));
        parts.push(sentence());
      } else {
        parts.push(el('div', {class: 'head'}, el('h2', {class: 'word', lang: 'en', tabindex: '-1', text: request.word}), el('span', {class: 'space'}), closer));
        if (state.loading) parts.push(el('div', {'aria-label': '正在查词', role: 'status'}, el('div', {class: 'wait'}), el('div', {class: 'wait'}), el('div', {class: 'wait'})));
        else if (state.error) parts.push(el('div', {role: 'alert'}, ...(failure?.(state.error, el) || [el('p', {class: 'note', text: state.error.message})])), el('div', {class: 'foot'}, el('button', {class: 'link', type: 'button', on: () => look(request.word, false), text: '重试'})));
        else parts.push(el('p', {class: 'note', text: '词典里没有找到。检查一下拼写，或选短一点再试。'}));
      }
      const name = button => button.getAttribute('aria-label') || button.textContent, held = root.activeElement && name(root.activeElement);
      inner.replaceChildren(...parts.filter(Boolean));
      onChange?.({request, data, state});     // the reader's bubble beside the word follows this card
      // Never onto another button: a space meant for the page must not press 撤销.
      if (held) ([...card.querySelectorAll('button')].find(button => name(button) === held) || card.querySelector('.word'))?.focus({preventScroll: true});
      style();
    }

    // S collects the word, P plays it, Esc closes. Returns true when the key was used.
    function key(event) {
      if (!host.isConnected || event.ctrlKey || event.metaKey || event.altKey || event.repeat) return false;
      if (event.key === 'Escape') { if (place === 'plain') return false; close(); return true; }
      // Collected, and reading on: the card leaves and the page takes the key.
      if (place !== 'plain' && state.answer && [' ', 'PageDown', 'ArrowDown'].includes(event.key) && !root.activeElement?.matches('button')) { close(); return false; }
      if (!data?.found) return false;
      if (event.key.toLowerCase() === 's' && data.can_save && !data.saved && !state.answer) { save(); return true; }
      if (event.key.toLowerCase() === 'p' && speak) { speak(data.word); return true; }
      return false;
    }
    return {show, close, key, host, save, undo, get data() { return data; }, get request() { return request; }, redraw: () => { if (host.isConnected && request) style(); }, get open() { return host.isConnected; }};
  }
  return {create, position};
})();
