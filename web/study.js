'use strict';
// Pure review helpers shared by the page and the Node tests. No DOM access here.
globalThis.LeafStudy = (() => {
  const clean = value => String(value ?? '').normalize('NFKC').replace(/[’‘`]/g, "'")
    .replace(/\s+/g, ' ').trim().toLowerCase();

  function distance(a, b) {
    if (a === b) return 0;
    const row = Array.from({length: b.length + 1}, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      let previous = row[0]; row[0] = i;
      for (let j = 1; j <= b.length; j++) {
        const saved = row[j];
        row[j] = Math.min(row[j] + 1, row[j - 1] + 1, previous + (a[i - 1] === b[j - 1] ? 0 : 1));
        previous = saved;
      }
    }
    return row[b.length];
  }

  // correct: the exact form in the sentence; form: right word, other inflection;
  // close: a small slip (one or two letters); wrong: anything else.
  function checkAnswer(input, cloze) {
    const typed = clean(input);
    if (!typed) return {result: 'empty'};
    const answer = clean(cloze.answer);
    if (typed === answer) return {result: 'correct'};
    if ((cloze.accept || []).some(form => clean(form) === typed)) return {result: 'form'};
    // One slip for ordinary words, two only for long ones, so a different word is not accepted.
    const allowed = answer.length >= 9 ? 2 : 1;
    if (distance(typed, answer) <= allowed) return {result: 'close'};
    return {result: 'wrong'};
  }

  // What a spelling attempt is worth: correct and form (another inflection) are passes;
  // a slip or a hint is not, and hints that gave most of the word away are a failure.
  function spellingOutcome(result, hints, answer) {
    if (result === 'correct' || result === 'form') {
      if (!hints) return result;
      return hints * 2 > String(answer).replace(/[^A-Za-z]/g, '').length ? 'wrong' : 'hint';
    }
    return result === 'close' ? 'close' : 'wrong';
  }

  // Misspelling a word is not forgetting it: 2 says it was recognised, 1 that it was not.
  // Giving up suggests nothing, the learner has to say which it was.
  function suggestedRating(outcome, gaveUp) {
    if (outcome === 'correct' || outcome === 'form') return 3;
    return gaveUp ? null : 2;
  }

  function hint(answer, level) {
    const letters = [...String(answer)];
    let shown = 0;
    return letters.map(ch => {
      if (!/[A-Za-z]/.test(ch)) return ch;
      shown++;
      return shown <= level ? ch : '·';
    }).join('');
  }

  // Words are due on study days (from 04:00), not at a clock time.
  function studyDay(ms) {
    const at = new Date(ms);
    if (at.getHours() < 4) at.setDate(at.getDate() - 1);
    return Date.UTC(at.getFullYear(), at.getMonth(), at.getDate()) / 86400000;
  }
  const daysUntil = (dueISO, nowMs = Date.now()) => studyDay(Date.parse(dueISO)) - studyDay(nowMs);

  function intervalLabel(dueISO, nowMs = Date.now()) {
    const days = daysUntil(dueISO, nowMs);
    if (days <= 0) return '今天';
    if (days === 1) return '明天';
    if (days < 31) return `${days} 天后`;
    if (days < 365) return `${Math.round(days / 30)} 个月后`;
    return `${(days / 365).toFixed(1)} 年后`;
  }

  // Goals describe progress; they never restrict the next learning session.
  const EXTRA_LIMIT = 100;
  function extraCount(value, available) {
    const most = Math.min(EXTRA_LIMIT, Math.max(0, available));
    const wanted = Math.round(Number(value));
    return Math.min(most, Math.max(1, Number.isFinite(wanted) && wanted > 0 ? wanted : 10));
  }

  function reviewPlan(stats, wanted = 10) {
    const q = stats.queue, g = stats.goal;
    const ready = q.remaining ?? q.due ?? 0;
    const available = Math.min(EXTRA_LIMIT, Math.max(0, q.new_total - q.new_left));
    const batch = extraCount(wanted, available);
    return {
      ready, batch, available,
      title: !stats.total ? '从阅读里带回第一个词'
        : !stats.active ? '生词都已暂停'
        : ready ? '继续学习'
        : '今日任务完成',
      description: !stats.total ? '查词后点“加入生词本”，就能开始学习。'
        : !stats.active ? '在生词本恢复想学的词，它们就会重新进入安排。'
        : g.met_goal ? '今天到期的词和新词都学完了，每日目标也已达成。想多学，可以再加一组新词。'
        : batch ? `今天到期的词和新词都学完了。离每日目标还差 ${g.remaining} 个，可以再加一组新词。`
        : '今天到期的词和新词都学完了。'
    };
  }

  function nextRefreshDelay(stats) {
    const now = Date.parse(stats.as_of);
    const moments = [stats.queue.next_due, stats.day_ends_at].filter(Boolean).map(Date.parse);
    const delay = Math.min(60000, ...moments.map(due => due - now + 250));
    return Number.isFinite(delay) ? Math.max(1000, delay) : 60000;
  }

  // Split a pasted passage into clickable English words.
  function tokens(text) {
    const parts = [];
    const pattern = /\p{Script=Latin}[\p{Script=Latin}\p{M}]*(?:['’-]\p{Script=Latin}[\p{Script=Latin}\p{M}]*)*/gu;
    let index = 0, match;
    while ((match = pattern.exec(text))) {
      if (match.index > index) parts.push({text: text.slice(index, match.index), word: false});
      parts.push({text: match[0], word: true});
      index = match.index + match[0].length;
    }
    if (index < text.length) parts.push({text: text.slice(index), word: false});
    return parts;
  }

  // Letter-by-letter comparison for spelling feedback: which typed letters were right, and which
  // letters of the answer were missed or different. Alignment is a minimal edit path (case-insensitive).
  function letterDiff(input, answer) {
    const a = Array.from(String(input ?? '').trim()), b = Array.from(String(answer ?? ''));
    const same = (x, y) => x.toLowerCase() === y.toLowerCase();
    const cost = Array.from({length: a.length + 1}, (_, i) => Array.from({length: b.length + 1}, (_, j) => i + j));
    for (let i = 1; i <= a.length; i++) {
      for (let j = 1; j <= b.length; j++) {
        cost[i][j] = Math.min(cost[i - 1][j] + 1, cost[i][j - 1] + 1, cost[i - 1][j - 1] + (same(a[i - 1], b[j - 1]) ? 0 : 1));
      }
    }
    const typed = [], expected = [];
    let i = a.length, j = b.length;
    while (i > 0 || j > 0) {
      if (i > 0 && j > 0 && cost[i][j] === cost[i - 1][j - 1] + (same(a[i - 1], b[j - 1]) ? 0 : 1)) {
        const ok = same(a[i - 1], b[j - 1]);
        typed.unshift({char: a[i - 1], ok}); expected.unshift({char: b[j - 1], ok}); i--; j--;
      } else if (i > 0 && cost[i][j] === cost[i - 1][j] + 1) {
        typed.unshift({char: a[i - 1], ok: false}); i--;
      } else {
        expected.unshift({char: b[j - 1], ok: false}); j--;
      }
    }
    return {typed, expected};
  }

  function looksLikePassage(text) {
    const value = String(text).trim();
    const words = value.split(/\s+/).length;
    return value.length > 120 || words >= 9 || (words > 1 && /[.!?;:。！？\n]/.test(value));
  }

  return {clean, distance, letterDiff, checkAnswer, spellingOutcome, suggestedRating, hint, daysUntil, intervalLabel, extraCount, reviewPlan, nextRefreshDelay, tokens, looksLikePassage};
})();
