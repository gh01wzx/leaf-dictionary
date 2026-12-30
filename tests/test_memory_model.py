"""Personal FSRS parameters: same arithmetic as the library, and used only when they predict better."""
from datetime import timedelta
from random import Random
import unittest
from unittest.mock import patch

import helpers  # first: it puts server/ on sys.path
import app
import memory_model

DEFAULT = memory_model.DEFAULT_PARAMETERS
FORGETFUL = [*DEFAULT[:8], 0.4, *DEFAULT[9:20], 0.7]    # gains less from a review and loses words faster over long gaps


def learner(parameters, words, seed=3, reviews=7):
    """Answers of a learner whose memory follows `parameters`, asked at varied gaps."""
    random, histories = Random(seed), []
    for _ in range(words):
        day = random.randrange(20)
        history = [(day, 0, random.choice((1, 1, 1, 3)))]
        for _ in range(reviews - 1):
            strength = memory_model.replay(DEFAULT, history)[1]
            gap = max(1, min(40, round(strength * random.uniform(.8, 4))))
            chance = memory_model.replay(parameters, [*history, (day + gap, gap, 3)])[0][-1]
            day += gap
            history.append((day, gap, 1 if random.random() > chance else random.choice((2, 3, 3, 3))))
        histories.append(history)
    return histories


class ArithmeticTests(helpers.TempData, unittest.TestCase):
    def test_replay_and_interval_match_the_library(self):
        random = Random(1)
        start = app.study_day(app.now())
        for parameters in (DEFAULT, tuple(FORGETFUL)):
            model = app.Scheduler(parameters=parameters, learning_steps=(), relearning_steps=(), enable_fuzzing=False)
            for _ in range(60):
                card, day, history = app.Card(), 0, []
                for n in range(8):
                    gap = random.randrange(1, 60) if n else 0
                    looked = random.randrange(1, gap) if gap > 2 and random.random() < .3 else 0
                    day += gap
                    rating = random.choice((1, 2, 3, 3, 4))
                    history.append((day, gap - looked, rating))
                    card, _ = app.graded_review(card, app.Rating(rating), app.day_start(start + timedelta(days=day)) + timedelta(hours=6),
                                                model, seen=start + timedelta(days=day - gap + looked))
                    _, strength, difficulty = memory_model.replay(parameters, history)
                    self.assertAlmostEqual(strength, card.stability, places=6)
                    self.assertAlmostEqual(difficulty, card.difficulty, places=6)
                    self.assertEqual(memory_model.interval(parameters, strength, .9),
                                     (app.study_day(card.due) - start).days - day)

    def test_a_fit_lowers_the_loss_and_stays_within_limits(self):
        histories = learner(FORGETFUL, 120)
        fitted = memory_model.fit(histories)
        self.assertTrue(memory_model.valid(fitted))
        self.assertLessEqual(fitted[1], fitted[2])
        self.assertTrue(all(fitted[i] == DEFAULT[i] for i in (16, 17, 18, 19)))
        recalled = memory_model.outcomes(histories)
        default, personal = (memory_model.loss(memory_model.predictions(w, histories), recalled) for w in (DEFAULT, fitted))
        self.assertLess(personal, default)

    def test_personal_parameters_have_to_win_on_answers_they_were_not_fitted_to(self):
        self.assertEqual(memory_model.evaluate(learner(FORGETFUL, 20))['status'], 'waiting')
        one_evening = [[(0, 0, 1), (1, 1, 3)]] * 500
        self.assertEqual(memory_model.evaluate(one_evening)['status'], 'waiting', 'nothing later to predict')
        typical = memory_model.evaluate(learner(DEFAULT, 150))
        self.assertEqual(typical['status'], 'default')
        self.assertNotIn('parameters', typical)
        forgetful = memory_model.evaluate(learner(FORGETFUL, 150))
        self.assertEqual(forgetful['status'], 'personal')
        self.assertLess(forgetful['loss'][1], forgetful['loss'][0])

    def test_invalid_parameters_are_refused(self):
        for value in (None, [], list(DEFAULT[:20]), [*DEFAULT[:20], float('nan')], [*DEFAULT[:20], 5], [*DEFAULT[:20], '0.2']):
            self.assertFalse(memory_model.valid(value))
        self.assertTrue(memory_model.valid(list(DEFAULT)))


