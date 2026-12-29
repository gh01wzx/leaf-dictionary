'use strict';
// The first screen: go on reading, today's review, the books; all highlights; and the ones made in WeRead.
const Shelf = (() => {
  const P = LeafPassage, ACCEPTED = /\.(epub|pdf|mobi|azw3?|prc|fb2|zip|docx|txt|html?|xhtml|md|markdown)$/i;
  const KINDS = {epub: 'EPUB', pdf: 'PDF', mobi: 'MOBI', txt: 'TXT', html: 'HTML', docx: 'Word', md: 'Markdown', fb2: 'FB2', web: '网页文章', note: '粘贴的文字'};
  let tab = 'books', request = 0, chosen = null, items = [], books = [], marked = [];
  try { tab = localStorage.getItem('leaf-reader-tab') || 'books'; } catch {}
  const failed = error => { if (error?.name !== 'AbortError') toast(error.message, true); };

  async function open() {
    if (Reader.isOpen) return;
    let last = null;
    try { last = sessionStorage.getItem('leaf-open-book'); sessionStorage.removeItem('leaf-open-book'); } catch {}
    await showTab(tab);
    if (last && books.some(b => b.id === last && !b.missing)) await Reader.open(last);      // the page was loaded again while reading
  }
  async function showTab(next) {
    tab = ['weread', 'marks'].includes(next) ? next : 'books';
    try { localStorage.setItem('leaf-reader-tab', tab); } catch {}
    $$('#shelf-tabs [data-shelf]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.shelf === tab)));
    $('#book-list').hidden = tab !== 'books'; $('#weread-panel').hidden = tab !== 'weread'; $('#marks-panel').hidden = tab !== 'marks';
    render(await api('books'));
    if (tab === 'marks') return loadMarks();
    if (tab === 'weread') return chosen ? openHighlights(chosen) : loadBooks();
  }

  // ---------------------------------------------------------------- books
  const toneOf = id => parseInt(id.slice(0, 4), 16) % 6;
  function coverHTML(book) {
    if (book.cover) return `<span class="cover"><img src="/api/book-cover?id=${book.id}" alt="" loading="lazy"></span>`;
    return `<span class="cover made tone-${toneOf(book.id)}"><b lang="en">${escapeHTML(book.title)}</b><i>${escapeHTML(book.author || book.site || KINDS[book.kind] || '')}</i></span>`;
  }
  const percent = book => Math.max(1, Math.round(book.share * 100));
  function stateOf(book) {
    if (book.missing) return '文件不在这台电脑上';
    if (!book.started) return book.words ? `${book.words >= 10000 ? (book.words / 10000).toFixed(1).replace('.0', '') + ' 万' : book.words.toLocaleString()} 词` : book.pages ? `${book.pages} 页` : '还没开始';
    if (book.share >= .995) return '读完了';
    return `${percent(book)}%${book.left ? ` · 还剩${timeText(book.left)}` : ''}`;
  }
  const timeText = minutes => minutes < 60 ? `约 ${Math.max(1, minutes)} 分钟` : `约 ${(minutes / 60).toFixed(minutes < 600 ? 1 : 0).replace('.0', '')} 小时`;
  function render({books: list, days, met, marks}) {
    books = list;
    const now = list.find(book => !book.missing && book.started && book.share < .995) || list.find(book => !book.missing);
    $('#now-book').innerHTML = now ? `<div class="go-on">${coverHTML(now)}<div class="go-on-text"><h2 lang="en">${escapeHTML(now.title)}</h2><span class="muted small">${escapeHTML(now.author || now.site || KINDS[now.kind] || '')}</span>
        ${now.started ? `<span class="meter"><span data-w="${percent(now)}"></span></span>` : ''}<span class="muted small">${stateOf(now)}</span><button class="button primary large" data-book="${now.id}">${now.started ? '继续读' : '开始读'}</button></div></div>`
      : `<div class="welcome"><h2>读英文，点一下就懂</h2><p class="muted">把书拖进这个窗口。点不认识的词，旁边就是中文意思。想记住的，点“加入生词本”，原句也一起存下，到时候提醒你复习。</p>
        <p class="muted small">EPUB、PDF、Kindle 的 MOBI 和 AZW3、Word、TXT、网页都能读。</p><div class="button-row"><button class="button primary large" id="welcome-add">选一本书</button><button class="button secondary large" id="welcome-try">先读一篇短文试试</button></div></div>`;
    const today = days.at(-1).minutes, most = Math.max(20, ...days.map(day => day.minutes)), sum = days.reduce((a, day) => a + day.minutes, 0);
    $('#home-minutes').textContent = today ? `今天读了 ${today} 分钟` : '今天还没读';
    $('#home-week').textContent = sum ? `近 7 天共 ${sum < 90 ? sum + ' 分钟' : (sum / 60).toFixed(1) + ' 小时'}` : '读过的时间会记在这里';
    $('#home-met').hidden = !met;
    if (met) { $('#met-count').textContent = `今天查过 ${met.count} 个词，还没加入生词本`; $('#met-pick').dataset.met = met.book; }
    $('#reading-chart').innerHTML = days.map(day => `<span class="${day.minutes ? '' : 'none'}" data-h="${Math.round(day.minutes / most * 100)}" title="${dateLabel(day.day + 'T12:00:00')}：${day.minutes} 分钟"></span>`).join('');
    $('#book-list').innerHTML = list.length ? `<div class="books">${list.map(book => `<article class="book"><button class="book-open" data-book="${book.id}"${book.missing ? ' disabled' : ''}>${coverHTML(book)}<strong lang="en">${escapeHTML(book.title)}</strong><span class="muted">${escapeHTML(stateOf(book))}</span>${book.started && !book.missing ? `<span class="meter"><span data-w="${percent(book)}"></span></span>` : ''}</button>
        <button class="icon-button book-more" data-book-remove="${book.id}" aria-label="从书架移除 ${escapeHTML(book.title)}" title="从书架移除" data-icon="trash"></button></article>`).join('')}</div>` : '';
    $('#shelf-tabs').hidden = !list.length && !marks && tab === 'books';
    for (const root of [$('#now'), $('#book-list')]) { applySizes(root); decorate(root); }
  }
  async function addBooks(files) {
    files = [...files];
    const good = files.filter(file => ACCEPTED.test(file.name));
    if (!files.length) return;
    if (!good.length) throw new Error('这种文件还读不了。可以用 EPUB、PDF、MOBI、AZW3、FB2、DOCX、TXT、HTML 或 Markdown。');
    const button = $('#add-book');
    button.disabled = true;
    let last = null, added = 0;
    try {
      for (const [i, file] of good.entries()) {
        button.textContent = good.length > 1 ? `正在添加 ${i + 1} / ${good.length}…` : '正在添加…';
        try {
          const response = await fetch('/api/book-import?name=' + encodeURIComponent(file.name), {method: 'POST', headers: {'X-Leaf-Token': token, 'Content-Type': 'application/octet-stream'}, body: file});
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || '这本书没有添加成功。');
          last = data; added++;
        } catch (error) { toast(good.length > 1 ? `${file.name}：${error.message}` : error.message, true); }
      }
    } finally { button.disabled = false; button.innerHTML = '<span data-icon="plus"></span>添加书'; decorate(button.parentElement); }
    if (good.length === 1 && last) {
      if (!last.new) toast('这本书已经在书架上，接着上次的位置读');
      return Reader.open(last.id);
    }
    if (tab !== 'books') await showTab('books'); else render(await api('books'));
    if (added) toast(`添加了 ${added} 本`);
  }
  function openAdd() { $('#add-error').hidden = true; $('#add-source').value = ''; $('#add-dialog').showModal(); $('#add-source').focus(); }
  async function addText(event) {
    event.preventDefault();
    const text = $('#add-source').value.trim(), button = $('#add-go'), alone = /^(https?:\/\/)?[\w-]+(\.[\w-]+)+(:\d+)?(\/\S*)?$/i.test(text);
    if (!text) return $('#add-source').focus();
    button.disabled = true; button.textContent = alone ? '正在取正文…' : '正在打开…'; $('#add-error').hidden = true;
    try {
      const data = alone ? await api('book-url', {url: text}) : await api('book-text', {title: '', text});
      $('#add-dialog').close();
      await Reader.open(data.id);
    } catch (error) { $('#add-error').textContent = error.message; $('#add-error').hidden = false; }
    finally { button.disabled = false; button.textContent = '开始读'; }
  }
  // A short text to try the reader with, written for Leaf.
  const SAMPLE = ['How to Read a Book You Cannot Quite Read', [
    'When I was nineteen, my aunt gave me a thick English novel and a piece of advice. “Do not look up every word,” she said. “If you do, you will finish the dictionary before you finish the book.” I nodded, went home, and promptly ignored her.',
    'On the first page there were eleven words I did not know. I looked up all of them. By the time I got back to the story, I had forgotten who was speaking, and why he was so reluctant to open the door. The second page took even longer. After a week I put the book away and told myself that my English was simply not good enough.',
    'A few months later I tried again, this time on a slow train with no dictionary at all. Something odd happened. Words I had never met before began to make sense, not because anyone explained them, but because the people in the story needed them. A man who “trudged” through the snow was obviously not dancing. A woman who “snapped” at her brother was clearly not in a good mood.',
    'I still missed a great deal, of course. Now and then a sentence would get stuck, and guessing did not help. Those were the words worth stopping for. If the same stranger turned up three times on the same page, I gave in and asked for its name.',
    'That is the whole method, and it has served me well ever since. Read for the story. Guess when you can. Stop when a word keeps coming back, or when the meaning of the sentence depends on it. Keep the sentence together with the word, because a word on its own is easy to forget, while a word that once slammed a door in your face tends to stay.',
    'My aunt is eighty-one now. Last spring I finally told her that she had been right. She looked at me over the top of her own novel, completely unsurprised, and turned the page.']];
  async function trySample() {
    const data = await api('book-text', {title: SAMPLE[0], text: SAMPLE[1].join('\n\n')});
    await Reader.open(data.id);
  }

  // ---------------------------------------------------------------- my highlights, book by book
  async function loadMarks() {
    const mine = ++request, {books: found} = await api('book-marks');
    if (mine !== request) return;
    marked = found;
    const all = marked.reduce((sum, book) => sum + book.marks.length, 0), box = $('#marks-panel');
    box.innerHTML = all ? `<div class="marks-head"><span class="muted small">共 ${all} 条，点一条回到原文</span>${all >= 8 ? '<label class="mini-search"><span data-icon="search"></span><input id="marks-find" placeholder="搜索划线和笔记" aria-label="搜索划线和笔记" maxlength="100" autocomplete="off" spellcheck="false"></label>' : ''}</div><div id="marks-list"></div>`
      : '<div class="empty"><strong>还没有划线</strong><p class="muted">读书时按住左键，拖过一段话，再点“划线”。每本书划过的重点和笔记都会收在这里。</p></div>';
    if (all) drawMarks();
    decorate(box);
  }
  function drawMarks() {
    const wanted = ($('#marks-find')?.value || '').trim().toLowerCase(), fits = mark => !wanted || (mark.text + '\n' + mark.note).toLowerCase().includes(wanted), box = $('#marks-list');
    const shown = marked.map(book => ({...book, marks: book.marks.filter(fits)})).filter(book => book.marks.length);
    box.innerHTML = shown.map((book, i) => `<details class="fold marked" data-marked="${book.id}"${wanted || !i || shown.length < 3 ? ' open' : ''}><summary><strong lang="en">${escapeHTML(book.title)}</strong><span class="muted">${book.marks.length} 条${book.here ? '' : ' · 书不在书架上'}</span><button class="link-button" data-marked-do="copy">复制全部</button></summary>
      ${book.marks.map(mark => `<article class="kept ${mark.color}" data-kept="${mark.id}"><button class="kept-text" lang="en" data-marked-do="open"${book.here ? '' : ' disabled'}>${escapeHTML(mark.text)}</button>${mark.note ? `<p class="kept-note">${escapeHTML(mark.note)}</p>` : ''}
        <footer><span>${[book.kind === 'pdf' ? `第 ${mark.n + 1} 页` : mark.chapter, dateLabel(mark.created)].filter(Boolean).map(escapeHTML).join(' · ')}</span><button class="link-button" data-marked-do="remove">删除</button></footer></article>`).join('')}</details>`).join('') || '<p class="muted">没有找到。</p>';
  }
  async function markedAction(event) {
    const button = event.target.closest('[data-marked-do]');
    if (!button) return;
    event.preventDefault();                       // the button in the summary does not fold the book
    const book = marked.find(each => each.id === button.closest('[data-marked]').dataset.marked), mark = book.marks.find(each => each.id === button.closest('[data-kept]')?.dataset.kept), action = button.dataset.markedDo;
    if (action === 'copy') {
      try { await navigator.clipboard.writeText(LeafMarks.markdown(book.title, book.marks, each => book.kind === 'pdf' ? `第 ${each.n + 1} 页` : each.chapter)); toast(`已复制 ${book.marks.length} 条划线`); }
      catch { toast('没有复制成功，请再试一次', true); }
    }
    if (action === 'open') return Reader.open(book.id, book.kind === 'pdf' ? {n: mark.n, share: 0} : {n: mark.n, block: mark.block, at: mark.start});
    if (action === 'remove') {
      await api('book-mark', {id: mark.id, delete: true});
      await loadMarks();
      toast('已删除划线', {action: async () => { const {n, block, start, last, stop, text, note, color} = mark; await api('book-mark', {book: book.id, n, block, start, last, stop, text, note, color}); await loadMarks(); }});
    }
  }

  // ---------------------------------------------------------- WeRead highlights
  const card = LeafCard.create({
    call: (name, data) => api('capture-' + name, data),
    speak: word => speakWord(word, false, document.createElement('button')),
    theme: () => document.documentElement.dataset.theme || null,
    onClose: () => { globalThis.CSS?.highlights?.delete('leaf-word'); stopSpeech(); },
    onSaved: (answer, asked) => { refreshStats({force: true}).catch(() => {}); if (answer && asked.mark) markDone([asked.mark], true).catch(failed); },
  });
  const panel = html => { $('#weread-panel').innerHTML = html; decorate($('#weread-panel')); };
  const waiting = '<div class="skeleton"><span></span><span></span><span></span></div>';
  async function loadBooks() {
    const mine = ++request;
    chosen = null;
    const {weread} = await api('connections');
    if (mine !== request) return;
    if (!weread.key) {
      return panel(`<div class="empty"><strong>从手机上划的线里挑生词</strong><p class="muted">Leaf 可以通过微信读书的官方接口读取你的划线，点划线里的词就能查、能加入生词本。</p>
        <p class="muted small">只在你打开这里时连接微信读书。需要先在设置里填写你自己的 Key。</p><button class="button primary" data-view="settings">去设置里填写</button></div>`);
    }
    panel(waiting);
    try {
      const {books: found} = await api('weread', {action: 'books'});
      if (mine !== request) return;
      panel(found.length ? `<div class="library-list">${found.map((b, i) => `<button class="word-row" data-weread-book="${i}"><span class="row-main"><strong>${escapeHTML(b.title)}</strong><span class="row-meaning">${escapeHTML(b.author)}</span></span><span class="row-side muted">${b.count} 条划线</span></button>`).join('')}</div>`
        : '<div class="empty"><strong>还没有划线</strong><p class="muted">在微信读书里给句子划线，再回到这里。划整句比划单个词好，Leaf 才有原句。</p></div>');
      $$('#weread-panel [data-weread-book]').forEach(el => el.addEventListener('click', () => openHighlights(found[el.dataset.wereadBook]).catch(failed)));
    } catch (error) { if (mine === request) problem(error, loadBooks); }
  }
  function problem(error, again) {
    panel(`<div class="empty"><strong>没有读到划线</strong><p class="muted">${escapeHTML(error.message)}</p><button class="button secondary" id="weread-retry">重试</button></div>`);
    $('#weread-retry').addEventListener('click', () => again());
  }
  async function openHighlights(book) {
    const mine = ++request;
    chosen = book;
    panel(waiting);
    try {
      const data = await api('weread', {action: 'highlights', book: book.id});
      if (mine !== request) return;
      items = data.items; book.other = data.other;
      renderHighlights();
    } catch (error) { if (mine === request) problem(error, () => openHighlights(book)); }
  }
  function highlightHTML(item) {
    const parts = P.tokens(item.text).map(part => part.word ? `<button type="button" class="token" data-at="${part.at}" data-length="${part.text.length}">${escapeHTML(part.text)}</button>` : `<span>${escapeHTML(part.text)}</span>`).join('');
    const phrase = P.words(item.text) > 1 && P.isPhrase(item.text);
    return `<article class="highlight${item.done ? ' done' : ''}" data-mark="${escapeHTML(item.id)}"><p lang="en">${parts}</p><footer class="muted small"><span>${escapeHTML(item.chapter)}</span>
      ${phrase ? `<button class="link-button" data-at="0" data-length="${item.text.length}">查整个短语</button>` : ''}<button class="link-button" data-done="${item.done ? '0' : '1'}">${item.done ? '放回去' : '不收了'}</button></footer></article>`;
  }
  function renderHighlights() {
    const left = items.filter(item => !item.done), done = items.filter(item => item.done);
    panel(`<div class="weread-head"><button class="link-button" id="weread-back">← 全部书</button><h2>${escapeHTML(chosen.title)}</h2>${left.length ? '<button class="button secondary" id="weread-all">全部标为已处理</button>' : ''}</div>
      <p class="muted small">点句子里的词来查。存过词的划线会移到“已处理”。${chosen.other ? `另有 ${chosen.other} 条中文划线，没有列出。` : ''}</p>
      ${left.length ? `<div class="highlights">${left.map(highlightHTML).join('')}</div>` : `<div class="empty"><strong>${items.length ? '这本书的划线都处理完了' : '这本书没有英文划线'}</strong></div>`}
      ${done.length ? `<details class="fold"><summary>已处理<span class="muted">${done.length}</span></summary><div class="highlights">${done.map(highlightHTML).join('')}</div></details>` : ''}`);
    $('#weread-back').addEventListener('click', () => loadBooks().catch(failed));
    $('#weread-all')?.addEventListener('click', () => markDone(left.map(item => item.id), true).then(renderHighlights).then(() => toast('已全部标为已处理', {action: async () => { await markDone(left.map(item => item.id), false); renderHighlights(); }})).catch(failed));
  }
  async function markDone(ids, done) {
    await api('weread', {action: 'done', ids, undo: !done});
    for (const item of items) if (ids.includes(item.id)) { item.done = done; $(`[data-mark="${CSS.escape(item.id)}"]`)?.classList.toggle('done', done); }
  }
  function pickHighlight(event) {
    const button = event.target.closest('button'), article = event.target.closest('[data-mark]');
    if (!button || !article) return;
    const item = items.find(each => each.id === article.dataset.mark);
    if (button.dataset.done) return markDone([item.id], button.dataset.done === '1').then(renderHighlights).catch(failed);
    const at = Number(button.dataset.at), end = at + Number(button.dataset.length);
    const sentence = P.sentenceAt(item.text, at, end), word = item.text.slice(at, end), alone = P.words(sentence.text) <= P.words(word);
    const range = document.createRange();
    range.selectNodeContents(button.classList.contains('token') ? button : article.querySelector('p'));
    if (globalThis.Highlight) CSS.highlights.set('leaf-word', new Highlight(range));
    card.show({word, sentence: alone ? '' : sentence.text, at: sentence, source: [chosen.title, item.chapter].filter(Boolean).join(' · ').slice(0, 200), mark: item.id}, [...range.getClientRects()].find(rect => rect.width > 0) || range.getBoundingClientRect());
  }

  function start() {
    const run = work => event => Promise.resolve(work(event)).catch(failed);
    $('#add-book').addEventListener('click', () => $('#book-file').click());
    $('#book-file').addEventListener('change', run(event => { const files = [...event.target.files]; event.target.value = ''; return addBooks(files); }));
    $('#add-text').addEventListener('click', openAdd); $('#add-form').addEventListener('submit', addText);
    $$('#shelf-tabs [data-shelf]').forEach(b => b.addEventListener('click', run(() => showTab(b.dataset.shelf))));
    $('#view-read').addEventListener('click', run(async event => {
      const opened = event.target.closest('[data-book]'), removed = event.target.closest('[data-book-remove]');
      if (event.target.closest('#welcome-add')) return $('#book-file').click();
      if (event.target.closest('#welcome-try')) return trySample();
      if (event.target.closest('#met-pick')) return Reader.open($('#met-pick').dataset.met, null, 'words');
      if (opened) return Reader.open(opened.dataset.book);
      if (removed) {
        const book = books.find(each => each.id === removed.dataset.bookRemove);
        if (await confirmAction(`移除《${book.title}》？`, '只删除 Leaf 里的这份副本。你电脑上原来的文件、生词本里的词都不受影响；划线会留在“我的划线”里，以后再添加同一个文件，还能点回原文。', '移除', true)) render(await api('book-delete', {id: book.id}));
      }
    }));
    $('#marks-panel').addEventListener('click', run(markedAction));
    $('#marks-panel').addEventListener('input', drawMarks);
    $('#weread-panel').addEventListener('click', pickHighlight);
    // Files can be dropped anywhere in the window.
    let depth = 0;
    const carries = event => [...event.dataTransfer?.types || []].includes('Files');
    addEventListener('dragenter', event => { if (carries(event)) { depth++; $('#drop-hint').hidden = false; } });
    addEventListener('dragleave', event => { if (carries(event) && --depth <= 0) { depth = 0; $('#drop-hint').hidden = true; } });
    addEventListener('dragover', event => { if (carries(event)) event.preventDefault(); });
    addEventListener('drop', event => { if (!carries(event)) return; event.preventDefault(); depth = 0; $('#drop-hint').hidden = true; const files = [...event.dataTransfer.files]; run(async () => { if (Reader.isOpen) Reader.close(); if (currentView !== 'read') await navigate('read'); await addBooks(files); })(); });
    document.addEventListener('mousedown', event => { if (event.target !== card.host) card.close(); }, true);
    window.addEventListener('keydown', event => { if (card.open && !inField() && card.key(event)) { event.preventDefault(); event.stopImmediatePropagation(); } }, true);
    window.addEventListener('resize', () => card.redraw());
    addEventListener('hashchange', () => card.close());
  }
  return {start, open};
})();
