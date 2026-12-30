'use strict';

class StudyClock {
  constructor(now = () => performance.now()) {
    this.now = now;
    this.stage = 'recall_ms';
    this.totals = {recall_ms:0, feedback_ms:0, copy_ms:0};
    this.started = document.hidden ? null : this.now();
  }
  pause() {
    if (this.started === null) return;
    this.totals[this.stage] += Math.min(60000, Math.max(0, this.now() - this.started));
    this.started = null;
  }
  resume(stage = this.stage) {
    this.pause();
    this.stage = stage;
    if (!document.hidden) this.started = this.now();
  }
  values() {
    this.pause();
    return Object.fromEntries(Object.entries(this.totals).map(([stage, value]) => [stage, Math.round(value)]));
  }
}

function questionBody(card) {
  return {question_id:card.question_id, state_version:card.state_version, collection_epoch:card.collection_epoch};
}

// The last answer stays in reach above the card, named, so a mistaken rating is easy to spot and take back.
function setLastRated(receipt) {
  lastRated = receipt;
  const button = $('#undo-review');
  button.hidden = !receipt;
  if (!receipt) return;
  const rated = RATINGS.find(([n]) => n === receipt.rating);
  const done = rated ? rated[1] : receipt.outcome === 'skipped' ? '已放下' : '拼写';
  button.innerHTML = `撤销上一个 · <strong lang="en">${escapeHTML(receipt.word)}</strong> · ${done}`;
}

function gistHTML(gist) {
  return gist ? `<p class="gist"><span class="sr-only">一句话释义：</span>${escapeHTML(gist)}</p>` : '';
}

async function loadReview({focus = null, manual = false} = {}) {
  stopSpeech();
  clearTimeout(waitTimer);
  review.clock?.pause();
  const request = reviewRequest.start();
  review = {card:null, shown:false, busy:false, loading:true};
  const box = $('#review-content');
  if (!box.firstElementChild) box.innerHTML = '<div class="skeleton tall"><span></span><span></span><span></span></div>';
  try {
    await api('day-plan', {});
    if (!request.current()) return;
    const params = new URLSearchParams({protocol:'2'});
    if (focus) params.set('focus', focus);
    if (manual) params.set('manual', '1');
    const {card, stats} = await api('review?' + params, undefined, request.signal);
    if (!request.current()) return;
    const complete = {...statsData, ...stats};
    // The quick answer has no week; today's bar follows the goal, which counts the same words.
    if (complete.week && complete.today in complete.week) complete.week = {...complete.week, [complete.today]: complete.goal.done};
    renderStats(complete);
    review = {card, shown:false, busy:false, loading:false, clock:card ? new StudyClock() : null};
    if (card) {
      renderReviewCard(card);
      if (card.mode === 'recognize') {
        review.exposure = api('study-exposure', questionBody(card)).catch(error => {
          toast(error.message, true);
          return false;
        });
      }
    } else {
      renderReviewDone(complete);
    }
    // History and forecasts are separate from the quick next-card response.
    if (!statsData.week) refreshStats({force: true}).catch(() => {});        // one asked for earlier would come too late to count
    else if (!card || $('#review-overview').open) refreshStats().catch(() => {});
  } catch (error) {
    if (request.current() && error.name !== 'AbortError') {
      box.innerHTML = `<div class="notice"><p>${escapeHTML(error.message)}</p><button class="button secondary" id="retry-review">重新加载</button></div>`;
    }
  } finally { if (request.current()) review.loading = false; }
}