class MonthlyCheckTests(helpers.TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.moment = app.day_start(app.study_day(app.now())) + timedelta(hours=10)
        clock = patch('app.now', side_effect=lambda: self.moment)
        clock.start()
        self.addCleanup(clock.stop)

    def record(self, histories):
        """Store the answers as the app would have, scheduled with the default parameters."""
        model = app.Scheduler(parameters=DEFAULT, learning_steps=(), relearning_steps=(), enable_fuzzing=False)
        yesterday = app.study_day(self.moment) - timedelta(days=1)
        last = max(history[-1][0] for history in histories)
        with app.connect() as db:
            for number, history in enumerate(histories):
                card = app.Card()
                ident = db.execute('INSERT INTO cards(word,sense_key,meaning,card_json,due,created,updated) VALUES(?,?,?,?,?,?,?)',
                    (f'word{number}', f'test:{number}', '测试', card.to_json(), card.due.isoformat(), *[self.moment.isoformat()] * 2)).lastrowid
                for day, _, rating in history:
                    moment = app.day_start(yesterday + timedelta(days=day - last)) + timedelta(hours=8)
                    db.execute('INSERT INTO reviews(card_id,rating,created,log_json,prev_card_json,mode) VALUES(?,?,?,?,?,?)',
                               (ident, rating, moment.isoformat(), '{}', card.to_json(), 'recognize'))
                    card, _ = app.graded_review(card, app.Rating(rating), moment, model)
                db.execute('UPDATE cards SET card_json=?,due=? WHERE id=?', (card.to_json(), card.due.isoformat(), ident))

    def cards(self):
        with app.connect() as db:
            return {row[0]:(app.Card.from_json(row[1]), row[2]) for row in db.execute('SELECT id,card_json,due FROM cards')}

    def test_better_parameters_are_used_and_reviews_only_come_sooner(self):
        self.record(learner(FORGETFUL, 120))
        before = self.cards()
        self.assertIn('通用参数', app.model_summary())
        report = app.study_service.refresh_model()
        self.assertEqual(report['status'], 'personal')
        self.assertIn('个人参数', app.model_summary())
        with app.connect() as db:
            self.assertEqual(app.current_scheduler(db).parameters, tuple(report['parameters']))
            histories = app.study_service.histories(db)
        tomorrow = app.day_start(app.study_day(self.moment) + timedelta(days=1))
        moved = 0
        for ident, (card, due) in self.cards().items():
            self.assertEqual(card.due.isoformat(), due)
            self.assertAlmostEqual(card.stability, memory_model.replay(report['parameters'], histories[ident])[1])
            self.assertEqual(card.last_review, before[ident][0].last_review)
            if card.due != before[ident][0].due:
                moved += 1
                self.assertLess(card.due, before[ident][0].due)
                self.assertGreaterEqual(card.due, tomorrow, "today's plan is left alone")
        self.assertGreater(moved, 0)
        app.validate_backup(app.export_backup(2))
        with patch('memory_model.evaluate') as evaluate:
            self.moment += timedelta(days=29)
            self.assertEqual(app.study_service.refresh_model(), report)
            evaluate.assert_not_called()
            self.moment += timedelta(days=1)
            evaluate.return_value = {'status':'default', 'events':700, 'loss':[.4, .4]}
            app.study_service.refresh_model()
        self.assertIn('没有更准', app.model_summary())
        for ident, (card, _) in self.cards().items():
            self.assertAlmostEqual(card.stability, before[ident][0].stability)

    def test_a_short_record_keeps_the_defaults(self):
        self.record(learner(DEFAULT, 10))
        self.assertEqual(app.study_service.refresh_model()['status'], 'waiting')
        with app.connect() as db:
            self.assertEqual(app.model_report(db), {})
            self.assertEqual(app.current_scheduler(db).parameters, DEFAULT)

    def test_histories_count_from_lookups_and_skip_words_with_a_missing_start(self):
        self.record([[(0, 0, 1), (4, 4, 3), (10, 6, 3)], [(6, 0, 1), (9, 3, 3)]])
        first, second = sorted(self.cards())
        looked = app.study_day(self.moment) - timedelta(days=1 + 4)
        with app.connect() as db:
            db.execute('INSERT INTO study_lookups VALUES(?,?)', (first, looked.isoformat()))
            db.execute('DELETE FROM reviews WHERE id=(SELECT MIN(id) FROM reviews WHERE card_id=?)', (second,))
            histories = app.study_service.histories(db)
        self.assertEqual([event[1:] for event in histories[first]], [(0, 1), (4, 3), (4, 3)])
        self.assertNotIn(second, histories)


if __name__ == '__main__':
    unittest.main()
