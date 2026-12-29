'use strict';
// The one movement the style sheets cannot make: when another tab or choice is taken, the line under it (or the
// face behind it) goes there from the old place. It watches what assistive technology reads as well, so no screen
// has to ask for it. Everything else that moves is in style.css, "motion".
(() => {
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  function moved(records) {
    if (still.matches) return;
    const before = new Map(), chosen = ({target, attributeName}) => target.getAttribute(attributeName) === 'true';
    for (const record of records) if (record.oldValue === 'true' && !chosen(record)) before.set(record.target.parentElement, record.target);
    for (const record of records) {
      const el = record.target, from = before.get(el.parentElement);
      if (!from || record.oldValue === 'true' || !chosen(record) || !el.matches('.tabs > *, .segmented > *')) continue;
      const a = from.getBoundingClientRect(), b = el.getBoundingClientRect();
      if (!a.width || !b.width || Math.abs(a.top - b.top) > 2) continue;          // not shown, or in another row
      const style = getComputedStyle(document.documentElement);
      el.animate([{left: a.left - b.left + 'px', right: b.right - a.right + 'px'}, {left: '0px', right: '0px'}],
        {duration: parseFloat(style.getPropertyValue('--d-calm')), easing: style.getPropertyValue('--ease').trim(), pseudoElement: '::after'});
    }
  }
  new MutationObserver(moved).observe(document.documentElement, {subtree: true, attributes: true, attributeOldValue: true, attributeFilter: ['aria-selected', 'aria-checked']});
})();
