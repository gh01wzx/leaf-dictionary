const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'web', 'study.js'), 'utf8'), context);
const Study = context.LeafStudy;
const cloze = {answer: 'exerted', accept: ['exerted', 'exert', 'exerts', 'exerting']};

test('exact form in the sentence is correct, ignoring case, spaces and curly quotes', () => {
  assert.equal(Study.checkAnswer('  Exerted ', cloze).result, 'correct');
  assert.equal(Study.checkAnswer('don’t', {answer: "don't", accept: ["don't"]}).result, 'correct');
});

test('another form of the right word is recognised separately from a spelling slip', () => {
  assert.equal(Study.checkAnswer('exerts', cloze).result, 'form');
  assert.equal(Study.checkAnswer('exerded', cloze).result, 'close');
  assert.equal(Study.checkAnswer('excited', cloze).result, 'wrong');
  assert.equal(Study.checkAnswer('', cloze).result, 'empty');
});

test('letter comparison marks wrong, extra and missing letters', () => {
  const show = items => items.map(item => item.ok ? item.char : `[${item.char}]`).join('');
  let diff = Study.letterDiff('recieve', 'receive');
  assert.equal(show(diff.typed), 'rec[i][e]ve');
  assert.equal(show(diff.expected), 'rec[e][i]ve');
  diff = Study.letterDiff('acomodate', 'accommodate');
  assert.equal(show(diff.typed), 'acomodate');
  assert.equal(diff.expected.filter(item => !item.ok).map(item => item.char).join(''), 'cm');
  diff = Study.letterDiff('Field', 'field');
  assert.ok(diff.typed.every(item => item.ok));
  assert.equal(Study.letterDiff('', 'cat').expected.length, 3);
});

test('short words tolerate only one slip', () => {
  const short = {answer: 'aide', accept: ['aide']};
  assert.equal(Study.checkAnswer('aid', short).result, 'close');
  assert.equal(Study.checkAnswer('ai', short).result, 'wrong');
});

test('suggested ratings follow how the recall went', () => {
  assert.equal(Study.suggestedRating('correct'), 3);
  assert.equal(Study.suggestedRating('form'), 3);
  for (const missed of ['close', 'hint', 'wrong']) assert.equal(Study.suggestedRating(missed), 2, 'a misspelling is not forgetting');
  assert.equal(Study.suggestedRating('wrong', true), null, 'giving up: the learner decides');
});

test('hints and slips are not passes; giving most of the word away is a failure', () => {
  assert.equal(Study.spellingOutcome('correct', 0, 'exerted'), 'correct');
  assert.equal(Study.spellingOutcome('form', 0, 'exerted'), 'form');
  assert.equal(Study.spellingOutcome('correct', 2, 'exerted'), 'hint');
  assert.equal(Study.spellingOutcome('correct', 5, 'exerted'), 'wrong');
  assert.equal(Study.spellingOutcome('close', 1, 'exerted'), 'close');
  assert.equal(Study.spellingOutcome('wrong', 0, 'exerted'), 'wrong');
});

test('hints reveal letters one at a time and keep spaces', () => {
  assert.equal(Study.hint('take off', 1), 't··· ···');
  assert.equal(Study.hint('take off', 5), 'take o··');
});

test('interval labels are readable', () => {
  const now = Date.parse('2026-11-18T10:00:00Z');
  assert.equal(Study.intervalLabel('2026-11-18T10:00:30Z', now), '今天');
  assert.equal(Study.intervalLabel('2026-11-19T10:00:00Z', now), '明天');
  assert.equal(Study.intervalLabel('2026-11-25T10:00:00Z', now), '7 天后');
  assert.equal(Study.intervalLabel('2027-02-18T10:00:00Z', now), '3 个月后');
});

test('due dates are study days: a word due tomorrow afternoon is due 明天, not in 18 hours', () => {
  const at = (day, hour, minute = 0) => new Date(2026, 10, day, hour, minute);
  const until = (due, now) => Study.daysUntil(due.toISOString(), now.getTime());
  assert.equal(until(at(19, 16), at(18, 22)), 1);
  assert.equal(Study.intervalLabel(at(19, 16).toISOString(), at(18, 22).getTime()), '明天');
  assert.equal(until(at(18, 23), at(18, 6)), 0, 'later today is today');
  assert.equal(until(at(19, 3, 59), at(18, 22)), 0, 'before 04:00 still belongs to the day before');
  assert.equal(until(at(19, 4), at(18, 22)), 1);
  assert.equal(until(at(17, 22), at(18, 6)), -1);
});

