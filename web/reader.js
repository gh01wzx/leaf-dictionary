'use strict';
// The reader: the book on the left, words on the right. shelf.js opens it, pages.js draws PDFs in it.
// Uses the page's shared helpers ($, $$, api, toast, icon, escapeHTML) from app.js at run time.

// The text of a paragraph and where each character stands on the page, both ways.
// A line break counts as one character and a picture as none, as in books.py.
class TextMap {
  constructor(root, n, block) {
    this.n = n; this.block = block; this.root = root; this.pieces = []; this.text = '';
    if (!root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.nodeType === 3) this.add(node, node.data);
      else if (node.tagName === 'BR') this.text += '\n';
    }
  }
  add(node, text) { if (text) { this.pieces.push({node, at: this.text.length, length: text.length}); this.text += text; } }
  offset(node, offset) {
    if (node.nodeType === 3) {
      const piece = this.pieces.find(each => each.node === node);
      return piece ? piece.at + Math.min(offset, piece.length) : 0;
    }
    const next = node.childNodes[offset];       // a point between elements: the first text after it
    const piece = next && this.pieces.find(each => next.contains(each.node) || next.compareDocumentPosition(each.node) & Node.DOCUMENT_POSITION_FOLLOWING);
    if (piece) return piece.at;
    const last = this.pieces.findLast(each => node.contains(each.node));
    return last ? last.at + last.length : this.text.length;
  }
  range(start, stop) {
    const range = document.createRange();
    const first = this.pieces.find(each => start < each.at + each.length) || this.pieces.at(-1);
    const last = this.pieces.find(each => stop <= each.at + each.length) || this.pieces.at(-1);
    if (!first) { range.selectNodeContents(this.root); return range; }
    range.setStart(first.node, Math.max(0, Math.min(first.length, start - first.at)));
    range.setEnd(last.node, Math.max(0, Math.min(last.length, stop - last.at)));
    return range;
  }
}

