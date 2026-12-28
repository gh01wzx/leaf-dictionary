'use strict';
// PDF pages inside the reader, drawn by PDF.js (web/pdf). A page is drawn when it comes near the
// window and dropped when it is far away; its text layer gives the words their places.
const Pages = (() => {
  const GAP = 14;
  let lib = null, doc = null, box = null, sheet = null, options = null, zoom = 1, scale = 1, mine = 0;
  let slots = [], watcher = null, waiting = new Map(), texts = new Map(), scanned = false;

  async function load() {
    if (!lib) {
      lib = await import('/pdf/pdf.min.mjs');
      lib.GlobalWorkerOptions.workerSrc = '/pdf/pdf.worker.min.mjs';
    }
    return lib;
  }
  async function open(settings) {
    const turn = ++mine;
    options = settings; box = settings.paper; sheet = settings.page; zoom = settings.zoom;
    sheet.innerHTML = '<p class="muted">正在打开…</p>';
    const {getDocument} = await load();
    const base = location.origin + '/pdf/';
    const task = getDocument({url: '/api/book-file?id=' + settings.book.id, cMapUrl: base + 'cmaps/', cMapPacked: true, standardFontDataUrl: base + 'standard_fonts/',
      useWasm: false, isEvalSupported: false, enableXfa: false, disableAutoFetch: true, rangeChunkSize: 262144});
    let opened;
    try { opened = await task.promise; }
    catch (error) {
      if (turn === mine) sheet.innerHTML = '';
      throw new Error(error?.name === 'PasswordException' ? '这个 PDF 设了密码，Leaf 打不开。' : '这个 PDF 打不开，文件可能已损坏。');
    }
    if (turn !== mine) { opened.destroy(); return; }
    doc = opened; scanned = false;
    const known = settings.book.pages === doc.numPages;
    settings.book.pages = doc.numPages;
    // Every page takes the size of the first until it is seen; most books are even.
    const first = await doc.getPage(1), view = first.getViewport({scale: 1});
    if (turn !== mine) return;
    sheet.replaceChildren(); slots = [];
    for (let n = 0; n < doc.numPages; n++) {
      const el = document.createElement('section');
      el.className = 'pdf-page'; el.dataset.b = n; el.setAttribute('aria-label', `第 ${n + 1} 页`);
      slots.push({n, el, w: view.width, h: view.height, map: null, work: null});
    }
    size();
    sheet.append(...slots.map(slot => slot.el));
    watcher = new IntersectionObserver(entries => {
      for (const entry of entries) { const slot = slots[entry.target.dataset.b]; if (slot) entry.isIntersecting ? draw(slot) : drop(slot); }
    }, {root: box, rootMargin: '120% 0px'});
    slots.forEach(slot => watcher.observe(slot.el));
    box.addEventListener('scroll', scrolled, {passive: true});
    show(settings.place?.n || 0, settings.place?.share || 0);
    if (!known) learn(turn).catch(() => {});
    settings.onInfo();
  }
  function close() {
    mine++;
    watcher?.disconnect(); watcher = null;
    box?.removeEventListener('scroll', scrolled);
    for (const slot of slots) slot.work?.cancel?.();
    slots = []; waiting.clear(); texts.clear();
    doc?.destroy(); doc = null;
  }

  // ------------------------------------------------------------------ size and place
  function size() {
    const width = Math.max(...slots.slice(0, 50).map(slot => slot.w), 1);
    scale = Math.max(.2, Math.min(box.clientWidth - 36, 980) / width * zoom);
    for (const slot of slots) { slot.el.style.width = Math.floor(slot.w * scale) + 'px'; slot.el.style.height = Math.floor(slot.h * scale) + 'px'; }
  }
  const top = slot => slot.el.offsetTop - sheet.offsetTop + 0;
  function where() {
    if (!slots.length) return {n: options?.place?.n || 0, share: options?.place?.share || 0};
    const at = box.scrollTop + 24;
    let low = 0, high = slots.length - 1;
    while (low < high) { const middle = (low + high) >> 1; if (top(slots[middle]) + slots[middle].el.offsetHeight + GAP <= at) low = middle + 1; else high = middle; }
    return {n: low, share: Math.max(0, Math.min(1, (at - top(slots[low])) / slots[low].el.offsetHeight))};
  }
  function show(n, share = 0) {
    const slot = slots[Math.max(0, Math.min(slots.length - 1, n))];
    if (slot) box.scrollTop = share ? top(slot) + share * slot.el.offsetHeight - 24 : slot.n ? top(slot) - 8 : 0;
  }
  function turn(by) { box.scrollTop += by * (box.clientHeight - 50); }
  let frame = 0;
  function scrolled() { if (!frame) frame = requestAnimationFrame(() => { frame = 0; if (doc) options.onMove(); }); }
  function layout() {
    if (!slots.length) return;
    const at = where(), before = scale;
    size();
    if (Math.abs(before - scale) > .002) { for (const slot of slots) { drop(slot); } slots.forEach(slot => { watcher.unobserve(slot.el); watcher.observe(slot.el); }); }
    show(at.n, at.share);
  }
  function setZoom(value) { zoom = value; layout(); }

  // ------------------------------------------------------------------ drawing
  async function draw(slot) {
    if (slot.work || !doc) return;
    const turn = mine, work = slot.work = {cancelled: false, cancel() { this.cancelled = true; this.task?.cancel(); this.layer?.cancel(); }};
    try {
      const page = await doc.getPage(slot.n + 1);
      if (work.cancelled || turn !== mine) return;
      const plain = page.getViewport({scale: 1});
      if (Math.abs(plain.width - slot.w) > 1 || Math.abs(plain.height - slot.h) > 1) {
        const at = where();
        slot.w = plain.width; slot.h = plain.height;
        slot.el.style.width = Math.floor(slot.w * scale) + 'px'; slot.el.style.height = Math.floor(slot.h * scale) + 'px';
        if (at.n > slot.n) show(at.n, at.share);
      }
      const view = page.getViewport({scale}), dense = Math.min(devicePixelRatio || 1, 2.5, Math.sqrt(16e6 / (view.width * view.height)));
      const canvas = document.createElement('canvas');
      canvas.width = Math.floor(view.width * dense); canvas.height = Math.floor(view.height * dense);
      work.task = page.render({canvas, canvasContext: canvas.getContext('2d', {alpha: false}), viewport: view, transform: dense === 1 ? null : [dense, 0, 0, dense, 0, 0]});
      const [content] = await Promise.all([page.getTextContent({includeMarkedContent: false}), work.task.promise]);
      if (work.cancelled || turn !== mine) return;
      const layer = document.createElement('div');
      layer.className = 'textLayer';
      layer.style.setProperty('--total-scale-factor', scale);
      work.layer = new lib.TextLayer({textContentSource: content, container: layer, viewport: view});
      await work.layer.render();
      if (work.cancelled || turn !== mine) return;
      slot.el.replaceChildren(canvas, layer);
      slot.map = textMap(slot, work.layer.textDivs, content.items);
      waiting.get(slot.n)?.forEach(done => done(slot.map)); waiting.delete(slot.n);
      if (!scanned && !slot.map.text.trim() && content.items.length === 0) noText();
      options.onText();
    } catch (error) {
      if (error?.name !== 'RenderingCancelledException' && error?.name !== 'AbortException' && turn === mine) { slot.work = null; console.warn('PDF page', slot.n + 1, error); }
    }
  }
  function drop(slot) {
    if (!slot.work) return;
    slot.work.cancel(); slot.work = null; slot.map = null;
    slot.el.replaceChildren();
  }
  // Lines of a page joined into running text: a hyphen at a line's end goes, a gap between paragraphs stays.
  function joined(items) {
    const parts = [];
    let last = null;
    items.filter(item => item.str !== undefined).forEach((item, i) => {
      const height = Math.abs(item.transform[3]) || item.height || 10, y = item.transform[5], x = item.transform[4];
      if (item.str.trim()) {
        if (last) {
          const drop = last.y - y, line = Math.max(last.height, 4), text = last.text;
          if (Math.abs(drop) > line * .5) {
            const apart = drop > line * 1.9 || drop < -line || Math.abs(last.height - height) > line * .25 || (x > last.lineX + line * .9 && /[.!?:”"’)]\s*$/.test(text));
            if (apart) parts.push({text: LeafPassage.BREAK});
            else if (/\p{L}[-\u00ad\u2010]\s*$/u.test(text) && /^\p{Ll}/u.test(item.str)) parts.push({cut: true});
            else if (!/\s$/.test(text)) parts.push({text: ' '});
            last.lineX = x;
          } else if (!/\s$/.test(text) && !/^\s/.test(item.str) && x - last.right > line * .18) parts.push({text: ' '});
        }
        last = {y, height, text: item.str, right: x + (item.width || 0), lineX: last ? last.lineX : x};
      } else if (last && item.str && !/\s$/.test(last.text)) { last = {...last, text: last.text + ' ', right: x + (item.width || 0)}; }
      parts.push({text: item.str, item: i});
    });
    return parts;
  }
  function textMap(slot, divs, items) {
    const map = new TextMap(null, slot.n, 0);
    map.root = slot.el;
    for (const part of joined(items)) {
      if (part.cut) { map.text = map.text.replace(/[-\u00ad\u2010]\s*$/, ''); const piece = map.pieces.at(-1); if (piece) piece.length = Math.min(piece.length, map.text.length - piece.at); continue; }
      const node = part.item === undefined ? null : [...divs[part.item]?.childNodes || []].find(each => each.nodeType === 3);
      if (node) map.add(node, node.data); else map.text += part.text;
    }
    return map;
  }
  function noText() {
    if (slots.filter(slot => slot.map).length < Math.min(3, slots.length) || slots.some(slot => slot.map?.text.trim())) return;
    scanned = true;
    toast('这个 PDF 是扫描的图片，里面没有文字，点词查不了。可以在右栏输入单词来查。', {duration: 9000});
  }
  function ready(n) {
    const slot = slots[n];
    if (!slot) return Promise.resolve(null);
    if (slot.map) return Promise.resolve(slot.map);
    return new Promise(done => { waiting.set(n, [...waiting.get(n) || [], done]); draw(slot); setTimeout(() => done(null), 4000); });
  }

  // ------------------------------------------------------------------ search, title, contents, cover
  async function pageText(n) {
    if (!texts.has(n)) {
      const page = await doc.getPage(n + 1), {items} = await page.getTextContent({includeMarkedContent: false});
      let text = '';
      for (const part of joined(items)) text = part.cut ? text.replace(/[-\u00ad\u2010]\s*$/, '') : text + part.text;
      texts.set(n, text);
    }
    return texts.get(n);
  }
  async function find(query, still) {
    const literal = query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/['’]/g, "['’]").replace(/\s+/g, '\\s+');
    const pattern = new RegExp((/^[A-Za-z]/.test(query) ? '(?<![A-Za-z])' : '') + literal, 'gi'), hits = [], turn = mine;
    for (let n = 0; n < slots.length; n++) {
      if (!still() || turn !== mine) return {hits: [], more: false};
      const text = await pageText(n);
      for (const match of text.matchAll(pattern)) {
        if (hits.length === 200) return {hits, more: true};
        const clean = part => part.replace(/[\u2029\s]+/g, ' ');
        hits.push({n, block: 0, start: match.index, stop: match.index + match[0].length, before: '…' + clean(text.slice(Math.max(0, match.index - 45), match.index)), hit: clean(match[0]), after: clean(text.slice(match.index + match[0].length, match.index + match[0].length + 90))});
      }
    }
    return {hits, more: false};
  }
  // What only the file itself knows; told to Leaf the first time.
  async function learn(turn) {
    const book = options.book, [{info}, outline] = await Promise.all([doc.getMetadata().catch(() => ({info: {}})), doc.getOutline().catch(() => null)]);
    const toc = [];
    const walk = async (entries, depth) => {
      for (const entry of entries || []) {
        if (turn !== mine || toc.length >= 1500) return;
        try {
          const target = typeof entry.dest === 'string' ? await doc.getDestination(entry.dest) : entry.dest;
          const n = target?.[0] == null ? null : typeof target[0] === 'number' ? target[0] : await doc.getPageIndex(target[0]);
          if (n !== null && entry.title.trim()) toc.push({title: entry.title.trim().slice(0, 160), n, block: 0, depth: Math.min(3, depth)});
        } catch {}
        await walk(entry.items, depth + 1);
      }
    };
    await walk(outline, 0);
    if (turn !== mine) return;
    if (toc.every(entry => /^(页|第|page|p\.?)?\s*\d+\s*页?$/i.test(entry.title))) toc.length = 0;          // page numbers are no contents
    toc.sort((a, b) => a.n - b.n);
    book.toc = toc; options.onInfo();
    const page = await doc.getPage(1), plain = page.getViewport({scale: 1}), view = page.getViewport({scale: 360 / plain.width}), canvas = document.createElement('canvas');
    canvas.width = view.width; canvas.height = Math.min(view.height, 620);
    await page.render({canvas, canvasContext: canvas.getContext('2d', {alpha: false}), viewport: view}).promise;
    if (turn !== mine) return;
    const named = String(info?.Title || '').trim(), sensible = /\p{L}{2,}\s+\p{L}{2,}|[\u3400-\u9fff]{4,}/u.test(named) && !/untitled|microsoft word|powerpoint|_|\.\w{2,5}$/i.test(named);      // often only the name of a working file
    const answer = await api('book-details', {id: book.id, pages: doc.numPages, toc, title: sensible ? named : '', author: String(info?.Author || '').trim() || book.author, cover: canvas.toDataURL('image/jpeg', .82).split(',')[1]});
    if (turn === mine && answer.title) { book.title = answer.title; $('#reader-title').textContent = book.title; document.title = book.title; }
  }
  return {open, close, show, where, turn, layout, zoom: setZoom, find, ready, map: n => slots[n]?.map || null, maps: () => slots.map(slot => slot.map).filter(Boolean)};
})();
