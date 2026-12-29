'use strict';
// Highlights: passages the reader draws in a book, never words to learn. Pure functions, no DOM,
// shared by the reader (reader.js) and the list of all highlights (shelf.js).
// A place is {n, block, start, last, stop}: from character `start` of `block` to character `stop` of block `last`, in chapter n.
globalThis.LeafMarks = (() => {
  // Amber is the word being looked up and green a collected word, so neither is a pen. Older highlights may still have them.
  const PENS = {blue: '蓝', purple: '紫', pink: '粉'}, PAINTS = [...Object.keys(PENS), 'yellow', 'green'];
  const earlier = (block, at, other, to) => block < other || block === other && at < to;
  const order = (a, b) => a.n - b.n || a.block - b.block || a.start - b.start;
  // They share at least one character.
  const meets = (a, b) => a.n === b.n && earlier(a.block, a.start, b.last, b.stop) && earlier(b.block, b.start, a.last, a.stop);
  const inside = (a, b) => a.n === b.n && !earlier(a.block, a.start, b.block, b.start) && !earlier(b.last, b.stop, a.last, a.stop);
  // Drawing over a highlight makes one of the two.
  function join(a, b) {
    const [first, final] = [earlier(b.block, b.start, a.block, a.start) ? b : a, earlier(a.last, a.stop, b.last, b.stop) ? b : a];
    return {n: a.n, block: first.block, start: first.start, last: final.last, stop: final.stop};
  }
  // What a paragraph's selection means: {start, stop} on whole words, or {word: true} for a click whose hand slipped inside one word.
  function snap(text, start, stop, clicks = 1) {
    const {wordAt} = LeafPassage;
    while (start < stop && /\s/.test(text[start])) start++;
    while (stop > start && /\s/.test(text[stop - 1])) stop--;
    if (start === stop) return null;
    const a = wordAt(text, start), b = wordAt(text, stop), left = a && a.end > start ? a : null, right = b && b.start < stop ? b : null;
    if (left && right && left.start === right.start && (clicks === 2 || start > left.start || stop < left.end)) return {start: left.start, stop: left.end, word: true};
    if (!/[\p{L}\p{N}]/u.test(text.slice(start, stop))) return null;
    return {start: left ? left.start : start, stop: right ? right.end : stop};
  }
  // For notes elsewhere: Markdown, chapter by chapter.
  function markdown(title, marks, chapterOf) {
    let part = null;
    const text = [...marks].sort(order).map(mark => {
      const chapter = chapterOf(mark) || '', head = chapter && chapter !== part ? `\n## ${chapter}\n` : '';
      part = chapter;
      return `${head}\n> ${mark.text.replace(/\n/g, '\n> ')}\n${mark.note ? `\n${mark.note}\n` : ''}`;
    }).join('');
    return `# ${title}\n${text}`;
  }
  return {PENS, PAINTS, order, meets, inside, join, snap, markdown};
})();
