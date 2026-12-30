from datetime import timedelta
import gzip
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

import helpers  # first: it puts server/ on sys.path
import app
import learning


class SeparatedStudyTests(helpers.TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.today = app.study_day(app.now())
        self.moment = app.day_start(self.today) + timedelta(hours=10)
        clock = patch('app.now', side_effect=lambda: self.moment)
        clock.start()
        self.addCleanup(clock.stop)
        self.study = app.study_service

    def next_day(self):
        self.today += timedelta(days=1)
        self.moment = app.day_start(self.today)+timedelta(hours=10)

    def task(self, **kwargs):
        self.study.plan({})
        return self.study.next(**kwargs)['card']

    def payload(self, question, **values):
        return {name:question[name] for name in ('question_id','state_version','collection_epoch')} | {
            'request_uuid':str(uuid4()), **values}

    def test_independent_failure_schedules_next_day_without_touching_fsrs(self):
        saved = helpers.collect('reluctant')
        recall = self.task()
        self.assertEqual(recall['task_kind'],'meaning_due')
        self.study.submit(self.payload(recall,recall_rating=3))
        self.next_day()
        before = helpers.full_row(saved['id'])
        q = self.task()
        self.assertEqual(q['task_kind'],'spelling_check')
        self.assertNotIn('word',q)
        self.assertNotIn('answer',q['cloze'])
        receipt = self.study.submit(self.payload(q,typed_answer='reluctanx'))
        self.assertEqual((receipt['outcome'],receipt['rating'],receipt['eligible']),('typo',None,True))
        self.assertEqual(receipt['spelling_due'],(self.today+timedelta(days=1)).isoformat())
        after = helpers.full_row(saved['id'])
        self.assertEqual((after['card_json'],after['due']),(before['card_json'],before['due']))
        self.assertEqual(self.study.statistics()['spelling']['rate'],0)

    def spelling_day(self, *words):
        saved = [helpers.collect(word) for word in words]
        for _ in words:
            self.study.submit(self.payload(self.task(),recall_rating=3))
        self.next_day()
        return saved

    def test_near_miss_gets_one_more_look_before_it_counts(self):
        saved, = self.spelling_day('reluctant')
        q = self.task()
        self.assertEqual(q['task_kind'],'spelling_check')
        self.assertEqual(self.study.submit(self.payload(q,typed_answer='reluctanx',second_look=True)),{'retry':True})
        self.assertEqual(self.study.statistics()['spelling']['reviews'],0)
        receipt = self.study.submit(self.payload(q,typed_answer='reluctant'))
        self.assertEqual((receipt['outcome'],receipt['eligible'],receipt['again']),('corrected',True,False))
        self.assertEqual(receipt['spelling_due'],(self.today+timedelta(days=3)).isoformat())
        self.assertEqual(self.study.statistics()['spelling']['rate'],1)
        with app.connect() as db:
            state = db.execute('SELECT spell_stage,clean_spelled FROM study_state WHERE card_id=?',(saved['id'],)).fetchone()
        self.assertEqual(tuple(state),(1,0),'a fixed near miss passes but is not a clean spelling')

    def test_second_look_is_offered_once_and_only_for_a_near_miss(self):
        self.spelling_day('reluctant','field')
        q = self.task()
        answer = self.study.spoken(q)
        first = self.payload(q,typed_answer=answer[:-1]+'x',second_look=True)
        self.assertEqual(self.study.submit(first),{'retry':True})
        self.assertEqual(self.study.submit(first),{'retry':True},'the same request stays idempotent')
        receipt = self.study.submit(self.payload(q,typed_answer=answer[:-1]+'z',second_look=True))
        self.assertEqual((receipt['outcome'],receipt['eligible']),('typo',True))
        q = self.task()
        self.assertEqual(q['task_kind'],'spelling_check')
        receipt = self.study.submit(self.payload(q,typed_answer='',second_look=True))
        self.assertEqual(receipt['outcome'],'wrong','an empty or distant answer is graded at once')

    def test_missed_spelling_returns_as_practice_after_other_words(self):
        self.spelling_day('field','exert','reluctant','contend')
        first = self.task()
        self.assertEqual(first['task_kind'],'spelling_check')
        receipt = self.study.submit(self.payload(first,typed_answer=''))
        self.assertTrue(receipt['again'])
        due = receipt['spelling_due']
        for _ in range(learning.SPELL_GAP):
            other = self.task()
            self.assertNotEqual(other['id'],first['id'])
            self.assertEqual(other['task_kind'],'spelling_check')
            self.study.submit(self.payload(other,typed_answer=''))
        again = self.task()
        self.assertEqual((again['id'],again['task_kind']),(first['id'],'spelling_practice'))
        receipt = self.study.submit(self.payload(again,typed_answer=self.study.spoken(again)))
        self.assertEqual((receipt['outcome'],receipt['eligible'],receipt['spelling_due']),('exact',False,due))
        with app.connect() as db:
            prompt = json.loads(db.execute('SELECT prompt FROM study_events ORDER BY id DESC LIMIT 1').fetchone()[0])
        self.assertTrue(prompt['audio'])
        self.assertNotEqual(self.task()['id'],first['id'],'a word spelled right is done for the day')

    def test_spelling_question_shows_the_gist_without_giving_the_word_away(self):
        gist = 'epi 是“在上面”，derm 是皮：和 dermal 比，epidermal 只说最外层。'
        with patch.dict(app.GISTS,{'epidermal':gist}):
            self.spelling_day('epidermal')
            q = self.task()
            self.assertEqual(q['task_kind'],'spelling_check')
            self.assertIn('最外层',q['cloze']['gist'])
            self.assertNotRegex(q['cloze']['gist'],'epi|derm')
            self.assertNotIn(gist,json.dumps(q,ensure_ascii=False))
            answer = self.payload(q,typed_answer='epidermal')
            receipt = self.study.submit(answer)
            self.assertEqual((receipt['outcome'],receipt['gist']),('exact',gist))
            self.assertEqual(self.study.submit(answer),receipt,'a retry returns the same answer')
        self.assertIn('basically',app.hide_gist('比 basically 更书面',"essentially",['essentially']))
        self.assertNotIn('obscure',app.hide_gist('来自 obscure',"obscurity",['obscurity']))

    def test_extra_words_come_most_common_first_in_the_number_asked_for(self):
        for word in ('reluctant','house','epidermal','water'):
            helpers.collect(word)
        with app.collection_write() as db:
            db.execute("INSERT INTO settings VALUES('new_per_day','0') ON CONFLICT(key) DO UPDATE SET value='0'")
        self.assertIsNone(self.task())
        def ask(count):
            return self.study.add_new({'count':count,'day':self.today.isoformat(),'request_id':str(uuid4())})
        ranked = sorted(('reluctant','house','epidermal','water'),key=app.learning_rank)
        self.assertEqual(ranked[2:],['reluctant','epidermal'])
        self.assertEqual(ask(3)['queue']['new_left'],3)
        self.assertEqual(ask(5)['queue']['new_left'],4,'only words that exist are added')
        seen = []
        for _ in ranked:
            q = self.task()
            seen.append(q['word'])
            self.study.submit(self.payload(q,recall_rating=3))
        self.assertEqual(seen,ranked)

    def test_repeat_waits_for_distinct_words_and_survives_a_day(self):
        helpers.collect('field')
        q = self.task()
        self.study.submit(self.payload(q,recall_rating=1))
        self.assertIsNone(self.task())
        self.assertEqual(self.study.statistics()['queue']['deferred_words'],1)
        for _ in range(2):
            retry = self.task(manual=True)
            self.assertEqual(retry['task_kind'],'meaning_practice')
            self.study.submit(self.payload(retry,recall_rating=1))
        self.assertIsNone(self.task(manual=True))
        self.next_day()
        self.assertEqual(self.task()['task_kind'],'meaning_due')

    def test_idempotency_two_windows_and_undo(self):
        helpers.collect('field')
        q1,q2 = self.task(),self.task()
        payload = self.payload(q1,recall_rating=3)
        receipt = self.study.submit(payload)
        self.assertEqual(self.study.submit(payload),receipt)
        with self.assertRaises(app.ReviewConflict):
            self.study.submit(self.payload(q2,recall_rating=3))
        self.study.undo(receipt)
        with self.assertRaises(app.ReviewConflict):
            self.study.submit(payload)
        with app.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM study_exposure').fetchone()[0],1)
        self.assertEqual(self.study.statistics()['goal']['done'],0)

    def test_spelling_changed_to_practice_after_lookup(self):
        saved = helpers.collect('exert')
        self.study.submit(self.payload(self.task(),recall_rating=3))
        self.next_day()
        q = self.task()
        self.study.expose({'word':'exert'})
        result = self.study.submit(self.payload(q,typed_answer='exert'))
        self.assertEqual((result['kind'],result['eligible']),('spelling_practice',False))
        self.assertEqual(self.study.statistics()['spelling']['reviews'],0)
        self.assertEqual(app.card_detail(saved['id'])['history'][-1]['result'],'exact')

    def test_assisted_spelling_is_in_denominator_and_feedback_report_excludes_it(self):
        helpers.collect('field')
        self.study.submit(self.payload(self.task(),recall_rating=3))
        self.next_day()
        q = self.task()
        self.study.letter(q)
        receipt = self.study.submit(self.payload(q,typed_answer='field'))
        self.assertEqual(receipt['outcome'],'hint')
        self.assertEqual(self.study.statistics()['spelling']['reviews'],1)
        self.study.report_feedback(receipt)
        metrics = self.study.statistics()
        self.assertEqual(metrics['spelling']['reviews'],0)
        self.assertEqual(metrics['invalid_tasks'],1)
        self.assertEqual(metrics['goal']['done'],0)

    def test_cross_day_rejects_old_prompt_and_plan_has_zero_quota(self):
        with app.connect() as db:
            for number in range(200):
                card = app.Card(due=self.moment, last_review=self.moment-timedelta(days=1), stability=10, difficulty=5)
                db.execute("""INSERT INTO cards(word,sense_key,meaning,card_json,due,created,updated) VALUES(?,?,?,?,?,?,?)""",
                           (f'auditword{number}',f'audit:{number}','测试',card.to_json(),self.moment.isoformat(),
                            self.moment.isoformat(),self.moment.isoformat()))
        helpers.collect('exert')
        first = self.task()
        self.assertEqual(self.study.statistics()['queue']['new_left'],0)
        app.update_settings({'daily_minutes':0})
        self.assertEqual(self.study.statistics()['queue']['new_left'],0)
        self.next_day()
        with self.assertRaises(app.ReviewConflict):
            self.study.submit(self.payload(first,recall_rating=3))

    def test_confirmed_example_and_edited_target(self):
        saved = helpers.collect('run','She ran a large company.')
        with patch.dict(app.CORE_DEFINITIONS,{'run':'【常用】动词：经营，管理\n【常用】动词：跑'}):
            detail = app.card_detail(saved['id'],True)
            target = next(item for item in detail['study']['options'] if '经营' in item['text'])
            data = {name:detail['card'][name] for name in ('id','collection_epoch','state_version')}
            self.study.set_target({**data,'key':target['key']})
            detail = app.card_detail(saved['id'],True)
            example = next(item for item in detail['study']['examples'] if item['text']=='She ran a large company.')
            self.study.set_target({**data,'state_version':detail['card']['state_version'],'key':target['key'],'example':example['key']})
            q = self.task()
            self.assertEqual(q['target']['text'],target['text'])
            self.study.submit(self.payload(q,recall_rating=3))
            self.next_day()
            q = self.task()
            self.assertFalse(q['cloze']['alone'])
            self.assertEqual(self.study.submit(self.payload(q,typed_answer='run'))['outcome'],'inflection')
            app.edit_definition({'word':'run','meaning':'【常用】动词：跑','expected':''})
            self.assertTrue(app.card_detail(saved['id'],True)['study']['needs_review'])

    def test_backup_round_trip_keeps_new_protocol(self):
        helpers.collect('field')
        self.study.submit(self.payload(self.task(),recall_rating=3))
        payload = app.export_backup(2)
        preview = app.preview_backup(gzip.compress(json.dumps(payload).encode()))
        app.apply_backup({'token':preview['token'],'restore':True})
        restored = app.export_backup(2)
        self.assertEqual(payload['learning'],restored['learning'])
        self.assertEqual(self.study.statistics()['goal']['done'],1)

    def test_new_words_come_most_common_first_with_a_place_for_older_ones(self):
        rows = [{'id':idx,'word':f'w{idx}','created':('2020-01-01' if idx<4 else '2024-01-01')} for idx in range(20)]
        rank = lambda word:100-int(word[1:])      # the last one is the most common
        chosen = learning.choose_new(rows,8,'2023-01-01',rank)
        self.assertEqual(chosen,[3,19,18,17,2,16,15,14])
        self.assertEqual(learning.choose_new(rows[:4],8,'2023-01-01',rank),[3,2,1,0])

    def studied(self, word, *, due=0, last=10, stability=10.0):
        """A word learned `last` days ago whose next check is `due` days from today."""
        saved = helpers.collect(word)
        card = app.Card(state=app.State.Review, step=None, stability=stability, difficulty=5.0,
                        due=self.moment+timedelta(days=due), last_review=self.moment-timedelta(days=last))
        with app.connect() as db:
            learning.ensure_state(db,saved['id'])
            db.execute('UPDATE cards SET card_json=?,due=? WHERE id=?',(card.to_json(),card.due.isoformat(),saved['id']))
        return saved['id']

    def stored(self, ident):
        return app.Card.from_json(helpers.full_row(ident)['card_json'])

    def answer(self, question, rating):
        return self.study.submit(self.payload(question,recall_rating=rating))

    def test_a_word_looked_up_today_is_checked_tomorrow_and_counts_from_the_lookup(self):
        app.update_settings({'typing':False})
        looked,plain = self.studied('field'),self.studied('exert')
        self.study.expose({'word':'field'})
        q = self.task()
        self.assertEqual(q['id'],plain,'only the word that was not looked up is asked')
        self.answer(q,3)
        self.assertIsNone(self.task())
        stats = self.study.statistics()
        self.assertEqual((stats['queue']['looked_up_words'],stats['queue']['held_words']),(1,0))
        tomorrow = (self.today+timedelta(days=1)).isoformat()
        self.assertEqual(stats['forecast'][tomorrow],1)
        self.next_day()
        q = self.task(focus=looked)
        self.assertEqual((q['id'],q['task_kind']),(looked,'meaning_due'))
        self.answer(q,3)
        self.assertLess(self.stored(looked).stability,14,'remembering for a day proves little')
        self.assertGreater(self.stored(plain).stability,20)

    def test_a_lookup_while_the_question_is_open_makes_it_practice(self):
        ident = self.studied('field')
        q = self.task()
        self.study.expose(q)                       # what the page sends when it shows the question
        self.assertEqual(self.task()['id'],ident,'showing the question is not a lookup')
        before = helpers.full_row(ident)
        self.study.expose({'word':'field'})
        receipt = self.answer(q,3)
        self.assertEqual((receipt['kind'],receipt['eligible']),('meaning_practice',False))
        self.assertEqual(helpers.full_row(ident)['card_json'],before['card_json'])
        self.next_day()
        self.assertEqual(self.task()['task_kind'],'meaning_due')

    def test_looking_up_a_word_that_is_not_due_leaves_its_date(self):
        ident = self.studied('field',due=5)
        before = helpers.full_row(ident)['due']
        self.study.expose({'word':'field'})
        self.assertEqual(helpers.full_row(ident)['due'],before)
        self.assertEqual(self.study.statistics()['queue']['looked_up_words'],0)

    def backlog(self, count):
        with app.connect() as db:
            for number in range(count):
                card = app.Card(state=app.State.Review, step=None, due=self.moment-timedelta(days=count-number),
                                last_review=self.moment-timedelta(days=200), stability=10, difficulty=5)
                db.execute("""INSERT INTO cards(word,sense_key,meaning,card_json,due,created,updated) VALUES(?,?,?,?,?,?,?)""",
                           (f'late{number}',f'audit:{number}','测试',card.to_json(),card.due.isoformat(),
                            self.moment.isoformat(),self.moment.isoformat()))

    def test_a_backlog_is_spread_over_days_without_new_words(self):
        self.backlog(40)
        helpers.collect('exert')
        app.update_settings({'daily_minutes':2,'typing':False})
        shown = self.study.statistics()['queue']            # before the plan exists, as the home page asks
        room = int(-(-120*learning.STRETCH//learning.PACE['meaning_due']))
        self.assertEqual((shown['due_today'],shown['held_words'],shown['new_left']),(room,40-room,0))
        first = self.task()
        self.assertEqual(first['word'],'late0','the longest overdue comes first')
        stats = self.study.statistics()
        self.assertEqual(stats['queue'],shown,'the plan keeps what the page showed')
        ahead = list(stats['forecast'].values())
        self.assertEqual(sum(ahead),40-room)
        self.assertLessEqual(max(ahead),room)
        for _ in range(room):
            self.answer(self.task(),3)
        self.assertIsNone(self.task())
        self.next_day()
        self.study.plan({})
        self.assertEqual(self.study.statistics()['queue']['due_today'],room)

    def test_more_of_the_backlog_can_be_done_the_same_day(self):
        self.backlog(40)
        app.update_settings({'daily_minutes':2})
        ask = {'count':10,'day':self.today.isoformat(),'request_id':str(uuid4()),'held':True}
        with self.assertRaises(app.ReviewConflict):
            self.study.add_new(ask)
        self.task()
        before = self.study.statistics()['queue']
        after = self.study.add_new(ask)['queue']
        self.assertEqual((after['due_today'],after['held_words']),(before['due_today']+10,before['held_words']-10))
        self.assertEqual(self.study.add_new(ask)['queue'],after,'a retry releases nothing more')
        self.assertEqual(after['new_left'],0)

    def test_no_time_limit_means_no_words_are_put_off(self):
        self.backlog(40)
        app.update_settings({'daily_minutes':0})
        self.assertEqual(self.study.statistics()['queue']['held_words'],0)

    def test_a_word_is_learned_when_it_should_last_three_weeks(self):
        weak,strong,misspelled = (self.studied('field',due=5,stability=20),self.studied('exert',due=5,stability=22),
                                  self.studied('reluctant',due=5,stability=60))
        with app.connect() as db:
            db.execute("INSERT INTO settings VALUES('learning_protocol','\"separated-v2\"')")
            db.execute('UPDATE study_state SET recall_streak=5,clean_spelled=card_id!=?',(misspelled,))
        self.assertEqual([row['id'] for row in app.library(status='mastered')],[strong])
        self.assertEqual({row['id'] for row in app.library(status='learning')},{weak,misspelled})
        self.assertEqual(self.study.statistics()['mastered'],1)
        progress = [app.card_detail(ident)['card']['progress'] for ident in (weak,strong,misspelled)]
        self.assertEqual([p['learned'] for p in progress],[False,True,False])
        app.update_settings({'typing':False})
        self.assertEqual(self.study.statistics()['mastered'],2)

    def test_forgetting_before_and_after_the_split_adds_up(self):
        ident = self.studied('field')
        with app.connect() as db:
            db.execute("INSERT INTO settings VALUES('learning_protocol','\"separated-v2\"')")
            db.execute('UPDATE cards SET failures=2 WHERE id=?',(ident,))
            db.execute('UPDATE study_state SET known_failures=1 WHERE card_id=?',(ident,))
        self.assertEqual([row['failures'] for row in app.library(status='struggling')],[3])
        self.assertEqual(app.card_detail(ident)['card']['progress']['failures'],3)

    def test_a_backup_keeps_lookups_and_older_backups_without_them_still_open(self):
        self.studied('field')
        self.study.expose({'word':'field'})
        payload = app.export_backup(2)
        self.assertEqual(len(payload['learning']['study_lookups']),1)
        for expected in (1,0):
            preview = app.preview_backup(gzip.compress(json.dumps(payload).encode()))
            app.apply_backup({'token':preview['token'],'restore':True})
            with app.connect() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM study_lookups').fetchone()[0],expected)
            payload['learning'].pop('study_lookups',None)

    def test_spelling_decision_table(self):
        entries = {'bat','unwilling','immoral','colored','running','was','on edge'}
        cases = (
            ('cat','cat','cat',(),0,'exact'), ('cat','Cat','ＣＡＴ',(),0,'exact'),
            ('cat','cat',' bat ',(),0,'wrong'), ('cat','cat','cxt',(),0,'typo'),
            ('cat','cat','ca',(),0,'typo'), ('cat','cat','xyz',(),0,'wrong'),
            ('cat','cat','',(),0,'wrong'), ('cat','cat','cat',(),1,'hint'),
            ('cat','cat','',(),2,'hint'), ('color','color','colour',(),0,'variant'),
            ('colour','colour','COLOR',(),0,'variant'), ('run','ran','run',('run',),0,'inflection'),
            ('run','ran','running',('running',),0,'inflection'), ('run','ran','running',(),0,'wrong'),
            ('be','were','was',('was',),0,'inflection'), ('be','were','were',('was',),0,'exact'),
            ('reluctant','reluctant','unwilling',(),0,'wrong'), ('moral','moral','immoral',(),0,'wrong'),
            ('longphrase','longphrase','longphrxxe',(),0,'typo'), ('some words','some words','some  words',(),0,'exact'),
            ("can't","can't",'can’t',(),0,'exact'), ('edgy','edgy','on edge',(),0,'wrong'),
        )
        with patch('app.lookup',side_effect=lambda word:{'found':word in entries}), patch('app.learner_entry',return_value=None), \
                patch('app.same_meaning',side_effect=lambda data:{'synonym':data['typed'].strip()=='unwilling'}), \
                patch.dict(app.SPELLING_VARIANTS,{'colour':'color'}):
            for word,answer,typed,forms,hints,expected in cases:
                with self.subTest(word=word, typed=typed, hints=hints):
                    question = {'id':1,'word':word,'hints':hints,'prompt':{'answer':answer,'accept':forms,'hint':'释义'}}
                    outcome,relation = self.study.spelling_result(question,typed)
                    self.assertEqual(outcome,expected)
                    self.assertEqual(relation,'possible' if typed=='unwilling' else 'no_match')
