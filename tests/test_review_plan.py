"""User-facing review contracts: continuation, truthful counts and due-time scheduling."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

import helpers
import app
from fsrs import Card, State


class ReviewPlanTests(helpers.TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.current = app.day_start(app.study_day(app.now())) + timedelta(hours=3)
        self.clock = patch('app.now', side_effect=lambda: self.current)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def grade(self, card_id, rating=3):
        row = helpers.full_row(card_id)
        return app.rate({'id':card_id, 'rating':rating, 'version':row['card_json'], 'include_next':True})

    def set_state(self, card_id, due, state=State.Review, paused=False):
        card = Card.from_json(helpers.full_row(card_id)['card_json'])
        card.state, card.step = state, None if state == State.Review else 0
        card.stability, card.difficulty = 8, 5
        card.last_review, card.due = self.current - timedelta(days=4), due
        with app.connect() as db:
            db.execute('UPDATE cards SET card_json=?,due=?,paused=? WHERE id=?',
                       (card.to_json(), due.isoformat(), int(paused), card_id))
        return card

    def test_goal_completion_never_blocks_continued_learning(self):
        app.update_settings({'daily_goal':1, 'daily_minimum':1, 'new_per_day':1})
        ids = [helpers.collect(w)['id'] for w in ('bank', 'field', 'exert', 'reluctant')]
        first = app.review_next()['card']
        result = self.grade(first['id'])
        self.assertTrue(result['stats']['goal']['met_goal'])
        self.assertIsNone(result['card'])
        self.assertEqual(result['stats']['queue']['can_add_new'], 3)
        result = app.add_new_today({'count':10, 'request_id':'continue-1', 'day':result['stats']['today']})
        self.assertEqual(result['queue']['new_left'], 3)
        self.assertEqual(result['queue']['extra_new'], 3, 'no phantom slots beyond available words')
        self.assertEqual(app.add_new_today({'count':10, 'request_id':'continue-1'})['queue']['extra_new'], 3)
        for _ in range(3):
            self.grade(app.review_next()['card']['id'])
        result = app.stats()
        self.assertEqual(result['goal']['done'], 4)
        self.assertEqual(result['queue']['new_total'], 0)
        self.assertEqual(result['queue']['can_add_new'], 0)
        self.assertEqual((result['queue']['remaining'], result['queue']['finished']), (0, 4))
        self.assertEqual(result['goal']['new_today'], len(ids))
        self.assertEqual(result['goal']['old_today'], 0)

    def test_concurrent_retries_add_only_one_batch(self):
        app.update_settings({'new_per_day':0})
        for w in ('bank', 'field', 'exert', 'reluctant'):
            helpers.collect(w)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: app.add_new_today({'count':2, 'request_id':'same-click'}), range(3)))
        self.assertEqual([r['queue']['extra_new'] for r in results], [2, 2, 2])
        app.add_new_today({'count':2, 'request_id':'another-click'})
        self.assertEqual(app.stats()['queue']['new_left'], 4)

    def test_day_rollover_rejects_old_top_up_and_resets_daily_counts(self):
        helpers.collect('bank')
        app.update_settings({'new_per_day':0})
        old_day = app.stats()['today']
        app.add_new_today({'count':1, 'request_id':'old', 'day':old_day})
        self.grade(app.review_next()['card']['id'])
        self.current = app.day_start(app.study_day(self.current) + timedelta(days=1))
        with self.assertRaises(app.ReviewConflict):
            app.add_new_today({'count':1, 'request_id':'late-click', 'day':old_day})
        stats = app.stats()
        self.assertEqual(stats['queue']['extra_new'], 0)
        self.assertEqual(stats['goal']['done'], 0)
        self.assertEqual(stats['queue']['due_today'], 0, 'a word answered 记得 is scheduled days ahead')
        self.assertEqual(stats['streak'], 0)  # one word is below the default minimum

    def test_everything_due_today_is_available_now_then_new_words(self):
        old = helpers.collect('bank')['id']
        learning = helpers.collect('field')['id']
        new = helpers.collect('exert')['id']
        later = helpers.collect('reluctant')['id']
        self.set_state(old, self.current - timedelta(days=2))
        self.set_state(learning, self.current, State.Learning)
        self.set_state(later, self.current + timedelta(minutes=30), State.Relearning)
        stats = app.stats()['queue']
        self.assertEqual((stats['due_today'], stats['new_left'], stats['task_total']), (3, 1, 4))
        order = []
        result = {'card':app.review_next()['card']}
        while result['card']:
            order.append(result['card']['id'])
            result = self.grade(result['card']['id'])
        self.assertEqual(order, [old, learning, later, new], 'words due later today do not make the queue wait')
        self.assertEqual(result['stats']['queue']['remaining'], 0)
        self.assertEqual(result['stats']['queue']['finished'], 4)

    def test_delayed_recall_excludes_immediate_repeats_cloze_and_future_records(self):
        first = helpers.collect('bank')['id']
        second = helpers.collect('exert')['id']
        prior = self.set_state(first, self.current).to_json()
        immediate = Card.from_json(prior)
        immediate.last_review = self.current - timedelta(hours=1)
        with app.connect() as db:
            rows = [
                (first, 1, self.current, prior, 'recognize'),
                (first, 3, self.current + timedelta(seconds=1), prior, 'recognize'),
                (second, 3, self.current, prior, 'cloze'),
                (second, 3, self.current, immediate.to_json(), 'recognize'),
                (second, 3, self.current + timedelta(days=1), prior, 'recognize'),
                (second, 3, self.current - timedelta(days=31), prior, 'recognize'),
            ]
            db.executemany('INSERT INTO reviews(card_id,rating,created,log_json,prev_card_json,mode) VALUES(?,?,?,\'{}\',?,?)',
                           [(cid, rating, at.isoformat(), version, mode) for cid, rating, at, version, mode in rows])
        self.current += timedelta(seconds=2)
        result = app.stats()['retention']
        self.assertEqual(result['reviews'], 1)
        self.assertEqual(result['rate'], 0, 'later successful repetition must not erase the delayed failure')

    def test_imported_established_word_is_not_counted_as_a_new_word(self):
        card_id = helpers.collect('bank')['id']
        self.set_state(card_id, self.current)
        result = self.grade(card_id)['stats']
        self.assertEqual(result['goal']['new_today'], 0)
        self.assertEqual(result['goal']['old_today'], 1)

    def test_forecast_excludes_new_and_paused_and_keeps_later_today_separate(self):
        ids = [helpers.collect(w)['id'] for w in ('bank', 'field', 'exert', 'reluctant', 'subtle')]
        tomorrow = app.day_start(app.study_day(self.current) + timedelta(days=1))
        self.set_state(ids[0], self.current + timedelta(minutes=10), State.Learning)
        self.set_state(ids[1], tomorrow)
        self.set_state(ids[2], tomorrow + timedelta(hours=1), paused=True)
        self.set_state(ids[3], tomorrow + timedelta(days=6))
        stats = app.stats()
        self.assertEqual(stats['queue']['due_today'], 1, 'a word due later today is part of today\'s task')
        self.assertEqual(sum(stats['forecast'].values()), 2)
        self.assertEqual(list(stats['forecast'].values()), [1, 0, 0, 0, 0, 0, 1])
        self.assertEqual(stats['queue']['new_total'], 1)
        self.assertEqual(stats['day_ends_at'], tomorrow.isoformat())

    def test_disabling_typing_really_disables_productive_cloze(self):
        card_id = helpers.collect('exert')['id']
        self.set_state(card_id, self.current)
        with app.connect() as db:
            db.execute("INSERT INTO reviews(card_id,rating,created,log_json) VALUES(?,3,?,'{}')",
                       (card_id, (self.current - timedelta(days=4)).isoformat()))
        self.assertEqual(app.review_next()['card']['mode'], 'cloze')
        app.update_settings({'typing':False})
        result = app.review_next()['card']
        self.assertEqual(result['mode'], 'recognize')
        self.assertIsNone(result['cloze'])

    def test_stale_undo_cannot_undo_a_reused_review_id(self):
        card = helpers.collect('bank')
        first = self.grade(card['id'])
        app.undo_review({'review_id':first['review_id'], 'card_id':card['id'], 'version':first['review_version']})
        self.current += timedelta(seconds=1)
        second = self.grade(card['id'], 1)
        self.assertEqual(first['review_id'], second['review_id'], 'SQLite may reuse the deleted latest row ID')
        with self.assertRaises(app.ReviewConflict):
            app.undo_review({'review_id':first['review_id'], 'card_id':card['id'], 'version':first['review_version']})
        self.assertEqual(app.stats()['review_attempts_today'], 1)
        app.undo_review({'review_id':second['review_id'], 'card_id':card['id'], 'version':second['review_version']})
        self.assertEqual(app.stats()['goal']['done'], 0)
        self.assertEqual(app.stats()['queue']['new_left'], 1)


class InSessionRepeatTests(helpers.TempData, unittest.TestCase):
    def test_forgotten_word_returns_after_a_gap_and_until_remembered(self):
        app.update_settings({'new_per_day':6})
        for w in ('bank', 'field', 'exert', 'reluctant', 'subtle', 'whim'):
            helpers.collect(w)
        first = app.review_next()['card']
        app.rate({'id':first['id'], 'rating':1, 'version':first['card_json']})
        shown = []
        for _ in range(3):
            card = app.review_next(last=(shown or [first['id']])[-1])['card']
            self.assertNotEqual(card['id'], first['id'], 'a repeat waits for a few other words')
            app.rate({'id':card['id'], 'rating':3, 'version':card['card_json']})
            shown.append(card['id'])
        repeat = app.review_next(last=shown[-1])['card']
        self.assertEqual(repeat['id'], first['id'])
        self.assertTrue(repeat['repeat'])
        before = helpers.full_row(first['id'])['card_json']
        app.rate({'id':first['id'], 'rating':2, 'version':repeat['card_json']})
        self.assertEqual(helpers.full_row(first['id'])['card_json'], before, 'repeats never change FSRS')
        queue = app.stats()['queue']
        self.assertEqual(queue['repeats'], 1, '费力想起 still needs another pass')
        # When the repeat is all that is left it comes back at once, never a wait screen.
        for _ in range(2):
            card = app.review_next(last=first['id'])['card']
            if card['id'] == first['id']:
                break
            app.rate({'id':card['id'], 'rating':3, 'version':card['card_json']})
        card = app.review_next(last=first['id'])['card']
        self.assertEqual(card['id'], first['id'])
        app.rate({'id':first['id'], 'rating':3, 'version':card['card_json']})
        queue = app.stats()['queue']
        self.assertEqual((queue['remaining'], queue['finished'], queue['task_total']), (0, 6, 6))
        self.assertIsNone(app.review_next()['card'])

    def test_undo_restores_a_repeat(self):
        card_id = helpers.collect('bank')['id']
        card = app.review_next()['card']
        app.rate({'id':card_id, 'rating':1, 'version':card['card_json']})
        repeat = app.review_next()['card']
        result = app.rate({'id':card_id, 'rating':3, 'version':repeat['card_json']})
        self.assertEqual(app.stats()['queue']['remaining'], 0)
        app.undo_review({'review_id':result['review_id']})
        self.assertEqual(app.stats()['queue']['repeats'], 1)
        self.assertTrue(app.review_next()['card']['repeat'])


class GradedCountTests(helpers.TempData, unittest.TestCase):
    def test_same_day_repeats_are_not_counted_as_reviews_or_failures(self):
        card_id = helpers.collect('bank')['id']
        card = app.review_next()['card']
        app.rate({'id':card_id, 'rating':1, 'version':card['card_json']})
        for _ in range(3):
            repeat = app.review_next()['card']
            self.assertTrue(repeat['repeat'])
            app.rate({'id':card_id, 'rating':1, 'version':repeat['card_json']})
        progress = app.card_detail(card_id)['card']['progress']
        self.assertEqual((progress['reviews'], progress['failures'], progress['leech']), (1, 1, False))
        self.assertEqual(app.library(status='struggling'), [], 'one forgotten day is not "常忘"')
        self.assertEqual([r['id'] for r in app.library(status='learning')], [card_id], '学习中 = started, not mastered')
        self.assertEqual(app.library_page()['cards'][0]['failures'], 1)


def sentence(text, pos='', gloss='', translation=''):
    return {'text':text, 'pos':pos, 'gloss':gloss, 'translation':translation, 'source':'词典例句'}


class ClozeSenseTests(unittest.TestCase):
    """A blank tests the meaning shown above it, and that meaning is a common one."""

    def hints(self, core, pool, forms):
        return [(x['text'], x['hint']) for x in app.cloze_pool(core, pool, forms)]

    def test_consort_practises_the_common_sense_not_the_royal_spouse(self):
        core = '【常用】动词：厮混，来往（consort with，多含贬义）\n名词：（君主的）配偶'
        pool = [sentence('She became consort to the king.', '名词', '君主的配偶', '她成为国王的配偶。'),
            sentence('He was warned not to consort with the smugglers.', '动词', '与……交往；结伴', '有人警告他不要和那些走私者来往。'),
            sentence('Her actions do not consort with her principles.', '动词', '相协调；一致', '她的行为与她的原则并不一致。')]
        self.assertEqual(self.hints(core, pool, ['consort']),
            [('He was warned not to consort with the smugglers.', '【常用】动词：厮混，来往（___ with，多含贬义）')])

    def test_a_narrow_or_minor_sense_is_not_used(self):
        core = '【常用】动词：尖叫\n名词：尖叫声；刺耳声\n动词：告密（口语）'
        pool = [sentence('The pig gave a loud squeal when it was moved.', '名词', '猪叫声', '那头猪被挪动时发出一声响亮的尖叫。'),
            sentence('She squealed when the cold water touched her feet.', '动词', '尖声叫喊', '冷水碰到她的脚时，她尖叫了一声。')]
        self.assertEqual(self.hints(core, pool, ['squeal', 'squealed']),
            [('She squealed when the cold water touched her feet.', '【常用】动词：尖叫')])

    def test_one_shared_character_is_not_the_same_sense(self):
        core = '【常用】形容词：有硬皮的，外皮酥脆的\n【常用】形容词：（人）脾气暴躁的，粗暴的'
        pool = [sentence('She sounded crusty on the phone.', '形容词', '粗鲁易怒的；说话生硬的', '她在电话里听起来很生硬。')]
        self.assertEqual(self.hints(core, pool, ['crusty']), [], '硬皮 and 生硬 share only 硬')
        prospect = [sentence('A fine prospect of the valley.', '名词', '眼前的景色', '山谷的美丽景色。')]
        self.assertEqual(self.hints('【常用】名词：前景，可能性', prospect, ['prospect']), [])

    def test_one_character_meanings_match_whole_gloss_items_only(self):
        lump = [sentence('There was a small lump of clay.', '名词', '结块；一团', '桌上有一小团黏土。')]
        self.assertEqual(len(self.hints('【常用】名词：块，团', lump, ['lump'])), 1)
        give = [sentence('The charity administered food to refugees.', '动词', '分发；配给', '慈善机构向难民分发了食物。')]
        self.assertEqual(self.hints('【常用】动词：给（药），施用', give, ['administer', 'administered']), [])

    def test_each_line_keeps_the_sense_that_fits_it_best(self):
        pool = [sentence('Mix the cocoa into the flour.', '名词', '可可粉', '把可可粉拌进面粉里。'),
            sentence('She wore a cocoa dress.', '名词', '可可色', '她穿着一条可可色的裙子。')]
        self.assertEqual([t for t, _ in self.hints('【常用】名词：可可粉', pool, ['cocoa'])], ['Mix the cocoa into the flour.'])

    def test_own_sentences_show_every_line_with_the_answer_hidden(self):
        core = '【常用】形容词：热衷的（an avid reader）\n副词：avidly 热切地（加 -ly）'
        own = {'text':'He is an avid collector.', 'own':True, 'source':'你的阅读'}
        self.assertEqual(self.hints(core, [own], ['avid']),
            [('He is an avid collector.', '【常用】形容词：热衷的（an ___ reader）\n副词：avidly 热切地（加 -ly）')])

    def test_without_a_core_definition_the_gloss_is_the_hint(self):
        pool = [sentence('A squeal of brakes.', '名词', '尖锐的叫声', '')]
        self.assertEqual(self.hints('', pool, ['squeal']), [('A squeal of brakes.', '尖锐的叫声')])


if __name__ == '__main__':
    unittest.main()
