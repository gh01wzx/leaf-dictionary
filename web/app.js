'use strict';
const $ = selector => document.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// Core definitions put each sense on its own line; compact lists show them on one line.
// A line starting with 【常用】 is a common sense; those come first and stand out, the others follow under a small label.
const COMMON_MARK = '【常用】';
const oneLine = value => String(value ?? '').split(/\n+/).map(part => part.trim().replace(COMMON_MARK, '')).filter(Boolean).join(' ｜ ');
const senseLines = value => String(value ?? '').split(/\n+/).map(part => part.trim()).filter(Boolean).map(line => {
  const common = line.startsWith(COMMON_MARK), text = common ? line.slice(COMMON_MARK.length) : line;
  const [, pos, meaning] = text.match(/^([^：（）\s]{2,4})：(.+)$/) || [null, '', text];
  return {common, pos, meaning};
});
function senseLinesHTML(value) {
  const lines = senseLines(value), marked = lines.some(line => line.common);
  if (!marked && !lines.every(line => line.pos)) return escapeHTML(value);      // the owner's own words, as written
  return lines.map((line, i) => `${marked && !line.common && (!i || lines[i - 1].common) ? '<span class="sense-more">其他意思</span>' : ''}<span class="sense-line${line.common || !marked ? ' common' : ''}">${line.pos ? `<span class="sense-pos">${escapeHTML(line.pos)}<span class="sr-only">：</span></span>` : ''}<span>${meaningHTML(line.meaning)}</span></span>`).join('');
}
// The same on one line, for lists.
const oneLineHTML = value => senseLines(value).map(line => `${line.pos ? `<i>${escapeHTML(line.pos)}</i>` : ''}${meaningHTML(line.meaning)}`).join('<i class="bar-between">｜</i>');
// The Chinese is what is remembered: the English patterns in brackets behind it step back.
const meaningHTML = value => escapeHTML(value).replace(/（[^（）]*[A-Za-z][^（）]*）/g, '<span class="pattern">$&</span>');
const icons = {
  translate:'<path d="M4 6h9M8.5 4v2c0 4-2 7-5 9"/><path d="M6 9c1 3 3 5 6 6"/><path d="m12 20 4.5-10L21 20m-7.4-3.4h5.8"/>',
  leaf:'<path d="M5 19c0-8 5-14 15-14 0 10-6 15-14 15"/><path d="M5 19c3-4 6-7 10-9"/>',
  search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/>',
  speaker:'<path d="m11 5-6 4H2v6h3l6 4V5Z"/><path d="M15 8.5a5 5 0 0 1 0 7m3-10a9 9 0 0 1 0 13"/>',
  book:'<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5v-15Z"/><path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5"/>',
  reader:'<path d="M12 6.5C10 5 7 4.5 3.5 4.5v13.5c3.5 0 6.5.5 8.5 2 2-1.5 5-2 8.5-2V4.5C17 4.5 14 5 12 6.5Z"/><path d="M12 6.5V20"/>',
  cards:'<rect x="7" y="6" width="13" height="15" rx="2.5"/><path d="M4 17V5a2 2 0 0 1 2-2h10"/>',
  settings:'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
  close:'<path d="M6 6l12 12M18 6 6 18"/>',
  quote:'<path d="M7 7h4v4c0 3-1.5 5-4 6M14 7h4v4c0 3-1.5 5-4 6"/>',
  edit:'<path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/>',
  check:'<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  pause:'<path d="M9 5v14M15 5v14"/>',
  play:'<path d="m8 5 11 7-11 7V5Z"/>',
  trash:'<path d="M4 7h16M10 11v6m4-6v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  clock:'<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  spark:'<path d="M12 3v4m0 10v4M3 12h4m10 0h4M6 6l2.5 2.5m7 7L18 18M6 18l2.5-2.5m7-7L18 6"/>',
  back:'<path d="M15 5l-7 7 7 7"/>',
  left:'<path d="M15 5l-7 7 7 7"/>',
  right:'<path d="m9 5 7 7-7 7"/>',
  list:'<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4.5 6h.01M4.5 12h.01M4.5 18h.01" class="bold"/>',
  'mouse-left':'<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 3v7H6"/><path d="M12 3a6 6 0 0 0-6 6v1h6z" fill="currentColor"/>',
  'mouse-draw':'<rect x="7.5" y="4" width="9" height="14" rx="4.5"/><path d="M12 4a4.5 4.5 0 0 0-4.500 4.500V10H12z" fill="currentColor"/><path d="M4 21.500h16" class="bold"/>',
  note:'<path d="M5 4.500h14a1.500 1.500 0 0 1 1.500 1.500v9a1.500 1.500 0 0 1-1.500 1.500h-7L7.500 20v-3.500H5A1.500 1.500 0 0 1 3.500 15V6A1.500 1.500 0 0 1 5 4.500Z"/><path d="M8 9h8M8 12.500h5"/>',
  'mouse-right':'<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 3v7h6"/><path d="M12 3a6 6 0 0 1 6 6v1h-6z" fill="currentColor"/>',
  'mouse-drag':'<rect x="7.5" y="4" width="9" height="14" rx="4.5"/><path d="M12 4a4.5 4.5 0 0 1 4.5 4.5V10H12z" fill="currentColor"/><path d="M4 9.5 1.8 12 4 14.500M20 9.500l2.200 2.500L20 14.500"/>',
  panel:'<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M14.5 4.5v15"/>',
  link:'<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  copy:'<rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M4 15V6a2 2 0 0 1 2-2h9"/>',
  pen:'<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5Z"/>',
};
function icon(name) { return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">${icons[name] || ''}</svg>`; }
// Inline style attributes are blocked by the page's CSP; set sizes through the CSSOM.
function applySizes(root) {
  root.querySelectorAll('[data-h]').forEach(el => el.style.setProperty('--h', el.dataset.h + '%'));
  root.querySelectorAll('[data-w]').forEach(el => { el.style.width = el.dataset.w + '%'; });
  root.querySelectorAll('[data-b]').forEach(el => { el.style.bottom = el.dataset.b + '%'; });
}
// The same keys carry other names on a Mac.
const MAC = /Mac/.test(navigator.platform), KEY_MOD = MAC ? '⌘' : 'Ctrl', KEY_ALT = MAC ? '⌥' : 'Alt';
if (MAC) {
  $$('[data-mod]').forEach(el => { el.textContent = KEY_MOD; }); $$('[data-alt]').forEach(el => { el.textContent = KEY_ALT; });
  $$('[title*="Ctrl+"]').forEach(el => { el.title = el.title.replace('Ctrl+', KEY_MOD); });
}
/** The key belongs to an input method: Enter takes its letters over, Esc drops them. A Mac passes these keys on to the page, Windows does not. */
function composing(event) { return event.isComposing || event.keyCode === 229; }
function decorate(root = document) { root.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon); }); }

const token = $('meta[name="leaf-token"]').content;
const api = LeafRequests.createClient(token, undefined, () => expired());
const Study = LeafStudy;
const lookupRequest = new LeafRequests.LatestRequest();
const suggestRequest = new LeafRequests.LatestRequest();
const libraryRequest = new LeafRequests.LatestRequest();
const reviewRequest = new LeafRequests.LatestRequest();
const sheetRequest = new LeafRequests.LatestRequest();
const libraryPageSize = 40;
// Recall grades determine intervals. Daily progress counts each practised word once.
const RATINGS = [[1,'不记得','想不起来，或看了答案才想起'],[2,'费力想起','想了一会儿才想起，没有看答案'],[3,'记得','很快就想起意思']];
const RATING_NAMES = {1:'不记得', 2:'费力想起', 3:'记得', 4:'记得'};  // 4: Easy from older versions
const stateLabel = progress => progress.learned ? '阶段达标' : STATE_LABEL[progress.state] || '';
const STATE_LABEL = {new:'新词', learning:'学习中', relearning:'重新学习', review:'复习中'};

let currentView = 'lookup', currentResult = null, statsData = null, settings = null;
let review = {card:null, shown:false, busy:false, loading:false, startedAt:0, check:null, hintLevel:0, hintBase:0, suggested:null};
let lastRated = null, waitTimer = null, undoBusy = false, extraBusy = false, extraRequest = null;
let libraryFilter = 'all', libraryCursor = null, libraryBusy = false;
const displayedWords = new Set();
let sheetCard = null, sheetResult = null;
let definitionEditor = null, definitionBusy = false, saveBusy = false;
let suggestions = [], suggestionIndex = -1, suggestTimer = null, toastTimer = null, statsPending = null;

