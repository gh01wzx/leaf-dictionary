'use strict';
// Words and sentences in running text. Pure functions, no DOM: shared by the reader, the small
// capture window and the browser extension (extension/passage.js is a copy; a test compares them).
globalThis.LeafPassage = (() => {
  const BREAK = '\u2029';                       // a paragraph end; callers put it between blocks
  const WORD = /\p{Script=Latin}[\p{Script=Latin}\p{M}]*(?:['’\-\u2010\u2011]\p{Script=Latin}[\p{Script=Latin}\p{M}]*)*/gu;
  const LIMIT = 420;                            // longest sentence kept as it is
  // A full stop after these does not end a sentence.
  const SHORT = new Set(('mr mrs ms dr prof st sr jr rev hon gen col capt lt sgt gov sen rep pres messrs mme mlle vs etc cf al ' +
    'inc ltd co corp dept univ assn bros no nos vol vols pp ch chap fig figs ed eds trans approx est ' +
    'jan feb mar apr jun jul aug sep sept oct nov dec mon tue tues wed thu thur thurs fri sat sun ' +
    'e.g i.e a.m p.m u.s u.k u.n d.c ph.d b.a m.a').split(' '));
  const CLOSERS = '"\'”’)]»›';
  const isSpace = ch => /\s/.test(ch);

  const clean = text => String(text ?? '').replace(/[\u00ad\u200b-\u200d\u2060\ufeff]/g, '').replace(/\s+/g, ' ').trim();

  // The word touching an offset, as {text, start, end}, or null between words.
  function wordAt(text, offset) {
    const from = Math.max(0, offset - 60), part = text.slice(from, offset + 60);
    for (const match of part.matchAll(WORD)) {
      const start = from + match.index, end = start + match[0].length;
      if (offset >= start && offset <= end) return {text: match[0], start, end};
      if (start > offset) break;
    }
    return null;
  }

  // Where the sentence that ends at position i (a full stop, ! ? or …) really stops, or 0.
  function endsAt(text, i) {
    const mark = text[i];
    if ('。！？'.includes(mark)) return i + 1;
    let after = i + 1;
    // American books print an ellipsis as ". . ."; a sentence that ends there has a fourth dot, or closing quotes.
    const before = /(?:\.\s)*$/.exec(text.slice(Math.max(0, i - 12), i))[0], ahead = /^(?:\s\.)*/.exec(text.slice(after, after + 12))[0];
    const dots = mark === '.' ? 1 + (before.length + ahead.length) / 2 : 1;
    if (dots > 2) after += ahead.length;
    while (after < text.length && '.!?…'.includes(text[after])) after++;
    const closed = after;
    while (after < text.length && CLOSERS.includes(text[after])) after++;
    if (after >= text.length) return after;
    if (dots === 3 && after === closed) return 0;
    if (!isSpace(text[after])) return 0;        // 3.14, example.com, U.S.A
    let next = after;
    while (next < text.length && isSpace(text[next])) next++;
    let lead = next;
    while (lead < text.length && '"\'“‘([«‹—–-'.includes(text[lead])) lead++;
    if (/\p{Ll}/u.test(text[lead] || '')) return 0;       // "What?" he asked.
    if (mark === '.' && dots < 3 && text[i + 1] !== '.') {
      const word = /[\p{L}.]*$/u.exec(text.slice(Math.max(0, i - 20), i))[0].replace(/^\.+/, '');
      if (SHORT.has(word.toLowerCase())) {
        // "at 5 p.m. The" ends; "Mr. Darcy" does not.
        return /^(etc|a\.m|p\.m|inc|ltd|co|corp|jr|sr)$/i.test(word) && /\p{Lu}/u.test(text[lead] || '') && !/^(jr|sr)$/i.test(word) ? after : 0;
      }
      if (/^\p{Lu}$/u.test(word) && word !== 'I') return 0;   // J. K. Rowling
      if (/^(\p{L}\.)+\p{L}$/u.test(word)) return 0;          // U.S. troops
    }
    return after;
  }

  const isHard = (text, i) => text[i] === BREAK || (text[i] === '\n' && /^\n[ \t]*\n/.test(text.slice(i, i + 12)));
  // A run of Chinese between English sentences is a translation, not part of the sentence.
  const isChineseRun = (text, i) => /^[\u3400-\u9fff，、；：“”《》]{4}/.test(text.slice(i, i + 4));

  // The sentence around text[start, end), as {text, start, end} with the word's place inside it.
  function sentenceAt(text, start, end = start) {
    let left = 0, right = text.length;
    for (let i = start - 1; i >= 0; i--) {
      if (isHard(text, i)) { left = i + 1; break; }
      if (/[\u3400-\u9fff]/.test(text[i]) && isChineseRun(text, i - 3)) { left = i + 1; break; }
      if ('.!?…。！？'.includes(text[i])) {
        const stop = endsAt(text, i);
        if (stop && stop <= start) { left = stop; break; }
      }
    }
    for (let i = end; i < text.length; i++) {
      if (isHard(text, i) || isChineseRun(text, i)) { right = i; break; }
      if ('.!?…。！？'.includes(text[i])) {
        const stop = endsAt(text, i);
        if (stop) { right = stop; break; }
      }
    }
    if (right - left > LIMIT) [left, right] = shorten(text, left, right, start, end);
    return trimmed(text, left, right, start, end);
  }

  // Too long for a card: keep whole clauses around the word, else whole words.
  function shorten(text, left, right, start, end) {
    for (const marks of [/[;；]\s/g, /[:：—–]\s?|--/g, /[,，]\s/g]) {
      let a = left, b = right;
      for (const match of text.slice(left, right).matchAll(marks)) {
        const at = left + match.index + match[0].length;
        if (at <= start) a = at;
        else if (at - match[0].length >= end) { b = at - match[0].length; break; }
      }
      if (b - a <= LIMIT && b - a >= 40) return [a, b];
    }
    const side = Math.max(0, Math.floor((LIMIT - (end - start)) / 2));
    let a = Math.max(left, start - side), b = Math.min(right, end + side);
    while (a > left && !isSpace(text[a - 1])) a++;
    while (b < right && !isSpace(text[b])) b--;
    return [a, b];
  }

  function trimmed(text, left, right, start, end) {
    while (left < right && isSpace(text[left])) left++;
    while (right > left && isSpace(text[right - 1])) right--;
    const before = clean(text.slice(left, start)), gap = start > left && isSpace(text[start - 1]) && before ? 1 : 0;
    const sentence = clean(text.slice(left, right)), at = before.length + gap;
    return {text: sentence, start: at, end: at + clean(text.slice(start, end)).length};
  }

  // Text split into words and the rest, for sentences whose words can be clicked.
  function tokens(text) {
    const parts = []; let index = 0;
    for (const match of text.matchAll(WORD)) {
      if (match.index > index) parts.push({text: text.slice(index, match.index), word: false, at: index});
      parts.push({text: match[0], word: true, at: match.index});
      index = match.index + match[0].length;
    }
    if (index < text.length) parts.push({text: text.slice(index), word: false, at: index});
    return parts;
  }

  const words = text => [...String(text).matchAll(WORD)].length;
  // What can be looked up: a word or a short phrase, without a sentence end inside.
  const isPhrase = text => { const n = words(text); return n > 0 && n <= 6 && clean(text).length <= 80 && !/[.!?;:]\s|\n|[\u3400-\u9fff]/.test(text.trim()); };

  return {BREAK, clean, wordAt, sentenceAt, tokens, words, isPhrase};
})();