function renderReviewCard(card) {
  const cloze = card.cloze;
  const tag = cloze ? (card.repeat ? '拼写练习' : '独立拼写检查') : (card.repeat ? '词义补练' : '回忆词义');
  const target = card.target ? `回忆选定用法${card.target.pos ? '（' + escapeHTML(card.target.pos) + '）' : ''}。` : '回忆这个词的核心意思。';
  let prompt;
  if (cloze) {
    let placed = false;
    const sentence = cloze.segments.map(segment => {
      if (!segment.blank) return escapeHTML(segment.text);
      if (placed) return '<span class="blank">_____</span>';
      placed = true;
      return `<input class="cloze-input" id="cloze-input" autocomplete="off" spellcheck="false" autocapitalize="off"
        aria-label="填入单词" maxlength="160" size="${Math.min(20, Math.max(5, cloze.letters+2))}" placeholder="${escapeHTML(cloze.placeholder)}">`;
    }).join('');
    prompt = `<p class="cloze-meaning"><span class="label">意思</span> <span>${senseLinesHTML(cloze.hint)}</span></p>
        ${gistHTML(cloze.gist)}
        <div class="cloze-tools">${questionSpeechControls()}<span class="muted small">可以先听读音 <kbd>${KEY_ALT}</kbd>+<kbd>P</kbd></span></div>
        <p class="cloze-sentence" lang="en">${sentence}</p>
        ${cloze.alone ? `<p class="muted small">${cloze.letters} 个字母 · 已给首字母</p>` : ''}
        <div id="cloze-feedback" aria-live="polite"></div>
        <div class="button-row" id="cloze-actions"><button class="button primary" id="cloze-check">检查 <kbd>↵</kbd></button>
        <button class="button secondary" id="cloze-hint">提示一个字母</button><button class="link-button" id="cloze-giveup">想不起来</button></div>`;
  } else {
    prompt = `${wordHeaderHTML(card.word, card.phonetic, '')}<p class="prompt">${target}</p>
        ${card.target_needs_review ? '<p class="muted small">原目标义项已变化，当前练习核心意思。可在生词本重新选择。</p>' : ''}
        <button class="button primary" id="reveal">翻开答案 <kbd>空格</kbd></button>`;
  }
  $('#review-content').innerHTML = `<article class="review-card surface" data-mode="${card.mode}">
    <div class="review-top"><span class="mode-tag">${tag}</span></div><div class="review-prompt">${prompt}</div>
    <div id="review-answer" class="review-answer" tabindex="-1" hidden></div>
    <div class="button-row" id="study-disposition"><button class="link-button" id="study-defer">今天先放下</button>
    <button class="link-button" id="study-report">题目不合适</button></div></article>
    <div id="rating-dock" class="rating-dock" hidden><div class="rating-buttons">
    ${RATINGS.map(([n, label, help]) => `<button class="rate r${n}" data-rating="${n}"><kbd>${n}</kbd><strong>${label}</strong><small>${help}</small></button>`).join('')}</div>
    <p class="muted small rating-tip">按翻开答案之前的回忆评分。</p></div>`;
  (cloze ? $('#cloze-input') : $('#reveal'))?.focus({preventScroll:true});
}

function revealAnswer() {
  const card = review.card;
  if (!card || card.mode !== 'recognize' || review.shown) return;
  review.shown = true;
  review.clock.resume('feedback_ms');
  const section = $('#review-answer');
  section.innerHTML = (card.target ? `<p><strong>选定用法</strong> · ${escapeHTML(card.target.text)}</p>` : '') +
    explanationHTML(card.explanation, false, 'review', card.word) +
    '<form class="own-sentence" id="own-sentence"><label for="own-sentence-text">记录一个例句</label><div class="inline-field"><input id="own-sentence-text" maxlength="500" lang="en"><button class="button secondary" type="submit">保存</button></div></form>';
  section.hidden = false;
  bindFolds(section);
  if (document.activeElement === $('#reveal')) section.focus({preventScroll:true});      // Tab goes on into the answer
  $('#reveal').remove();
  $('#rating-dock').hidden = false;
  // Hear the word with its meaning. A device without a voice stays quiet; a sound already playing goes on.
  const speaker = $('#review-content .speech-button:not(.speech-slow)');
  if (speaker && speechButton !== speaker && speechInfo?.available !== false) speakWord(card.word, false, speaker);
}

