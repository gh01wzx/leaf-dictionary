const assert = require('node:assert/strict');
const test = require('node:test');
require('../web/wheel.js');

/** Pages turned by these events: [milliseconds, pixels, more]. */
function pages(events) {
  const push = LeafWheel.create();
  return events.reduce((sum, [now, delta, more = {wheelDeltaY: -3 * delta}]) => sum + push({deltaY: delta, ...more}, now), 0);
}
/** One push on a touchpad: the fingers for `hand` ms up to `peak` pixels an event, then what macOS goes on sending. */
function pushed(peak, {from = 1000, hand = 100, every = 16, shake = () => 0, cut = Infinity, way = 1} = {}) {
  const events = [];
  for (let t = 0; t < cut; t += every) {
    const size = t < hand ? peak * (t + every) / hand : peak * Math.exp(-(t - hand) / 325);
    if (t > hand && size < 1) break;
    events.push([from + t + shake(t), way * Math.min(peak, size)]);
  }
  return events;
}

test('one push on a touchpad is one page, gentle or strong, for as long as it runs out', () => {
  for (const every of [8, 11, 16]) for (const peak of [8, 12, 40, 100, 220]) {
    assert.equal(pages(pushed(peak, {every})), 1, `${peak} px every ${every} ms`);
    assert.equal(pages(pushed(peak, {every, way: -1})), -1, 'and back');
  }
});
test('events that come unevenly or two at a time do not turn another page', () => {
  assert.equal(pages(pushed(60, {shake: t => (t * 7919) % 13 - 6})), 1);
  const events = pushed(60), joined = [];
  for (let i = 0; i < events.length; i++) {
    if (i % 9 === 4 && events[i + 1]) { joined.push([events[i + 1][0], events[i][1] + events[i + 1][1]]); i++; } else joined.push(events[i]);
  }
  assert.equal(pages(joined), 1);
});
test('a second push turns a second page, also before the first has run out', () => {
  for (const cut of [450, 700, 1000]) for (const peak of [25, 40, 100]) {
    assert.equal(pages([...pushed(peak, {cut}), ...pushed(peak, {from: 1000 + cut + 60})]), 2, `${peak} px after ${cut} ms`);
  }
  assert.equal(pages([...pushed(40, {cut: 500}), ...pushed(40, {from: 1560, way: -1})]), 0, 'forth and back');
});
test('a wheel with notches turns a page for each, and goes on while it is rolled', () => {
  const notch = {wheelDeltaY: -120};
  assert.equal(pages([[1000, 100, notch]]), 1);
  assert.equal(pages([[1000, 100, notch], [1500, 100, notch], [2000, 100, notch]]), 3);
  assert.equal(pages(Array.from({length: 21}, (_, i) => [1000 + i * 60, 100, notch])), 4, '1.2 seconds without a pause');
  assert.equal(pages([[1000, 66.67, notch], [1400, 66.67, notch]]), 2, 'on a scaled screen');
});
test('sideways counts like down, and lines like pixels', () => {
  const push = LeafWheel.create();
  assert.equal(push({deltaX: -80, deltaY: 3}, 1000), -1);
  assert.equal(LeafWheel.create()({deltaY: 3, deltaMode: 1}, 1000), 1);
});