const Reader = (() => {
  const P = LeafPassage;
  const FONTS = [15, 16, 17, 18, 19, 20, 21, 22, 24, 26, 28, 31, 34], LEADING = {tight: 1.5, normal: 1.7, loose: 1.95}, WIDTH = {narrow: 27, normal: 33, wide: 41};
  const PAPERS = {auto: '跟随外观', white: '白', sepia: '米黄', green: '灰绿', night: '夜间'};
  const HINTS = {off: Infinity, few: 10000, many: 5000};           // from which place in the frequency list a word gets a hint
  const M = LeafMarks, {PENS, PAINTS} = M;
  const look = {flow: 'pages', size: 19, font: 'serif', leading: 'normal', width: 'normal', columns: 'auto', paper: 'auto', justify: false, hints: 'off', bubble: true, side: null, share: 1 / 3, zoom: 1, known: true, sentence: false, pen: 'blue'};
  try { Object.assign(look, JSON.parse(localStorage.getItem('leaf-reader') || '{}')); } catch {}
  const remember = () => { try { localStorage.setItem('leaf-reader', JSON.stringify(look)); } catch {} };

  let book = null, chapter = null, request = 0;
  let maps = [], before = [], total = 1;                 // of the open chapter: text maps by block, characters before each block
  let columnStep = 1, step = 1, pages = 1, anchor = null;                // paged view: distance between pages, their number; anchor: the first character shown
  let known = {saved: {}, hints: {}}, words = null;      // collected words and hints for the text on screen; this book's word list
  let spot = null, trail = [], find = null, drawer = 'contents', side = 'word', bar = null, detailOpen = false;
  const chapters = new Map();
  const isPDF = () => book?.kind === 'pdf';
  const root = () => $('#reader'), paper = () => $('#paper'), page = () => $('#book-page');
  const failed = error => { if (error?.name !== 'AbortError') toast(error.message, true); };
  const paged = () => look.flow === 'pages' && !isPDF();
  const crowded = () => innerWidth < 1180;               // the list of contents lies over the page

  // ---------------------------------------------------------------- open and close
  async function open(id, at = null, panel = null) {
    const mine = ++request;
    if (book) save();
    await caughtUp;
    const data = await api('book?id=' + encodeURIComponent(id));
    if (mine !== request) return;
    if (!isOpen()) history.pushState({book: id}, '', '#read');
    clear();
    book = data; chapter = null; trail = []; words = null; met = new Map(); known = {saved: {}, hints: {}};
    try { sessionStorage.setItem('leaf-open-book', id); } catch {}
    document.title = book.title; document.body.classList.add('reading');
    behind(true); root().hidden = false; root().dataset.kind = book.kind;
    $('#reader-title').textContent = book.title; $('#reader-chapter').textContent = '';
    page().replaceChildren(); $('#reader-toc').replaceChildren(); $('#find-hits').replaceChildren(); $('#find-text').value = ''; $('#find-note').textContent = '';
    showSide('word'); showIdle(); countWords();
    dress();
    if (isPDF()) {
      paper().style.width = paper().style.height = paper().style.padding = ''; Object.assign(page().style, {columnCount: '', columnGap: '', width: ''});      // left by the book open before
      await Pages.open({paper: paper(), page: page(), book, zoom: look.zoom, place: at || book.place, onInfo: () => { drawContents(); moved(); }, onText: textReady, onMove: () => moved(true)});
      if (mine !== request) return;
    } else await goTo(at || {...book.place, saved: true});
    drawContents();
    startClock();
    if (panel) { showPanel(true, false); showSide(panel); }
    paper().focus({preventScroll: true});
  }
  const isOpen = () => Boolean(book) && !root().hidden;
  function clear() {
    settle(); dismiss(); closeOptions(); showDrawer(false);
    for (const name of ['leaf-saved', 'leaf-find', 'leaf-word', ...PAINTS.map(c => 'leaf-' + c)]) paint(name, []);
    if (isPDF()) Pages.close();
    maps = []; drawn = []; $('#mark-pins').replaceChildren(); chapters.clear();
  }
  // The book covers the whole window: what lies behind it must not take a key or be read out.
  function behind(covered) { for (const el of $$('body > .skip-link, body > .app, body > .tabbar')) el.inert = covered; }
  function close({back = true} = {}) {
    if (!isOpen()) return;
    const id = book.id;
    save(); request++;
    clear(); stopSpeech(); clearInterval(clock);
    book = chapter = null;
    behind(false); root().hidden = true; document.body.classList.remove('reading'); document.title = 'Leaf · 英文阅读';
    try { sessionStorage.removeItem('leaf-open-book'); } catch {}
    paintTitleBar();
    if (back && history.state?.book) history.back();
    // The keyboard goes on from the book just closed.
    if (currentView === 'read') Shelf.open().then(() => { if (!isOpen() && (document.activeElement === document.body || root().contains(document.activeElement))) $(`#now-book [data-book="${id}"], #book-list [data-book="${id}"]`)?.focus({preventScroll: true}); }).catch(failed);
  }

  // ---------------------------------------------------------------- chapters
  function load(n) {
    if (!chapters.has(n)) {
      const work = api(`book-chapter?id=${book.id}&n=${n}`);
      chapters.set(n, work);
      work.catch(() => chapters.delete(n));
      if (chapters.size > 6) chapters.delete(chapters.keys().next().value);
    }
    return chapters.get(n);
  }
  const TAGS = {h1: 'h2', h2: 'h2', h3: 'h3', h4: 'h4', h5: 'h4', h6: 'h4'};
  // block.h is escaped text with a few inline tags written by book_formats.py, nothing of the file's own markup.
  function blockHTML(block, i) {
    const center = block.c ? ' center' : '';
    if (block.k === 'hr') return `<hr data-b="${i}">`;
    if (block.k === 'img') return `<figure data-b="${i}"><img data-src="${escapeHTML(block.src)}" alt="${escapeHTML(block.alt)}"${block.w ? ` data-w0="${block.w}" data-h0="${block.t}"` : ''}></figure>`;
    if (block.k === 'table') return `<div data-b="${i}" class="b-table"><table>${block.h}</table></div>`;
    const tag = TAGS[block.k] || 'p';
    return `<${tag} data-b="${i}" class="b-${block.k}${center}"${block.k === 'li' ? ` data-n="${escapeHTML(block.n ?? '•')}"` : ''}>${block.h}</${tag}>`;
  }
  async function goTo(target) {
    const mine = ++request;
    settle(); dismiss();
    if (isPDF()) { Pages.show(target.n, target.share || 0); moved(); return; }
    if (chapter?.n !== target.n) {
      const data = await load(target.n);
      if (mine !== request) return;
      chapter = data;
      const last = chapter.n >= book.sizes.length - 1;
      page().innerHTML = chapter.blocks.map(blockHTML).join('') + (paged() ? '' : `<footer class="chapter-end">${chapter.n ? '<button class="link-button" data-turn="-1">← 上一章</button>' : '<span></span>'}${last ? '<span class="muted">读完了</span>' : '<button class="link-button" data-turn="1">下一章 →</button>'}</footer>`);
      page().querySelectorAll('img[data-src]').forEach(img => {
        img.src = `/api/book-image?id=${book.id}&path=${encodeURIComponent(img.dataset.src)}`;
        if (!img.dataset.w0 && !img.width) img.addEventListener('load', () => layout(), {once: true});
        img.addEventListener('error', () => { img.hidden = true; }, {once: true});
      });
      readMaps();
      known = {saved: {}, hints: {}};
      layout(false);
      drawMarks();
      textReady();
      setTimeout(() => { if (book && !isPDF() && chapter.n + 1 < book.sizes.length) load(chapter.n + 1).catch(() => {}); }, 600);
    }
    if (target.end) anchor = {block: maps.length - 1, at: Math.max(0, maps.at(-1).text.length - 1)};
    else {
      const block = Math.max(0, Math.min(target.block || 0, maps.length - 1));
      // A saved place also knows how far into the chapter it was, which finds the page inside a long paragraph.
      const at = target.saved ? Math.round((target.share || 0) * total) - before[block] : target.at || 0;
      anchor = {block, at: Math.max(0, Math.min(at, Math.max(0, maps[block].text.length - 1)))};
    }
    show(anchor);
    moved();
  }
  function readMaps() {
    maps = [...page().children].filter(el => el.dataset.b !== undefined).map((el, i) => new TextMap(el, chapter.n, i));
    before = []; let sum = 0;
    for (const map of maps) { before.push(sum); sum += map.text.length + 1; }
    total = Math.max(1, sum);
  }

  // ---------------------------------------------------------------- layout
  // Fit the text to the window. `keep` stays on the character that was at the top of the page.
  function layout(keep = true) {
    if (!book) return;
    const stage = $('#reader-stage'), room = stage.clientWidth, style = root().style;
    if (isPDF()) { Pages.layout(); return; }
    const measure = look.size * WIDTH[look.width];
    let gap = Math.max(44, Math.round(look.size * 2.8));
    if (paged()) {
      const margin = room < 560 ? 26 : room < 760 ? 44 : 60, free = room - 2 * margin;
      const two = look.columns === 'auto' && free >= measure * 1.62 + gap;
      const width = Math.floor(two ? Math.min(free, 2 * measure + gap) : Math.min(free, measure)), column = two ? (width - gap) / 2 : width;
      const side = Math.max(26, Math.floor((room - width) / 2));
      // The sheet reaches past its text, so that a page drawn aside goes out at the edge of the paper. The next page must stay hidden there.
      if (!two) gap = Math.max(gap, side + 8);      // 8: strokes that reach out of their letter
      const past = Math.min(gap, side);
      paper().style.width = width + 2 * past + 'px'; paper().style.padding = `0 ${past}px`; paper().style.height = stage.clientHeight + 'px';      // fixed, so that a moving window does not set the text again at every step
      Object.assign(page().style, {columnCount: two ? 2 : 1, columnGap: gap + 'px', width: width + 'px'});
      root().dataset.columns = two ? 2 : 1;
      style.setProperty('--margin', side + 'px');
      style.setProperty('--tallest', (paper().clientHeight - 60) + 'px');
      step = width + gap; columnStep = two ? column + gap : step;
      fitPictures(column, paper().clientHeight - 60);
      pages = countPages();
      paper().style.setProperty('--end', (pages - 1) * step + width + 2 * past - 1 + 'px');      // room to turn to the last page
    } else {
      paper().style.width = paper().style.height = paper().style.padding = '';
      Object.assign(page().style, {columnCount: '', columnGap: '', width: ''});
      delete root().dataset.columns;
      const margin = room < 560 ? 20 : 44, column = Math.min(measure, room - 2 * margin);
      style.setProperty('--margin', margin + 'px'); style.setProperty('--column', column + 'px');
      style.setProperty('--tallest', '80vh');
      fitPictures(column, innerHeight * .8);
    }
    if (keep && anchor) { show(anchor); moved(false, true); }
    drawPins();
  }
  function fitPictures(width, height) {
    page().querySelectorAll('img[data-w0]').forEach(img => {
      const w = Number(img.dataset.w0), h = Number(img.dataset.h0), scale = Math.min(1, width / w, height / h);
      img.style.width = Math.round(w * scale) + 'px'; img.style.height = Math.round(h * scale) + 'px';
    });
  }
  function countPages() {
    const last = [...page().children].at(-1)?.getClientRects(), left = paper().getBoundingClientRect().left - paper().scrollLeft;
    return last?.length ? Math.max(1, Math.floor((last[last.length - 1].left - left + 4) / step) + 1) : 1;
  }
  const pageNow = () => Math.round(paper().scrollLeft / step);
  const rectOf = ({block, at}) => {
    const map = maps[block];
    if (!map) return null;
    if (!at || !map.pieces.length) return map.root.getClientRects()[0] || null;
    const range = map.range(at, Math.min(map.text.length, at + 1));
    return [...range.getClientRects()].find(rect => rect.width > 0) || range.getClientRects()[0] || map.root.getClientRects()[0] || null;
  };
  function show(target) {
    const rect = rectOf(target), box = paper().getBoundingClientRect();
    if (!rect) return;
    if (paged()) paper().scrollLeft = Math.max(0, Math.min(pages - 1, Math.floor((rect.left - box.left + paper().scrollLeft + 4) / step))) * step;
    else paper().scrollTop += target.block || target.at ? rect.top - box.top - 11 : -paper().scrollTop;
  }
  // The first character on the page now: what a new size or the next opening must bring back. With `after`, the first of the next page.
  function here(after = false) {
    if (!maps.length) return {block: 0, at: 0};
    const box = paper().getBoundingClientRect();
    const passed = rect => after ? rect.left < box.right - 2 : paged() ? rect.right <= box.left + 2 : rect.bottom <= box.top + 14;
    let low = 0, high = maps.length - 1;
    while (low < high) {
      const middle = (low + high) >> 1, rects = maps[middle].root.getClientRects();
      if (rects.length && passed(rects[rects.length - 1])) low = middle + 1; else high = middle;
    }
    const map = maps[low], first = map.root.getClientRects()[0];
    if (!first || !passed(first) && (paged() || first.top > box.top - 40) || !map.pieces.length) return {block: low, at: 0};
    let from = 0, to = map.text.length - 1;
    while (from < to) {
      const middle = (from + to) >> 1, rect = rectOf({block: low, at: middle || 1});
      if (rect && passed(rect)) from = middle + 1; else to = middle;
    }
    return {block: low, at: from};
  }
  async function turn(by) {
    if (!book) return;
    settle(); dismiss();
    if (isPDF()) return Pages.turn(by);
    if (paged()) {
      const next = pageNow() + by;
      if (next >= 0 && next < pages) { paper().scrollLeft = next * step; anchor = here(); return moved(true); }
    } else {
      const max = paper().scrollHeight - paper().clientHeight, at = paper().scrollTop;
      if (by > 0 ? at < max - 4 : at > 4) { paper().scrollTop = at + by * (paper().clientHeight - look.size * 3); return; }
    }
    const n = chapter.n + by;
    if (n < 0 || n >= book.sizes.length) { if (by > 0) toast('这本读完了'); return; }
    const position = progress();
    await goTo(by > 0 ? {n} : {n, end: true});
    counted(position);
  }

  // ---------------------------------------------------------------- place, progress, reading time
  let saveTimer = null, clock = null, seconds = 0, characters = 0, active = 0, lastTurn = 0, lastAt = 0;
  // Characters from the start of the book to the top of this page.
  function progress() {
    if (isPDF()) { const at = Pages.where(); return at.n + at.share; }
    const sum = book.sizes.reduce((a, b, i) => i < chapter.n ? a + b : a, 0);
    return sum + book.sizes[chapter.n] * Math.min(1, (before[anchor.block] + anchor.at) / total);
  }
  const whole = () => isPDF() ? Math.max(1, book.pages) : book.sizes.reduce((a, b) => a + b, 0) || 1;
  function atEnd() {
    if (isPDF()) return paper().scrollTop + paper().clientHeight >= paper().scrollHeight - 4;
    return chapter.n === book.sizes.length - 1 && (paged() ? pageNow() >= pages - 1 : paper().scrollTop + paper().clientHeight >= paper().scrollHeight - 8);
  }
  // Text counts as read when the page was open long enough to read a fair part of it.
  function counted(from) {
    const at = progress(), read = at - from, spent = (Date.now() - lastTurn) / 60000;
    if (!isPDF() && read > 0 && read < 9000 && spent > read / book.speed * .2) characters += Math.round(read);
    lastTurn = Date.now(); lastAt = at;
  }
  function moved(byReading = false, quiet = false) {
    if (!book || (!isPDF() && !chapter)) return;
    if (byReading) counted(lastAt); else if (!quiet) { lastTurn = Date.now(); lastAt = progress(); }
    const share = atEnd() ? 1 : Math.min(1, progress() / whole());
    const slider = $('#reader-slider');
    if (document.activeElement !== slider || !slider.matches(':active')) { slider.value = Math.round(share * 1000); slider.style.setProperty('--done', share * 100 + '%'); }
    $('#foot-right').textContent = isPDF() ? `第 ${Pages.where().n + 1} / ${book.pages || '…'} 页` : Math.round(share * 100) + '%';
    $('#foot-left').textContent = isPDF() ? '' : timeLeft();
    const entry = entryAt();
    $('#reader-chapter').textContent = entry && entry.title !== book.title ? entry.title : '';
    $('#page-before').disabled = !isPDF() && paged() && chapter.n === 0 && pageNow() === 0;
    $('#page-after').disabled = !isPDF() && paged() && atEnd();
    $$('#reader-toc [aria-current]').forEach(el => el.removeAttribute('aria-current'));
    if (entry) $(`#reader-toc [data-entry="${book.toc.indexOf(entry)}"]`)?.setAttribute('aria-current', 'true');
    if (!quiet && !saveTimer) saveTimer = setTimeout(save, 700);
    if (paged()) drawPins();
  }
  const position = () => isPDF() ? {n: Pages.where().n, block: 0} : {n: chapter.n, block: anchor.block, at: anchor.at};
  function entryAt(at = position()) {
    // On a page whose text starts a new part lower down, the part that fills the page is meant: the one at its top.
    return book.toc.findLast(entry => entry.n < at.n || entry.n === at.n && entry.block <= at.block) || null;
  }
  function timeLeft() {
    const now = entryAt(), index = now ? book.toc.indexOf(now) : -1;
    const next = book.toc.find((entry, i) => i > index && entry.depth <= (now?.depth ?? 0) && (entry.n > chapter.n || entry.n === chapter.n && entry.block > anchor.block));
    const inside = before[anchor.block] + anchor.at;
    let left;
    if (next?.n === chapter.n) left = before[next.block] - inside;
    else {
      left = total - inside;
      for (let n = chapter.n + 1; n < (next ? next.n : book.sizes.length); n++) left += book.sizes[n];
    }
    const minutes = left / book.speed;
    if (atEnd()) return '';
    const name = book.toc.length > 1 || book.sizes.length > 1 ? '本章' : '全文';
    return minutes < 1 ? `${name}还剩不到 1 分钟` : minutes < 90 ? `${name}还剩约 ${Math.round(minutes)} 分钟` : `${name}还剩约 ${(minutes / 60).toFixed(1)} 小时`;
  }
  function save(leaving = false) {
    clearTimeout(saveTimer); saveTimer = null;
    if (!book || (!isPDF() && !chapter)) return;
    const at = isPDF() ? Pages.where() : null;
    const body = {id: book.id, n: at ? at.n : chapter.n, block: at ? 0 : anchor.block, share: at ? at.share : atEnd() ? 1 : (before[anchor.block] + anchor.at) / total, seconds, characters};
    book.place = {n: body.n, block: body.block, share: body.share};
    seconds = characters = 0;
    keepPlace(body, leaving === true);
  }
  // Leaf itself may be gone, or have been started again behind an old window. The place then waits in
  // the browser and goes along with the next one that arrives, or when Leaf opens again.
  const WAITING = 'leaf-waiting-places';
  let unheard = false;
  function waitingPlaces() { try { return JSON.parse(localStorage.getItem(WAITING)) || {}; } catch { return {}; } }
  function wait(places) { try { Object.keys(places).length ? localStorage.setItem(WAITING, JSON.stringify(places)) : localStorage.removeItem(WAITING); } catch { /* no room: the place is lost, as before */ } }
  function addWaiting(body) {
    const places = waitingPlaces(), earlier = places[body.id];
    places[body.id] = {...body, seconds: body.seconds + (earlier?.seconds || 0), characters: body.characters + (earlier?.characters || 0)};
    wait(places);
  }
  async function keepPlace(body, leaving = false) {
    if (leaving && unheard) return addWaiting(body);           // the page will not be here to hear the answer
    const places = waitingPlaces(), earlier = places[body.id];
    if (earlier) { body.seconds += earlier.seconds; body.characters += earlier.characters; delete places[body.id]; wait(places); }
    try {
      const response = await fetch('/api/book-place', {method: 'POST', keepalive: leaving, headers: {'Content-Type': 'application/json', 'X-Leaf-Token': token}, body: JSON.stringify(body)});
      if (response.status === 400) return;                       // not a place Leaf can keep: trying again would not help
      if (!response.ok) throw new Error(String(response.status));
      unheard = false;
    } catch {
      addWaiting(body);
      if (!unheard && isOpen()) toast('Leaf 没有回应，读到的位置先记在这个窗口里。重新打开 Leaf 后会自动补存。', {error: true, duration: 9000});
      unheard = true;
    }
  }
  let caughtUp = Promise.resolve();      // a book opens only after the places that waited for Leaf have arrived
  function keepWaitingPlaces() { caughtUp = Promise.all(Object.values(waitingPlaces()).map(body => keepPlace(body))); }
  function startClock() {
    clearInterval(clock); active = Date.now();
    clock = setInterval(() => {
      // Reading is quiet: two minutes without a key, a click or a move still count.
      if (document.hidden || Date.now() - active > 120000) return;
      seconds += 5;
      if (seconds >= 60) save();
    }, 5000);
  }
  function returnTo() {
    const target = trail.pop();
    $('#reader-return').hidden = !trail.length;
    if (target) goTo(target).catch(failed);
  }
  function jump(target) {
    trail.push(isPDF() ? Pages.where() : {n: chapter.n, block: anchor.block, at: anchor.at});
    if (trail.length > 20) trail.shift();
    $('#reader-return').hidden = false;
    return goTo(target);
  }

  // ---------------------------------------------------------------- contents and search
  function drawContents() {
    const list = $('#reader-toc');
    list.innerHTML = book.toc.length ? book.toc.map((entry, i) => `<li class="d${Math.min(3, entry.depth)}"><button data-entry="${i}"><span>${escapeHTML(entry.title)}</span>${isPDF() ? `<small>${entry.n + 1}</small>` : ''}</button></li>`).join('')
      : '<li class="muted">这本书没有目录。拖动底部的进度条可以跳到任何位置。</li>';
    if (chapter || isPDF()) moved(false, true);
  }
  function showDrawer(which) {
    const el = $('#reader-drawer'), open = Boolean(which), inside = el.contains(document.activeElement);
    if (!open) LeafGroups.giveBack(el, $(drawer === 'find' ? '#reader-find' : '#reader-contents'));
    el.hidden = !open; root().classList.toggle('finding', open && which === 'find');      // the page moves aside, so that no hit lies under the list
    $('#reader-contents').setAttribute('aria-expanded', String(open && which === 'contents'));
    if (!open) { paint('leaf-find', []); find = null; return; }
    drawer = which;
    $$('#reader-drawer [data-drawer]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.drawer === which)));
    $('#reader-toc').hidden = which !== 'contents'; $('#reader-search').hidden = which !== 'find';
    if (which === 'find') { $('#find-text').focus(); $('#find-text').select(); }
    else {
      $('#reader-toc [aria-current]')?.scrollIntoView({block: 'center'});
      if (LeafGroups.byKeyboard && !inside) $('#reader-toc [aria-current], #reader-toc button')?.focus({preventScroll: true});
    }
  }
  let findTimer = null, findRequest = 0;
  async function search() {
    const text = P.clean($('#find-text').value), mine = ++findRequest;
    if (text.length < 2) { $('#find-hits').replaceChildren(); $('#find-note').textContent = ''; return; }
    $('#find-note').textContent = '正在找…';
    const {hits, more} = isPDF() ? await Pages.find(text, () => mine === findRequest) : await api(`book-search?id=${book.id}&q=${encodeURIComponent(text)}`);
    if (mine !== findRequest || !book) return;
    find = hits;
    $('#find-note').textContent = hits.length ? `${more ? '前 ' : ''}${hits.length} 处` : '没有找到';
    let last = null;
    $('#find-hits').innerHTML = hits.map((hit, i) => {
      const part = isPDF() ? `第 ${hit.n + 1} 页` : entryAt(hit)?.title || '', head = part !== last ? `<small>${escapeHTML(part)}</small>` : '';
      last = part;
      return `<li>${head}<button data-hit="${i}">${escapeHTML(hit.before)}<mark>${escapeHTML(hit.hit)}</mark>${escapeHTML(hit.after)}</button></li>`;
    }).join('');
  }
  async function openHit(hit) {
    await jump({n: hit.n, block: hit.block, at: hit.start});
    const map = await mapFor(hit.n, hit.block);
    if (map) paint('leaf-find', [map.range(hit.start, hit.stop)]);
    if (crowded()) showDrawer(false);
  }
  const mapFor = async (n, block) => isPDF() ? Pages.ready(n) : chapter?.n === n ? maps[block] : null;

  // ---------------------------------------------------------------- what is drawn over the text
  function paint(name, ranges) {
    if (!globalThis.Highlight) return;
    if (!ranges.length) { CSS.highlights.delete(name); return; }
    const highlight = new Highlight(...ranges);
    highlight.priority = {'leaf-word': 3, 'leaf-find': 2, 'leaf-saved': 1}[name] || 0;
    CSS.highlights.set(name, highlight);
  }
  const live = () => isPDF() ? Pages.maps() : maps;
  const plainForm = text => text.normalize('NFKC').replace(/[’‘`]/g, "'").toLowerCase();
  let asked = new Set();
  // Text came on screen: find the collected words in it, and the meanings for harder ones.
  async function textReady() {
    const mine = request, shown = live(), forms = new Set();
    if (!isPDF()) asked = new Set();
    for (const map of shown) for (const part of P.tokens(map.text)) if (part.word && part.text.length > 1 && part.text.length <= 60) { const form = plainForm(part.text); if (!asked.has(form)) forms.add(form); }
    drawMarks();
    if (forms.size) {
      forms.forEach(form => asked.add(form));
      const found = await api('text-words', {words: [...forms].slice(0, 20000)});
      if (mine !== request && !isPDF() || !book) return;
      Object.assign(known.saved, found.saved); Object.assign(known.hints, found.hints);
    }
    drawHints(); drawSaved();
  }
  function drawSaved() {
    const ranges = [];
    if (look.known) for (const map of live()) for (const part of P.tokens(map.text)) if (part.word) {
      const own = known.saved[plainForm(part.text)];
      if (own && !own[2]) ranges.push(map.range(part.at, part.at + part.text.length));      // words learnt long ago stay plain
    }
    paint('leaf-saved', ranges);
  }
  // A highlight's text on screen, or null while its page is not drawn.
  function rangeOf(mark) {
    if (isPDF()) return Pages.maps().find(map => map.n === mark.n)?.range(mark.start, mark.stop) || null;
    const first = mark.n === chapter?.n && maps[mark.block], last = first && maps[mark.last];
    if (!last) return null;
    const range = first.range(mark.start, first === last ? mark.stop : first.text.length);
    if (first !== last) { const end = last.range(0, mark.stop); range.setEnd(end.endContainer, end.endOffset); }
    return range;
  }
  let drawn = [];                                         // [highlight, range] of those on screen
  function drawMarks() {
    drawn = book.marks.map(mark => [mark, rangeOf(mark)]).filter(([, range]) => range);
    for (const color of PAINTS) paint('leaf-' + color, drawn.filter(([mark]) => mark.color === color).map(([, range]) => range));
    drawPins();
  }
  // Words are touched in the text, highlights in the margin: a dot beside the first line, or a small sheet when there is a note.
  function drawPins() {
    const box = $('#mark-pins');
    if (!book || !drawn.length) { if (box.firstChild) box.replaceChildren(); return; }
    const frame = paper().getBoundingClientRect(), across = paper().scrollLeft - frame.left, down = paper().scrollTop - frame.top, taken = new Set();
    const past = parseFloat(paper().style.paddingLeft) || 0, margin = paged() ? 0 : page().getBoundingClientRect().left + parseFloat(getComputedStyle(page()).paddingLeft);
    box.replaceChildren(...drawn.flatMap(([mark, range]) => {
      // Turned pages lie side by side: only this page has its dots, or those of the next would show at the edge.
      const rect = [...range.getClientRects()].find(each => each.width > 0 && (!paged() || each.left >= frame.left && each.left < frame.right - 2));
      if (!rect) return [];
      const text = isPDF() ? range.startContainer.parentElement.closest('.pdf-page').getBoundingClientRect().left + 25
        : paged() ? frame.left + past + Math.floor((rect.left - frame.left - past + 2) / columnStep) * columnStep : margin;
      let top = Math.round(rect.top + down + (rect.height - 22) / 2);
      const left = Math.round(text + across - (mark.note ? 24 : 21));
      while (taken.has(left + ':' + top)) top += 16;
      taken.add(left + ':' + top);
      const el = document.createElement('button');
      el.className = `pin ${mark.color}${mark.note ? ' noted' : ''}`; el.dataset.pin = mark.id; el.lang = 'zh';
      el.title = mark.note || '这条划线：改颜色、写笔记、删除'; el.setAttribute('aria-label', mark.note ? '划线和笔记' : '划线');
      if (mark.note) el.innerHTML = icon('note');
      el.style.left = left + 'px'; el.style.top = top + 'px';
      return [el];
    }));
  }
  // Hints wrap a word in an element that draws the meaning above it; the text itself does not change.
  function drawHints() {
    if (isPDF()) return;
    const least = HINTS[look.hints] ?? Infinity, had = page().querySelectorAll('.hint');
    root().classList.toggle('hinting', least < Infinity);
    if (!had.length && least === Infinity) return;
    had.forEach(el => { el.replaceWith(...el.childNodes); });
    if (had.length) page().normalize();
    if (had.length) readMaps();
    if (least < Infinity) {
      const seen = new Set();
      for (const map of maps) {
        if (/^H\d$/.test(map.root.tagName)) continue;
        const spots = [];
        let lead = true;                       // at the start of a sentence a capital says nothing about a name
        for (const part of P.tokens(map.text)) {
          if (!part.word) { lead = /[.!?…:“"‘(—]\s*$|\n/.test(part.text) || lead && !/\S/.test(part.text); continue; }
          const form = plainForm(part.text), hint = known.hints[form], name = /^\p{Lu}/u.test(part.text) && !lead;
          lead = false;
          if (!hint || hint[1] < least || name || seen.has(form)) continue;
          seen.add(form); spots.push([part.at, part.at + part.text.length, hint[0]]);
        }
        for (const [start, stop, text] of spots.reverse()) {     // from the end, so that earlier places stay right
          const range = map.range(start, stop), node = range.startContainer;
          if (node !== range.endContainer) continue;
          const el = document.createElement('span');
          el.className = 'hint'; el.dataset.hint = text;
          range.surroundContents(el);
        }
      }
      if (seen.size) readMaps();
    }
    layout(); drawMarks();
  }

  // ---------------------------------------------------------------- a word
  let card = null;
  const makeCard = () => LeafCard.create({
    call: (name, data) => api('capture-' + name, data),
    speak: word => speakWord(word, false, $('#bubble .speech-button') || document.createElement('button')),
    place: 'plain', parent: $('#side-card'),
    theme: () => root().dataset.dark !== undefined ? 'dark' : 'light',
    onSaved: (answer, asked) => {
      refreshStats({force: true}).catch(() => {});
      words = null; countWords();
      if (!asked.form) return;
      const form = plainForm(asked.form);
      if (answer) leaveSoon(); else clearTimeout(leaving);
      if (answer) known.saved[form] = [answer.saved?.id, answer.saved?.word, 0]; else delete known.saved[form];
      drawSaved();
    },
    onChange: ({request: wanted, data, state}) => {
      if (spot?.asked === wanted && data?.found && !spot.recorded) recordLookup(spot, data);
      drawBubble(data, state);
      drawMore(wanted, data);
    },
  });
  const source = () => `${book.title}${entryAt()?.title && entryAt().title !== book.title ? ' · ' + entryAt().title : ''}`.slice(0, 200);
  function caretAt(x, y) {
    const caret = document.caretPositionFromPoint?.(x, y);
    if (caret) return {node: caret.offsetNode, offset: caret.offset};
    const range = document.caretRangeFromPoint?.(x, y);
    return range ? {node: range.startContainer, offset: range.startOffset} : null;
  }
  function mapAt(node) {
    const el = (node?.nodeType === 3 ? node.parentElement : node)?.closest?.('#book-page [data-b]');
    return el ? isPDF() ? Pages.map(Number(el.dataset.b)) : maps[Number(el.dataset.b)] : null;
  }
  // The text drawn over with the left button, or null for a click. On a screen at 125 % Chromium loses the start of about one
  // drag in twenty, on any page, and selects nothing: then the points where the button went down and up tell it.
  let pressed = null;
  function chosen(event) {
    const selection = getSelection(), from = pressed;
    pressed = null;
    if (selection.rangeCount && !selection.isCollapsed) return page().contains(selection.anchorNode) ? selection.getRangeAt(0) : null;
    if (!from || Math.hypot(event.clientX - from.x, event.clientY - from.y) < 12) return null;
    const a = caretAt(from.x, from.y), b = caretAt(event.clientX, event.clientY), range = document.createRange();
    if (!a || !b || !page().contains(a.node) || !page().contains(b.node)) return null;
    range.setStart(a.node, a.offset); range.setEnd(b.node, b.offset);
    if (range.collapsed) { range.setStart(b.node, b.offset); range.setEnd(a.node, a.offset); }      // drawn backwards
    return range.collapsed ? null : range;
  }
  function pick(event) {
    const link = event.target.closest('a'), action = event.target.closest('[data-turn]');
    if (action) return turn(Number(action.dataset.turn)).catch(failed);
    const range = chosen(event);
    if (range) return pickSelection(range, event);
    if (link) return follow(event, link);
    const caret = caretAt(event.clientX, event.clientY), map = caret && mapAt(caret.node);
    const word = map && P.wordAt(map.text, map.offset(caret.node, caret.offset));
    // A click beside the text finds the nearest letter; only a click on the word itself counts.
    if (!word || ![...map.range(word.start, word.end).getClientRects()].some(rect => event.clientX > rect.left - 5 && event.clientX < rect.right + 5 && event.clientY > rect.top - 6 && event.clientY < rect.bottom + 6)) return void putAway();
    lookAt(map, word.start, word.end);
  }
  // Drawn over with the left button: a passage to highlight. It never looks anything up by itself; words are clicked.
  function pickSelection(range, event) {
    const first = mapAt(range.startContainer);
    let last = mapAt(range.endContainer);
    if (!first) return;
    let start = first.offset(range.startContainer, range.startOffset), stop = last ? last.offset(range.endContainer, range.endOffset) : 0;
    if (!last || (isPDF() && last !== first)) { last = first; stop = first.text.length; }
    if (last !== first && !stop) { const index = maps.indexOf(last); last = maps[index - 1]; stop = last.text.length; }    // dragged to the start of the next paragraph
    // Drawn past the edge of a page: the text on the other pages, which cannot be seen, stays out of it.
    if (paged()) {
      const top = here(), next = pageNow() < pages - 1 ? here(true) : null;
      if (first.block < top.block || first.block === top.block && start < top.at) return pickPlace(maps[top.block], top.at, last, stop, event);
      if (next && (last.block > next.block || last.block === next.block && stop > next.at)) {
        last = next.at ? maps[next.block] : maps[next.block - 1]; stop = next.at || last.text.length;
      }
    }
    pickPlace(first, start, last, stop, event);
  }
  function pickPlace(first, start, last, stop, event) {
    if (first === last) {
      const taken = M.snap(first.text, start, stop, event.detail);
      if (!taken) return void putAway();
      if (taken.word) return lookAt(first, taken.start, taken.stop);
      ({start, stop} = taken);
    } else {
      start = M.snap(first.text, start, first.text.length)?.start ?? start;
      stop = M.snap(last.text, 0, stop)?.stop ?? stop;
    }
    dismiss(false);
    const at = {n: first.n, block: isPDF() ? 0 : first.block, start, last: isPDF() ? 0 : last.block, stop};
    at.text = textOf(at);
    if (!at.text) return;
    const exact = rangeOf(at);
    if (!exact) return;
    getSelection().removeAllRanges(); getSelection().addRange(exact);              // whole words: what is shown is what is kept
    openBar({at, range: exact, mark: book.marks.find(mark => M.inside(at, mark)) || null, hand: {x: event.clientX, y: event.clientY}});
  }
  // The words of a place in the open chapter, paragraph by paragraph.
  function textOf({n, block, start, last, stop}) {
    const here = isPDF() ? [Pages.map(n)] : maps.slice(block, last + 1);
    return here.map((map, i) => map.text.slice(i ? 0 : start, i === here.length - 1 ? stop : undefined)).map(P.clean).filter(Boolean).join('\n');
  }
  function lookAt(map, start, stop) {
    const text = map.text.replace(/[\n\t]/g, ' '), form = P.clean(text.slice(start, stop));
    if (spot && spot.map === map && spot.start === start && spot.stop === stop) { if ($('#bubble').hidden) { paint('leaf-word', [spot.range]); drawBubble(card.data, lastState); } return; }     // the second click of a double click; or the card had left
    const sentence = P.sentenceAt(text, start, stop), alone = P.words(sentence.text) <= P.words(form), block = isPDF() ? 0 : map.block;
    dismiss(false);
    const range = map.range(start, stop);
    const wanted = {word: form, form, sentence: alone ? '' : sentence.text, at: sentence, source: source(), url: `leaf:book/${book.id}/${map.n}/${block}`};
    spot = {map, start, stop, range, asked: wanted, n: map.n, block};
    paint('leaf-word', [range]);
    showSide('word');
    $('#side-query').value = ''; $('#side-idle').hidden = true; $('#side-zh').innerHTML = '';
    card.show(wanted);
    $('#side-word').scrollTop = 0;
    if (look.sentence) translateSentence(false, true);
  }
  function recordLookup(at, data) {
    at.recorded = true; at.times = (met.get(data.word) || 0) + 1;      // known at once, so that the bubble does not grow while it is read
    api('book-lookup', {book: book.id, word: data.word, form: at.asked.form, n: at.n, block: at.block, sentence: at.asked.sentence})
      .then(({times}) => { met.set(data.word, times); words = null; countWords(); }).catch(() => {});
  }
  function lookFor(word) {                    // typed in the panel
    word = P.clean(word);
    if (!word) return;
    dismiss(false);
    $('#side-idle').hidden = true; $('#side-zh').innerHTML = '';
    card.show({word, sentence: '', source: '', url: ''});
  }
  function dismiss(selection = true) {
    if (spot) { spot = null; paint('leaf-word', []); }
    lastState = {};
    $('#bubble').hidden = true; closeBar();
    if (selection && !getSelection().isCollapsed && page().contains(getSelection().anchorNode)) getSelection().removeAllRanges();
  }

  // One step back, by the right button or Esc: what lies over the page goes, the top one first. It never leaves the book.
  function putAway() {
    stopSpeech();
    if (!$('#reader-options').hidden) closeOptions();
    else if (lookingUp()) dismiss();
    else if (!$('#reader-drawer').hidden) showDrawer(false);
    else return false;
    calmed = Date.now();
    return true;
  }
  const lookingUp = () => !$('#bubble').hidden || Boolean(bar) || Boolean(globalThis.Highlight && CSS.highlights.has('leaf-word')) || !getSelection().isCollapsed && page().contains(getSelection().anchorNode);
  const covered = () => !$('#bubble').hidden || Boolean(bar) || !$('#reader-options').hidden || !$('#reader-drawer').hidden && crowded();
  let calmed = 0;

  // Collected: the eye goes back to the line, so the small card leaves by itself and the word turns green.
  // The panel still offers to undo.
  let leaving = null;
  function leaveSoon() {
    const at = spot;
    clearTimeout(leaving);
    leaving = setTimeout(() => {
      if (spot !== at || $('#bubble').hidden) return;
      if ($('#bubble').matches(':hover, :focus-within') || at?.zh || !panelShown()) return leaveSoon();
      $('#bubble').hidden = true; paint('leaf-word', []);
    }, 1800);
  }

  // The short answer where the eye is: the meaning to read, and one button to keep the word.
  // It follows the card in the panel, which holds everything.
  let lastState = {};
  function drawBubble(data, state) {
    const el = $('#bubble');
    lastState = state;
    if (!spot || !look.bubble || spot.asked !== card.request) { el.hidden = true; return; }
    if (state.loading && el.hidden) return;                    // it comes with its content, in a moment
    if (state.error && !data) { el.innerHTML = `<p>${escapeHTML(state.error.message)}</p>`; el.hidden = false; return place(el, spot.range); }
    if (!data) return;
    const answer = state.answer, all = data.senses || [];
    const link = (name, text) => `<button class="link-button" data-bubble="${name}"${state.busy ? ' disabled' : ''}>${text}</button>`;
    let keep = '';
    if (state.error) keep = `<span class="error-text" role="alert">${escapeHTML(state.error.message)}</span>`;
    else if (answer) keep = `<span class="ok" role="status">✓ ${answer.new ? '已加入生词本' : '这句话也存好了'}</span>${answer.undo ? link('undo', '撤销') : ''}`;
    else if (data.saved) keep = '<span class="ok">✓ 已在生词本</span>';
    else if (data.can_save) keep = `<button class="add-word" data-bubble="save" title="快捷键 S"${state.busy ? ' disabled' : ''}>${icon('plus')}加入生词本</button>`;
    else if (data.found) keep = '<span>暂缺中文解释</span>';
    const more = data.found && (all.length > 3 || !panelShown()) ? link('more', all.length > 3 ? `全部 ${all.length} 条` : '详细') : '';
    const parts = data.found ? [] : P.tokens(spot.map.text.slice(spot.start, spot.stop)).filter(part => part.word);
    // The word itself stands in the text, marked. Its base form is told only when it is another word.
    const other = data.found && plainForm(data.word) !== plainForm(spot.asked.form);
    el.innerHTML = `${other || data.form ? `<p class="bubble-form">${other ? `<b lang="en">${escapeHTML(data.word)}</b>` : ''}${escapeHTML(data.form || '')}</p>` : ''}
      ${data.found ? `<ol class="bubble-senses">${all.slice(0, 3).map(sense => `<li><span>${sense.pos ? `<small>${escapeHTML(sense.pos)}</small>` : ''}${meaningHTML(sense.text)}</span></li>`).join('')}</ol>` : parts.length > 1 ? `<p class="muted">词典里没有这个说法，看其中一个词：</p><p class="bubble-parts" lang="en">${parts.map(part => `<button data-part="${part.at}" data-length="${part.text.length}">${escapeHTML(part.text)}</button>`).join('')}</p>` : '<p class="muted">词典里没有这个词，也许是名字。</p>'}
      ${spot.zh?.where === 'bubble' ? zhHTML(spot.zh) : ''}
      <div class="bubble-foot">${keep}${data.found ? `<button class="speech-button" data-bubble="speak" aria-label="朗读" title="朗读（P）">${icon('speaker')}</button>` : ''}${spot.times > 1 && !data.saved ? `<span title="在这本书里查过 ${spot.times} 次">查过 ${spot.times} 次</span>` : ''}<span class="spacer"></span>${Translate.supported() && spot.asked.sentence && spot.zh?.where !== 'bubble' ? '<button class="link-button" data-zh="sentence" title="看整句的中文">整句</button>' : ''}${more}</div>`;
    el.hidden = false;
    place(el, spot.range);
  }
  function place(el, range) {
    const stage = $('#reader-stage').getBoundingClientRect(), rects = [...range.getClientRects()].filter(rect => rect.width > 0);
    const seen = rects.filter(rect => rect.bottom > stage.top && rect.top < stage.bottom), first = seen[0] || range.getBoundingClientRect(), last = seen.at(-1) || first;
    const height = el.offsetHeight, width = el.offsetWidth, above = first.top - stage.top, below = stage.bottom - last.bottom;
    // Above the word when there is room: that part has been read, the lines below are what comes next.
    const over = above >= height + 10 || above > below, anchorRect = over ? first : last;
    el.style.visibility = seen.length || !rects.length ? '' : 'hidden'; el.classList.toggle('over', over);
    el.style.left = Math.max(8, Math.min(anchorRect.left - stage.left - (el.id === 'bubble' ? 14 : 0), stage.width - width - 8)) + 'px';
    el.style.top = Math.max(4, over ? above - height - 7 : Math.min(last.bottom - stage.top + 7, stage.height - height - 4)) + 'px';
  }
  // ---------------------------------------------------------------- the whole sentence in Chinese
  function zhHTML(zh) {
    if (zh.text) return `<div class="zh"><p>${escapeHTML(zh.text).replace(/\n/g, '<br>')}</p><small>机器翻译，仅供参考</small></div>`;
    if (zh.error) return `<div class="zh"><p class="error-text">${escapeHTML(zh.error)}</p><button class="link-button" data-zh="again">再试一次</button></div>`;
    if (zh.ask) return '<div class="zh"><p>第一次用，浏览器要下载一个翻译模型。只下载一次，以后翻译都在这台电脑上完成，不联网。</p><button class="button secondary" data-zh="again">下载并翻译</button></div>';
    return `<div class="zh"><p class="muted">${zh.loaded ? `正在下载翻译模型 ${Math.round(zh.loaded * 100)}%` : '正在翻译…'}</p></div>`;
  }
  // `holder` keeps the answer: the word being looked up, or the passage. `draw` shows its state.
  async function translate(holder, text, where, draw, agreed) {
    const zh = holder.zh = {where};
    draw();
    try {
      if (!agreed && await Translate.status() !== 'available') { zh.ask = true; draw(); return; }
      zh.text = await Translate.run(text, loaded => { zh.loaded = loaded; draw(); });
    } catch (error) { zh.error = error.message; }
    draw();
  }
  function translateSentence(agreed = false, quiet = false) {
    const at = spot;
    if (!at?.asked.sentence || !Translate.supported()) return;
    const where = quiet ? panelShown() ? 'panel' : 'bubble' : $('#bubble').hidden ? 'panel' : 'bubble';
    return translate(at, at.asked.sentence, where, () => {
      if (spot !== at) return;
      if (quiet && at.zh.ask) at.zh = null;                  // by itself it never starts a download
      if (where === 'panel') { $('#side-zh').innerHTML = at.zh ? zhHTML(at.zh) : ''; } else drawBubble(card.data, lastState);
    }, agreed);
  }
  function translatePassage(agreed = false) {
    const mine = bar;
    if (mine) return translate(mine, mine.at.text, 'bar', () => { if (bar === mine) drawBar(); }, agreed);
  }

  function drawMore(wanted, data) {
    const box = $('#side-more');
    if (box.word === data?.word && data?.found) return;
    box.word = data?.found ? data.word : null;
    box.innerHTML = data?.found ? `<details class="fold"${detailOpen ? ' open' : ''}><summary>例句和用法</summary><div class="fold-body"></div></details>` : '';
    if (data?.found && detailOpen) loadDetail(box);
  }
  async function loadDetail(box) {
    const body = box.querySelector('.fold-body'), word = box.word;
    if (!word || body.dataset.word === word) return;
    body.dataset.word = word;
    try {
      const result = await api('explain', {query: word, context: '', source: '', save: false});
      if (box.word !== word) return;
      body.innerHTML = result.found ? explanationHTML(result.explanation, false, 'side', word, false) || '<p class="muted">没有更多内容。</p>' : '<p class="muted">没有更多内容。</p>';
      bindFolds(body);
    } catch (error) { body.innerHTML = `<p class="muted">${escapeHTML(error.message)}</p>`; }
  }

  // ---------------------------------------------------------------- links and notes inside the book
  async function follow(event, link) {
    if (link.href && !link.dataset.to) return;            // an address on the web: the browser opens it
    event.preventDefault();
    const [n, block] = (link.dataset.to || '').split(':').map(Number);
    if (!Number.isInteger(n)) return;
    if (!/^[[(]?[\d*†‡§¶]{1,4}[\])]?$/.test(link.textContent.trim())) return jump({n, block}).catch(failed);
    const {blocks} = await load(n).catch(error => { failed(error); return {blocks: []}; }), note = blocks[block];
    if (!note?.h) return jump({n, block}).catch(failed);
    dismiss();
    const el = $('#bubble');
    el.innerHTML = `<div class="bubble-note" lang="en">${note.h.replace(/<\/?a\b[^>]*>/g, '').replace(/<img\b[^>]*>/g, '')}</div><div class="bubble-foot"><span class="spacer"></span><button class="link-button" data-bubble="note" data-to="${n}:${block}">翻到这条注释</button></div>`;
    el.hidden = false;
    const range = document.createRange(); range.selectNodeContents(link);
    place(el, range);
  }

  // ---------------------------------------------------------------- highlights
  // The bar of a passage. It opens for a new selection, stays a moment once it is highlighted, and comes back
  // from the dot in the margin: {at: the place and its text, range, mark, made, noting, hand: where the mouse was}.
  function openBar(next) {
    $('#bubble').hidden = true;
    bar = next; drawBar();
  }
  function closeBar() {
    const last = bar;
    if (!last) return;
    clearTimeout(leaving);
    if (last.noting) keepNote(last).catch(failed);
    bar = null;
    $('#selection-bar').hidden = true;
  }
  const penHTML = mark => `<span class="pens" role="group" aria-label="颜色">${Object.entries(PENS).map(([color, name]) => `<button class="swatch ${color}" data-mark-color="${color}" aria-pressed="${mark.color === color}" aria-label="${name}色" title="${name}色"></button>`).join('')}</span>`;
  function drawBar() {
    const el = $('#selection-bar'), {at, mark, made, noting, zh} = bar, act = (name, text, more = '') => `<button data-mark-do="${name}"${more}>${text}</button>`, line = '<span class="divide"></span>';
    const tools = made ? '' : `${Translate.supported() && !zh ? act('zh', icon('translate') + '翻译') : ''}${P.isPhrase(at.text) ? act('look', icon('search') + (P.words(at.text) > 1 ? '查短语' : '查词')) : ''}${act('copy', icon('copy'), ' class="alone" aria-label="复制" title="复制"')}${at.text.length <= 700 ? act('speak', icon('speaker'), ' class="alone" aria-label="朗读" title="朗读（P）"') : ''}`;
    const note = act('note', icon('note') + (mark?.note ? '改笔记' : '写笔记'));
    el.innerHTML = noting ? `<textarea rows="3" maxlength="5000" aria-label="笔记" placeholder="写点什么"></textarea><div class="bar-row"><span class="muted">点别处也会存下</span><span class="spacer"></span>${act('done', '写好了', ' class="strong"')}</div>`
      : `${mark?.note && !made ? `<p class="bar-note">${escapeHTML(mark.note)}</p>` : ''}<div class="bar-row">${!mark ? act('draw', icon('pen') + '划线', ` class="strong ${look.pen}" title="快捷键 S"`) + note + line + tools
        : made ? `<span class="ok ${mark.color}" role="status">✓ ${bar.linked ? '已和上一页连成一条' : '已划线'}</span>${penHTML(mark)}${line}${note}${act('undo', '撤销')}` : `${penHTML(mark)}${line}${note}${tools}${line}${act('remove', icon('trash'), ' class="alone" aria-label="删除划线" title="删除划线"')}`}</div>${zh ? zhHTML(zh) : ''}`;
    if (noting) { const field = el.querySelector('textarea'); field.value = mark.note; el.hidden = false; placeBar(); field.focus({preventScroll: true}); return; }
    el.hidden = false; placeBar();
  }
  // Near the hand that drew it: above a short passage, below the end of a long one.
  function placeBar() {
    const el = $('#selection-bar'), stage = $('#reader-stage').getBoundingClientRect();
    const seen = [...bar.range.getClientRects()].filter(rect => rect.width > 0 && rect.bottom > stage.top && rect.top < stage.bottom && rect.right > stage.left && rect.left < stage.right);
    el.style.visibility = seen.length ? '' : 'hidden';
    if (!seen.length) return;
    const first = seen[0], last = seen.at(-1), hand = bar.hand || {x: first.left, y: first.top}, height = el.offsetHeight, width = el.offsetWidth;
    const above = first.top - stage.top >= height + 12, below = stage.bottom - last.bottom >= height + 12, short = last.top >= first.top && last.bottom - first.top < 110;
    const over = above && (!below || short || last.top >= first.top && Math.abs(hand.y - first.top) < Math.abs(hand.y - last.bottom));
    el.classList.toggle('over', over);
    el.style.left = Math.max(8, Math.min(hand.x - stage.left - 46, stage.width - width - 8)) + 'px';
    el.style.top = Math.max(4, Math.min(over ? first.top - stage.top - height - 8 : last.bottom - stage.top + 8, stage.height - height - 4)) + 'px';
  }
  // Highlighted, and reading on: the bar leaves by itself, unless the hand is on it.
  function barLeaves() {
    const mine = bar;
    clearTimeout(leaving);
    leaving = setTimeout(() => { if (bar !== mine) return; if (bar.noting || bar.zh || $('#selection-bar').matches(':hover, :focus-within')) return barLeaves(); closeBar(); }, 2200);
  }
  // A sentence that runs over the page: drawn to the end of one page and on from the top of the next, it is one highlight.
  const goesOn = (mark, at) => paged() && anchor && mark.n === at.n && mark.last === at.block && mark.color === look.pen && at.block === anchor.block && at.start <= anchor.at + 1 &&
    mark.stop <= at.start && !/\S/.test(maps[at.block].text.slice(mark.stop, at.start));
  async function drawLine(noting = false) {
    const mine = bar;
    if (!mine || mine.mark || mine.busy) return;
    mine.busy = true;
    const {at} = mine, color = look.pen, olds = book.marks.filter(mark => M.meets(mark, at) || goesOn(mark, at)), place = olds.reduce(M.join, at), text = olds.length ? textOf(place) : at.text;
    const note = olds.map(mark => mark.note).filter(Boolean).join('\n'), home = book;
    try {
      const {id} = await api('book-mark', {...place, text, book: home.id, color, note, replaces: olds.map(mark => mark.id)});
      const mark = {id, ...place, text, color, note, created: new Date().toISOString()};
      home.marks = home.marks.filter(each => !olds.includes(each)); home.marks.push(mark);
      if (book !== home) return;
      marksChanged();
      if (bar !== mine) return;
      if (!getSelection().isCollapsed) getSelection().removeAllRanges();
      Object.assign(mine, {mark, olds, made: true, linked: olds.some(old => !M.meets(old, at)), noting, range: rangeOf(mark) || mine.range, at: {...place, text}});
      drawBar(); barLeaves();
    } finally { mine.busy = false; }
  }
  // Undo gives back the highlights it had taken in.
  async function undoLine() {
    const {mark, olds} = bar, back = [];
    closeBar();
    if (!olds.length) await api('book-mark', {id: mark.id, delete: true});
    for (const [i, old] of olds.entries()) back.push({...old, ...await restore(old, i ? [] : [mark.id])});
    book.marks = [...book.marks.filter(each => each !== mark), ...back];
    marksChanged();
  }
  async function restore(mark, replaces = []) {
    const {id} = await api('book-mark', {book: book.id, n: mark.n, block: mark.block, start: mark.start, last: mark.last, stop: mark.stop, text: mark.text, note: mark.note, color: mark.color, replaces});
    return {id};
  }
  async function keepNote(from) {
    const field = $('#selection-bar textarea'), note = field?.value.trim();
    if (field && note !== from.mark.note) await changeMark(from.mark, {note});
  }
  async function changeMark(mark, change) {
    await api('book-mark', {id: mark.id, color: mark.color, note: mark.note, ...change});
    Object.assign(mark, change);
    if (book) marksChanged();
  }
  async function removeMark(mark) {
    await api('book-mark', {id: mark.id, delete: true});
    book.marks = book.marks.filter(each => each !== mark);
    marksChanged();
    toast('已删除划线', {action: async () => { const {id} = await restore(mark); book.marks.push({...mark, id}); marksChanged(); }});
  }
  function marksChanged() {
    book.marks.sort(M.order);
    drawMarks(); countWords();
    if (side === 'marks') drawMarkList();
  }
  function drawMarkList(editing = null) {
    const box = $('#side-marks-list');
    box.innerHTML = book.marks.length ? book.marks.map(mark => `<article class="kept ${mark.color}" data-kept="${mark.id}"><button class="kept-text" lang="en" data-kept-do="open">${escapeHTML(mark.text)}</button>
        ${editing === mark.id ? `<textarea rows="3" maxlength="5000" aria-label="笔记" placeholder="写点什么">${escapeHTML(mark.note)}</textarea><footer><span></span><button class="link-button" data-kept-do="cancel">取消</button><button class="link-button" data-kept-do="save">保存</button></footer>`
          : `${mark.note ? `<p class="kept-note">${escapeHTML(mark.note)}</p>` : ''}<footer><span>${isPDF() ? `第 ${mark.n + 1} 页` : escapeHTML(entryAt(mark)?.title || '')}</span><button class="link-button" data-kept-do="note">${mark.note ? '改笔记' : '写笔记'}</button><button class="link-button" data-kept-do="remove">删除</button></footer>`}</article>`).join('') +
        '<p class="button-row"><button class="button secondary" data-kept-do="copy">复制全部划线</button></p>'
      : '<p class="side-idle">按住左键，拖过一段话，再点“划线”，或按 <kbd>S</kbd>。划过的会列在这里；所有书的划线，在书架旁边的“我的划线”里。</p>';
    box.querySelector('textarea')?.focus();
  }
  async function markAction(event) {
    const button = event.target.closest('[data-kept-do]'), action = button?.dataset.keptDo;
    if (!action) return;
    if (action === 'copy') {
      await copy(M.markdown(book.title, book.marks, mark => entryAt(mark)?.title));
      return;
    }
    const mark = book.marks.find(each => each.id === button.closest('[data-kept]').dataset.kept);
    if (action === 'open') { await jump(isPDF() ? {n: mark.n, share: 0} : {n: mark.n, block: mark.block, at: mark.start}); }
    if (action === 'note') drawMarkList(mark.id);
    if (action === 'cancel') drawMarkList();
    if (action === 'save') { await changeMark(mark, {note: button.closest('article').querySelector('textarea').value.trim()}); drawMarkList(); }
    if (action === 'remove') await removeMark(mark);
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast('已复制'); }
    catch { toast(`没有复制成功，请选中后按 ${KEY_MOD}+C`, true); }
  }

  // ---------------------------------------------------------------- right panel
  const panelShown = () => !$('#reader-panel').hidden && !root().querySelector('.reader-body').classList.contains('wide');
  function showPanel(open, keep = true) {
    root().querySelector('.reader-body').classList.toggle('wide', !open);
    $('#reader-panel').hidden = !open;
    $('#reader-side').setAttribute('aria-expanded', String(open));
    if (keep) { look.side = open; remember(); }
  }
  function showSide(which) {
    side = which;
    $$('#reader-panel [data-side]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.side === which)));
    $('#side-word').hidden = which !== 'word'; $('#side-words-list').hidden = which !== 'words'; $('#side-marks-list').hidden = which !== 'marks';
    if (which === 'words') drawWords().catch(failed);
    if (which === 'marks') drawMarkList();
  }
  async function bookWords() { return words ||= api('book-words?id=' + book.id).catch(error => { words = null; throw error; }); }
  let countTimer = null, met = new Map();                // how often each word was looked up in this book
  function countWords() {
    $('#side-marks').textContent = book?.marks.length || '';
    clearTimeout(countTimer);
    countTimer = setTimeout(async () => {
      if (!book) return;
      const {saved, looked} = await bookWords().catch(() => ({saved: [], looked: []}));
      met = new Map(looked.map(item => [item.word, item.times]));
      $('#side-words').textContent = saved.length || '';
      if (side === 'words') drawWords().catch(failed);
      if (!$('#side-idle').hidden) idleHTML(saved, looked);
    }, 350);
  }
  function metHTML(item, kept) {
    return `<article class="met" data-met="${escapeHTML(item.word)}" data-n="${item.n}" data-block="${item.block}"><button class="met-open" data-met-do="open"><strong lang="en">${escapeHTML(item.word)}${!kept && item.times > 1 ? `<small lang="zh">查了 ${item.times} 次</small>` : ''}</strong><span>${escapeHTML(item.gloss)}</span>${item.sentence ? `<em lang="en">${highlightWord(item.sentence, item.form || item.word)}</em>` : ''}</button>
      ${kept ? '' : `<div class="met-actions"><button class="met-save" data-met-do="save" aria-label="把 ${escapeHTML(item.word)} 加入生词本" title="加入生词本">加入</button><button class="met-forget" data-met-do="forget" aria-label="从列表去掉 ${escapeHTML(item.word)}" title="从列表去掉">不要</button></div>`}</article>`;
  }
  async function drawWords() {
    const {saved, looked} = await bookWords(), box = $('#side-words-list');
    // Words looked up again and again are the ones worth keeping.
    const met = [...looked].sort((a, b) => b.times - a.times || (a.created < b.created ? 1 : -1));
    box.innerHTML = (met.length ? `<h3>查过，还没加入生词本（${met.length}）</h3>${met.slice(0, 200).map(item => metHTML(item, false)).join('')}` : '') +
      (saved.length ? `<h3>从这本书加入的（${saved.length}）</h3>${saved.map(item => metHTML(item, true)).join('')}` : '') ||
      '<p class="side-idle">在这本书里查过的词会列在这里。读的时候只管查，读完再来挑要记的。</p>';
  }
  async function wordAction(event) {
    const button = event.target.closest('[data-met-do]'), row = button?.closest('[data-met]');
    if (!row) return;
    const {saved, looked} = await bookWords(), item = [...looked, ...saved].find(each => each.word === row.dataset.met), action = button.dataset.metDo;
    if (action === 'open') {
      await jump(isPDF() ? {n: item.n, share: 0} : {n: item.n, block: item.block});
      const map = await mapFor(item.n, item.block);
      const at = map ? map.text.toLowerCase().search(new RegExp('(?<![a-z])' + (item.form || item.word).toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/['’]/g, "['’]"))) : -1;
      if (at >= 0) { const hit = P.wordAt(map.text, at + 1); if (!isPDF()) show(anchor = {block: map.block, at}); lookAt(map, hit?.start ?? at, Math.max(hit?.end ?? 0, at + (item.form || item.word).length)); }
      return;
    }
    button.disabled = true;
    if (action === 'forget') await api('book-lookup', {book: book.id, word: item.word, forget: true});
    if (action === 'save') {
      const answer = await api('capture-save', {word: item.word, sentence: item.sentence, source: source(), url: `leaf:book/${book.id}/${item.n}/${item.block}`});
      known.saved[plainForm(item.form || item.word)] = [answer.saved?.id, item.word, 0];
      drawSaved(); refreshStats({force: true}).catch(() => {});
      toast(`已加入生词本：${item.word}`);
    }
    words = null; await drawWords(); countWords();
  }
  function showIdle() { $('#side-idle').hidden = false; $('#side-idle').innerHTML = ''; card.close(); $('#side-zh').innerHTML = ''; $('#side-more').innerHTML = ''; $('#side-more').word = null; }
  function idleHTML(saved, looked) {
    const recent = looked.slice(0, 8);
    $('#side-idle').innerHTML = `<dl class="ways"><div><dt>${icon('mouse-left')}</dt><dd><b>左键</b>点一个词，查词</dd></div><div><dt>${icon('mouse-draw')}</dt><dd><b>左键</b>按住，拖过一段话，划线</dd></div><div><dt>${icon('mouse-right')}</dt><dd><b>右键</b>点一下，收起</dd></div><div><dt>${icon('mouse-drag')}</dt><dd><b>右键</b>按住，左右拖，翻页</dd></div><div><dt><kbd>A</kbd></dt><dd>上一页</dd></div><div><dt><kbd>S</kbd></dt><dd>留下：词进生词本，话划上线</dd></div><div><dt><kbd>D</kbd></dt><dd>下一页</dd></div></dl>` +
      (recent.length ? `<h3>最近查过，还没加入生词本</h3>${recent.map(item => metHTML(item, false)).join('')}` : '');
  }

  // ---------------------------------------------------------------- how it looks
  function setShare(share) { look.share = Math.max(.2, Math.min(.55, share)); root().style.setProperty('--side-width', `clamp(240px, ${(look.share * 100).toFixed(2)}%, 60%)`); }
  function dress() {
    const el = root();
    el.dataset.flow = isPDF() ? 'scroll' : look.flow; el.dataset.paper = look.paper; el.dataset.font = look.font;
    el.toggleAttribute('data-justify', look.justify);
    el.style.setProperty('--size', look.size + 'px'); el.style.setProperty('--leading', LEADING[look.leading]);
    const dark = look.paper === 'night' || look.paper === 'auto' && getComputedStyle(document.documentElement).colorScheme === 'dark';
    el.toggleAttribute('data-dark', dark);
    setShare(look.share);
    showPanel(look.side ?? true, false);                  // at every size, until it is closed
    paintTitleBar(); card.redraw();
  }
  const segment = (name, choices) => `<div class="segmented compact" role="radiogroup">${Object.entries(choices).map(([value, label]) => `<button role="radio" data-look="${name}" data-value="${value}" aria-checked="${String(look[name]) === value}">${label}</button>`).join('')}</div>`;
  const switchHTML = (name, label) => `<label class="switch"><input type="checkbox" data-look="${name}"${look[name] ? ' checked' : ''}><span></span><span class="sr-only">${label}</span></label>`;
  const option = (label, control) => `<div class="option"><span>${label}</span>${control}</div>`;
  function drawOptions() {
    const size = isPDF() ? Math.round(look.zoom * 100) + '%' : look.size;
    const html = option(isPDF() ? '缩放' : '字号', `<span class="option-size"><button class="icon-button" data-size="-1" aria-label="小一点">−</button><output>${size}</output><button class="icon-button" data-size="1" aria-label="大一点">＋</button></span>`) +
      option('纸张', `<div class="papers" role="radiogroup" aria-label="纸张">${Object.entries(PAPERS).map(([value, label]) => `<button role="radio" data-look="paper" data-value="${value}" aria-checked="${look.paper === value}" aria-label="${label}" title="${label}"></button>`).join('')}</div>`) +
      (isPDF() ? '' : option('翻页方式', segment('flow', {pages: '翻页', scroll: '滚动'})) + (look.flow === 'pages' ? option('分栏', segment('columns', {auto: '自动', one: '单栏'})) : '') +
        option('字体', segment('font', {serif: '衬线', sans: '无衬线'})) + option('行距', segment('leading', {tight: '紧', normal: '适中', loose: '松'})) +
        option('栏宽', segment('width', {narrow: '窄', normal: '适中', wide: '宽'})) + option('两端对齐', switchHTML('justify', '两端对齐')) +
        option('难词上方标中文', segment('hints', {off: '关', few: '少', many: '多'}))) +
      option('词旁也显示释义', switchHTML('bubble', '词旁也显示释义')) + option('标出生词本里的词', switchHTML('known', '标出生词本里的词')) + (Translate.supported() ? option('查词时带上整句中文', switchHTML('sentence', '查词时带上整句中文')) : '');
    // The same controls as before keep their place and the keyboard; only what is chosen changes.
    const box = $('#reader-options'), next = document.createElement('template'); next.innerHTML = html;
    const controls = root => [...root.querySelectorAll('button, input, output')], name = el => [el.tagName, el.dataset.look, el.dataset.value, el.dataset.size].join(), now = controls(box), then = controls(next.content);
    if (now.map(name).join(' ') !== then.map(name).join(' ')) {
      const at = box.contains(document.activeElement) && name(document.activeElement);
      box.replaceChildren(next.content); if (at) controls(box).find(el => name(el) === at)?.focus();
      return;
    }
    now.forEach((el, i) => {
      if (el.tagName === 'INPUT') el.checked = then[i].checked;
      else if (el.tagName === 'OUTPUT') el.textContent = then[i].textContent;
      else if (el.getAttribute('aria-checked') !== then[i].getAttribute('aria-checked')) el.setAttribute('aria-checked', then[i].getAttribute('aria-checked'));
    });
  }
  function change(name, value) {
    look[name] = value; remember();
    drawOptions();
    if (name === 'sentence') { if (value) turnOnSentences().catch(failed); return; }
    if (name === 'known') return drawSaved();
    if (name === 'paper' || name === 'bubble') { dress(); if (name === 'bubble' && spot) drawBubble(card.data, lastState); return; }
    dismiss();
    if (name === 'flow') { const at = anchor, n = chapter.n; dress(); chapter = null; goTo({n, ...at}).catch(failed); return; }
    dress();
    if (name === 'hints') drawHints(); else layout();
  }
  async function turnOnSentences() {              // the click that turns it on may also start the one download
    if (await Translate.status() === 'available') return;
    toast('浏览器正在下载翻译模型，只下载这一次…', {duration: 60000});
    try { await Translate.run('Hello.'); toast('翻译可以用了'); } catch (error) { look.sentence = false; remember(); drawOptions(); throw error; }
  }
  function resize(by) {
    if (isPDF()) { look.zoom = Math.max(.5, Math.min(3, Math.round((look.zoom + by * .1) * 10) / 10)); remember(); Pages.zoom(look.zoom); }
    else { const at = FONTS.findIndex(size => size >= look.size); look.size = FONTS[Math.max(0, Math.min(FONTS.length - 1, at + by))]; remember(); dismiss(); dress(); layout(); }
    if (!$('#reader-options').hidden) drawOptions();
  }
  function closeOptions() { LeafGroups.giveBack($('#reader-options'), $('#reader-look')); $('#reader-options').hidden = true; $('#reader-look').setAttribute('aria-expanded', 'false'); }

  // ---------------------------------------------------------------- keys, wheel, touch
  function key(event) {
    if (!isOpen() || anyDialogOpen()) return;
    active = Date.now();
    const mod = event.ctrlKey || event.metaKey, name = event.key;
    if (mod && name.toLowerCase() === 'f') { event.preventDefault(); showDrawer('find'); return; }
    if (mod && ['=', '+', '-'].includes(name)) { event.preventDefault(); resize(name === '-' ? -1 : 1); return; }
    if (name === 'Escape') {
      event.preventDefault(); event.stopImmediatePropagation();
      if (inField()) document.activeElement.blur(); else putAway();
      return;
    }
    if (inField() || mod || event.altKey) return;
    if (bar && ['s', 'p'].includes(name.toLowerCase())) {       // the passage is what is open, not the word looked up before it
      event.preventDefault(); event.stopImmediatePropagation();
      if (event.repeat) return;
      if (name.toLowerCase() === 's') drawLine().catch(failed); else speakPassage(bar.at.text, $('#selection-bar [data-mark-do="speak"]') || document.createElement('button'));
      return;
    }
    const onButton = document.activeElement?.closest?.('button, summary, [role="separator"]');
    // Three keys side by side under the left hand, the mouse in the right: A back, D on, and S keeps what is open:
    // the word (the card's own key) or, above, the passage.
    // The rest is what every reader knows without being told.
    const act = {
      a: () => turn(-1), d: () => turn(1),
      ArrowRight: () => turn(1), ArrowLeft: () => turn(-1), PageDown: () => turn(1), PageUp: () => turn(-1),
      ' ': () => onButton ? null : turn(event.shiftKey ? -1 : 1),
      ArrowDown: () => paged() ? null : paper().scrollBy({top: 60}), ArrowUp: () => paged() ? null : paper().scrollBy({top: -60}),
      Home: () => jump({n: 0}), End: () => jump(isPDF() ? {n: book.pages - 1} : {n: book.sizes.length - 1, end: true}),
    }[name.length === 1 ? name.toLowerCase() : name];
    if (onButton?.matches('[role="separator"]') && name.startsWith('Arrow')) return;
    if (act) {
      if (name === ' ' && onButton) return;
      event.preventDefault(); event.stopImmediatePropagation();
      Promise.resolve(act()).catch(failed);
    } else if (!event.repeat && card.key(event)) { event.preventDefault(); event.stopImmediatePropagation(); }
  }
  let wheel = 0, wheelAt = 0, turnedAt = 0;
  function rolled(event) {
    active = Date.now();
    if (event.ctrlKey) {                         // the letters, not the whole window
      event.preventDefault();
      if (Date.now() - turnedAt > 90 && event.deltaY) { turnedAt = Date.now(); resize(event.deltaY < 0 ? 1 : -1); }
      return;
    }
    if (!paged()) return;
    event.preventDefault();
    const now = Date.now(), delta = Math.abs(event.deltaY) > Math.abs(event.deltaX) ? event.deltaY : event.deltaX;
    if (now - wheelAt > 180) wheel = 0;          // a new movement
    wheelAt = now; wheel += delta * (event.deltaMode ? 30 : 1);
    // One notch of a wheel, or one push on a touchpad, is one page; what the push still sends after it is ignored.
    if (Math.abs(wheel) < 50 || now - turnedAt < 320) return;
    turnedAt = now; turn(wheel > 0 ? 1 : -1).catch(failed); wheel = 0;
  }

  // The right button. A click puts away what is open; held and drawn sideways it turns the page, which follows the hand.
  // Where the text scrolls, the hand moves it up and down as well.
  let grip = null, swiped = false, gripped = 0, gliding = null, warned = false;
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  function take(event) {
    if (event.button !== 2 || inFieldAt(event.target)) return;
    settle(); swiped = false; active = Date.now();
    grip = {id: event.pointerId, x: event.clientX, y: event.clientY, dx: 0, dy: 0, left: paper().scrollLeft, top: paper().scrollTop, page: paged() ? pageNow() : 0, axis: '', track: [[event.timeStamp, event.clientX]], frame: 0};
    try { $('#reader-stage').setPointerCapture(event.pointerId); } catch {}
  }
  function pull(event) {
    if (!grip || event.pointerId !== grip.id) return;
    if (!(event.buttons & 2)) return letGo(event);
    grip.dx = event.clientX - grip.x; grip.dy = event.clientY - grip.y;
    grip.track.push([event.timeStamp, event.clientX]); if (grip.track.length > 6) grip.track.shift();
    if (!grip.axis) {
      if (Math.hypot(grip.dx, grip.dy) < 8) return;
      grip.axis = Math.abs(grip.dx) >= Math.abs(grip.dy) ? 'x' : 'y';
      if (grip.axis === 'x' || !paged()) { dismiss(); root().classList.add('gripping'); }
    }
    grip.frame ||= requestAnimationFrame(() => { if (grip) { grip.frame = 0; carry(); } });
  }
  function carry() {
    if (grip.axis === 'x' && paged()) {
      const at = grip.left - Math.max(-step, Math.min(step, grip.dx)), end = (pages - 1) * step, kept = Math.max(0, Math.min(end, at));
      paper().scrollLeft = kept;
      page().style.translate = at === kept ? '' : `${Math.round((kept - at) / 3)}px`;      // the first or last page of the chapter gives a little
    } else if (!paged()) {
      if (grip.axis === 'y') paper().scrollTop = grip.top - grip.dy;
      else if (wide()) paper().scrollLeft = grip.left - grip.dx;
      else page().style.translate = `${Math.max(-48, Math.min(48, Math.round(grip.dx / 4)))}px`;
    }
  }
  const wide = () => paper().scrollWidth > paper().clientWidth + 4;       // an enlarged PDF: sideways looks around
  function letGo(event) {
    if (!grip || event.pointerId !== grip.id) return;
    const held = grip, {dx, axis} = held;
    grip = null; cancelAnimationFrame(held.frame); root().classList.remove('gripping'); page().style.translate = '';
    if (!axis || axis === 'y' && paged()) return;              // a click: the menu event after it puts things away
    swiped = true; gripped = performance.now();
    if (axis === 'y' || !paged() && wide()) return;
    const [then, from] = held.track[0], speed = (event.clientX - from) / Math.max(1, event.timeStamp - then);
    const far = Math.abs(dx) > Math.min(90, paper().clientWidth * .16), flick = Math.abs(dx) > 20 && speed * dx > 0 && Math.abs(speed) > .35, back = speed * dx < 0 && Math.abs(speed) > .35;
    const by = event.type !== 'pointercancel' && (far && !back || flick) ? dx < 0 ? 1 : -1 : 0;
    if (!paged()) { if (by) turn(by).catch(failed); return; }
    const next = held.page + by;
    if (by && (next < 0 || next >= pages)) { paper().scrollLeft = held.left; turn(by).catch(failed); return; }
    glide(next * step, () => { if (by) { anchor = here(); moved(true); } });
  }
  // The rest of the way, slowing down. Whatever comes next finishes it at once (settle).
  function glide(to, done) {
    const el = paper(), from = el.scrollLeft, start = performance.now(), time = still() ? 0 : Math.min(240, 110 + Math.abs(to - from) * .18);
    const mine = gliding = {end: () => { gliding = null; cancelAnimationFrame(mine.frame); el.scrollLeft = to; done(); }};
    const go = now => {
      const share = time ? Math.min(1, Math.max(0, now - start) / time) : 1;
      if (share === 1) return mine.end();
      el.scrollLeft = from + (to - from) * (1 - (1 - share) ** 3);
      mine.frame = requestAnimationFrame(go);
    };
    mine.frame = requestAnimationFrame(go);
  }
  function settle() { gliding?.end(); }
  const inFieldAt = el => Boolean(el.closest?.('input, textarea, select, [contenteditable]'));
  function menu(event) {
    // Fields keep their own menu, and so do words selected in the panel: to paste and to copy.
    if (inFieldAt(event.target) || event.target.closest('.reader-panel, .reader-drawer') && !getSelection().isCollapsed) return;
    event.preventDefault();
    if (swiped) { swiped = false; return; }
    putAway();
  }
  // Edge has mouse gestures of its own: the same movement to the left means "back" there. Leaf stays in the book.
  function heldBack() {
    if (!grip && performance.now() - gripped > 900) return false;
    history.pushState({book: book.id}, '', '#read');
    if (!warned) { warned = true; toast('Edge 自带的“鼠标手势”也在用右键拖动。在 Edge 的设置里搜“鼠标手势”，关掉就不会打架。', {duration: 12000}); }
    return true;
  }

  let touch = null;
  function start() {
    keepWaitingPlaces();
    card = makeCard();
    const run = work => event => Promise.resolve(work(event)).catch(failed), on = (selector, type, work) => $(selector).addEventListener(type, run(work));
    $('#book-page').addEventListener('mousedown', event => { pressed = event.button ? null : {x: event.clientX, y: event.clientY}; });
    on('#book-page', 'click', pick);
    // The margins turn the page too, but not while something is open: that click only puts it away.
    const edge = by => () => { paper().focus({preventScroll: true}); if (covered()) putAway(); else if (Date.now() - calmed > 400) return turn(by); };
    on('#page-before', 'click', edge(-1)); on('#page-after', 'click', edge(1));
    const stage = $('#reader-stage');
    stage.addEventListener('pointerdown', take); stage.addEventListener('pointermove', pull);
    stage.addEventListener('pointerup', event => { if (event.button === 2) letGo(event); }); stage.addEventListener('pointercancel', letGo);
    stage.addEventListener('mousedown', event => { if (event.button === 2) event.preventDefault(); });      // the selection stays as it is
    $('#reader').addEventListener('contextmenu', menu);
    $('#reader-stage').addEventListener('wheel', rolled, {passive: false});
    $('#paper').addEventListener('scroll', () => {
      if (!book || paged()) return;
      active = Date.now();
      requestAnimationFrame(() => {
        if (!book || paged()) return;
        if (!isPDF() && chapter) { anchor = here(); moved(true); }
        if (spot && !$('#bubble').hidden) place($('#bubble'), spot.range);
        if (bar) placeBar();
      });
    }, {passive: true});
    on('#paper', 'click', event => {
      const pin = event.target.closest('[data-pin]'), mark = pin && book.marks.find(each => each.id === pin.dataset.pin), range = mark && rangeOf(mark);
      if (event.target === $('#paper')) return void putAway();
      if (!range) return;
      if (bar?.mark === mark && !bar.made) return void putAway();
      dismiss();
      openBar({at: mark, range, mark, hand: {x: event.clientX, y: event.clientY}});
    });
    $('#reader-stage').addEventListener('touchstart', event => { touch = event.touches.length === 1 ? {x: event.touches[0].clientX, y: event.touches[0].clientY} : null; }, {passive: true});
    $('#reader-stage').addEventListener('touchend', event => {
      if (!touch || !paged() || !getSelection().isCollapsed) return;
      const x = event.changedTouches[0].clientX - touch.x, y = event.changedTouches[0].clientY - touch.y;
      if (Math.abs(x) > 50 && Math.abs(x) > 2 * Math.abs(y)) turn(x < 0 ? 1 : -1).catch(failed);
    }, {passive: true});
    // A selection that ends outside the text still gets its toolbar.
    document.addEventListener('mouseup', event => {
      if (event.button || !isOpen() || page().contains(event.target) || event.target.closest('.bubble, .reader-panel, .reader-drawer, .reader-bar, .reader-foot')) return;
      const range = chosen(event);
      if (range) pickSelection(range, event);
    });
    for (const type of ['mousemove', 'mousedown', 'touchstart']) $('#reader').addEventListener(type, () => { active = Date.now(); }, {passive: true});

    on('#reader-back', 'click', () => close());
    on('#reader-contents', 'click', () => showDrawer($('#reader-drawer').hidden || drawer !== 'contents' ? 'contents' : false));
    on('#reader-find', 'click', () => showDrawer($('#reader-drawer').hidden || drawer !== 'find' ? 'find' : false));
    on('#drawer-close', 'click', () => showDrawer(false));
    on('#reader-side', 'click', () => showPanel(!panelShown()));
    on('#reader-look', 'click', () => { const open = $('#reader-options').hidden; closeOptions(); if (open) { drawOptions(); $('#reader-options').hidden = false; $('#reader-look').setAttribute('aria-expanded', 'true'); if (LeafGroups.byKeyboard) $('#reader-options button').focus(); } });
    on('#reader-options', 'keydown', event => {              // Tab past either end puts the choices away, back to their button
      if (event.key !== 'Tab') return;
      const stops = $$('#reader-options button, #reader-options input').filter(el => el.tabIndex >= 0);
      if (document.activeElement === stops.at(event.shiftKey ? 0 : -1)) { event.preventDefault(); closeOptions(); }
    });
    on('#reader-drawer', 'click', event => {
      const tab = event.target.closest('[data-drawer]'), entry = event.target.closest('[data-entry]'), hit = event.target.closest('[data-hit]');
      if (tab) showDrawer(tab.dataset.drawer);
      if (entry) { showDrawer(false); paper().focus({preventScroll: true}); return jump(book.toc[entry.dataset.entry]); }
      if (hit) return openHit(find[hit.dataset.hit]);
    });
    on('#find-form', 'submit', event => { event.preventDefault(); return search(); });
    on('#find-text', 'input', () => { clearTimeout(findTimer); findTimer = setTimeout(() => search().catch(failed), 260); });
    on('#reader-options', 'click', event => {
      const size = event.target.closest('[data-size]'), choice = event.target.closest('button[data-look]');
      if (size) resize(Number(size.dataset.size));
      if (choice) change(choice.dataset.look, choice.dataset.value);
    });
    on('#reader-options', 'change', event => { if (event.target.dataset.look) change(event.target.dataset.look, event.target.checked); });
    document.addEventListener('mousedown', event => { if (!event.button && isOpen() && !$('#reader-options').hidden && !event.target.closest('#reader-options, #reader-look')) closeOptions(); }, true);
    on('#reader-return', 'click', returnTo);
    const at = value => {                         // the place at a share of the book
      let left = value * whole(), n = 0;
      if (isPDF()) return {n: Math.min(book.pages - 1, Math.floor(left)), share: left % 1};
      while (n < book.sizes.length - 1 && left > book.sizes[n]) left -= book.sizes[n++];
      return {n, share: Math.min(1, left / Math.max(1, book.sizes[n]))};
    };
    on('#reader-slider', 'input', event => {
      const value = event.target.value / 1000, place = at(value), entry = book.toc.findLast(each => each.n <= place.n);
      event.target.style.setProperty('--done', value * 100 + '%');
      $('#foot-right').textContent = isPDF() ? `第 ${place.n + 1} 页` : `${Math.round(value * 100)}%`;
      $('#foot-left').textContent = entry?.title || '';
    });
    on('#reader-slider', 'change', async event => {
      const target = at(event.target.value / 1000);
      event.target.blur();
      if (isPDF()) return jump(target);
      await jump({n: target.n});
      const inside = target.share * total, block = Math.max(0, before.findLastIndex(sum => sum <= inside));
      anchor = {block, at: Math.max(0, Math.min(Math.round(inside - before[block]), maps[block].text.length - 1))};
      show(anchor); anchor = here(); moved();
    });

    on('#bubble', 'click', event => {
      const action = event.target.closest('[data-bubble]')?.dataset.bubble;
      if (action === 'save') return card.save();
      if (event.target.closest('[data-zh]')) { const agreed = event.target.dataset.zh === 'again'; return translateSentence(agreed); }
      if (action === 'undo') return card.undo();
      if (action === 'speak') return speakWord(card.data.word, false, event.target.closest('button'));
      if (action === 'more') { showPanel(true); showSide('word'); return; }
      if (event.target.dataset.part) { const from = spot.start + Number(event.target.dataset.part); getSelection().removeAllRanges(); return lookAt(spot.map, from, from + Number(event.target.dataset.length)); }
      if (action === 'note') { const [n, block] = event.target.dataset.to.split(':').map(Number); return jump({n, block}); }
    });
    $('#selection-bar').addEventListener('mousedown', event => { if (!event.target.closest('textarea, .zh, .bar-note')) event.preventDefault(); });      // keep the selection
    $('#selection-bar').addEventListener('keydown', event => { if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.isComposing) { event.preventDefault(); closeBar(); } });
    on('#selection-bar', 'click', async event => {
      const color = event.target.closest('[data-mark-color]')?.dataset.markColor, button = event.target.closest('[data-mark-do]'), action = button?.dataset.markDo, mine = bar;
      if (!mine) return;
      if (event.target.closest('[data-zh]')) return translatePassage(true);
      if (color) { look.pen = color; remember(); await changeMark(mine.mark, {color}); if (bar === mine) { drawBar(); if (mine.made) barLeaves(); } }
      if (action === 'draw') return drawLine();
      if (action === 'note') { if (!mine.mark) return drawLine(true); mine.noting = true; mine.made = false; return drawBar(); }
      if (action === 'done') return closeBar();
      if (action === 'undo') return undoLine();
      if (action === 'remove') { closeBar(); return removeMark(mine.mark); }
      if (action === 'zh') return translatePassage();
      if (action === 'look') { const map = isPDF() ? Pages.map(mine.at.n) : maps[mine.at.block]; dismiss(); return lookAt(map, mine.at.start, mine.at.stop); }
      if (action === 'copy') await copy(mine.at.text);
      if (action === 'speak') speakPassage(mine.at.text, button);
    });
    on('#side-zh', 'click', event => { if (event.target.closest('[data-zh]')) return translateSentence(true); });
    on('#reader-panel', 'click', event => { const tab = event.target.closest('[data-side]'); if (tab) showSide(tab.dataset.side); });
    on('#side-search', 'submit', event => { event.preventDefault(); lookFor($('#side-query').value); $('#side-query').blur(); });
    $('#side-more').addEventListener('toggle', event => { if (event.target.matches('#side-more > details')) { detailOpen = event.target.open; if (detailOpen) loadDetail($('#side-more')); } }, true);
    on('#side-words-list', 'click', wordAction); on('#side-idle', 'click', wordAction); on('#side-marks-list', 'click', markAction);

    const divider = $('#reader-divider');
    divider.addEventListener('pointerdown', event => {
      divider.setPointerCapture(event.pointerId); divider.classList.add('dragging'); dismiss();
      const move = moving => setShare((innerWidth - moving.clientX) / innerWidth);
      const stop = () => { divider.removeEventListener('pointermove', move); divider.classList.remove('dragging'); remember(); };
      divider.addEventListener('pointermove', move);
      divider.addEventListener('pointerup', stop, {once: true}); divider.addEventListener('pointercancel', stop, {once: true});
    });
    divider.addEventListener('dblclick', () => { setShare(1 / 3); remember(); });
    divider.addEventListener('keydown', event => { if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); setShare(look.share + (event.key === 'ArrowLeft' ? .02 : -.02)); remember(); } });
    // A long chapter takes a tenth of a second to set again: while the window or the divider is moving, wait for the hand to rest.
    let waiting = 0, fitted = '', cost = 0;
    new ResizeObserver(([entry]) => {
      const size = `${Math.round(entry.contentRect.width)}x${Math.round(entry.contentRect.height)}`;
      if (!isOpen() || size === fitted) return;
      fitted = size; $('#bubble').hidden = true; $('#selection-bar').hidden = true;
      clearTimeout(waiting);
      waiting = setTimeout(() => {
        if (!isOpen()) return;
        const began = performance.now();
        settle(); layout(); if (spot) drawBubble(card.data, lastState); if (bar) { $('#selection-bar').hidden = false; placeBar(); }
        cost = performance.now() - began;
      }, cost > 12 ? 110 : 0);
    }).observe($('#reader-stage'));
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (isOpen()) dress(); });
    window.addEventListener('keydown', key, true);
    window.addEventListener('pagehide', () => { if (isOpen()) save(true); });
    document.addEventListener('visibilitychange', () => { if (document.hidden && isOpen()) save(true); });
    window.addEventListener('popstate', event => { if (isOpen() && !event.state?.book && !heldBack()) close({back: false}); });
  }
  // From the word sheet: back to the paragraph where a word was met.
  async function goBack(link) {
    const [, id, n, block] = /^leaf:book\/([0-9a-f]{16})\/(\d+)\/(\d+)$/.exec(link) || [];
    if (!id) return;
    if (currentView !== 'read') await navigate('read');
    await open(id, {n: Number(n), block: Number(block)});
  }
  return {start, open, close, goTo: goBack, look, get isOpen() { return isOpen(); }};
})();
