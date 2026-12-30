'use strict';
// The small window the global hotkey opens: a word gets its card, a sentence shows its words to pick from.
(() => {
  const $ = selector => document.querySelector(selector), P = LeafPassage;
  const token = $('meta[name="leaf-token"]').content, api = LeafRequests.createClient(token);
  const inMenu = new URLSearchParams(location.search).get('in') === 'menu';      // under the icon in a Mac's menu bar (menubar.py)
  let source = '', sentence = '', seen = null, player = null, current = null;
  try { const theme = localStorage.getItem('leaf-theme'); if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme; } catch {}

  async function speak(word) {
    let accent = 'en-US';
    try { accent = localStorage.getItem('leaf-speech-accent') || accent; } catch {}
    const response = await fetch('/api/speech', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Leaf-Token': token}, body: JSON.stringify({word, accent, slow: false})});
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || '读音暂时无法播放。');
    player?.pause();
    player = new Audio(URL.createObjectURL(await response.blob()));
    player.onended = () => URL.revokeObjectURL(player.src);
    await player.play();
  }
  const card = LeafCard.create({
    call: (name, data) => api('capture-' + name, data), speak: word => speak(word).then(() => { $('#hint').textContent = ''; }, error => { if (error.name !== 'AbortError') $('#hint').textContent = /[一-鿿]/.test(error.message) ? error.message : '读音未能播放，请检查声音输出后重试。'; }),
    place: 'plain', parent: $('#card'), theme: () => document.documentElement.dataset.theme || null,
  });

  function look(word, at = null) {
    word = P.clean(word);
    if (!word) return;
    current = word;
    $('#hint').textContent = ''; $('#word').value = word; $('#more').hidden = Boolean(sentence);
    card.show({word, sentence: at?.text || '', at, source});
    document.activeElement?.blur?.();           // so that S and P reach the card
  }
  function passage(text) {
    sentence = text;
    $('#passage').hidden = false; $('#more').hidden = true;
    $('#words').replaceChildren(...P.tokens(text).map(part => {
      const node = document.createElement(part.word ? 'button' : 'span');
      node.textContent = part.text;
      if (part.word) {
        node.type = 'button'; node.className = 'token';
        node.addEventListener('click', () => {
          document.querySelectorAll('.token.on').forEach(other => other.classList.remove('on'));
          node.classList.add('on');
          look(part.text, P.sentenceAt(text, part.at, part.at + part.text.length));
        });
      }
      return node;
    }));
  }
  function take(item) {
    source = item.source; sentence = '';
    card.close(); $('#passage').hidden = true; $('#more').hidden = true; $('#more').open = false; $('#sentence').value = ''; $('#word').value = '';
    if (!item.text) {
      $('#hint').textContent = '没有取到选中的文字。先在别的软件里选中一个词或一句话，再按快捷键；也可以直接在上面输入。';
      $('#word').focus();
    } else if (P.isPhrase(item.text)) look(item.text);
    else if (P.words(item.text)) { passage(item.text); $('#hint').textContent = ''; }
    else { $('#hint').textContent = '选中的文字里没有英文单词。'; $('#word').focus(); }
  }

  $('#ask').addEventListener('submit', event => { event.preventDefault(); look($('#word').value); });
  $('#sentence').addEventListener('input', event => {
    const text = P.clean(event.target.value), at = text.toLowerCase().indexOf(String(current).toLowerCase());
    if (P.words(text) < 2) return;
    // The word may appear in another form (possessions): then the whole text is kept as the sentence.
    card.show({word: current, source, sentence: at >= 0 ? P.sentenceAt(text, at, at + current.length).text : text.slice(0, 420), at: at >= 0 ? P.sentenceAt(text, at, at + current.length) : null});
  });
  addEventListener('keydown', event => {
    const typing = ['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName);
    if (event.isComposing || event.keyCode === 229) return;      // an input method's own Enter or Esc
    if (event.key === 'Escape') { window.close(); return; }
    if (!typing && card.key(event)) event.preventDefault();
  });

  // Under the icon there is no hotkey to wait for. The window is only hidden when it closes: opened again, it is ready for the next word.
  const ready = () => { if (!document.hidden) { $('#word').focus(); $('#word').select(); } };
  if (inMenu) { document.addEventListener('visibilitychange', ready); addEventListener('focus', ready); ready(); }
  // Wait for the next press of the hotkey while this window stays open.
  else (async () => {
    let failures = 0;
    while (failures < 5) {
      try {
        const item = await api('capture-next', seen === null ? {} : {after: seen});
        failures = 0;
        if (item.id !== seen) { seen = item.id; take(item); }
      } catch (error) {
        if (error.status === 403) return location.reload();   // Leaf was restarted
        failures++;
        await new Promise(resolve => setTimeout(resolve, 1500));
      }
    }
    $('#hint').textContent = 'Leaf 已经退出。重新打开 Leaf 后，再按快捷键。';
  })();
})();