// ------------------------------------------------------------------ basics
function toast(message, options = {}) {
  if (typeof options === 'boolean') options = {error:options};
  clearTimeout(toastTimer);
  const el = $('#toast'), action = $('#toast-action');
  $('#toast-text').textContent = message;
  el.classList.toggle('error', Boolean(options.error));
  el.classList.toggle('celebrate', Boolean(options.celebrate));
  action.hidden = !options.action;
  action.textContent = options.actionLabel || '撤销';
  action.onclick = options.action ? async () => { el.hidden = true; try { await options.action(); } catch (e) { toast(e.message, true); } } : null;
  el.hidden = false;
  toastTimer = setTimeout(() => { el.hidden = true; }, options.duration || (options.action ? 6500 : options.error ? 6000 : 2800));
}
function dateLabel(value, options = {}) { return new Date(value).toLocaleDateString('zh-CN', {month:'numeric', day:'numeric', ...options}); }
function confirmAction(title, message, ok = '确认', takesAway = false) {
  const dialog = $('#confirm-dialog');
  $('#confirm-title').textContent = title; $('#confirm-message').textContent = message; $('#confirm-ok').textContent = ok; $('#confirm-ok').classList.toggle('danger', takesAway);
  dialog.returnValue = ''; dialog.showModal();
  return new Promise(resolve => dialog.addEventListener('close', () => resolve(dialog.returnValue === 'ok'), {once:true}));
}
function inField() { const el = document.activeElement; return el && (['INPUT','TEXTAREA','SELECT'].includes(el.tagName) || el.isContentEditable); }
function anyDialogOpen() { return $$('dialog').some(d => d.open); }
function highlightWord(text, word) {
  if (!word) return escapeHTML(text);
  const literal = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/['’]/g, "['’]");
  const wholeWord = new RegExp('(?<![\\p{L}\\p{M}])(' + literal + ')(?![\\p{L}\\p{M}])', 'giu');
  return String(text).split(wholeWord).map((part, i) => i % 2 ? '<mark>' + escapeHTML(part) + '</mark>' : escapeHTML(part)).join('');
}
// ------------------------------------------------------------------ theme
function applyTheme(choice) {
  if (choice === 'light' || choice === 'dark') document.documentElement.dataset.theme = choice;
  else delete document.documentElement.dataset.theme;
  paintTitleBar();
  $$('#setting-theme [data-theme-choice]').forEach(b => b.setAttribute('aria-checked', String(b.dataset.themeChoice === (choice || 'auto'))));
}
// The app window's title bar takes the colour of what is under it.
function paintTitleBar() {
  const reading = !$('#reader').hidden;
  $('meta[name="theme-color"]').content = getComputedStyle(reading ? $('#reader') : document.body).backgroundColor;
}
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', paintTitleBar);
let themeChoice = 'auto';
try { themeChoice = localStorage.getItem('leaf-theme') || 'auto'; } catch {}
applyTheme(themeChoice);

// ------------------------------------------------------------------ stats
function goalSummary(data) {
  const g = data.goal;
  if (!data.total) return {state:'', label:'', text:'查词后加入生词本，就能开始学习。'};
  if (g.met_goal) return {state:'goal', label:'目标完成', text:'目标已达成，想学可以继续。'};
  if (g.met_minimum) return {state:'min', label:'已达最低', text:`再学 ${g.remaining} 个达到每日目标。`};
  return {state:'none', label:g.done ? '进行中' : '未开始', text:`再学 ${g.to_minimum} 个达到最低目标。`};
}
function paintGoalBar(bar, g) {
  if (!bar) return;
  const fill = bar.querySelector('.goal-fill'), tick = bar.querySelector('.goal-min');
  fill.style.width = Math.min(100, Math.round(g.done / g.target * 100)) + '%';
  fill.className = 'goal-fill ' + (g.met_goal ? 'goal' : g.met_minimum ? 'min' : 'below');
  tick.style.left = Math.min(100, g.minimum / g.target * 100) + '%';
  tick.hidden = g.minimum >= g.target;
  bar.setAttribute('aria-valuemax', String(g.target));
  bar.setAttribute('aria-valuenow', String(Math.min(g.done, g.target)));
  bar.setAttribute('aria-valuetext', `已学 ${g.done} 个不同的词，目标 ${g.target} 个，最低 ${g.minimum} 个`);
}
// Returns a short message when this update crosses the minimum or the goal.
function renderStats(data) {
  if (statsData?.as_of && data.as_of && Date.parse(data.as_of) < Date.parse(statsData.as_of)) return '';
  const previous = statsData; statsData = data;
  const q = data.queue, g = data.goal, summary = goalSummary(data);
  const level = g.met_goal ? 'goal' : g.met_minimum ? 'min' : 'below';
  for (const id of ['#nav-due', '#tab-due']) { const el = $(id); el.textContent = data.due; el.hidden = !data.due; }
  // Rail: progress toward today's goal.
  $('#ring-value').style.strokeDashoffset = String(97.4 * (1 - Math.min(1, g.done / g.target)));
  $('#today-ring').className = 'ring ' + level;
  $('#today-ring').setAttribute('aria-label', `今日已学 ${g.done} 个不同的词，目标 ${g.target} 个`);
  $('#ring-text').textContent = g.done;
  $('#sidebar-today').title = `今天已学 ${g.done} / ${g.target} 个词` + (data.streak > 1 ? `，连续 ${data.streak} 天达标` : '');
  // Home card.
  $('#goal-done').textContent = g.done;
  $('#goal-target').textContent = g.target;
  $('#goal-state').textContent = summary.label;
  $('#goal-state').hidden = !summary.label;
  $('#goal-state').className = 'pill ' + (summary.state === 'goal' ? 'ok' : summary.state === 'min' ? 'accent' : '');
  $('#goal-text').textContent = summary.text + (data.streak > 1 ? `已连续 ${data.streak} 天。` : '');
  $('#home-due').textContent = !data.total ? '还没有生词' : q.remaining ? `${q.remaining} 个词该复习` : '今天的复习做完了';
  $('#home-breakdown').textContent = !data.total ? '读书时查到的词，点“加入生词本”就在这里' : q.remaining ? (q.minutes_left ? `约 ${q.minutes_left} 分钟` : `今天已学 ${g.done} 个`) : `已学 ${g.done} 个词`;
  $('#goal-mix').innerHTML = g.done ? `<span class="mix r3">记得 ${g.good}</span><span class="mix r2">费力想起 ${g.hard}</span><span class="mix r1">不记得 ${g.forgot}</span>` : '';
  paintGoalBar($('#home-goal-bar'), g);
  // Review header: today's task, like a word app's daily list. A word is
  // finished for today once it is answered 记得; others come back this session.
  const taskPct = q.task_total ? Math.round(q.finished / q.task_total * 100) : 0;
  $('#task-fill').style.width = taskPct + '%';
  $('#task-fill').className = 'goal-fill ' + (q.task_total && !q.remaining ? 'goal' : 'min');
  $('#task-bar').setAttribute('aria-valuemax', String(q.task_total));
  $('#task-bar').setAttribute('aria-valuenow', String(q.finished));
  $('#task-bar').setAttribute('aria-valuetext', `今日任务已完成 ${q.finished} 个，共 ${q.task_total} 个`);
  $('#task-label').innerHTML = q.task_total ? `今日任务 已完成 <strong>${q.finished}</strong> / ${q.task_total}` : '今日任务 0';
  $('#queue-pills').innerHTML = data.total ? `<span class="pill" title="今天到期、还没复习的词">复习 ${q.due_today}</span>${q.new_left ? `<span class="pill accent" title="今天安排的新词">新词 ${q.new_left}</span>` : ''}${q.spelling_due ? `<span class="pill">拼写 ${q.spelling_due}</span>` : ''}${q.repeats ? `<span class="pill warn" title="今天可以继续巩固的词">再练 ${q.repeats}</span>` : ''}${q.held_words ? `<span class="pill" title="今天排不下、分到后面几天的词">积压 ${q.held_words}</span>` : ''}` : '';
  $('#review-sub').textContent = q.remaining ? `今日任务还剩 ${q.remaining} 个${q.minutes_left ? `，约 ${q.minutes_left} 分钟` : ''} · 先回忆，再看答案` : ((q.deferred_words || q.blocked_spelling_words) ? '当前可做任务已结束，有词留下次巩固' : q.task_total ? '今日任务完成' : '先回忆，再看答案');
  renderReviewOverview(data);
  // Week chart with the goal drawn as a dashed line.
  const goalChanged = !previous?.goal || previous.goal.target !== g.target || previous.goal.minimum !== g.minimum;
  if (goalChanged || ['week', 'week_recalled', 'week_attempts'].some(key => JSON.stringify(previous?.[key]) !== JSON.stringify(data[key]))) {
    // Headroom above the goal keeps the dashed line visible when a day lands exactly on it.
    const week = Object.entries(data.week || {}), scale = Math.max(g.target * 1.15, ...week.map(([, n]) => n));
    const line = Math.round(g.target / scale * 100);
    $('#week-chart').innerHTML = week.map(([day, n], i) => {
      const reached = n >= g.target ? 'goal' : n >= g.minimum ? 'min' : 'below';
      const label = `${dateLabel(day + 'T12:00:00')}：学过 ${n} 个不同的词，${data.week_attempts?.[day] ?? n} 次练习；最近回答中想起 ${data.week_recalled?.[day] ?? n} 个${reached === 'goal' ? '，完成目标' : reached === 'min' ? '，达到最低' : ''}`;
      return `<button class="bar-col${i === 6 ? ' today' : ''}" data-chart-day="${day}" title="${label}" aria-label="${label}"><span class="bar-n">${n || ''}</span><span class="bar-track"><span class="bar ${reached}" data-h="${n ? Math.max(4, Math.round(n / scale * 100)) : 0}"></span><span class="goal-line" data-b="${line}"></span></span><span class="bar-d">${i === 6 ? '今天' : '日一二三四五六'[new Date(day + 'T12:00:00').getDay()]}</span></button>`;
    }).join('');
    applySizes($('#week-chart'));
  }
  if (JSON.stringify(previous?.recent) !== JSON.stringify(data.recent)) {
    $('#recent-list').innerHTML = data.recent?.length ? data.recent.map(row => `<button class="recent" data-open-card="${row.id}"><strong>${escapeHTML(row.word)}</strong><span class="one-line">${oneLineHTML(row.meaning)}</span></button>`).join('')
      : '<div class="empty"><strong>生词本还是空的</strong><p class="muted">查一个词，点“加入生词本”，它就会出现在这里。</p></div>';
  }
  if (!previous?.goal || previous.today !== data.today) return '';
  if (!previous.goal.met_goal && g.met_goal) return `今日目标完成，已学 ${g.done} 个词，还可以继续`;
  if (!previous.goal.met_minimum && g.met_minimum) return `最低目标完成（已学 ${g.done} / ${g.target}）`;
  return '';
}
function renderReviewOverview(data) {
  const g = data.goal;
  $('#review-overview').hidden = !data.total;
  $('#overview-summary').textContent = `今天 ${g.done} 个词 · ${data.review_attempts_today} 次练习`;
  $('#review-today-stats').innerHTML = `<div><strong>${g.new_today}</strong><span>首次学习</span></div><div><strong>${g.old_today}</strong><span>复习旧词</span></div><div><strong>${data.review_attempts_today}</strong><span>总练习次数</span></div>`;
  $('#review-count-note').textContent = `同一个词今天只计一次。最近一次回答：记得 ${g.good} · 费力想起 ${g.hard} · 不记得 ${g.forgot}。`;
  const forecast = Object.entries(data.forecast || {}), scale = Math.max(1, ...forecast.map(([, n]) => n));
  $('#review-forecast').innerHTML = forecast.map(([day, n], i) => {
    const label = `${dateLabel(day + 'T12:00:00')}：${n} 个词到期`;
    return `<div class="forecast-day" aria-label="${label}" title="${label}"><strong>${n}</strong><div class="forecast-track"><span data-h="${n / scale * 100}"></span></div><span>${i === 0 ? '明天' : dateLabel(day + 'T12:00:00')}</span></div>`;
  }).join('');
  applySizes($('#review-forecast'));
  const r = data.retention || {};
  const notes = [];
  if (r.reviews) notes.push(`隔日词义回忆 ${Math.round(r.rate * 100)}%（${r.reviews} 次，模型目标 ${Math.round(r.target * 100)}%）`);
  if (data.spelling?.reviews) notes.push(`独立拼写 ${Math.round(data.spelling.rate * 100)}%（${data.spelling.reviews} 次，词形待巩固 ${data.spelling.inflection || 0} 次）`);
  if (data.invalid_tasks) notes.push(`题目已标记 ${data.invalid_tasks} 次`);
  if (data.legacy_retention?.reviews) notes.push(`旧版混合回忆记录 ${data.legacy_retention.reviews} 次`);
  $('#recall-note').textContent = notes.join(' · ') || '多做几次隔日复习后，这里会显示回忆和拼写记录。';
}
function refreshStats({force = false} = {}) {
  if (statsPending && !force) return statsPending;
  const pending = api('stats?protocol=2').then(data => { renderStats(data); return data; }).finally(() => { if (statsPending === pending) statsPending = null; });
  statsPending = pending;
  return pending;
}

