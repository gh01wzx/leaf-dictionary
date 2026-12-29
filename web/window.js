'use strict';
// Leaf's own window (Edge or Chrome without its bars) opens where it was left. launch.py asks the browser
// for that place, but a browser that is running already ignores it, so the window sees to it itself, before
// anything is drawn. A tab in an ordinary browser window is never moved.
globalThis.LeafWindow = (() => {
  const KEY = 'leaf-window', SIZE = {w: 1280, h: 880}, LEAST = {w: 480, h: 420};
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
    try { if (!own() || sessionStorage.getItem(KEY)) return; sessionStorage.setItem(KEY, '1'); } catch { return; }      // loaded again: it stays where it is
    const place = kept(), area = room(), filled = outerWidth >= area.w && outerHeight >= area.h;
    const to = place?.max ? area : fit(place, area);
    if (filled && place?.max) return;
    if (Math.abs(outerWidth - to.w) > 2 || Math.abs(outerHeight - to.h) > 2) resizeTo(to.w, to.h);
    if (Math.abs(screenX - to.x) > 2 || Math.abs(screenY - to.y) > 2) moveTo(to.x, to.y);
  }
  let timer = null;
  function start() {
    restore();
    addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(remember, 400); });
  }
  return {start, remember, fit};
})();
if (globalThis.document) LeafWindow.start();