async function studySubmit(action, values = {}) {
  const session = review, card = session.card;
  if (!card || session.busy || session.saved || anyDialogOpen()) return;
  session.busy = true;
  const controls = $$('#review-content button');
  controls.forEach(button => { button.disabled = true; });
  const signature = JSON.stringify({action, ...values});
  if (session.pending?.signature !== signature) {
    session.pending = {signature, body:{...questionBody(card), ...session.clock.values(),
      request_uuid:crypto.randomUUID(), action, ...values}};
  }
  try {
    // Finish recording the rendering event before a rating can commit.
    if (session.exposure) await session.exposure;
    const receipt = await api('study-answer', session.pending.body);
    if (receipt.retry) {
      // A near miss: one more look before it counts, nothing recorded yet.
      session.secondLook = true;
      session.pending = null;
      session.clock.resume();
      if (review === session) {
        $('#cloze-feedback').innerHTML = '<p class="verdict near">差一点，有个字母不对，再看一眼</p>';
        const input = $('#cloze-input');
        input.classList.add('near');
        input.focus({preventScroll:true});
        input.setSelectionRange(input.value.length, input.value.length);
      }
      return;
    }
    setLastRated({...receipt, word:card.word || receipt.answer || '拼写题'});
    session.saved = true;
    if (currentView !== 'review' || review !== session) return;
    if (card.mode === 'cloze' && action === 'answer') {
      const input = $('#cloze-input');
      input.readOnly = true;
      input.classList.remove('near');
      input.classList.add(spellingTone(receipt.outcome));
      $('#cloze-actions').hidden = true;
      $('#study-disposition').hidden = true;
      session.answer = receipt.answer;
      $('#cloze-feedback').innerHTML = spellingFeedbackHTML(receipt, session.typed);
      const gist = $('.cloze-meaning + .gist');   // now with the words that would have given the answer away
      if (gist && receipt.gist) gist.outerHTML = gistHTML(receipt.gist);
      ($('#retype-input') || $('#study-next')).focus({preventScroll:true});
      const speaker = $('#cloze-feedback .speech-button:not(.speech-slow)');
      if (speaker) speakWord(receipt.answer, false, speaker);
      session.clock.resume('feedback_ms');
    } else {
      if (action !== 'answer') toast(action === 'report' ? '题目已标记，留待下次' : '已放到下一学习日');
      await loadReview();
    }
  } catch (error) {
    toast(error.message, true);
    if (error.status === 409 && currentView === 'review' && review === session) {
      const typed = $('#cloze-input')?.value;
      await loadReview({focus:card.id});
      if (typed && review.card?.id === card.id && $('#cloze-input')) $('#cloze-input').value = typed;
    } else {
      session.clock.resume();
    }
  } finally {
    session.busy = false;
    if (!session.saved) controls.forEach(button => { button.disabled = false; });
  }
}

function submitRating(rating) {
  if (review.card?.mode !== 'recognize' || !review.shown) return;
  return studySubmit('answer', {recall_rating:Number(rating)});
}

const SPELLING_PASS = ['exact', 'variant', 'corrected'];
function spellingTone(outcome) {
  return SPELLING_PASS.includes(outcome) ? 'ok' : ['typo', 'inflection'].includes(outcome) ? 'near' : 'bad';
}

function spellingFeedbackHTML(receipt, typed) {
  const pass = SPELLING_PASS.includes(receipt.outcome);
  const labels = {exact:'拼对了', variant:'正确的拼写变体', corrected:'改对了', inflection:'词是对的，这里要用另一个词形',
    typo:'差一点', hint:'用了提示', wrong:typed ? '没拼对' : '答案是'};
  let compare = '';
  if (!pass && typed) {
    const diff = Study.letterDiff(typed, receipt.answer);
    const row = (items, miss) => items.map(item => `<span class="${item.ok ? 'ok' : miss}">${escapeHTML(item.char)}</span>`).join('');
    compare = `<div class="letter-diff" lang="en"><div><span class="label">你写的</span><span class="letters">${row(diff.typed, 'bad')}</span></div>
      <div><span class="label">正确</span><span class="letters">${row(diff.expected, 'miss')}</span></div></div>`;
  }
  const possible = receipt.synonym === 'possible' ? '<p class="muted small">你输入的词可能意思相近；如果也成立，点“答案也成立”。</p>' : '';
  const again = receipt.again ? '<p class="muted small">过几个词之后会再拼一次。</p>' : '';
  const retype = pass ? '' : `<label class="retype"><span class="muted small">盖住答案再写一遍（可跳过，回车继续）</span>
      <input class="cloze-input retype-input" id="retype-input" autocomplete="off" spellcheck="false" autocapitalize="off" aria-label="再写一遍" maxlength="160"></label>`;
  const report = ['exact', 'corrected'].includes(receipt.outcome) ? '' : '<button class="link-button" id="study-report-feedback">答案也成立</button>';
  return `<p class="verdict ${spellingTone(receipt.outcome)}">${labels[receipt.outcome] || '参考答案'}</p>
    <div class="spell-answer"><strong lang="en">${escapeHTML(receipt.answer)}</strong>${pronunciationControls(receipt.answer)}</div>
    ${compare}${possible}${again}${retype}
    <div class="button-row"><button class="button primary" id="study-next">下一词 <kbd>↵</kbd></button>${report}</div>`;
}