// ------------------------------------------------------------------ navigation
const VIEWS = ['read', 'lookup', 'review', 'library', 'settings'];
async function navigate(view, {focus = null} = {}) {
  if (!VIEWS.includes(view)) view = 'lookup';
  if (currentView !== view) { stopSpeech(); review.clock?.pause(); }
  if (Reader.isOpen) Reader.close();
  libraryRequest.cancel(); libraryBusy = false; reviewRequest.cancel(); review.loading = false;
  hideSuggestions();
  clearTimeout(waitTimer); clearTimeout(libraryTimer);
  currentView = view;
  $$('.view').forEach(el => { el.hidden = el.id !== 'view-' + view; });
  $$('[data-view]').forEach(el => {
    if (!el.closest('nav') && !el.classList.contains('nav-item')) return;
    const active = el.dataset.view === view;
    el.classList.toggle('active', active);
    if (active) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
  });
  if (location.hash !== '#' + view) {
    if (location.hash && VIEWS.includes(location.hash.slice(1))) LeafWindow.visit(null, '#' + view);
    else history.replaceState(null, '', '#' + view);
  }
  $('#main').scrollTo({top:0, behavior:'instant'});
  try {
    if (view === 'review') await loadReview({focus});
    else {
      if (view === 'lookup') $('#query').focus({preventScroll:true});
      const work = view === 'library' ? loadLibrary() : view === 'settings' ? loadSettings() : view === 'read' ? Shelf.open() : Promise.resolve();
      await Promise.all([refreshStats(), work]);
    }
  } catch (error) { if (error.name !== 'AbortError') toast(error.message, true); }
}