test('goals never hide continuation; only the available word pool limits a batch', () => {
  const stats = {total:915, active:915, goal:{met_goal:true, remaining:0}, queue:{remaining:0, new_total:854, new_left:0}};
  assert.equal(Study.reviewPlan(stats).batch, 10);
  assert.equal(Study.reviewPlan(stats).title, '今日任务完成');
  assert.match(Study.reviewPlan(stats).description, /目标也已达成/);
  stats.goal.met_goal = false;
  assert.equal(Study.reviewPlan(stats).batch, 10);
  assert.equal(Study.reviewPlan(stats, 35).batch, 35, 'the learner picks the number');
  assert.equal(Study.reviewPlan(stats).available, 100);
  assert.deepEqual([0, -5, 'x', 3.4, 500].map(value => Study.extraCount(value, 854)), [10, 10, 10, 3, 100]);
  stats.queue.new_total = 4;
  assert.equal(Study.reviewPlan(stats).batch, 4);
  stats.queue.new_left = 4;
  assert.equal(Study.reviewPlan(stats).batch, 0);
  stats.queue.remaining = 4;
  assert.equal(Study.reviewPlan(stats).title, '继续学习');
  stats.active = 0;
  assert.equal(Study.reviewPlan(stats).title, '生词都已暂停');
  stats.total = 0;
  assert.equal(Study.reviewPlan(stats).title, '从阅读里带回第一个词');
});

test('reviews put off to later days are offered before more new words', () => {
  const stats = {total:915, active:915, goal:{met_goal:true, remaining:0},
    queue:{remaining:0, new_total:500, new_left:0, held_words:150, seconds:{new:15, review:9, upkeep:60}}};
  let plan = Study.reviewPlan(stats, 20);
  assert.deepEqual([plan.batch, plan.available, plan.held], [20, 100, 150]);
  assert.equal(plan.title, '今天这份复习做完了');
  assert.match(plan.description, /还有 150 个到期的词/);
  assert.equal(Study.extraLabel(stats.queue, 20), '再复习 20 个');
  assert.equal(Study.extraCost(stats.queue, 20), '约 3 分钟');
  stats.queue.held_words = 0;
  plan = Study.reviewPlan(stats, 20);
  assert.equal(plan.title, '今日任务完成');
  assert.equal(Study.extraLabel(stats.queue, 20), '再学 20 个新词');
});

test('adding new words says what they cost later, not only today', () => {
  const q = {held_words:0, seconds:{new:15, review:9, upkeep:60}};
  assert.equal(Study.extraCost(q, 4), '今天约 1 分钟；之后一个月平均每天多复习不到 1 分钟。');
  assert.equal(Study.extraCost(q, 40), '今天约 10 分钟；之后一个月平均每天多复习约 1 分钟。如果天天加这么多，每天光复习就要约 40 分钟。');
  assert.equal(Study.extraCost({}, 40), '');
});

test('idle refresh respects actual due time and the study-day boundary', () => {
  const stats = {as_of:'2026-11-20T10:00:00Z', queue:{next_due:'2026-11-20T10:00:20Z'}, day_ends_at:'2026-11-20T15:00:00Z'};
  assert.equal(Study.nextRefreshDelay(stats), 20250);
  stats.queue.next_due = '2026-11-21T10:00:00Z';
  assert.equal(Study.nextRefreshDelay(stats), 60000);
  stats.day_ends_at = '2026-11-20T10:00:03Z';
  assert.equal(Study.nextRefreshDelay(stats), 3250);
  stats.queue.next_due = '2026-11-20T09:00:00Z';
  assert.equal(Study.nextRefreshDelay(stats), 1000, 'never spin in an immediate request loop');
});

test('pasted passages are detected and split into clickable words', () => {
  assert.equal(Study.looksLikePassage('take off'), false);
  assert.equal(Study.looksLikePassage('put up with'), false);
  assert.equal(Study.looksLikePassage('a storm in a teacup'), false);
  assert.equal(Study.tokens('ménage, déjà vu.')[0].text, 'ménage');
  assert.equal(Study.looksLikePassage('Her choices are informed by years of experience.'), true);
  const parts = Study.tokens("It's informed, isn't it?");
  assert.equal(JSON.stringify(parts.filter(p => p.word).map(p => p.text)), JSON.stringify(["It's", 'informed', "isn't", 'it']));
  assert.equal(parts.map(p => p.text).join(''), "It's informed, isn't it?");
});
