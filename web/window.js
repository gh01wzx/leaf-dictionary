'use strict';
// Leaf's own window (Edge or Chrome without its bars) opens where it was left. The browser keeps that place itself.
// Only when it knows none, the first time, it puts the window in the corner of the screen; then the window sees to
// it here, before anything is drawn. Anywhere else it stays: a window that jumps is worse than one a little off.
// A tab in an ordinary browser window is never moved.
// There is one such window: the newest takes over from the one before (`only`).
globalThis.LeafWindow = (() => {
  let born = 0;                                    // when this window opened; loading the page again does not make it newer
  const KEY = 'leaf-window', SIZE = {w: 1280, h: 880}, LEAST = {w: 480, h: 420};
  const CORNER = 24;                               // browsers leave 10 there, on a Mac 22
  const own = () => matchMedia('(display-mode: standalone)').matches;
  const room = () => ({x: screen.availLeft || 0, y: screen.availTop || 0, w: screen.availWidth, h: screen.availHeight});
  const kept = () => { try { return JSON.parse(localStorage.getItem(KEY)); } catch { return null; } };

  /** Where a window goes: as it was left, but on the screen there is now, and never too small to use. */
  function fit(place, area) {
    const w = Math.min(area.w, Math.max(LEAST.w, place?.w || SIZE.w)), h = Math.min(area.h, Math.max(LEAST.h, place?.h || SIZE.h));
    const within = (at, from, length, size) => Math.round(Math.max(from, Math.min(at, from + length - size)));
    const x = Number.isFinite(place?.x) ? place.x : area.x + (area.w - w) / 2, y = Number.isFinite(place?.y) ? place.y : area.y + (area.h - h) / 2;
    return {x: within(x, area.x, area.w, w), y: within(y, area.y, area.h, h), w, h};
  }
  /** The place now, or null while the window is minimised. A window that fills the screen keeps the size it had before. */
  function now() {
    if (!own() || document.hidden || outerWidth < 200 || outerHeight < 200) return null;
    const area = room(), before = kept();
    if (outerWidth >= area.w && outerHeight >= area.h) return {...(before || fit(null, area)), max: true};
    return {x: screenX, y: screenY, w: outerWidth, h: outerHeight};
  }
  function remember() {
    const place = now();
    if (place) try { localStorage.setItem(KEY, JSON.stringify(place)); } catch { /* not remembered */ }
    return place;
  }
  function restore() {
    try { if (!own() || (born = Number(sessionStorage.getItem(KEY)))) return; sessionStorage.setItem(KEY, born = Date.now()); } catch { return; }      // loaded again: it stays where it is
    const place = kept(), area = room(), filled = outerWidth >= area.w && outerHeight >= area.h;
    const to = place?.max ? area : fit(place, area);
    if (filled && place?.max || screenX - area.x > CORNER || screenY - area.y > CORNER) return;
    if (Math.abs(outerWidth - to.w) > 2 || Math.abs(outerHeight - to.h) > 2) resizeTo(to.w, to.h);
    if (Math.abs(screenX - to.x) > 2 || Math.abs(screenY - to.y) > 2) moveTo(to.x, to.y);
  }

  // ---------------------------------------------------------------- one window
  // A browser lets a window close itself only as long as it has seen a single page. So in Leaf's own window
  // nothing is added to the browser's history, and the way back is kept here. A tab uses the browser's.
  const past = [];
  function visit(state, hash) {
    if (!own()) return history.pushState(state, '', hash);
    past.push([history.state, location.hash]);
    if (past.length > 50) past.shift();
    history.replaceState(state, '', hash);
  }
  function back() {
    if (!own()) return history.back();
    const [state, hash] = past.pop() || [null, location.hash], moved = hash !== location.hash;
    history.replaceState(state, '', hash);
    dispatchEvent(new PopStateEvent('popstate', {state}));
    if (moved) dispatchEvent(new Event('hashchange'));
  }
  /** What goes back in a browser does so here: the side button of a mouse, Alt+← (⌘[ on a Mac). */
  function backKeys() {
    const mac = /^Mac/.test(navigator.platform);
    addEventListener('mouseup', event => { if (event.button === 3) back(); });
    addEventListener('keydown', event => {
      if (mac ? event.metaKey && event.key === '[' : event.altKey && event.key === 'ArrowLeft') { event.preventDefault(); event.stopImmediatePropagation(); back(); }
    }, true);
  }

  /** The newest window is Leaf's window, whatever opened it: the one before hands over what it shows and closes.
   *  writing(): text in it would be lost, so it stays until that is gone, and waits() says so once.
   *  handOver(): everything is saved; answers what it shows. follow(shown): the new window goes there.
   *  stuck(): the browser did not let it close. */
  function only({writing, waits, handOver, follow, stuck}) {
    if (!own() || !globalThis.BroadcastChannel) return;
    const name = Math.random().toString(36).slice(2), line = new BroadcastChannel(KEY), began = performance.now();
    let touched = false, waiting = null, leaving = false;
    for (const kind of ['pointerdown', 'keydown']) addEventListener(kind, () => { touched = true; }, {capture: true, once: true});
    async function giveWay(to) {
      if (leaving) return;
      if (writing()) {
        if (!waiting) { waiting = setInterval(() => giveWay(to), 2000); waits(); }
        return;
      }
      leaving = true; clearInterval(waiting); remember();
      const shown = await handOver().catch(() => null);
      line.postMessage({to, shown}); line.close();
      window.close();
      setTimeout(stuck, 600);
    }
    const here = () => line.postMessage({name, born});
    line.onmessage = ({data}) => {
      if (data.to) { if (data.to === name && data.shown && !touched && performance.now() - began < 4000) follow(data.shown); }      // later it would take the page from under a hand
      else if (data.born > born || data.born === born && data.name > name) giveWay(data.name);
      else if (!leaving) here();                          // an older one that was loaded again: now it knows
    };
    here();
  }

  let timer = null;
  function start() {
    restore();
    addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(remember, 400); });
    addEventListener('blur', remember);                   // moved, and then another program: there is no event for the move
    if (own()) backKeys();
  }
  return {start, remember, fit, visit, back, only};
})();
if (globalThis.document) LeafWindow.start();
