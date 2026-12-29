'use strict';
// The keyboard in a row of tabs or choices, as every system does it: Tab reaches the chosen one, the arrows go on
// from there and choose. In an open book the arrows turn the page, so there they only do this for who came with Tab:
// after a click of the mouse on a tab they still turn the page.
// giveBack: what is put away hands the keyboard to the button that brought it.
globalThis.LeafGroups = (() => {
  const ITEMS = '[role="tab"], [role="radio"]', STEPS = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1};
  const chosen = el => (el.getAttribute('aria-selected') ?? el.getAttribute('aria-checked')) === 'true';
  const items = group => [...group.querySelectorAll(ITEMS)].filter(el => el.checkVisibility() && !el.disabled);
  let byKeyboard = false;
  addEventListener('pointerdown', () => { byKeyboard = false; }, true);
  addEventListener('keydown', event => {
    if (event.key === 'Tab') {                    // just before the browser looks for the next place
      byKeyboard = true;
      for (const group of document.querySelectorAll('[role="tablist"], [role="radiogroup"]')) {
        const list = items(group), stop = list.find(chosen) || list[0];
        list.forEach(el => { el.tabIndex = el === stop ? 0 : -1; });
      }
      return;
    }
    const step = STEPS[event.key], el = document.activeElement;
    if (!step || event.ctrlKey || event.metaKey || event.altKey || !el?.matches(ITEMS) || Reader.isOpen && !byKeyboard) return;
    const list = items(el.closest('[role="tablist"], [role="radiogroup"]')), row = list[0].offsetTop === list.at(-1).offsetTop;
    if (row && el.matches('[role="tab"]') && /Up|Down/.test(event.key)) return;       // tabs side by side leave these to the page
    event.preventDefault(); event.stopImmediatePropagation();
    const next = list[(list.indexOf(el) + step + list.length) % list.length];
    next.focus(); next.click(); if (next.isConnected) next.focus();
  }, true);
  return {
    get byKeyboard() { return byKeyboard; },
    giveBack(box, button) { if (byKeyboard && box.contains(document.activeElement)) button.focus({preventScroll: true}); },
  };
})();