// ------------------------------------------------------------------ lookup
function setContextOpen(open) {
  $('#context-panel').hidden = !open;
  $('#context-toggle').setAttribute('aria-expanded', String(open));
  updateContextState();
}
function updateContextState() {
  const value = $('#context').value.trim();
  $('#context-state').textContent = value ? '· 已填写' : '';
  const words = $('#context-words');
  if (!value) { words.innerHTML = ''; return; }
  const current = Study.clean($('#query').value);
  words.innerHTML = Study.tokens(value.slice(0, 1500)).map(part => part.word
    ? `<button type="button" class="token${Study.clean(part.text) === current ? ' on' : ''}" data-token="${escapeHTML(part.text)}">${escapeHTML(part.text)}</button>`
    : `<span>${escapeHTML(part.text)}</span>`).join('');
}
function placePassage(text) {
  clearLookup();
  $('#context').value = text.trim().slice(0, 6000);
  $('#query').value = '';
  setContextOpen(true);
  $('#clear-query').hidden = true;
  toast('已放入原句，点句中的词来查');
}
function clearLookup() {
  lookupRequest.cancel();
  stopSpeech();
  currentResult = null;
  const panel = $('#search-result');
  panel.replaceChildren();
  panel.removeAttribute('aria-busy');
  $('#clear-query').hidden = !$('#query').value;
  hideSuggestions();
}
function hideSuggestions() {
  suggestRequest.cancel(); clearTimeout(suggestTimer);
  suggestions = []; suggestionIndex = -1;
  $('#suggestions').hidden = true; $('#suggestions').innerHTML = '';
  $('#query').setAttribute('aria-expanded', 'false');
  $('#query').removeAttribute('aria-activedescendant');
}
function renderSuggestions() {
  const list = $('#suggestions');
  if (!suggestions.length) { hideSuggestions(); return; }
  list.innerHTML = suggestions.map((item, i) => `<li role="option" id="sg-${i}" class="${i === suggestionIndex ? 'active' : ''}" aria-selected="${i === suggestionIndex}" data-suggest="${escapeHTML(item.word)}"><strong>${escapeHTML(item.word)}</strong><span>${escapeHTML(oneLine(item.gloss))}</span>${item.own ? '<em>生词本</em>' : ''}</li>`).join('');
  list.hidden = false;
  $('#query').setAttribute('aria-expanded', 'true');
  if (suggestionIndex >= 0) $('#query').setAttribute('aria-activedescendant', 'sg-' + suggestionIndex);
}
function scheduleSuggestions() {
  hideSuggestions();
  const value = $('#query').value.trim();
  if (!value || Study.looksLikePassage(value)) { hideSuggestions(); return; }
  suggestTimer = setTimeout(async () => {
    const request = suggestRequest.start();
    try {
      const data = await api('suggest?q=' + encodeURIComponent(value), undefined, request.signal);
      if (!request.current() || document.activeElement !== $('#query')) return;
      suggestions = data.items; suggestionIndex = -1; renderSuggestions();
    } catch (error) { if (error.name !== 'AbortError') hideSuggestions(); }
  }, 90);
}
async function searchWord(word) {
  word = String(word || '').trim();
  if (!word) { $('#query').focus(); return; }
  if (Study.looksLikePassage(word)) { placePassage(word); return; }
  hideSuggestions(); stopSpeech();
  const request = lookupRequest.start();
  $('#query').value = word; $('#clear-query').hidden = false;
  currentResult = null;
  const panel = $('#search-result');
  panel.setAttribute('aria-busy', 'true');
  panel.innerHTML = '<div class="skeleton"><span></span><span></span><span></span></div>';
  updateContextState();
  try {
    const result = await api('explain', {query:word, context:$('#context').value, source:$('#source').value, save:false}, request.signal);
    if (!request.current()) return;
    if (!result.found) {
      panel.innerHTML = `<div class="notice"><strong>没有找到「${escapeHTML(result.query)}」</strong><p class="muted">${escapeHTML(result.explanation?.warning || '检查一下拼写，或试试单词原形。')}</p></div>`;
      return;
    }
    currentResult = result;
    // Looking up "frenzies" while "frenzy" is the collected word shows what frenzy means.
    const base = result.base_form;
    const studied = !result.saved_card && base?.saved_id && base.primary && base.kind !== 'derivation' ? base.word : result.query;
    api('study-exposure', {word:studied}).catch(() => {});
    renderResult();
    if (currentView === 'lookup' && !anyDialogOpen()) $('#search-result .headword')?.focus({preventScroll:true});
  } catch (error) {
    if (request.current() && error.name !== 'AbortError') panel.innerHTML = `<div class="notice"><strong>这次查询没有完成</strong><p class="muted">${escapeHTML(error.message)}</p><button class="button secondary" id="retry-query">重试</button></div>`;
  } finally { if (request.current()) panel.removeAttribute('aria-busy'); }
}
function saveButtonHTML(result) {
  const saved = result.saved_card;
  if (result.can_save === false) return '<span class="pill muted-pill">暂缺中文解释</span>';
  // When a base form is suggested, collecting that is the main action; this form stays available.
  if (!saved && result.base_form?.primary) return `<button class="button ghost" id="save-word">仍加入 ${escapeHTML(result.query)}</button>`;
  if (!saved) return `<button class="button primary" id="save-word">${icon('plus')}加入生词本 <kbd>S</kbd></button>`;
  const newContext = result.context && (result.context !== saved.context || result.source !== saved.source);
  if (newContext) return `<button class="button secondary" id="save-word">${icon('quote')}保存这条原句</button>`;
  return `<span class="pill ok">${icon('check')}已在生词本${saved.paused ? ' · 已暂停' : ''}</span>`;
}
function wordHeaderHTML(word, phonetic, meta) {
  return `<div class="word-line"><h2 class="headword" tabindex="-1">${escapeHTML(word)}</h2>${pronunciationControls(word)}</div><div class="word-meta">${phonetic ? `<span class="phonetic">/${escapeHTML(phonetic)}/</span>` : ''}${meta}</div>`;
}
function renderResult() {
  const result = currentResult;
  if (!result) return;
  const meaning = result.explanation;
  const base = (result.lemma && result.lemma !== result.query && result.lemma) || meaning.related_lemma;
  const lemma = base && base !== result.query ? `<span>原形 <button class="link-button" data-search="${escapeHTML(base)}">${escapeHTML(base)}</button></span>` : '';
  $('#search-result').innerHTML = `<article class="result surface">
    <header class="result-head"><div>${wordHeaderHTML(result.query, result.phonetic, `${meaning.part_of_speech ? `<span>${escapeHTML(meaning.part_of_speech)}</span>` : ''}${lemma}`)}</div>
      <div class="result-actions">${saveButtonHTML(result)}</div></header>
    ${baseFormHTML(result)}
    ${explanationHTML(meaning, Boolean(result.context), 'lookup', result.query)}
    ${result.context ? `<details class="fold"><summary>本次原句</summary><blockquote>${highlightWord(result.context, result.query)}</blockquote></details>` : ''}
    <footer class="result-foot muted small"><span>${escapeHTML(result.dictionary_source || meaning.dictionary_source || '词典')}</span>${result.saved_card ? `<button class="link-button" data-open-card="${result.saved_card.id}">查看学习记录</button>` : ''}</footer>
  </article>`;
  bindFolds($('#search-result'));
}
function baseFormHTML(result) {
  const b = result.base_form;
  if (!b) return '';
  const kind = {inflection:'变化形式', derivation:'派生词', phrase:'短语变形'}[b.kind] || '原形';
  const action = b.saved_id
    ? `<span class="pill ok">${icon('check')}${escapeHTML(b.word)} 已在生词本</span><button class="link-button" data-search="${escapeHTML(b.word)}">查看 ${escapeHTML(b.word)} →</button>`
    : `<button class="button ${b.primary ? 'primary' : 'secondary'}" id="save-base">${icon('plus')}加入生词本：${escapeHTML(b.word)}${b.primary ? ' <kbd>S</kbd>' : ''}</button><button class="link-button" data-search="${escapeHTML(b.word)}">查看 ${escapeHTML(b.word)} →</button>`;
  return `<section class="base-form${b.primary ? ' primary' : ''}"><div class="base-form-head"><span class="label">学原形</span><strong lang="en">${escapeHTML(b.word)}</strong><span class="pill tiny">${kind}</span></div><p>${escapeHTML(b.note)}</p><div class="button-row">${action}</div></section>`;
}
async function saveBase() {
  const result = currentResult, base = result?.base_form;
  if (!base || saveBusy || base.saved_id) return;
  saveBusy = true;
  const button = $('#save-base');
  if (button) button.disabled = true;
  try {
    const data = await api('explain', {query:base.word, context:result.context, source:result.source, save:true});
    if (!data.saved_card) throw new Error('这个词暂时不能加入生词本，请稍后重试。');
    refreshStats({force:true}).catch(() => {});
    toast(`已加入生词本：${base.word}（来自 ${result.query}）`, {action:data.newly_collected ? async () => {
      const card = data.saved_card;
      await api('undo-collection', {id:card.id, created:card.created, version:card.card_json});
      await refreshStats({force:true}); toast('已撤销，没有加入生词本');
      if (currentResult === data) { data.saved_card = null; renderResult(); }
    } : undefined});
    if (currentResult === result) { currentResult = data; $('#query').value = base.word; renderResult(); }
  } catch (error) { toast(error.message, true); if (button?.isConnected) button.disabled = false; }
  finally { saveBusy = false; }
}
// The keyboard shortcut S follows the main action; the "仍加入" button always saves this form.
async function saveSurface() {
  if (!currentResult || saveBusy || !$('#save-word') || currentResult.can_save === false) return;
  return saveThisForm();
}
async function saveCurrent() {
  if (currentResult?.base_form?.primary && !currentResult.base_form.saved_id && !currentResult.saved_card && $('#save-base')) return saveBase();
  if (!currentResult || saveBusy || !$('#save-word') || currentResult.can_save === false) return;
  return saveThisForm();
}
async function saveThisForm() {
  const result = currentResult;
  saveBusy = true;
  const button = $('#save-word');
  if (button) { button.disabled = true; }
  try {
    const data = await api('explain', {query:result.query, context:result.context, source:result.source, save:true});
    if (!data.saved_card) throw new Error('这个词暂时不能加入生词本，请稍后重试。');
    if (currentResult === result) { currentResult = data; renderResult(); }
    refreshStats({force:true}).catch(() => {});
    if (data.newly_collected) toast('已加入生词本，将在复习中出现', {action:async () => {
      const card = data.saved_card;
      await api('undo-collection', {id:card.id, created:card.created, version:card.card_json});
      if (currentResult?.query === data.query) { currentResult.saved_card = null; renderResult(); }
      await refreshStats({force:true}); toast('已撤销，没有加入生词本');
    }});
    else toast('原句已保存，复习进度不变');
  } catch (error) { toast(error.message, true); if (button?.isConnected) button.disabled = false; }
  finally { saveBusy = false; }
}

