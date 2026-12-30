'use strict';
// The word lists of two computers become one: here a code is shown, there it is typed in. Settings → 同步与备份.
const Sync = (() => {
  let state = {id: 0, phase: 'off'}, joining = false, problem = '', waiting = false, done = '';
  const small = text => `<p class="muted small">${text}</p>`;
  const bad = text => text ? `<p class="error-text" role="alert">${escapeHTML(text)}</p>` : '';

  const outcome = ({added, given}) => added || given ? `同步好了：这台新增 ${added} 个词，另一台新增 ${given} 个词` : '同步好了：两边的词已经一样了';
  function offerHTML() {
    if (state.phase === 'waiting') return `<div class="setting"><div><strong>在另一台电脑上输入</strong><p class="sync-code" aria-label="同步码 ${state.code.split('').join(' ')}">${state.code}</p>${small(`那边也打开“设置 → 同步与备份”。同步码 ${state.minutes} 分钟内有效，只能用一次。`)}</div><button class="button secondary" data-sync="cancel">取消</button></div>`;
    if (state.phase === 'busy') return `<div class="setting"><div><strong>正在同步…</strong>${small('两台电脑都先别关 Leaf。')}</div></div>`;
    const news = state.phase === 'over' ? '同步码已经过期，需要时再显示一个。' : state.phase === 'failed' ? (state.added ? `这台已经新增 ${state.added} 个词。` : '') + state.error : '';
    return `<div class="setting"><div><strong>和另一台电脑同步生词本</strong>${small('两台连着同一个 Wi-Fi，一台显示同步码，另一台输入。两边的生词合在一起，都不会少；两边都有的词，各自保留自己的复习进度。书和划线不同步。')}${bad(news)}${done ? `<p class="sync-done" role="status">${done}</p>` : ''}</div><button class="button secondary" data-sync="offer"${joining ? ' disabled' : ''}>显示同步码</button></div>`;
  }
  function joinHTML() {
    if (state.phase === 'waiting' || state.phase === 'busy') return '';
    return `<div class="setting"><div><strong>输入另一台的同步码</strong>${bad(problem)}</div><form class="inline-field" id="sync-form"><label class="sr-only" for="sync-code">同步码</label><input id="sync-code" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="XXXX-XXXX-XXXX" maxlength="24"${joining ? ' disabled' : ''}><button class="button secondary"${joining ? ' disabled' : ''}>${joining ? '正在同步…' : '同步'}</button></form></div>`;
  }
  function render() {
    const typed = $('#sync-code')?.value, inside = $('#sync').contains(document.activeElement), at = document.activeElement?.id;
    $('#sync').innerHTML = offerHTML() + joinHTML();
    if (typed && $('#sync-code')) $('#sync-code').value = typed;
    if (inside && document.activeElement === document.body) (at && document.getElementById(at) || $('#sync [data-sync]'))?.focus({preventScroll: true});
  }
  async function finished(result) {
    done = outcome(result) + '。';           // stays on the page: nobody may be looking at this computer
    render();
    setLastRated(null);
    clearLookup();
    await refreshStats({force: true});
    toast(outcome(result));
  }
  // One request at a time waits for news, and only while a code is on the screen.
  async function follow() {
    if (waiting) return;
    waiting = true;
    try {
      while (state.phase === 'waiting' || state.phase === 'busy') {
        const latest = await api('sync', {action: 'wait', seen: state.id});
        if (latest.id < state.id) continue;        // an answer from before the newest click
        state = latest; render();
        if (state.phase === 'done') await finished(state);
      }
    } catch (error) { state = {id: 0, phase: 'failed', error: error.message}; render(); }
    finally { waiting = false; }
  }
  async function join(code) {
    joining = true; problem = done = ''; render();
    try {
      const result = await api('sync', {action: 'join', code});
      $('#sync-code').value = '';
      await finished(result);
    } catch (error) { problem = error.message; }
    finally { joining = false; render(); $('#sync-code')?.focus({preventScroll: true}); }
  }
  function start() {
    const root = $('#sync');
    render();
    root.addEventListener('click', async event => {
      const action = event.target.closest('[data-sync]')?.dataset.sync;
      if (!action) return;
      try { problem = done = ''; state = await api('sync', {action}); render(); follow(); }
      catch (error) { state = {id: 0, phase: 'failed', error: error.message}; render(); }
    });
    root.addEventListener('submit', event => {
      event.preventDefault();
      const field = $('#sync-code');
      if (field.value.trim()) join(field.value); else field.focus();
    });
  }
  return {start};
})();
