const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '..', 'web', 'window.js'), 'utf8');
function windowIn({bars = false, screen, at = {}, kept = null, again = false}) {
  const store = values => ({getItem: key => values[key] ?? null, setItem: (key, value) => { values[key] = String(value); }});
  const local = kept ? {'leaf-window': JSON.stringify(kept)} : {}, moves = [];
  const context = {screen: {availLeft: 0, availTop: 0, ...screen}, document: {hidden: false}, matchMedia: query => ({matches: query.includes('standalone') !== bars}), localStorage: store(local),
    navigator: {platform: 'MacIntel'}, sessionStorage: store(again ? {'leaf-window': '1'} : {}), screenX: at.x ?? 10, screenY: at.y ?? 10, outerWidth: at.w ?? 1265, outerHeight: at.h ?? 1380,
    addEventListener() {}, setTimeout, clearTimeout,
    resizeTo(w, h) { moves.push('size'); context.outerWidth = w; context.outerHeight = h; }, moveTo(x, y) { moves.push('place'); context.screenX = x; context.screenY = y; }};
  context.window = context.globalThis = context;
  vm.runInNewContext(source, context);
  return {context, moves, local, place: () => [context.screenX, context.screenY, context.outerWidth, context.outerHeight]};
}
const large = {availWidth: 2560, availHeight: 1400};

test('a first window has the usual size, in the middle of the screen', () => {
  assert.deepEqual(windowIn({screen: large}).place(), [640, 260, 1280, 880]);
  assert.deepEqual(windowIn({screen: {availWidth: 1280, availHeight: 700}}).place(), [0, 0, 1280, 700], 'a small screen is not overfilled');
});
test('a window comes back where it was left, also when the browser was running already', () => {
  assert.deepEqual(windowIn({screen: large, kept: {x: 200, y: 120, w: 1100, h: 700}}).place(), [200, 120, 1100, 700]);
  const {moves} = windowIn({screen: large, kept: {x: 200, y: 120, w: 1100, h: 700}, at: {x: 200, y: 120, w: 1100, h: 700}});
  assert.deepEqual(moves, [], 'nothing jumps when the browser did as asked');
});
test('a window the browser has put somewhere itself does not jump', () => {
  assert.deepEqual(windowIn({screen: large, kept: {x: 200, y: 120, w: 1100, h: 700}, at: {x: 420, y: 90, w: 1000, h: 800}}).moves, []);
  assert.deepEqual(windowIn({screen: large, at: {x: 420, y: 90, w: 1000, h: 800}}).moves, [], 'also when the page knows no place');
});
test('a window left on a screen that is gone, or made tiny, can be seen and used', () => {
  assert.deepEqual(windowIn({screen: large, kept: {x: 5200, y: 300, w: 1500, h: 1000}}).place(), [1060, 300, 1500, 1000]);
  assert.deepEqual(windowIn({screen: large, kept: {x: -3000, y: -900, w: 210, h: 200}}).place(), [0, 0, 480, 420]);
  assert.deepEqual(windowIn({screen: {availLeft: 2560, availTop: 0, availWidth: 1920, availHeight: 1040}, kept: {x: 2700, y: 50, w: 1200, h: 800}, at: {x: 2570, y: 10}}).place(), [2700, 50, 1200, 800], 'the second screen');
});
test('a window that filled the screen does so again and remembers its size from before', () => {
  const full = windowIn({screen: large, kept: {x: 200, y: 120, w: 1100, h: 700, max: true}});
  assert.deepEqual(full.place(), [0, 0, 2560, 1400]);
  full.context.LeafWindow.remember();
  assert.deepEqual(JSON.parse(full.local['leaf-window']), {x: 200, y: 120, w: 1100, h: 700, max: true});
});
test('a tab in the browser, a reload and a minimised window are left alone', () => {
  assert.deepEqual(windowIn({screen: large, bars: true, kept: {x: 1, y: 1, w: 900, h: 600}}).moves, []);
  assert.deepEqual(windowIn({screen: large, again: true, kept: {x: 1, y: 1, w: 900, h: 600}}).moves, []);
  const small = windowIn({screen: large, kept: {x: 200, y: 120, w: 1100, h: 700}});
  small.context.document.hidden = true;
  assert.equal(small.context.LeafWindow.remember(), null);
});