// ------------------------------------------------------------------ explanation markup
const foldStore = new Map(); let foldCounter = 0;
function foldHTML(label, senses) {
  const id = 'f' + (++foldCounter); foldStore.set(id, senses);
  return `<details class="fold" data-fold="${id}"><summary>${escapeHTML(label)}<span class="muted">${senses.length}</span></summary><div class="fold-body"></div></details>`;
}
function bindFolds(root) {
  root.querySelectorAll('[data-fold]').forEach(el => { el.foldSenses = foldStore.get(el.dataset.fold); foldStore.delete(el.dataset.fold); el.removeAttribute('data-fold'); });
}
document.addEventListener('toggle', event => {
  const el = event.target;
  if (el.open && el.hasAttribute('data-review-details') && review.card) {
    el.removeAttribute('data-review-details');
    const card = review.card, body = el.querySelector('.fold-body');
    body.innerHTML = explanationHTML(card.explanation, false, 'review', card.word, false);
    bindFolds(body);
  }
  if (el.open && el.foldSenses) { el.querySelector('.fold-body').innerHTML = el.foldSenses.map(s => senseHTML(s)).join(''); el.foldSenses = null; }
}, true);
function senseHTML(sense, hideDefinition = false) {
  const example = sense.examples?.[0];
  return `<div class="sense"><div class="sense-head"><span class="pos">${escapeHTML(sense.pos_label)}</span><strong>${escapeHTML(sense.gloss)}</strong>${sense.section_label ? `<small class="muted">${escapeHTML(sense.section_label)}</small>` : ''}</div>${hideDefinition ? '' : `<p>${escapeHTML(sense.definition)}</p>`}${sense.verified_usage && sense.usage ? `<p class="usage">${escapeHTML(sense.usage)}</p>` : ''}${example ? `<div class="example"><p lang="en">${escapeHTML(example.text)}</p><p>${escapeHTML(example.translation)}</p></div>` : ''}</div>`;
}
function coreHTML(meaning, scope) {
  const source = meaning.definition_origin === 'unknown_legacy' ? '旧版保存的释义' : '我的释义';
  return `<section class="core"><div class="core-head"><span class="label">${escapeHTML(meaning.core_label || '核心释义')}${meaning.custom_definition ? `<span class="pill accent tiny">${source}</span>` : ''}</span><button class="link-button" data-edit-definition="${scope}">${icon('edit')}用自己的话改写</button></div>${meaning.gist ? `<p class="gist"><span class="sr-only">一句话释义：</span>${escapeHTML(meaning.gist)}</p>` : ''}<p class="core-text">${senseLinesHTML(meaning.core_meaning)}</p></section>`;
}
function explanationHTML(meaning, hasContext, scope, word, includeCore = true) {
  const parts = includeCore ? [coreHTML(meaning, scope)] : [];
  if (hasContext && meaning.context_meaning) parts.push(`<section class="in-context"><span class="label">在这句话里</span><p>${escapeHTML(meaning.context_meaning)}</p>${meaning.context_translation ? `<p class="muted">${escapeHTML(meaning.context_translation)}</p>` : ''}${meaning.explanation ? `<p class="muted small">${escapeHTML(meaning.explanation)}</p>` : ''}</section>`);
  else if (meaning.explanation) parts.push(`<p class="note">${escapeHTML(meaning.explanation)}</p>`);
  if (meaning.word_family) parts.push(`<p class="note">${escapeHTML(meaning.word_family)}</p>`);
  if (meaning.learner_senses) {
    parts.push(`<div class="senses"><span class="label">词典解释</span>${meaning.learner_senses.map(s => senseHTML(s, meaning.learner_senses.length === 1)).join('')}</div>`);
    if (meaning.more_main_senses?.length) parts.push(foldHTML('更多常用义', meaning.more_main_senses));
    if (meaning.supplementary_senses?.length) parts.push(foldHTML('专业、少见及专名用法', meaning.supplementary_senses));
  } else {
    if (meaning.usage) parts.push(`<div class="usage-strip"><strong lang="en">${escapeHTML(meaning.usage)}</strong><span>${escapeHTML(meaning.usage_meaning)}</span></div>`);
    if (meaning.example_en) parts.push(`<div class="example"><p lang="en">${highlightWord(meaning.example_en, word)}</p><p>${escapeHTML(meaning.example_zh)}</p></div>`);
    if (meaning.other_uses?.length) parts.push(`<details class="fold"><summary>${escapeHTML(meaning.other_uses_label || '其他用法')}</summary><div class="fold-body">${meaning.other_uses.map(u => `<p>${escapeHTML(u)}</p>`).join('')}</div></details>`);
    if (meaning.source_meanings?.length) parts.push(`<details class="fold"><summary>更多中文释义</summary><div class="fold-body">${meaning.source_meanings.map(u => `<p>${escapeHTML(u)}</p>`).join('')}</div></details>`);
    if (meaning.english_definition) parts.push(`<details class="fold"><summary>英文原始释义</summary><div class="fold-body"><p lang="en">${escapeHTML(meaning.english_definition)}</p></div></details>`);
  }
  if (meaning.warning) parts.push(`<p class="warning">${escapeHTML(meaning.warning)}</p>`);
  if (meaning.source_note) {
    const refs = (meaning.editorial_references || []).filter(u => /^https:\/\//.test(u));
    const link = meaning.reference_url && /^https:\/\//.test(meaning.reference_url) ? `<a href="${escapeHTML(meaning.reference_url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(meaning.reference_title || '来源')} ↗</a>` : '';
    parts.push(`<details class="fold quiet"><summary>来源与说明</summary><div class="fold-body"><p class="muted small">${escapeHTML(meaning.source_note)}</p>${link ? `<p class="small">${link}</p>` : ''}${refs.length ? `<p class="small">修订参考：${refs.map((u, i) => `<a href="${escapeHTML(u)}" target="_blank" rel="noopener noreferrer">${i + 1} ↗</a>`).join(' · ')}</p>` : ''}</div></details>`);
  }
  return parts.join('');
}

// ------------------------------------------------------------------ definition editor
function editorTarget(scope) {
  if (scope === 'review') return review.shown ? {word:review.card.word, meaning:review.card.explanation} : null;
  if (scope === 'sheet') return sheetResult ? {word:sheetResult.query, meaning:sheetResult.explanation} : null;
  return currentResult ? {word:currentResult.query, meaning:currentResult.explanation} : null;
}
function openDefinitionEditor(scope) {
  if (definitionBusy) return;
  const target = editorTarget(scope);
  if (!target) return;
  const m = target.meaning;
  definitionEditor = {scope, word:target.word, expected:m.custom_updated || ''};
  $('#definition-word').textContent = target.word;
  $('#definition-text').value = m.core_meaning;
  $('#definition-original').textContent = m.dictionary_core_meaning ?? m.core_meaning;
  const personal = m.origin === 'personal';
  $('#definition-reference summary').textContent = personal ? '查看导入时的释义' : '查看词典原释义';
  $('#definition-restore').textContent = personal ? '恢复导入时的释义' : '恢复词典释义';
  $('#definition-restore').hidden = !m.custom_definition;
  $('#definition-reference').open = false;
  $('#definition-error').hidden = true;
  updateDefinitionInput();
  $('#definition-dialog').showModal();
  $('#definition-text').focus();
}
function updateDefinitionInput() {
  const field = $('#definition-text');
  $('#definition-count').textContent = `${field.value.length.toLocaleString()} / 3,000`;
  $('#definition-save').disabled = definitionBusy || !field.value.trim() || field.value.length > 3000;
}
async function persistDefinition(reset = false) {
  if (!definitionEditor || definitionBusy) return;
  const editor = definitionEditor, text = $('#definition-text').value.trim();
  if (!reset && (!text || text.length > 3000)) { updateDefinitionInput(); return; }
  definitionBusy = true; $('#definition-error').hidden = true;
  for (const id of ['definition-save', 'definition-cancel', 'definition-restore']) $('#' + id).disabled = true;
  try {
    const change = await api('definition', {word:editor.word, meaning:reset ? null : text, expected:editor.expected});
    const apply = m => {
      if (!m) return;
      m.dictionary_core_meaning ??= m.core_meaning;
      m.core_meaning = change.meaning ?? m.dictionary_core_meaning;
      m.custom_definition = change.meaning !== null;
      m.custom_updated = change.updated;
    };
    if (currentResult?.query === editor.word) { apply(currentResult.explanation); const el = $('#search-result .core'); if (el) el.outerHTML = coreHTML(currentResult.explanation, 'lookup'); }
    if (review.card?.word === editor.word) { apply(review.card.explanation); review.card.meaning = review.card.explanation.core_meaning; const el = $('#review-answer .core'); if (el) el.outerHTML = coreHTML(review.card.explanation, 'review'); }
    if (sheetResult?.query === editor.word) { apply(sheetResult.explanation); const el = $('#sheet-body .core'); if (el) el.outerHTML = coreHTML(sheetResult.explanation, 'sheet'); }
    $('#definition-dialog').close();
    refreshStats({force:true}).catch(() => {});
    if (currentView === 'library') {
      if ($('#library-search').value.trim()) await loadLibrary();
      else {
        const row = [...$('#library-list').querySelectorAll('.word-row')].find(el => el.querySelector('strong').textContent === editor.word);
        if (row) row.querySelector('.row-meaning').innerHTML = oneLineHTML(change.meaning ?? $('#definition-original').textContent);
      }
    }
    toast(reset ? '已恢复原释义' : '已保存，查词和复习都会用你的释义');
  } catch (error) {
    $('#definition-error').textContent = error.message; $('#definition-error').hidden = false;
  } finally {
    definitionBusy = false;
    for (const id of ['definition-cancel', 'definition-restore']) $('#' + id).disabled = false;
    updateDefinitionInput();
  }
}

// ------------------------------------------------------------------ review
async function saveOwnSentence(form) {
  const card = form.id === 'sheet-sentence' ? sheetCard : review.card;
  const field = form.querySelector('input'), button = form.querySelector('button');
  const text = field.value.trim();
  if (!card || !text) { field.focus(); return; }
  if (button.disabled) return;
  button.disabled = true;
  try {
    const data = await api('sentence', {id:card.id, text});
    if (field.value.trim() === text) field.value = '';
    if (review.card?.id === card.id) review.card.encounters = data.encounters;
    if (sheetCard?.id === card.id) {
      const contexts = $('#sheet-contexts');
      if (contexts) contexts.innerHTML = encountersHTML(data.encounters, card.word);
    }
    toast(data.contains_word ? '造句已保存到 ' + card.word : `已保存到 ${card.word}。句中未找到这个词，填空练习会使用其他例句。`);
  } finally { button.disabled = false; }
}

// ------------------------------------------------------------------ library
async function loadLibrary(append = false) {
  if (append && (libraryBusy || !libraryCursor)) return;
  const request = libraryRequest.start();
  const list = $('#library-list'), more = $('#library-more'), summary = $('#library-summary');
  const q = $('#library-search').value.trim();
  const params = new URLSearchParams({q, status:libraryFilter, sort:$('#library-sort').value, limit:libraryPageSize});
  const filtered = Boolean(q || libraryFilter !== 'all');
  if (append) params.set('cursor', libraryCursor);
  else {
    libraryCursor = null;
    more.hidden = true;
    if (!list.childElementCount) summary.textContent = '正在读取…';
  }
  libraryBusy = true;
  list.setAttribute('aria-busy', 'true');
  more.disabled = true;
  try {
    const data = await api('library?' + params, undefined, request.signal);
    if (!request.current()) return;
    libraryCursor = data.next_cursor;
    if (!append) { displayedWords.clear(); list.replaceChildren(); }
    const fragment = document.createElement('template'), markup = [];
    for (const row of data.cards) {
      if (displayedWords.has(row.id)) continue;
      displayedWords.add(row.id);
      markup.push(libraryRowHTML(row));
    }
    fragment.innerHTML = markup.join('');
    applySizes(fragment.content);
    list.append(fragment.content);
    summary.textContent = `${filtered ? '找到' : '共'} ${data.total.toLocaleString()} 个词`;
    more.hidden = !libraryCursor;
    more.textContent = `再显示 ${Math.min(libraryPageSize, Math.max(1, data.total - displayedWords.size))} 个`;
    if (!displayedWords.size) list.innerHTML = libraryFilter === 'trash' && !q ? '<div class="empty"><strong>回收站是空的</strong><p class="muted">移到回收站的词会放在这里，可以随时恢复。</p><button class="button secondary" id="reset-library">显示全部</button></div>' : filtered ? '<div class="empty"><strong>没有符合条件的词</strong><p class="muted">换个关键词或筛选试试。</p><button class="button secondary" id="reset-library">显示全部</button></div>'
      : '<div class="empty"><strong>留下你想学会的词</strong><button class="button primary" data-view="lookup">去查词</button></div>';
  } catch (error) {
    if (request.current() && error.name !== 'AbortError') {
      if (append) toast(error.message, true);
      else {
        summary.textContent = '';
        list.innerHTML = `<div class="notice"><p>${escapeHTML(error.message)}</p><button class="button secondary" id="retry-library">重新加载</button></div>`;
      }
    }
  } finally {
    if (request.current()) { libraryBusy = false; more.disabled = false; list.removeAttribute('aria-busy'); }
  }
}
function strengthHTML(row) {
  if (row.paused) return '<span class="pill">已暂停</span>';
  if (row.state === 'new') return '<span class="pill accent">新词</span>';
  const r = Math.round((row.retrievability ?? 0) * 100);
  const due = Study.daysUntil(row.due) <= 0;
  return `<span class="strength" title="模型估计的记忆强度 ${r}%，不代表实际测试成绩"><span class="meter"><span data-w="${r}"></span></span>${due ? '<span class="due-now">待复习</span>' : `<span class="muted">${Study.intervalLabel(row.due)}</span>`}</span>`;
}
function libraryRowHTML(row) {
  return `<button class="word-row" data-open-card="${row.id}"><span class="row-main"><strong>${escapeHTML(row.word)}</strong><span class="row-meaning one-line">${oneLineHTML(row.meaning)}</span></span><span class="row-side">${strengthHTML(row)}${row.deleted_at ? '<span class="pill">回收站</span>' : row.failures >= 3 && libraryFilter !== 'struggling' ? '<span class="pill warn">常忘</span>' : ''}</span></button>`;
}
async function openCard(id) {
  const sheet = $('#card-sheet'), request = sheetRequest.start();
  sheetCard = null; sheetResult = null;
  $('#sheet-title').textContent = '正在打开…';
  $('#sheet-body').innerHTML = '<div class="skeleton"><span></span><span></span><span></span></div>';
  if (!sheet.open) sheet.showModal();
  sheet.scrollTop = 0;
  try {
    const detail = await api('card?explain=1&id=' + Number(id), undefined, request.signal);
    if (!request.current() || !sheet.open) return;
    if (!detail.card) { sheet.close(); toast('这个词已经不在生词本里', true); return; }
    sheetCard = detail.card;
    api('study-exposure', {word:detail.card.word}).catch(() => {});
    sheetResult = detail.result;
    renderSheet(detail, detail.result);
  } catch (error) {
    if (request.current() && error.name !== 'AbortError') $('#sheet-body').innerHTML = `<p class="error-text">${escapeHTML(error.message)}</p>`;
  }
}
// Where a sentence was read; links back to the page or to the paragraph in Leaf's reader.
function sourceHTML(e) {
  if (!e.source) return '';
  if (/^https?:\/\//.test(e.url || '')) return `<cite><a href="${escapeHTML(e.url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(e.source)}</a></cite>`;
  if (/^leaf:book\//.test(e.url || '')) return `<cite><button class="link-button" data-go-book="${escapeHTML(e.url)}">${escapeHTML(e.source)}</button></cite>`;
  return `<cite>${escapeHTML(e.source)}</cite>`;
}
function encountersHTML(encounters, word) {
  const contexts = encounters.filter(e => e.context);
  if (!contexts.length) return '';
  return `<details class="fold" open><summary>你遇到它的地方<span class="muted">${contexts.length}</span></summary><div class="fold-body">${contexts.map(e => `<blockquote>${highlightWord(e.context, word)}${sourceHTML(e)}</blockquote>`).join('')}</div></details>`;
}
function studyTargetHTML(study) {
  if (!study?.options.length) return '';
  return `<section class="study-target"><label for="study-target">复习时重点记的意思</label>
    <select id="study-target" class="select"><option value="">回忆核心意思</option>
      ${study.options.map(item => `<option value="${item.key}"${item.key === study.selected?.key ? ' selected' : ''}>${escapeHTML(oneLine(item.text))}</option>`).join('')}
    </select>
    ${study.needs_review ? '<p class="muted small">旧的目标义项已变化。请选择新的目标。</p>' : ''}
    ${study.examples.length ? `<details><summary>绑定这个意思的例句</summary><label class="sr-only" for="study-example">用于填空的例句</label><select id="study-example" class="select"><option value="">只看释义拼写</option>
      ${study.examples.map(item => `<option value="${item.key}"${item.key === study.example ? ' selected' : ''}>${escapeHTML(item.text)}</option>`).join('')}
    </select><p class="muted small">选择例句即确认它使用了上面选定的意思。</p></details>` : ''}
  </section>`;
}

function renderSheet(detail, result) {
  const card = detail.card, p = card.progress;
  $('#sheet-title').innerHTML = wordHeaderHTML(card.word, result.phonetic, `<span class="pill">${card.deleted_at ? '回收站' : card.paused ? '已暂停' : stateLabel(p)}</span>`);
  const facts = [                                     // the first two above the meaning, the rest at the end
    p.is_new ? '还没开始复习' : `复习 ${p.reviews} 次 · 忘记 ${p.failures} 次`,
    card.deleted_at || card.paused || p.is_new ? '' : (Study.daysUntil(card.due) <= 0 ? '今天待复习' : `下次 ${dateLabel(card.due)}（${Study.intervalLabel(card.due)}）`),
    p.is_new ? '' : p.learned ? '阶段达标' : `阶段进度：预计能记住 ${Math.min(Math.floor(p.stability || 0), p.goal_days)} / ${p.goal_days} 天${p.spelled ? '，已拼对' : settings && !settings.typing ? '' : '，还没拼对'}`,
    p.retrievability != null ? `模型估计记忆强度 ${Math.round(p.retrievability * 100)}%` : '',
    p.learned && p.stability ? `预计能记住 ${Math.round(p.stability)} 天` : '',
    `${dateLabel(card.created, {year:'numeric'})} 加入`,
  ].filter(Boolean);
  if (detail.study?.spell_day && !card.paused) facts.push(`拼写检查 ${detail.study.spell_day}`);
  if (p.legacy_learned) facts.push('旧版阶段达标');
  const spellingLabels = {exact:'拼对',variant:'拼写变体',corrected:'差一点后改对',inflection:'词形待巩固',typo:'拼写差一点',wrong:'拼写未通过',hint:'使用了提示'};
  const history = detail.history.length ? `<div class="history" aria-label="复习记录">${detail.history.slice(-30).map(h => `<span class="dot-r r${h.rating == null ? 2 : Math.min(h.rating, 3)}" title="${dateLabel(h.created)} · ${RATING_NAMES[h.rating] || spellingLabels[h.result] || ''}${h.archived ? ' · 合并历史' : ''}"></span>`).join('')}</div>` : '';
  $('#sheet-body').innerHTML = `<div class="facts">${facts.splice(0, 2).map(f => `<span>${escapeHTML(f)}</span>`).join('')}</div>${history}
    ${result.found ? explanationHTML(result.explanation, false, 'sheet', card.word) : `<p class="core-text">${senseLinesHTML(card.meaning)}</p>`}
    ${studyTargetHTML(detail.study)}
    <div id="sheet-contexts">${encountersHTML(detail.encounters, card.word)}</div>
    ${card.deleted_at ? '' : `<form class="own-sentence" id="sheet-sentence"><label for="sheet-sentence-text">${icon('pen')}用它造个句子</label><div class="inline-field"><input id="sheet-sentence-text" maxlength="500" lang="en" placeholder="Write your own sentence…"><button class="button secondary" type="submit">保存</button></div></form>`}
    <div class="facts more">${facts.map(f => `<span>${escapeHTML(f)}</span>`).join('')}</div>
    <div class="sheet-actions">${card.deleted_at ? `<button class="button primary" data-sheet-restore="${card.id}">恢复到生词本</button>` : `<button class="button secondary" data-sheet-toggle="${card.id}">${icon(card.paused ? "play" : "pause")}${card.paused ? "恢复复习" : "暂停复习"}</button><button class="button ghost danger" data-sheet-delete="${card.id}">${icon("trash")}移到回收站</button>`}</div>`;
  bindFolds($('#sheet-body'));
}

document.addEventListener('change', async event => {
  const field = event.target;
  if (!sheetCard || !['study-target','study-example'].includes(field.id)) return;
  const card = sheetCard;
  field.disabled = true;
  try {
    await api('study-target', {id:card.id, state_version:card.state_version, collection_epoch:card.collection_epoch,
      key:$('#study-target').value, example:field.id === 'study-example' ? field.value : null});
    if (sheetCard === card) await openCard(card.id);
  } catch (error) {
    toast(error.message, true);
    if (sheetCard === card) await openCard(card.id);
  }
});

// ------------------------------------------------------------------ settings
let backupFileLimit = null, restoreBackup = false, importingBackup = false;
let settingsRevision = 0, settingsQueue = Promise.resolve();
async function loadSettings() {
  let panel = 'connect';
  try { panel = localStorage.getItem('leaf-settings') || panel; } catch {}
  showPanel($('#panel-' + panel) ? panel : 'connect');
  const atEntry = settingsRevision;
  await settingsQueue;
  loadSpeechInfo().catch(() => { $('#speech-status').textContent = '本机语音暂时不可用。'; });
  Connect.load().catch(error => toast(error.message, true));
  const info = await api('info');
  backupFileLimit = info.backup_file_limit;
  if (atEntry === settingsRevision) { settings = info.settings; renderSettings(); }
  $('#app-info').innerHTML = [
    ['词库', info.dictionary.current], ['中文学习词条', `${Number(info.dictionary.learner?.entries || 0).toLocaleString()} 条`],
    ['复习算法', info.algorithm], ['数据位置', info.data_dir], ['许可', 'Wiktionary / Open Dictionary · CC BY-SA 4.0'],
  ].map(([k, v]) => `<div><span class="muted">${k}</span><span>${escapeHTML(v)}</span></div>`).join('');
}
function showPanel(name) {
  try { localStorage.setItem('leaf-settings', name); } catch {}
  $$('#settings-nav [data-panel]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.panel === name)));
  $$('.settings-body .panel').forEach(panel => { panel.hidden = panel.id !== 'panel-' + name; });
}
function renderSettings() {
  if (!settings) return;
  $('#study-settings').inert = false;
  $('#setting-new').value = settings.new_per_day;
  $('#setting-minutes').value = settings.daily_minutes;
  $('#setting-goal').value = settings.daily_goal;
  $('#setting-minimum').value = settings.daily_minimum;
  $$('#setting-retention [data-retention]').forEach(b => b.setAttribute('aria-checked', String(Number(b.dataset.retention) === settings.retention)));
  $('#retention-note').textContent = {0.85:'复习最少，忘得也多一些。适合词很多的时候。', 0.9:'推荐。记忆效果和复习量比较平衡。', 0.95:'忘得更少，但复习明显更频繁。'}[settings.retention] || '';
  $('#setting-typing').checked = settings.typing;
  applyTheme(themeChoice);
}
async function changeSetting(change) {
  if (!settings) return;
  const revision = ++settingsRevision;
  settings = {...settings, ...change};
  renderSettings();
  const write = settingsQueue.then(() => api('settings', change));
  settingsQueue = write.catch(() => {});
  try {
    const saved = await write;
    if (revision === settingsRevision) {
      settings = saved; renderSettings();
      refreshStats({force:true}).catch(() => {}); toast('已保存');
    }
  } catch (error) {
    toast(error.message, true);
    if (revision === settingsRevision) {
      const saved = await api('settings');
      if (revision === settingsRevision) { settings = saved; renderSettings(); }
    }
  }
}

// ------------------------------------------------------------------ events
document.addEventListener('click', async event => {
  const el = event.target.closest('button,[data-open-card],li[data-suggest],a[data-view]');
  if (!el) return;
  try {
    if (el.dataset.view) {
      event.preventDefault();
      if ($('#card-sheet').open) $('#card-sheet').close();
      if (el.dataset.view !== currentView) return navigate(el.dataset.view);
      if (currentView === 'lookup') $('#query').focus();
      return;
    }
    if (el.dataset.suggest) return searchWord(el.dataset.suggest);
    if (el.dataset.search) return searchWord(el.dataset.search);
    if (el.dataset.token) { $('#query').value = el.dataset.token; return searchWord(el.dataset.token); }
    if (el.dataset.speakQuestion) return speakQuestion(review.card, el.dataset.slow === 'true', el);
    if (el.dataset.speak) return speakWord(el.dataset.speak, el.dataset.slow === 'true', el);
    if (el.dataset.editDefinition) return openDefinitionEditor(el.dataset.editDefinition);
    if (el.dataset.openCard) return openCard(el.dataset.openCard);
    if (el.dataset.rating) return await submitRating(el.dataset.rating);
    if (el.dataset.close) return $('#' + el.dataset.close).close();
    if (el.dataset.goBook) { $('#card-sheet').close(); return await Reader.goTo(el.dataset.goBook); }
    if (el.dataset.filter) { clearTimeout(libraryTimer); libraryFilter = el.dataset.filter; $$('#library-filter [data-filter]').forEach(b => b.setAttribute('aria-selected', String(b === el))); return loadLibrary(); }
    if (el.dataset.adjust) return await changeSetting(adjustedSetting(el.dataset.adjust, (settings?.[el.dataset.adjust] ?? 0) + Number(el.dataset.by)));
    if (el.dataset.extraBy) return setExtraCount(Number($('#extra-count').value) + Number(el.dataset.extraBy));
    if (el.dataset.extraNew) return await continueLearning(Number(el.dataset.extraNew));
    if (el.dataset.retention) return changeSetting({retention:Number(el.dataset.retention)});
    if (el.dataset.panel) return showPanel(el.dataset.panel);
    if (el.dataset.themeChoice) { themeChoice = el.dataset.themeChoice; try { localStorage.setItem('leaf-theme', themeChoice); } catch {} return applyTheme(themeChoice); }
    if (el.dataset.chartDay) { $('#week-note').textContent = el.title; return; }
    if (el.dataset.sheetToggle) {
      const id = Number(el.dataset.sheetToggle);
      el.disabled = true;
      try {
        const data = await api('toggle', {id, collection_epoch:sheetCard?.collection_epoch});
        refreshStats({force:true}).catch(() => {});
        if (currentResult?.saved_card?.id === id) { currentResult.saved_card.paused = data.paused; renderResult(); }
        if ($('#card-sheet').open && sheetCard?.id === id) await openCard(id);
        if (currentView === 'library') await loadLibrary();
      } finally { el.disabled = false; }
      return;
    }
    if (el.dataset.sheetRestore) {
      const data = await api('restore', {id:Number(el.dataset.sheetRestore), collection_epoch:sheetCard?.collection_epoch});
      refreshStats({force:true}).catch(() => {});
      $('#card-sheet').close();
      toast('已恢复到生词本');
      if (currentView === 'library') await loadLibrary();
      return;
    }
    if (el.dataset.sheetDelete) {
      const epoch = sheetCard?.collection_epoch;
      if (!await confirmAction('移到回收站？', '该词会退出复习队列。原句和学习记录可以一起恢复。', '移到回收站', true)) return;
      const data = await api('delete', {id:Number(el.dataset.sheetDelete), collection_epoch:epoch}); refreshStats({force:true}).catch(() => {});
      $('#card-sheet').close(); toast('已移到回收站'); if (currentView === 'library') loadLibrary();
      if (currentResult?.saved_card?.id === Number(el.dataset.sheetDelete)) { currentResult.saved_card = null; renderResult(); }
      return;
    }
    switch (el.id) {
      case 'save-word': return saveSurface();
      case 'save-base': return saveBase();
      case 'clear-query': $('#query').value = ''; clearLookup(); updateContextState(); $('#query').focus(); return;
      case 'context-toggle': setContextOpen($('#context-panel').hidden); if (!$('#context-panel').hidden) $('#context').focus(); return;
      case 'retry-query': return searchWord($('#query').value);
      case 'reveal': return revealAnswer();
      case 'cloze-check': return checkCloze();
      case 'cloze-hint': return await useHint();
      case 'cloze-giveup': return checkCloze(true);
      case 'study-defer': return studySubmit('defer');
      case 'study-report': return studySubmit('report', {reason:'ambiguous'});
      case 'study-report-feedback':
        await api('study-report-feedback', lastRated);
        setLastRated(null);
        toast('已标记为题目有歧义');
        return loadReview();
      case 'study-next': return finishSpelling();
      case 'practice-one': return loadReview({manual:true});
      case 'undo-review': return await undoLastRating();
      case 'retry-review': return loadReview();
      case 'retry-library': return loadLibrary();
      case 'reset-library': $('#library-search').value = ''; libraryFilter = 'all'; $$('#library-filter [data-filter]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.filter === 'all'))); return loadLibrary();
      case 'library-more': return loadLibrary(true);
      case 'definition-cancel': if (!definitionBusy) $('#definition-dialog').close(); return;
      case 'definition-restore': return persistDefinition(true);
      case 'import-button':
      case 'restore-button':
        if (importingBackup) return;
        restoreBackup = el.id === 'restore-button';
        return $('#import-file').click();
      case 'quit-button':
        if (await confirmAction('退出 Leaf？', '学习记录已自动保存。后台也会停止，下次启动 Leaf 即可重新打开。', '退出')) {
          await api('quit', {});
          document.body.innerHTML = '<div class="farewell"><div class="done"><h2>学习记录已保存</h2><p class="muted">本地服务已停止，可以关闭这个窗口了。</p></div></div>';
        }
        return;
    }
  } catch (error) { toast(error.message, true); }
});
$('#search-form').addEventListener('submit', event => {
  event.preventDefault();
  if (suggestionIndex >= 0 && suggestions[suggestionIndex]) return searchWord(suggestions[suggestionIndex].word);
  searchWord($('#query').value);
});
$('#query').addEventListener('input', () => { clearLookup(); scheduleSuggestions(); });
$('#query').addEventListener('paste', event => {
  const text = event.clipboardData?.getData('text') || '';
  if (Study.looksLikePassage(text)) { event.preventDefault(); placePassage(text); }
});
$('#query').addEventListener('keydown', event => {
  if (!suggestions.length || $('#suggestions').hidden) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    const n = suggestions.length;
    suggestionIndex = event.key === 'ArrowDown' ? (suggestionIndex + 1) % n : (suggestionIndex < 0 ? n - 1 : (suggestionIndex - 1 + n) % n);
    renderSuggestions();
  } else if (event.key === 'Escape') { event.stopPropagation(); hideSuggestions(); }
});
$('#query').addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== $('#query')) hideSuggestions(); }, 150));
$('#query').addEventListener('focus', () => $('#query').select());
$('#suggestions').addEventListener('mousedown', event => event.preventDefault());
$('#context').addEventListener('input', () => { clearTimeout($('#context').t); $('#context').t = setTimeout(updateContextState, 200); });
$('#definition-form').addEventListener('submit', event => { event.preventDefault(); persistDefinition(); });
$('#definition-text').addEventListener('input', updateDefinitionInput);
$('#definition-dialog').addEventListener('cancel', event => { if (definitionBusy) event.preventDefault(); });
$('#definition-dialog').addEventListener('close', () => { if (!$('#definition-dialog').open) definitionEditor = null; });      // the news of a closing comes late: it may be open again
$('#card-sheet').addEventListener('close', () => { if ($('#card-sheet').open) return; sheetRequest.cancel(); sheetCard = null; sheetResult = null; stopSpeech(); });
$('#card-sheet').addEventListener('click', event => { if (event.target === $('#card-sheet')) $('#card-sheet').close(); });
document.addEventListener('submit', async event => {
  if (event.target.id === 'own-sentence' || event.target.id === 'sheet-sentence') {
    event.preventDefault();
    try { await saveOwnSentence(event.target); } catch (error) { toast(error.message, true); }
  }
});
let libraryTimer;
$('#library-search').addEventListener('input', () => { libraryRequest.cancel(); libraryCursor = null; $('#library-more').hidden = true; clearTimeout(libraryTimer); libraryTimer = setTimeout(() => { if (currentView === 'library') loadLibrary().catch(e => toast(e.message, true)); }, 160); });
$('#library-sort').addEventListener('change', () => { clearTimeout(libraryTimer); loadLibrary(); });
// Keep the minimum at or below the goal, whichever one is changed.
function adjustedSetting(key, value) {
  const limits = {new_per_day:[0, 100], daily_minutes:[0, 180], daily_goal:[1, 500], daily_minimum:[1, 500]};
  const [low, high] = limits[key];
  value = Math.max(low, Math.min(high, Math.round(Number(value) || 0)));
  if (key === 'daily_goal' && value < (settings?.daily_minimum ?? 1)) return {daily_goal:value, daily_minimum:value};
  if (key === 'daily_minimum' && value > (settings?.daily_goal ?? 500)) return {daily_minimum:value, daily_goal:value};
  return {[key]:value};
}
$('.skip-link').addEventListener('click', event => { event.preventDefault(); $('#main').focus(); });
$$('[data-setting]').forEach(input => input.addEventListener('change', event => changeSetting(adjustedSetting(event.target.dataset.setting, event.target.value))));
$('#setting-typing').addEventListener('change', event => changeSetting({typing:event.target.checked}));
$('#speech-accent').addEventListener('change', event => { stopSpeech(); speechAccent = event.target.value; try { localStorage.setItem('leaf-speech-accent', speechAccent); } catch {} });
$('#import-file').addEventListener('change', async event => {
  const file = event.target.files[0];
  if (!file || importingBackup) return;
  const restore = restoreBackup;
  importingBackup = true;
  const actions = [$('#import-button'), $('#restore-button')];
  actions.forEach(button => { button.disabled = true; });
  try {
    if (backupFileLimit != null && file.size > backupFileLimit) throw new Error('备份文件超过大小限制。');
    const response = await fetch('/api/import-file', {
      method:'POST', headers:{'X-Leaf-Token':token, 'Content-Type':'application/octet-stream'}, body:file
    });
    const preview = await response.json();
    if (!response.ok) throw new Error(preview.error || '无法打开备份。');
    const counts = `备份有 ${preview.cards} 个词、${preview.reviews} 条学习记录。`;
    const message = restore
      ? `${counts} 完整恢复会替换当前词汇和学习记录，并还原 ${preview.changed_settings} 项不同的设置。Leaf 会先保存当前数据库。`
      : `${counts} 新增 ${preview.new} 个词，${preview.existing} 个词已有记录，保留本机进度与设置。`;
    if (!await confirmAction(restore ? '用备份完整恢复？' : '合并这份备份？', message, restore ? '完整恢复' : '合并', restore)) return;
    const result = await api('apply-backup', {token:preview.token, restore});
    setLastRated(null);
    clearLookup();
    await loadSettings();
    await refreshStats({force:true});
    toast(restore ? `已恢复 ${result.imported} 个词及学习设置` : `已导入 ${result.imported} 个新词`);
  } catch (error) { toast(error.message, true); }
  finally {
    event.target.value = '';
    importingBackup = false;
    actions.forEach(button => { button.disabled = false; });
  }
});
window.addEventListener('pagehide', stopSpeech);
window.addEventListener('hashchange', () => { const v = location.hash.slice(1); if (v !== currentView || Reader.isOpen) navigate(v); });