function checkCloze(giveUp = false) {
  if (review.card?.mode !== 'cloze' || review.saved) return;
  const field = $('#cloze-input');
  if (!giveUp && !field.value.trim()) { field.focus(); return; }
  const typed = giveUp ? '' : field.value.trim();
  review.typed = typed;
  // The first try asks for one more look on a near miss; the second try is graded as it stands.
  return studySubmit('answer', {typed_answer:typed, ...(giveUp || review.secondLook ? {} : {second_look:true})});
}

// Optional: write the word again with the answer covered. Right goes on, wrong shows the answer again.
function checkRetype() {
  const field = $('#retype-input'), box = $('#cloze-feedback');
  if (!field || !review.saved) return;
  if (!field.value.trim()) return finishSpelling();
  box.classList.remove('retyping');
  if (Study.clean(field.value) === Study.clean(review.answer)) {
    field.classList.remove('bad');
    field.classList.add('ok');
    field.readOnly = true;
    setTimeout(finishSpelling, 450);
  } else {
    field.classList.add('bad');
    field.select();
  }
}

function playReviewAudio() {
  ($('#cloze-feedback .speech-button:not(.speech-slow)') || $('#review-content .speech-button:not(.speech-slow)'))?.click();
}

document.addEventListener('keydown', event => {
  if (event.target.id === 'extra-count' && event.key === 'Enter' && !event.repeat && !composing(event)) $('[data-extra-new]')?.click();
});
document.addEventListener('change', event => {
  if (event.target.id === 'extra-count') setExtraCount(event.target.value);
});
document.addEventListener('input', event => {
  if (event.target.id === 'extra-count') setExtraCount(event.target.value, true);
  if (event.target.id === 'cloze-input') event.target.classList.remove('near');
  if (event.target.id === 'retype-input') {
    event.target.classList.remove('bad', 'ok');
    $('#cloze-feedback')?.classList.toggle('retyping', Boolean(event.target.value));
  }
});

async function useHint() {
  const session = review;
  if (session.card?.mode !== 'cloze' || session.busy || session.saved || session.hintBusy) return;
  session.hintBusy = true;
  try {
    const result = await api('study-hint', questionBody(session.card));
    if (session === review) $('#cloze-input').placeholder = result.placeholder;
  } finally { session.hintBusy = false; }
}

async function finishSpelling() {
  if (!review.saved || review.busy) return;
  review.busy = true;
  try { await api('study-timing', {...lastRated,...review.clock.values()}); } catch {}
  await loadReview();
}

async function undoLastRating() {
  if (!lastRated || undoBusy || review.busy || review.loading) return;
  undoBusy = true;
  const target = lastRated;
  try {
    await api('study-undo', target);
    setLastRated(null);
    if (currentView !== 'review') await navigate('review', {focus:target.card_id});
    else await loadReview({focus:target.card_id});
    toast('已撤销最近一次练习');
  } catch (error) {
    if (error.status === 409) setLastRated(null);
    throw error;
  } finally { undoBusy = false; }
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) review.clock?.pause();
  else if (currentView === 'review') review.clock?.resume();
});

for (const event of ['keydown','pointerdown','focusin']) {
  document.addEventListener(event, input => {
    const clock = review.clock;
    if (clock && currentView === 'review') {
      if (anyDialogOpen()) clock.pause();
      else clock.resume(review.saved ? (input.target.id === 'retype-input' ? 'copy_ms' : 'feedback_ms') : clock.stage);
    }
  });
}

