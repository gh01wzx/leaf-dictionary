'use strict';
// When the wheel or the touchpad turns a page: one notch, or one push, is one page. A touchpad goes on sending
// after the fingers have left it, on a Mac for a second or more, slower and slower: that is still the same push.
// Only a pause, the other direction, or a movement that gets faster again is a new one.
globalThis.LeafWheel = (() => {
  const PAUSE = 180, REST = 320, ENOUGH = 50, SPAN = 50;      // milliseconds, except ENOUGH: pixels
  /** Answers each wheel event with the pages to turn: 1, -1 or 0. `now` is the time of the event. */
  function create() {
    let sum = 0, way = 0, at = -Infinity, turned = -Infinity;
    let spent = false, slowest = Infinity, run = 0, since = 0;      // after a page: the speed, measured over SPAN
    return function push(event, now) {
      const {deltaX = 0, deltaY = 0, deltaMode = 0, wheelDeltaX = 0, wheelDeltaY = 0} = event, down = Math.abs(deltaY) > Math.abs(deltaX);
      const delta = (down ? deltaY : deltaX) * (deltaMode ? 30 : 1), ticks = Math.abs(down ? wheelDeltaY : wheelDeltaX);
      if (!delta) return 0;
      if (now - at > PAUSE || Math.sign(delta) !== way) { sum = 0; spent = false; way = Math.sign(delta); }
      at = now;
      if (now - turned < REST) { run = 0; since = now; return 0; }
      // A wheel with notches (120 each; a touchpad reports three times its pixels) has no run-out: it turns on while it is rolled.
      const notched = ticks > 0 && ticks % 120 === 0 && Math.abs(ticks - 3 * Math.abs(delta)) > 1;
      if (spent && !notched) {
        run += Math.abs(delta);
        if (now - since < SPAN) return 0;
        const speed = run / (now - since), more = run;
        run = 0; since = now;
        if (speed <= slowest * 1.5 + .3) { slowest = Math.min(slowest, speed); return 0; }
        sum = way * more; spent = false;
      } else sum += delta;
      if (Math.abs(sum) < ENOUGH) return 0;
      sum = 0; turned = now; spent = true; slowest = Infinity;
      return way;
    };
  }
  return {create};
})();