document.addEventListener('keydown', event => {
  if (composing(event)) return;
  if (event.key === 'Escape') stopSpeech();
  if (event.repeat || anyDialogOpen() || Reader.isOpen) return;
  const mod = event.ctrlKey || event.metaKey;
  if (mod && event.key.toLowerCase() === 'z' && lastRated && !inField()) { event.preventDefault(); undoLastRating().catch(e => toast(e.message, true)); return; }
  if (currentView === 'review' && review.card) {
    if (event.altKey && event.code === 'KeyP') { event.preventDefault(); playReviewAudio(); return; }
    if (document.activeElement?.id === 'retype-input' && event.key === 'Enter') { event.preventDefault(); checkRetype(); return; }
    if (review.saved && event.key === 'Enter' && !inField()) { event.preventDefault(); finishSpelling(); return; }
    if (document.activeElement?.id === 'cloze-input' && event.key === 'Enter') { event.preventDefault(); checkCloze(); return; }
    if (inField() || mod || event.altKey) return;
    if (event.code === 'Space' && document.activeElement?.tagName !== 'BUTTON') { event.preventDefault(); if (review.card.mode === 'cloze') { if (!review.shown) $('#cloze-input')?.focus(); } else revealAnswer(); return; }
    if (['1', '2', '3'].includes(event.key)) { if ($(`.rate[data-rating="${event.key}"]`)) submitRating(event.key); return; }
    if (event.key.toLowerCase() === 'h') { useHint().catch(error => toast(error.message, true)); return; }
    if (event.key.toLowerCase() === 'p') { playReviewAudio(); return; }
  }
  if (inField() || mod || event.altKey) return;
  if (event.key === '/') { event.preventDefault(); navigate('lookup').then(() => $('#query').focus()); }
  else if (event.key.toLowerCase() === 'r' && currentView !== 'review') navigate('review');
  else if (event.key.toLowerCase() === 's' && currentView === 'lookup' && currentResult) saveCurrent();
  else if (event.key.toLowerCase() === 'p' && currentView === 'lookup' && currentResult) $('#search-result [data-speak]')?.click();
});