function scheduleIdleReview(stats) {
  clearTimeout(waitTimer);
  waitTimer = setTimeout(() => {
    if (currentView !== 'review' || review.card || review.loading || review.busy) return;
    if (document.hidden || anyDialogOpen() || extraBusy || undoBusy || document.activeElement?.id === 'extra-count') { scheduleIdleReview(stats); return; }
    loadReview();
  }, Study.nextRefreshDelay(stats));
}
function renderReviewDone(stats) {
  const q = stats.queue, g = stats.goal, plan = Study.reviewPlan(stats, wantedExtra());
  const ready = plan.ready > 0;
  const pending = !plan.held && (q.deferred_words || 0) + (q.blocked_spelling_words || 0) - (q.looked_up_words || 0) > 0;
  const action = !stats.total ? '<button class="button primary" data-view="lookup">去查词</button>'
    : !stats.active ? '<button class="button primary" data-view="library">查看生词本</button>'
    : ready ? '<button class="button primary" id="retry-review">继续学习</button>'
    : plan.batch ? `<div class="stepper extra-stepper"><button class="icon-button" data-extra-by="-5" aria-label="少加 5 个">−</button><input id="extra-count" type="number" min="1" max="${plan.available}" step="1" value="${plan.batch}" aria-label="${plan.held ? '要再复习的词数' : '要加学的新词数'}"><button class="icon-button" data-extra-by="5" aria-label="多加 5 个">＋</button></div>
      <button class="button primary continue-learning" data-extra-new="${plan.batch}">${icon('plus')}<span>${Study.extraLabel(q, plan.batch)}</span></button>`
    : '<button class="button primary" data-view="read">去读书</button>';
  const tomorrow = Object.values(stats.forecast || {})[0] || 0;
  const next = !ready && stats.active ? (tomorrow ? `明天约有 ${tomorrow} 个词到期。` : q.next_due ? `下一次复习：${dateLabel(q.next_due)}。` : '') : '';
  $('#review-content').innerHTML = `<div class="done">
    <h2>${!ready && pending ? '当前可做任务已结束' : plan.title}</h2><p class="muted done-description">${!ready && pending ? '还有词留待后续巩固。' : plan.description}${!ready && q.looked_up_words ? `<br>今天查过 ${q.looked_up_words} 个到期的词，刚看过答案不算数，留到明天再考。` : ''}</p>
    ${stats.total ? `<div class="done-progress"><strong>${g.done}</strong><span>个词今天已学<span class="muted small">每日目标 ${g.target} 个 · 最低 ${g.minimum} 个</span></span>${g.met_goal ? '<span class="pill ok">目标达成</span>' : ''}</div>` : ''}
    <div class="done-actions">${action}${q.manual_tasks ? '<button class="button secondary" id="practice-one">再练一个</button>' : ''}${stats.total && stats.active && (plan.batch || ready) ? '<button class="button ghost" data-view="read">去读书</button>' : ''}</div>
    ${plan.batch && stats.active ? `<p class="muted small" id="extra-cost">${Study.extraCost(q, plan.batch)}</p>
      <p class="muted small">${plan.held ? '等得最久的先来' : `还有 ${q.new_total} 个未学新词，从最常用的开始加`} · 一次最多 ${plan.available} 个</p>` : ''}
    ${next ? `<div class="next-review">${icon('clock')}<span>${next}</span></div>` : ''}
  </div>`;
  scheduleIdleReview(stats);
}
function wantedExtra() {
  try { return Number(localStorage.getItem('leaf-extra-new')) || 10; } catch { return 10; }
}
// Clamp the chosen number, remember it, and keep the button saying what it will do.
function setExtraCount(value, typing = false) {
  const field = $('#extra-count'), button = $('[data-extra-new]');
  if (!field || !button || extraBusy) return;
  const count = Study.extraCount(value, Number(field.max));
  if (!typing) field.value = count;
  button.dataset.extraNew = count;
  button.querySelector('span').textContent = Study.extraLabel(statsData.queue, count);
  $('#extra-cost').textContent = Study.extraCost(statsData.queue, count);
  try { localStorage.setItem('leaf-extra-new', count); } catch {}
}
async function continueLearning(count) {
  if (extraBusy || review.busy || review.loading) return;
  extraBusy = true;
  const session = review;
  clearTimeout(waitTimer);
  if (!extraRequest || extraRequest.day !== statsData.today || extraRequest.count !== count) {
    extraRequest = {count, day:statsData.today, held:Boolean(statsData.queue.held_words), request_id:crypto.randomUUID()};
  }
  $$('[data-extra-new]').forEach(button => { button.disabled = true; });
  try {
    const data = await api('study-extra-new', extraRequest);
    extraRequest = null;
    renderStats(data);
    if (currentView === 'review' && review === session) await loadReview();
  } catch (error) {
    if (error.status === 409) {
      extraRequest = null;
      if (currentView === 'review' && review === session) await loadReview();
    }
    throw error;
  } finally {
    extraBusy = false;
    $$('[data-extra-new]').forEach(button => { button.disabled = false; });
    if (currentView === 'review' && !review.card && !review.loading) scheduleIdleReview(statsData);
  }
}
