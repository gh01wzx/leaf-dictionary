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

async function loadReview({focus = null, manual = false} = {}) {
  stopSpeech();
  clearTimeout(waitTimer);
  review.clock?.pause();
  const request = reviewRequest.start();
  review = {card:null, shown:false, busy:false, loading:true};
  const box = $('#review-content');
  if (!box.firstElementChild) box.innerHTML = '<div class="skeleton glass tall"><span></span><span></span><span></span></div>';
  try {
    await api('day-plan', {});
    if (!request.current()) return;
    const params = new URLSearchParams({protocol:'2'});
    if (focus) params.set('focus', focus);
    if (manual) params.set('manual', '1');
    const {card, stats} = await api('review?' + params, undefined, request.signal);
    if (!request.current()) return;
    const complete = {...statsData, ...stats};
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
    if (!card || $('#review-overview').open || !statsData.week) refreshStats().catch(() => {});
  } catch (error) {
    if (request.current() && error.name !== 'AbortError') {
      box.innerHTML = `<div class="notice glass"><p>${escapeHTML(error.message)}</p><button class="button secondary" id="retry-review">重新加载</button></div>`;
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
  $('#review-content').innerHTML = `<article class="review-card glass strong" data-mode="${card.mode}">
    <div class="review-top"><span class="mode-tag">${tag}</span></div><div class="review-prompt">${prompt}</div>
    <div id="review-answer" class="review-answer" hidden></div>
    <div class="button-row" id="study-disposition"><button class="link-button" id="study-defer">今天先放下</button>
    <button class="link-button" id="study-report">题目不合适</button></div></article>
    <div id="rating-dock" class="rating-dock glass strong" hidden><div class="rating-buttons">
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
  $('#reveal').remove();
  $('#rating-dock').hidden = false;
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
    lastRated = {...receipt, word:card.word};
    $('#undo-review').hidden = false;
    session.saved = true;
    if (currentView !== 'review' || review !== session) return;
    if (card.mode === 'cloze' && action === 'answer') {
      const input = $('#cloze-input');
      input.readOnly = true;
      $('#cloze-actions').hidden = true;
      $('#study-disposition').hidden = true;
      const labels = {exact:'拼对了', variant:'正确拼写变体', inflection:'词是对的，检查这里需要的词形',
        typo:'拼写差一点', hint:'使用了额外提示', wrong:'参考答案'};
      const possible = receipt.synonym === 'possible' ? '<p class="muted small">你输入的词可能意思相近。</p>' : '';
      $('#cloze-feedback').innerHTML = `<p class="verdict">${labels[receipt.outcome]} · <strong>${escapeHTML(receipt.answer)}</strong></p>${possible}
        <details><summary>可选：照着写一遍</summary><input class="cloze-input" aria-label="抄写" spellcheck="false"></details>
        <div class="button-row"><button class="button primary" id="study-next">下一词 <kbd>↵</kbd></button>
        ${receipt.outcome === 'exact' ? '' : '<button class="link-button" id="study-report-feedback">答案也成立</button>'}</div>`;
      $('#study-next').focus({preventScroll:true});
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

function checkCloze(giveUp = false) {
  if (review.card?.mode !== 'cloze') return;
  const field = $('#cloze-input');
  if (!giveUp && !field.value.trim()) { field.focus(); return; }
  return studySubmit('answer', {typed_answer:giveUp ? '' : field.value.trim()});
}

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
    lastRated = null;
    $('#undo-review').hidden = true;
    if (currentView !== 'review') await navigate('review', {focus:target.card_id});
    else await loadReview({focus:target.card_id});
    toast('已撤销最近一次练习');
  } catch (error) {
    if (error.status === 409) { lastRated = null; $('#undo-review').hidden = true; }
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
      else clock.resume(review.saved ? (input.target.matches?.('.cloze-feedback details input, #cloze-feedback details input')
        ? 'copy_ms' : 'feedback_ms') : clock.stage);
    }
  });
}

function scheduleIdleReview(stats) {
  clearTimeout(waitTimer);
  waitTimer = setTimeout(() => {
    if (currentView !== 'review' || review.card || review.loading || review.busy) return;
    if (document.hidden || anyDialogOpen() || extraBusy || undoBusy) { scheduleIdleReview(stats); return; }
    loadReview();
  }, Study.nextRefreshDelay(stats));
}
function renderReviewDone(stats) {
  const q = stats.queue, g = stats.goal, plan = Study.reviewPlan(stats);
  const ready = plan.ready > 0;
  const pending = (q.deferred_words || 0) + (q.blocked_spelling_words || 0);
  const action = !stats.total ? '<button class="button primary" data-view="lookup">去查词</button>'
    : !stats.active ? '<button class="button primary" data-view="library">查看生词本</button>'
    : ready ? '<button class="button primary" id="retry-review">继续学习</button>'
    : plan.batch ? `<button class="button primary continue-learning" data-extra-new="${plan.batch}">${icon('plus')}再学 ${plan.batch} 个新词</button>`
    : '<button class="button primary" data-view="lookup">继续阅读</button>';
  const tomorrow = Object.values(stats.forecast || {})[0] || 0;
  const next = !ready && stats.active ? (tomorrow ? `明天约有 ${tomorrow} 个词到期。` : q.next_due ? `下一次复习：${dateLabel(q.next_due)}。` : '') : '';
  $('#review-content').innerHTML = `<div class="done glass strong">
    <div class="done-icon ${g.met_goal ? 'ok' : ''}">${icon(g.met_goal ? 'check' : q.next_due ? 'clock' : 'leaf')}</div>
    <h2>${!ready && pending ? '当前可做任务已结束' : plan.title}</h2><p class="muted done-description">${!ready && pending ? '还有词留待后续巩固。' : plan.description}</p>
    ${stats.total ? `<div class="done-progress"><strong>${g.done}</strong><span>个词今天已学<span class="muted small">每日目标 ${g.target} 个 · 最低 ${g.minimum} 个</span></span>${g.met_goal ? '<span class="pill ok">目标达成</span>' : ''}</div>` : ''}
    <div class="done-actions">${action}${q.manual_tasks ? '<button class="button secondary" id="practice-one">再练一个</button>' : ''}${stats.total && stats.active && (plan.batch || ready) ? '<button class="button ghost" data-view="lookup">回到阅读</button>' : ''}</div>
    ${plan.batch && stats.active ? `<p class="muted small">还有 ${q.new_total} 个未学新词 · 每轮学完可继续添加</p>` : ''}
    ${next ? `<div class="next-review">${icon('clock')}<span>${next}</span></div>` : ''}
  </div>`;
  scheduleIdleReview(stats);
}
async function continueLearning(count) {
  if (extraBusy || review.busy || review.loading) return;
  extraBusy = true;
  const session = review;
  clearTimeout(waitTimer);
  if (!extraRequest || extraRequest.day !== statsData.today || extraRequest.count !== count) {
    extraRequest = {count, day:statsData.today, request_id:crypto.randomUUID()};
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