// ------------------------------------------------------------------ start
decorate();
Reader.start(); Shelf.start(); Connect.start(); Sync.start();
{
  // The browser extension opens a page it has sent over as /?book=<id>. Otherwise Leaf opens for looking a word up.
  const asked = /^[0-9a-f]{16}$/.exec(new URLSearchParams(location.search).get('book'))?.[0];
  if (location.search) history.replaceState(null, '', '/');
  const opened = navigate(location.hash.slice(1) || (asked ? 'read' : 'lookup')).then(() => asked && Reader.open(asked)).catch(error => toast(error.message, true));
  LeafWindow.only({
    writing,
    waits: () => toast('Leaf 在新窗口里打开了。这里还有没保存的文字，保存或清空以后，这个窗口会自己关掉。', {duration: 3600000}),
    async handOver() {
      stopSpeech();
      return {view: currentView, word: currentView === 'lookup' && currentResult?.query, book: await Reader.handOver()};
    },
    async follow({view, word, book}) {
      await opened;
      if (view !== currentView) await navigate(view);
      if (book) await Reader.open(book.id, book.place).catch(error => toast(error.message, true)); else if (word) await searchWord(word);
    },
    stuck() {
      reportPresence('closed'); gone = true; document.title = 'Leaf 已在另一个窗口打开';
      document.body.innerHTML = '<div class="farewell"><div class="done"><h2>Leaf 已在另一个窗口打开</h2><p class="muted">这个窗口可以关掉了。</p></div></div>';
    },
  });
}
// A link inside the page would add to the window's history.
$('.skip-link').addEventListener('click', event => { event.preventDefault(); $('#main').focus(); });
setInterval(() => { if (!document.hidden && !review.busy && !(currentView === 'review' && !review.card)) refreshStats().catch(() => {}); }, 60000);
$('#review-overview').addEventListener('toggle', event => {
  if (event.target.open) refreshStats().catch(() => {});
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden || Reader.isOpen) return;
  if (currentView === 'review' && !review.card && !review.loading && !extraBusy && !anyDialogOpen()) loadReview();
  else if (currentView === 'read' && !anyDialogOpen()) Shelf.open().catch(() => {});       // the extension may have added a page
  else refreshStats().catch(() => {});
});

