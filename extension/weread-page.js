'use strict';
// WeRead draws its text on a canvas, one letter at a time, so there is nothing to select. This
// script runs inside the WeRead page and notes each letter and where it was drawn. It answers
// one question: which text is at this place? Nothing is stored or sent anywhere.
(() => {
  const pages = new Map();                      // canvas -> its letters, in the order drawn
  const proto = CanvasRenderingContext2D.prototype, draw = proto.fillText, wipe = proto.clearRect;
  const sizes = new Map();
  const fontSize = font => {
    if (!sizes.has(font)) sizes.set(font, parseFloat(/([\d.]+)px/.exec(font)?.[1]) || 16);
    return sizes.get(font);
  };

  function page(canvas) {
    let found = pages.get(canvas);
    if (!found || found.width !== canvas.width || found.height !== canvas.height) {   // resizing clears a canvas
      found = {width: canvas.width, height: canvas.height, letters: []};
      pages.set(canvas, found);
      for (const other of pages.keys()) if (other !== canvas && !other.isConnected && pages.size > 40) pages.delete(other);
    }
    return found;
  }
  proto.fillText = function (text, x, y) {
    try {
      const m = this.getTransform(), {width, height, letters} = page(this.canvas), size = fontSize(this.font);
      let at = x;
      for (const ch of String(text)) {
        const w = this.measureText(ch).width;
        letters.push({ch, x: (m.a * at + m.e) / width, y: (m.d * y + m.f) / height, w: m.a * w / width, h: m.d * size / height});
        at += w;
      }
    } catch { /* the page's own drawing always goes on */ }
    return draw.apply(this, arguments);
  };
  proto.clearRect = function (x, y, w, h) {
    try {
      const m = this.getTransform(), known = pages.get(this.canvas);
      if (known) {
        const {width, height} = known, left = (m.a * x + m.e) / width, top = (m.d * y + m.f) / height;
        const right = left + m.a * w / width, bottom = top + m.d * h / height;
        known.letters = known.letters.filter(g => g.x + g.w / 2 < left || g.x + g.w / 2 > right || g.y < top || g.y - g.h > bottom);
      }
    } catch { /* as above */ }
    return wipe.apply(this, arguments);
  };

  const CJK = /[\u3400-\u9fff\u3000-\u303f]/;
  // WeRead's typesetting turns English punctuation into full-width marks.
  const NARROW = {'，': ',', '；': ';', '：': ':', '？': '?', '！': '!', '（': '(', '）': ')'};
  const middle = values => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)] || 0;

  // The letters of one canvas in lines, in the order they were drawn.
  function linesOf(canvas) {
    const box = canvas.getBoundingClientRect(), lines = [];
    let line = null;
    for (const g of pages.get(canvas).letters) {
      const letter = {ch: g.ch, left: box.left + g.x * box.width, width: g.w * box.width, base: box.top + g.y * box.height, size: g.h * box.height};
      if (!line || Math.abs(letter.base - line.base) > letter.size * .45) lines.push(line = {base: letter.base, size: letter.size, letters: []});
      line.letters.push(letter);
    }
    return lines;
  }
  // All letters on the page as text: lines joined with spaces, paragraphs with a break mark.
  function reading() {
    const canvases = [...pages.keys()].filter(c => c.isConnected && c.getClientRects().length)
      .sort((a, b) => a.compareDocumentPosition(b) & 4 ? -1 : 1);
    let text = ''; const places = [];           // places[i]: the letter behind text[i]
    const add = (string, letter) => { for (let i = 0; i < string.length; i++) places.push(letter); text += string; };
    let above = null;
    for (const canvas of canvases) {
      const lines = linesOf(canvas), steps = lines.slice(1).map((l, i) => l.base - lines[i].base).filter(step => step > 0);
      // Most lines follow another line of their paragraph; a clearly larger step starts a new one.
      const usual = Math.min(middle(steps) || Infinity, ...steps.filter(step => step > (lines[0]?.size || 0) * 1.1)), edge = Math.min(...lines.map(l => l.letters[0].left));
      lines.forEach((line, i) => {
        const chinese = line.letters.filter(g => CJK.test(g.ch)).length > line.letters.length / 4;
        if (above) {
          const apart = i > 0 && line.base - above.base > usual * 1.25, indented = i > 0 && line.letters[0].left - edge > line.size * .8;
          const resized = Math.abs(line.size - above.size) > above.size * .12;
          if (apart || resized || chinese !== above.chinese || (indented && /[.!?…"”'’)]\s*$/.test(text))) add('\u2029', null);
          else if (!/\s$/.test(text) && !/\p{L}[-\u2010]$/u.test(text) && !chinese) add(' ', null);
        }
        let last = null;
        for (const letter of line.letters) {
          const spaced = last && letter.left - (last.left + last.width) > letter.size * .18;
          const after = last && NARROW[last.ch] && last.ch !== '（';
          if (!chinese && !/\s$/.test(text) && ((spaced && /[\p{L}\p{N}“‘("']/u.test(letter.ch)) || (after && /[\p{L}\p{N}“‘(]/u.test(letter.ch)))) add(' ', null);
          add(!chinese && NARROW[letter.ch] || letter.ch, letter);
          last = letter;
        }
        above = {base: line.base, size: line.size, chinese};
      });
    }
    return {text, places};
  }

  const answer = value => document.dispatchEvent(new CustomEvent('leaf-weread-answer', {detail: JSON.stringify(value)}));
  document.addEventListener('leaf-weread-ask', event => {
    let ask;
    try { ask = JSON.parse(event.detail); } catch { return; }
    const {text, places} = reading();
    const hit = [];
    places.forEach((g, i) => {
      if (!g) return;
      const x = g.left + g.width / 2, y = g.base - g.size * .35;
      const inside = ask.rects
        ? ask.rects.some(r => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom)
        : ask.x >= g.left - 1 && ask.x <= g.left + g.width + 1 && ask.y >= g.base - g.size * 1.1 && ask.y <= g.base + g.size * .4;
      if (inside) hit.push(i);
    });
    if (!hit.length) return answer(null);
    let start = hit[0], end = hit[hit.length - 1] + 1;
    if (!ask.rects) {                           // a point: the whole word around it
      const part = /[\p{Script=Latin}\p{M}'’\-\u2010]/u;
      while (start > 0 && part.test(text[start - 1])) start--;
      while (end < text.length && part.test(text[end])) end++;
    }
    const letters = places.slice(start, end).filter(Boolean), a = letters[0];
    const line = letters.filter(g => Math.abs(g.base - a.base) < a.size * .45), z = line[line.length - 1];
    // Only the neighbourhood is needed for one sentence.
    const from = Math.max(0, start - 3000), to = Math.min(text.length, end + 3000);
    answer({text: text.slice(from, to), start: start - from, end: end - from,
      rect: {left: a.left, top: a.base - a.size, right: z.left + z.width, bottom: a.base + a.size * .32}});
  });
})();
