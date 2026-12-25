"""User-facing review contracts: continuation, truthful counts and due-time scheduling."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

import helpers
import app
from fsrs import Card, Rating, State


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

    def test_delayed_recall_excludes_immediate_repeats_and_future_records(self):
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
        self.assertEqual(result['reviews'], 2)
        self.assertEqual(result['rate'], .5, 'later successful repetition must not erase the delayed failure')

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
        self.assertEqual((progress['reviews'], progress['failures'], progress['leech']), (1, 0, False))
        self.assertEqual(app.library(status='struggling'), [], 'one forgotten day is not "常忘"')
        self.assertEqual([r['id'] for r in app.library(status='learning')], [card_id], '学习中 = started, not mastered')
        self.assertEqual(app.library_page()['cards'][0]['failures'], 0)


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


class Clock(helpers.TempData):
    """A movable clock; `answer` grades a word as the page does."""

    def setUp(self):
        super().setUp()
        self.current = app.day_start(app.study_day(app.now())) + timedelta(hours=18)
        clock = patch('app.now', side_effect=lambda: self.current)
        clock.start()
        self.addCleanup(clock.stop)

    def answer(self, card_id, rating=3, result=None):
        card = app.review_next(focus=card_id)['card']
        self.assertEqual(card['id'], card_id)
        outcome = app.rate({'id':card_id, 'rating':rating, 'version':card['card_json'], 'mode':card['mode'],
            'result':(result or 'correct') if card['mode'] == 'cloze' else None})
        self.current += timedelta(minutes=1)
        return card['mode'], outcome

    def next_due(self, card_id, hour=12):
        day = app.study_day(datetime.fromisoformat(helpers.full_row(card_id)['due']))
        self.current = app.day_start(day) + timedelta(hours=hour)

    def progress(self, card_id):
        return app.card_detail(card_id)['card']['progress']


class StudyDayScheduleTests(Clock, unittest.TestCase):
    def test_a_review_earlier_on_the_next_day_counts_as_a_whole_day(self):
        early, late = helpers.collect('bank')['id'], helpers.collect('exert')['id']
        for card_id in (early, late):
            self.answer(card_id, 2)
            self.answer(card_id, 3)       # the repeat that finishes the day
        day = app.day_start(app.study_day(self.current) + timedelta(days=1))
        stability = []
        for card_id, hour in ((early, 6), (late, 23)):      # 12 and 29 hours later
            with app.connect() as db:
                db.execute('UPDATE cards SET due=? WHERE id=?', (day.isoformat(), card_id))
            self.current = day + timedelta(hours=hour)
            self.answer(card_id, 3)
            stability.append(Card.from_json(helpers.full_row(card_id)['card_json']).stability)
        self.assertAlmostEqual(*stability)
        self.assertGreater(stability[0], 2, 'a delayed recall strengthens the word')

    def test_last_review_and_due_stay_real_moments(self):
        card_id = helpers.collect('bank')['id']
        self.answer(card_id, 3)
        card = Card.from_json(helpers.full_row(card_id)['card_json'])
        self.assertEqual(card.last_review, self.current - timedelta(minutes=1))
        self.assertEqual((card.due - card.last_review).seconds, 0)

    def test_old_schedules_are_replayed_once_from_the_history(self):
        card_id, untouched = helpers.collect('bank')['id'], helpers.collect('exert')['id']
        before = helpers.full_row(untouched)
        start = app.day_start(app.study_day(self.current)) - timedelta(days=5)
        times = [start + timedelta(hours=18), start + timedelta(hours=18, minutes=5), start + timedelta(days=1, hours=8), start + timedelta(days=2, hours=2)]
        with app.connect() as db:
            for at, rating, mode in zip(times, (1, 3, 3, 3), ('recognize', 'practice', 'recognize', 'recognize')):
                db.execute("INSERT INTO reviews(card_id,rating,created,log_json,mode) VALUES(?,?,?,'{}',?)", (card_id, rating, at.isoformat(), mode))
            db.execute("DELETE FROM settings WHERE key='schedule_version'")
        app.initialize()
        self.assertEqual(len(list((app.DATA_DIR / 'backups').glob('before-study-day-schedule-*.sqlite3'))), 1)
        row = helpers.full_row(card_id)
        card = Card.from_json(row['card_json'])
        self.assertEqual(card.last_review, times[-1])
        self.assertEqual(row['due'], card.due.isoformat())
        self.assertGreater(card.stability, 1)
        self.assertEqual(row['streak'], 2)
        self.assertEqual(helpers.full_row(untouched)['card_json'], before['card_json'])
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0], 4, 'the history itself is kept')
        app.initialize()
        self.assertEqual(helpers.full_row(card_id), row, 'only once')
        self.assertEqual(len(list((app.DATA_DIR / 'backups').glob('before-study-day-schedule-*.sqlite3'))), 1)


    def test_daylight_saving_never_moves_a_word_to_a_neighbouring_day(self):
        card = Card.from_json(helpers.collect('bank')['card_json'])
        base, change = datetime(2027, 4, 1, tzinfo=timezone.utc), datetime(2027, 4, 4, tzinfo=timezone.utc)
        for before, after in ((13, 12), (12, 13)):      # clocks go back, clocks go forward
            offset = lambda t: timedelta(hours=before if t < change else after)
            def study_day(t):
                return (t + offset(t) - timedelta(hours=4)).date()
            def day_start(day):
                local = datetime(day.year, day.month, day.day, 4, tzinfo=timezone.utc)
                return local - offset(local - timedelta(hours=before))
            with patch('app.study_day', study_day), patch('app.day_start', day_start):
                for minutes in range(0, 24 * 60, 15):
                    moment = base + timedelta(minutes=minutes)
                    updated, _ = app.graded_review(card, Rating.Easy, moment, app.scheduler(.9))   # 8 days: across the change
                    plain, _ = app.scheduler(.9).review_card(card, Rating.Easy, review_datetime=moment)
                    days = (study_day(updated.due) - study_day(moment)).days
                    self.assertIn(days, range(6, 12))
                    if study_day(plain.due) == study_day(moment) + timedelta(days=(plain.due - moment).days):
                        continue
                    # Where the clock change matters, the due moment was moved inside the right day.
                    self.assertEqual((updated.due - day_start(study_day(updated.due))), timedelta(hours=12))

    def test_library_due_list_is_the_daily_task(self):
        card_id = helpers.collect('bank')['id']
        self.answer(card_id, 3)
        self.next_due(card_id, hour=1)      # hours before the clock time of the last review
        self.assertEqual(app.stats()['queue']['due_today'], 1)
        self.assertEqual([c['id'] for c in app.library_page(status='due')['cards']], [card_id])

    def test_a_merged_backup_keeps_statistics_and_orders_history_by_time(self):
        card_id = helpers.collect('exert')['id']
        for rating in (1, 3, 3, 3):
            self.answer(card_id, rating)
            if rating == 1:
                self.answer(card_id, 3)
            self.next_due(card_id)
        before, payload = app.stats(), app.export_backup()
        with app.connect() as db:
            pace = app.pace(db, self.current)
            db.execute('DELETE FROM reviews WHERE id IN (SELECT id FROM reviews ORDER BY id LIMIT 3)')
        app.import_backup(payload)          # the three oldest reviews now have the newest ids
        row = helpers.full_row(card_id)
        self.assertEqual((row['streak'], row['spelled'], row['failures']), (3, 1, 0))
        with app.connect() as db:
            db.execute('DELETE FROM cards')
        app.import_backup(payload)
        after = app.stats()
        for key in ('mastered', 'retention', 'spelling', 'forecast', 'week'):
            self.assertEqual(after[key], before[key], key)
        with app.connect() as db:
            self.assertEqual(app.pace(db, self.current), pace)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reviews WHERE prev_card_json IS NULL').fetchone()[0], 0)

    def test_a_backup_from_before_study_days_is_rescheduled(self):
        card_id = helpers.collect('bank')['id']
        for rating in (3, 3):
            self.answer(card_id, rating)
            self.next_due(card_id)
        payload = app.export_backup()
        right = Card.from_json(payload['cards'][0]['card_json'])
        weak = Card.from_json(payload['cards'][0]['card_json']); weak.stability = .2
        payload['cards'][0]['card_json'] = weak.to_json()
        for versioned, expected in ((True, .2), (False, right.stability)):
            if not versioned:
                del payload['schedule']
            with app.connect() as db:
                db.execute('DELETE FROM cards')
            app.import_backup(payload)
            self.assertAlmostEqual(Card.from_json(app.library()[0]['card_json']).stability, expected)

    def test_the_same_question_cannot_be_answered_twice(self):
        card_id = helpers.collect('bank')['id']
        self.answer(card_id, 1)
        shown = app.review_next()['card']   # the same-day repeat, open in two windows
        answer = lambda: app.rate({'id':card_id, 'rating':1, 'version':shown['card_json'], 'mode':'recognize', 'last_review_id':shown['last_review_id']})
        answer()
        with self.assertRaises(app.ReviewConflict):
            answer()
        self.assertEqual(app.stats()['queue']['attempts_today'], 2)


class SpellingTests(Clock, unittest.TestCase):
    def start(self, word='exert'):
        card_id = helpers.collect(word)['id']
        self.answer(card_id, 1)
        self.answer(card_id, 3)
        self.next_due(card_id)
        return card_id

    def test_one_delayed_recall_then_spelling_until_it_is_spelled(self):
        card_id = self.start()
        self.assertEqual(self.answer(card_id, 3)[0], 'recognize')
        for result in ('close', 'hint'):
            self.next_due(card_id)
            mode, outcome = self.answer(card_id, 2, result)
            self.assertEqual(mode, 'cloze')
            self.assertFalse(outcome['again_today'], 'a slip was copied out and is done for today')
            self.assertEqual(outcome['stats']['queue']['remaining'], 0)
        self.next_due(card_id)
        self.assertEqual(self.answer(card_id, 3, 'form')[0], 'cloze', 'another inflection is a pass')
        self.next_due(card_id)
        self.assertEqual(self.answer(card_id, 3)[0], 'recognize')

    def test_a_word_not_spelled_at_all_is_spelled_again_today_and_next_time(self):
        card_id = self.start()
        self.answer(card_id, 3)
        self.next_due(card_id)
        before = Card.from_json(helpers.full_row(card_id)['card_json']).stability
        mode, outcome = self.answer(card_id, 3, 'wrong')
        with app.connect() as db:
            row = db.execute('SELECT rating,mode,result FROM reviews ORDER BY id DESC').fetchone()
        self.assertEqual(tuple(row), (2, 'cloze', 'wrong'), 'a word that was not spelled cannot be 记得')
        self.assertTrue(outcome['again_today'])
        self.assertGreaterEqual(Card.from_json(helpers.full_row(card_id)['card_json']).stability, before, 'misspelling is not forgetting')
        mode, outcome = self.answer(card_id, 3)
        self.assertEqual((mode, outcome['repeat'], outcome['again_today']), ('cloze', True, False))
        self.next_due(card_id)
        self.assertEqual(self.answer(card_id, 3)[0], 'cloze', 'a same-day repeat does not settle the spelling')

    def test_forgetting_the_word_in_a_spelling_question_still_asks_for_the_spelling(self):
        card_id = self.start()
        self.answer(card_id, 3)
        self.next_due(card_id)
        _, outcome = self.answer(card_id, 1, 'close')
        self.assertTrue(outcome['again_today'])
        self.assertEqual(self.progress(card_id)['streak'], 0)
        self.answer(card_id, 3)
        self.next_due(card_id)
        self.assertEqual(self.answer(card_id, 3)[0], 'cloze')

    def test_learned_needs_three_days_in_a_row_and_one_clean_spelling(self):
        card_id = self.start()
        modes = []
        for expected in (1, 2, 3):
            modes.append(self.answer(card_id, 3)[0])
            progress = self.progress(card_id)
            self.assertEqual((progress['streak'], progress['learned']), (expected, expected == 3))
            self.next_due(card_id)
        self.assertEqual(modes, ['recognize', 'cloze', 'recognize'])
        self.assertEqual([r['id'] for r in app.library(status='mastered')], [card_id])
        self.assertEqual(app.library(status='learning'), [])
        self.assertTrue(app.library_page()['cards'][0]['learned'])
        for _ in range(4):
            modes.append(self.answer(card_id, 3)[0])
            self.next_due(card_id)
        self.assertEqual(modes[2:], ['recognize', 'recognize', 'recognize', 'cloze', 'recognize'], 'then every fourth review')
        _, outcome = self.answer(card_id, 1)
        self.assertEqual(outcome['stats']['mastered'], 0, 'forgetting the meaning returns it to 学习中')
        app.undo_review({'review_id':outcome['review_id']})
        self.assertEqual(app.stats()['mastered'], 1)

    def test_misspelling_a_learned_word_keeps_it_learned_but_asks_again(self):
        card_id = self.start()
        for _ in range(5):
            self.answer(card_id, 3)
            self.next_due(card_id)
        mode, _ = self.answer(card_id, 2, 'close')
        self.assertEqual(mode, 'cloze')
        progress = self.progress(card_id)
        self.assertEqual((progress['learned'], progress['respell']), (True, True))

    def test_never_spelled_words_are_learned_only_when_spelling_is_off(self):
        app.update_settings({'typing':False})
        card_id = self.start()
        for _ in range(3):
            self.assertEqual(self.answer(card_id, 3)[0], 'recognize')
            self.next_due(card_id)
        self.assertEqual(app.stats()['mastered'], 1)
        app.update_settings({'typing':True})
        self.assertEqual(app.stats()['mastered'], 0)
        self.assertEqual(self.answer(card_id, 3)[0], 'cloze')

    def test_a_word_without_a_fitting_sentence_is_spelled_from_its_meaning(self):
        question = app.build_spelling('avid', ['avid'], '【常用】形容词：热衷的（an avid reader）\n副词：avidly 热切地（加 -ly）')
        self.assertEqual(question['answer'], 'avid')
        self.assertTrue(question['alone'])
        self.assertNotIn('avid', question['hint'], 'the meaning must not give the word away')
        self.assertIn('reader', question['hint'])
        self.assertNotIn('chute', app.build_spelling('chute', ['chute'], '【常用】名词：滑道（parachute 的简称）')['hint'])
        phrase = app.build_spelling('cobble together', ['cobble together'], '【常用】动词：拼凑（cobble sth together）')
        self.assertNotRegex(phrase['hint'], 'cobble|together')
        self.assertIsNone(app.build_spelling('avid', ['avid'], ''))
        card_id = self.start('demagogue')
        self.answer(card_id, 3)
        self.next_due(card_id)
        card = app.review_next(focus=card_id)['card']
        self.assertEqual((card['mode'], card['cloze']['alone']), ('cloze', True))

    def test_the_meaning_above_a_sentence_does_not_give_the_word_away(self):
        card_id = self.start()
        self.answer(card_id, 3)
        self.next_due(card_id)
        app.edit_definition({'word':'exert', 'meaning':'【常用】动词：施加，运用（exert influence）\n名词：exertion 努力（加 -ion）', 'expected':''})
        app.add_sentence({'id':card_id, 'text':'They exert pressure on prices.'})
        hints = set()
        for _ in range(12):
            cloze = app.review_next(focus=card_id)['card']['cloze']
            hints.add(cloze['hint'])
            with app.connect() as db:       # move on to the next sentence in the rotation
                db.execute("INSERT INTO reviews(card_id,rating,created,log_json,mode,result) VALUES(?,3,'2020-01-01T00:00:00+00:00','{}','cloze','wrong')", (card_id,))
        self.assertTrue(any('努力' in hint for hint in hints), 'the own sentence was shown')
        self.assertFalse(any('exert' in hint for hint in hints), hints)

    def test_british_and_american_spellings_are_both_accepted(self):
        with patch.dict(app.SPELLING_VARIANTS, {'exhert':'exert'}):
            card_id = self.start()
            self.answer(card_id, 3)
            self.next_due(card_id)
            self.assertIn('exhert', app.review_next(focus=card_id)['card']['cloze']['accept'])

    def test_a_synonym_is_not_a_mistake(self):
        card_id = helpers.collect('reluctant')['id']
        ask = lambda typed, hint: app.same_meaning({'id':card_id, 'typed':typed, 'hint':hint})['synonym']
        with patch.dict(app.CORE_DEFINITIONS, {'unwilling':'【常用】形容词：不愿意的，勉强的', 'hungry':'【常用】形容词：饥饿的'}):
            self.assertTrue(ask('unwilling', '【常用】形容词：不愿意的，不情愿的'))
            self.assertFalse(ask('hungry', '【常用】形容词：不愿意的，不情愿的'))
            self.assertFalse(ask('unwilling', '【常用】名词：不愿意'), 'another part of speech')
            self.assertFalse(ask('reluctant', '【常用】形容词：不愿意的'))
            self.assertFalse(ask('zzqx', '【常用】形容词：不愿意的'))
            self.assertFalse(ask('', '【常用】形容词：不愿意的'))

    def test_spelling_results_survive_a_backup(self):
        card_id = self.start()
        self.answer(card_id, 3)
        self.next_due(card_id)
        self.answer(card_id, 3)
        payload = app.export_backup()
        self.assertEqual(app.stats()['spelling'], {'reviews':1, 'rate':1.0})
        with app.connect() as db:
            db.execute('DELETE FROM cards')
        app.import_backup(payload)
        row = helpers.full_row(app.library()[0]['id'])
        self.assertEqual((row['streak'], row['spelled']), (2, 1))


class DailyPlanTests(Clock, unittest.TestCase):
    def test_new_words_fill_what_the_reviews_leave_of_the_time_budget(self):
        settings = {'new_per_day':30, 'daily_minutes':20}
        self.assertEqual(app.new_allowance(settings, 0, (8, 24)), 30, 'never above the cap')
        self.assertEqual(app.new_allowance(settings, 90, (8, 24)), 20)
        self.assertEqual(app.new_allowance(settings, 500, (8, 24)), app.NEW_FLOOR, 'a few new words even on a heavy day')
        self.assertEqual(app.new_allowance({**settings, 'new_per_day':2}, 500, (8, 24)), 2)
        self.assertEqual(app.new_allowance({**settings, 'daily_minutes':0}, 500, (8, 24)), 30, 'no time budget')

    def test_the_plan_does_not_move_while_it_is_worked_through(self):
        app.update_settings({'new_per_day':10, 'daily_minutes':2})
        words = ('bank', 'field', 'exert', 'reluctant', 'subtle', 'whim', 'prompt', 'ubiquitous', 'frenzy', 'abrupt')
        ids = [helpers.collect(w)['id'] for w in words]
        for card_id in ids[:2]:
            card = Card.from_json(helpers.full_row(card_id)['card_json'])
            card.state, card.step, card.stability, card.difficulty = State.Review, None, 8, 5
            card.last_review, card.due = self.current - timedelta(days=4), self.current
            with app.connect() as db:
                db.execute('UPDATE cards SET card_json=?,due=? WHERE id=?', (card.to_json(), card.due.isoformat(), card_id))
        totals, card = [], app.review_next()['card']
        while card:
            queue = app.stats()['queue']
            totals.append(queue['task_total'])
            self.current += timedelta(seconds=5)
            card = app.rate({'id':card['id'], 'rating':3, 'version':card['card_json'], 'mode':card['mode'], 'result':'correct', 'include_next':True})['card']
        self.assertEqual(set(totals), {2 + app.NEW_FLOOR})
        self.assertEqual(len(totals), 2 + app.NEW_FLOOR)

    def test_pace_is_measured_on_earlier_days_and_includes_repeats(self):
        with app.connect() as db:
            self.assertEqual(app.pace(db, self.current), (app.REVIEW_SECONDS, app.NEW_SECONDS))
        seed = helpers.collect('bank')
        seen = '{"last_review":"2026-01-01T00:00:00+00:00"}'
        yesterday = self.current - timedelta(days=1)
        with app.connect() as db:
            for i in range(app.PACE_WORDS):
                card_id = db.execute("INSERT INTO cards(word,sense_key,meaning,card_json,due,created,updated) VALUES(?,'t','m',?,?,?,?)",
                    (f'w{i}', seed['card_json'], seed['due'], seed['created'], seed['updated'])).lastrowid
                for at, prev, mode, ms in ((yesterday, seen, 'recognize', 6000), (yesterday, seen, 'practice', 4000), (self.current, seen, 'recognize', 59000),
                        (yesterday - timedelta(days=1), None, 'recognize', 900000), (yesterday - timedelta(days=1), seen, 'practice', 5000)):
                    db.execute("INSERT INTO reviews(card_id,rating,created,log_json,prev_card_json,mode,duration_ms) VALUES(?,3,?,'{}',?,?,?)",
                        (card_id, at.isoformat(), prev, mode, ms))
            review, new = app.pace(db, self.current)
        self.assertAlmostEqual(review, 10)
        self.assertAlmostEqual(new, 65, msg='one answer counts for at most a minute')

    def test_fresh_words_come_first_then_common_before_rare(self):
        ids = {w:helpers.collect(w)['id'] for w in ('creel', 'bank', 'effervescence', 'whim', 'abrupt')}
        old = (self.current - timedelta(days=30)).isoformat()
        with app.connect() as db:
            db.execute('UPDATE cards SET created=? WHERE word!=?', (old, 'whim'))
        order, card = [], app.review_next()['card']
        while card:
            order.append(card['word'])
            self.current += timedelta(seconds=5)
            card = app.rate({'id':card['id'], 'rating':3, 'version':card['card_json'], 'include_next':True})['card']
        self.assertEqual(order, ['whim', 'bank', 'abrupt', 'creel', 'effervescence'])
        self.assertEqual(len(ids), 5)


if __name__ == '__main__':
    unittest.main()