// ------------------------------------------------------------------ window presence
// Tell the local service this window is open; when the last window closes the
// service exits, so the next launch always runs the newest Leaf.exe.
// Leaf was started again behind this window: the window starts again too, but never over something being written.
let expiredShown = false, gone = false;
function writing() {
  return $$('textarea, #own-sentence-text, #sheet-sentence-text, #definition-text').some(field => field.checkVisibility() && field.value.trim() && field.value !== field.defaultValue);
}
function expired() {
  if (!writing()) return location.reload();
  if (expiredShown) return;
  expiredShown = true;
  toast('Leaf 重新启动过。把没保存的文字复制下来，再刷新。', {duration: 3600000, actionLabel: '刷新', action: () => location.reload()});
}
const clientId = (crypto.randomUUID && crypto.randomUUID()) || String(Math.random()).slice(2);
function reportPresence(state) {
  if (gone) return Promise.resolve();
  const place = LeafWindow.remember();            // there is no event for a window that was moved
  return fetch('/api/presence', {method:'POST', keepalive:state === 'closed',
    headers:{'Content-Type':'application/json', 'X-Leaf-Token':token},
    body:JSON.stringify({client:clientId, state, title:document.title, ...(place && {window:place})})})
    .then(response => { if (response.status === 403 && state === 'open') expired(); })
    .catch(() => {});
}
reportPresence('open');
setInterval(() => reportPresence('open'), 20000);
new MutationObserver(() => reportPresence('open')).observe($('title'), {childList: true});      // Windows finds the window by its title
window.addEventListener('pagehide', event => { if (!event.persisted) reportPresence('closed'); });
window.addEventListener('pageshow', event => { if (event.persisted) reportPresence('open'); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) reportPresence('open'); });
