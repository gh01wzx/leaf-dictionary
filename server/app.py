"""Leaf: a strictly local reading dictionary with science-based vocabulary review.

Review design (see README "复习是怎样安排的"):
* Retrieval practice: every review asks you to recall before showing anything.
* Spacing: FSRS-6 schedules each word at the moment recall probability falls to
  the target retention (default 90%).
* Receptive -> productive: a new word is first reviewed as "see the word, recall
  the meaning". After one success it must be spelled (cloze, or from its meaning
  when no sentence fits), and stays a spelling question until it is spelled.
* Learned: recalled on three study days in a row, spelled without help in between.
* Varied contexts: cloze sentences rotate through your own reading, your own
  sentences and dictionary examples.
* Manageable load: reviews come first and are never capped; new words only fill
  the rest of the daily time budget, so no backlog builds up.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
import hashlib
import gzip
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from logging.handlers import RotatingFileHandler
from math import isfinite
import os
from pathlib import Path
import re
import secrets
import selectors
import shutil
import signal
import socket
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import threading
from time import monotonic
import traceback
import urllib.request
from urllib.parse import parse_qs, urlsplit
import zipfile

from paths import BUNDLE, DEFAULT_DATA_DIR, FROZEN, HOME, LEGACY_DATA_DIR, data_file

import browser_link
import launch
from launch import open_app

if FROZEN and sys.platform == 'win32':
    _signed = launch.sign_folder(BUNDLE)          # held until this program ends

if __name__ == '__main__' and browser_link.is_host_call(sys.argv[1:]):
    # Started by the browser for the extension: answer it without loading the dictionaries.
    host_parser = argparse.ArgumentParser()
    host_parser.add_argument('--port', type=int, default=49183)
    host_parser.add_argument('--data-dir')
    host_args = host_parser.parse_known_args()[0]
    browser_link.serve_host(Path(host_args.data_dir or DEFAULT_DATA_DIR), host_args.port,
                            ('--data-dir', host_args.data_dir) if host_args.data_dir else ())
    raise SystemExit

_early = launch.head_start(sys.argv[1:]) if __name__ == '__main__' else None      # before the slow imports

sys.path.insert(0, str(BUNDLE / 'vendor'))
from fsrs import Card, Rating, Scheduler, State  # noqa: E402
from fsrs.scheduler import DEFAULT_PARAMETERS  # noqa: E402

import books  # noqa: E402
import capture  # noqa: E402
import connections  # noqa: E402
import hotkey  # noqa: E402
import learning  # noqa: E402
import memory_model  # noqa: E402
import menubar  # noqa: E402
import startup  # noqa: E402
import study_backup  # noqa: E402
import sync  # noqa: E402
import trouble  # noqa: E402
import weread  # noqa: E402
from dictionary_engine import PRESENTATION_VERSION, make_result  # noqa: E402
from learner_dictionary import forms as learner_forms  # noqa: E402
from learner_dictionary import get_entry as learner_entry  # noqa: E402
from learner_dictionary import info as learner_info  # noqa: E402
from learner_dictionary import stored_explanation  # noqa: E402
from offline_speech import SpeechUnavailable, pronounce, speech_status  # noqa: E402

VERSION = '2.5.0'
APP_ID = 'leaf-offline-dictionary-v1'
TOKEN = secrets.token_urlsafe(32)
# The browser extension gets this one instead: it opens the CAPTURE_ROUTES and nothing else.
CAPTURE_TOKEN = secrets.token_urlsafe(32)
CURATED = json.loads(data_file('insights.json').read_text(encoding='utf-8'))
MANIFEST = json.loads(data_file('manifest.json').read_text(encoding='utf-8'))
# Curated core definitions (definitions/core.json): shown for every word they cover,
# collected or not. A definition the learner wrote in the app still wins.
CORE_LEDGER = BUNDLE / 'definitions' / 'core.json'
CORE_DEFINITIONS = {word:entry['text'] for word, entry in json.loads(CORE_LEDGER.read_text(encoding='utf-8')).items()} if CORE_LEDGER.exists() else {}
# One-sentence gists (definitions/gist.json): the core picture of a word, how it differs
# from its everyday synonym and how its senses grow from that core. Shown above the senses.
GIST_LEDGER = BUNDLE / 'definitions' / 'gist.json'
# A gist of "-" means the word needs none (its sense list says it all): show nothing for it.
GISTS = {word:entry['text'] for word, entry in json.loads(GIST_LEDGER.read_text(encoding='utf-8')).items() if entry['text'] != '-'} if GIST_LEDGER.exists() else {}
VARIANTS_FILE = BUNDLE / 'definitions' / 'variants.json'
SPELLING_VARIANTS = json.loads(VARIANTS_FILE.read_text(encoding='utf-8'))['variants'] if VARIANTS_FILE.exists() else {}
DATA_DIR = DEFAULT_DATA_DIR   # Documents/tools data/Leaf unless --data-dir says otherwise
DICTIONARY_PATH = data_file('dictionary.sqlite3')

# A study day starts at 04:00 local time, so late-night reading counts toward
# the day you are still living in (the convention used by Anki and SuperMemo).
DAY_START_HOUR = 4
# Daily task (like MaiMemo / Anki "learn"): everything due today plus today's new
# words is available at once; nothing waits for a clock time. A word answered
# 不记得 or 费力想起 comes back in the same session after a few other words and
# keeps coming back until it is answered 记得. Only the first answer of the day
# updates FSRS; same-day repeats consolidate without changing the interval.
DONE_RATING = 3                     # 记得 finishes a word for today
REPEAT_GAP = {1:3, 2:5}             # other words shown before a repeat comes back
# Outcome of a spelling question (reviews.result). A slip or a hint is not a pass, but
# the word was recalled and has been copied out, so it does not come back the same day.
SPELLED = ('correct', 'form')
SPELLING_SLIP = ('close', 'hint')
SPELLING_RESULTS = (*SPELLED, *SPELLING_SLIP, 'wrong')
LEARNED_STREAK = 3                  # study days in a row recalled before a word is 学会
RESPELL_EVERY = 4                   # once spelled, every fourth review asks for the spelling
# daily_goal / daily_minimum: how many different words to review per study day
# (a habit target and the smallest amount that still counts as a "kept" day).
# daily_minutes: reviews first, new words fill the rest (0: no time budget).
# new_per_day: the most new words a day may bring.
DEFAULT_SETTINGS = {'new_per_day':20, 'daily_minutes':20, 'retention':0.9, 'typing':True, 'daily_goal':30, 'daily_minimum':8}
NEW_FLOOR = 5               # new words on a day whose reviews already fill the budget
REVIEW_SECONDS, NEW_SECONDS = 9.0, 24.0   # per word, until enough answers are recorded
PACE_DAYS, PACE_WORDS, PACE_CAP_MS = 14, 30, 60_000
FRESH_DAYS = 7              # words collected this recently are introduced first
SCHEDULE_VERSION = 2        # 2: intervals counted in study days
GOAL_LIMIT = 500
RETENTION_CHOICES = (0.85, 0.9, 0.95)
# Three answers: 1 不记得, 2 费力想起, 3 记得 (FSRS Again / Hard / Good). FSRS's
# fourth grade, Easy, is omitted to keep answers quick. Older Easy reviews
# still count as successful recall.
RATINGS = {1:'不记得', 2:'费力想起', 3:'记得'}
REMEMBERED_RATING = 2       # 费力想起 and 记得 are successful recalls
LEECH_FAILURES = 5          # repeated forgetting suggests rewriting the definition
OWN_SENTENCE = '我的造句'

STATE_SQL = "json_extract(c.card_json,'$.state')"
SEEN_SQL = "json_extract(c.card_json,'$.last_review') IS NOT NULL"
STATE_NAMES = {State.Learning:'learning', State.Review:'review', State.Relearning:'relearning'}
# Same-day repeats are stored with mode='practice'; only graded answers count as reviews.
GRADED_SQL = "(r.mode IS NULL OR r.mode!='practice')"
SCHEMA_VERSION = 4
BACKUP_FILE_LIMIT = 64 * 1024 * 1024
BACKUP_JSON_LIMIT = 128 * 1024 * 1024
BACKUP_TABLES = {'cards':100_000, 'encounters':500_000, 'reviews':500_000, 'definition_overrides':100_000}
BACKUP_COLUMNS = {
    'cards':('id','word','sense_key','meaning','context','source','card_json','due','paused','created',
             'updated','lookups','explanation_json','streak','spelled','failures','deleted_at','state_version'),
    'encounters':('id','card_id','context','source','created'),
    'reviews':('id','card_id','rating','created','log_json','prev_card_json','prev_due','mode',
               'duration_ms','result','archived'),
    'definition_overrides':('word','meaning','updated','origin'),
}
# 学会. cards.streak / cards.spelled are derived from the reviews by refresh_progress().
LEARNED_SQL = f'(c.streak>={LEARNED_STREAK} AND (c.spelled=1 OR :typing=0))'
# The latest answer of the day still asks for another go this session.
OPEN_SQL = f"(rating<{DONE_RATING} AND (rating=1 OR result IS NULL OR result NOT IN {SPELLING_SLIP}))"


def now():
    return datetime.now(timezone.utc)


def study_day(value):
    """The local study day a moment belongs to."""
    return (value.astimezone() - timedelta(hours=DAY_START_HOUR)).date()


def day_start(day):
    """UTC instant at which a local study day begins."""
    return datetime.combine(day, time(DAY_START_HOUR)).astimezone().astimezone(timezone.utc)


@lru_cache(maxsize=8)
def scheduler(retention, parameters=DEFAULT_PARAMETERS):
    # No minute-level learning steps: every graded answer is scheduled in days,
    # so the queue never empties and refills during a session. Same-day
    # repetition is handled by the in-session repeat queue instead.
    # Fuzzing spreads words collected together over neighbouring days, which
    # avoids review spikes without changing the expected retention.
    return Scheduler(parameters=parameters, desired_retention=retention, learning_steps=(), relearning_steps=(), enable_fuzzing=True)


def model_report(db):
    """The last monthly check of the memory model (learning.refresh_model), or {}."""
    row = db.execute("SELECT value FROM settings WHERE key='memory_model'").fetchone()
    return json.loads(row[0]) if row else {}


def current_scheduler(db, settings=None):
    """FSRS with the learner's own parameters when a check has shown they predict better."""
    parameters = model_report(db).get('parameters')
    return scheduler((settings or get_settings(db))['retention'],
                     tuple(parameters) if memory_model.valid(parameters) else DEFAULT_PARAMETERS)


def in_study_days(card, moment, seen=None):
    """The card as FSRS should see it at `moment`: elapsed time in whole study days,
    counted from the last review or from `seen`, a later day the word was looked up.

    py-fsrs counts completed 24-hour periods, so a word answered at 22:00 and again at
    16:00 the next day would look like a same-day repeat and hardly gain any strength."""
    if card.last_review is None:
        return card
    last = study_day(card.last_review)
    days = (study_day(moment) - (max(last, seen) if seen else last)).days
    shifted = Card.from_json(card.to_json())
    shifted.last_review = moment - timedelta(days=max(0, days))
    return shifted


def graded_review(card, rating, moment, model, duration=None, *, seen=None):
    """FSRS's answer to a review, counted and due in study days."""
    updated, log = model.review_card(in_study_days(card, moment, seen), rating, review_datetime=moment, review_duration=duration)
    due_day = study_day(moment) + timedelta(days=(updated.due - moment).days)
    if study_day(updated.due) != due_day:
        # Close to 04:00 a daylight-saving change would move the word to a neighbouring day.
        updated.due = day_start(due_day) + timedelta(hours=12)
    return updated, log


def recall_chance(card, moment, model):
    return round(model.get_card_retrievability(in_study_days(card, moment), moment), 3)


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


LOCK_WAIT = 8       # seconds to wait while another program holds the collection; then the page says so


def connect():
    db = sqlite3.connect(DATA_DIR / 'learning.sqlite3', timeout=LOCK_WAIT, factory=ClosingConnection)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


_lexicon_local = threading.local()


def lexicon():
    """Read-only ECDICT connection reused per thread."""
    db = getattr(_lexicon_local, 'db', None)
    if db is None:
        db = sqlite3.connect(DICTIONARY_PATH.as_uri() + '?mode=ro', uri=True, check_same_thread=False)
        db.row_factory = sqlite3.Row
        _lexicon_local.db = db
    return db


MOVED_NOTE = '已迁移到 tools data.txt'


def migrate_legacy_data(legacy, target):
    """Copy the pre-1.6 data folder (user_data beside the program) to the new location once.

    The old folder is left exactly as it was, as a backup. The collection is copied last,
    through SQLite's backup API (consistent even with a WAL file); its arrival marks the move
    as complete, so an interrupted copy is simply redone on the next launch."""
    source = legacy / 'learning.sqlite3'
    if not source.is_file() or (target / 'learning.sqlite3').exists():
        return False
    if legacy.resolve() == target.resolve():
        return False
    target.mkdir(parents=True, exist_ok=True)
    transient = {'learning.sqlite3', 'learning.sqlite3-wal', 'learning.sqlite3-shm', 'instance.json',
                 'write-lock.sqlite3', MOVED_NOTE}
    for item in legacy.iterdir():
        if item.name in transient:
            continue
        if item.is_dir():
            shutil.copytree(item, target / item.name, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target / item.name)
    temporary = target / 'learning.sqlite3.migrating'
    try:
        with sqlite3.connect(source, timeout=20, factory=ClosingConnection) as original, \
                sqlite3.connect(temporary, factory=ClosingConnection) as copy:
            original.backup(copy)
            if copy.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise sqlite3.DatabaseError('The copied collection failed its integrity check')
        temporary.replace(target / 'learning.sqlite3')
    finally:
        temporary.unlink(missing_ok=True)
    try:
        (legacy / MOVED_NOTE).write_text(
            f'Leaf 1.6 起，生词本、复习记录、设置和备份保存在：\n{target}\n\n'
            '这个文件夹是迁移前的原样备份，新版 Leaf 不再读写它；确认新位置一切正常后可以自行删除。\n',
            encoding='utf-8')
    except OSError:
        pass
    return True


def initialize():
    if DATA_DIR == DEFAULT_DATA_DIR:
        migrate_legacy_data(LEGACY_DATA_DIR, DATA_DIR)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    trouble.check(DATA_DIR)
    with collection_lock():
        initialize_locked()


def initialize_locked():
    database = DATA_DIR / 'learning.sqlite3'
    if database.exists():
        with connect() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            existing = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cards'").fetchone()
        if version > SCHEMA_VERSION:
            raise trouble.newer()
        if existing and version < SCHEMA_VERSION:
            backup_learning_database('before-schema-upgrade')
    with connect() as db:
        db.executescript('''
            PRAGMA journal_mode=WAL;
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS cards(
                id INTEGER PRIMARY KEY, word TEXT NOT NULL, sense_key TEXT NOT NULL,
                meaning TEXT NOT NULL, context TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',
                card_json TEXT NOT NULL, due TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0,
                created TEXT NOT NULL, updated TEXT NOT NULL, lookups INTEGER NOT NULL DEFAULT 1,
                UNIQUE(word,sense_key));
            CREATE TABLE IF NOT EXISTS encounters(
                id INTEGER PRIMARY KEY, card_id INTEGER REFERENCES cards(id) ON DELETE CASCADE,
                context TEXT NOT NULL, source TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reviews(
                id INTEGER PRIMARY KEY, card_id INTEGER REFERENCES cards(id) ON DELETE CASCADE,
                rating INTEGER NOT NULL, created TEXT NOT NULL, log_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS definition_overrides(
                word TEXT PRIMARY KEY, meaning TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS reviews_created_idx ON reviews(created);
            CREATE INDEX IF NOT EXISTS reviews_card_idx ON reviews(card_id,created);
            CREATE INDEX IF NOT EXISTS encounters_card_idx ON encounters(card_id);
            CREATE INDEX IF NOT EXISTS cards_due_idx ON cards(paused,due);
            CREATE INDEX IF NOT EXISTS cards_recent_idx ON cards(created DESC,id DESC);
            CREATE INDEX IF NOT EXISTS cards_word_nocase_idx ON cards(word COLLATE NOCASE);
        ''')
        columns = {row[1] for row in db.execute('PRAGMA table_info(cards)')}
        if 'explanation_json' not in columns:
            db.execute("ALTER TABLE cards ADD COLUMN explanation_json TEXT NOT NULL DEFAULT ''")
        review_columns = {row[1] for row in db.execute('PRAGMA table_info(reviews)')}
        for name, kind in (('prev_card_json', 'TEXT'), ('prev_due', 'TEXT'), ('mode', 'TEXT'), ('duration_ms', 'INTEGER'), ('result', 'TEXT')):
            if name not in review_columns:
                db.execute(f'ALTER TABLE reviews ADD COLUMN {name} {kind}')
        if 'archived' not in review_columns:
            db.execute('ALTER TABLE reviews ADD COLUMN archived INTEGER NOT NULL DEFAULT 0')
        for name in ('streak', 'spelled', 'failures'):
            if name not in columns:
                db.execute(f'ALTER TABLE cards ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0')
        if 'deleted_at' not in columns:
            db.execute('ALTER TABLE cards ADD COLUMN deleted_at TEXT')
        if 'state_version' not in columns:
            db.execute('ALTER TABLE cards ADD COLUMN state_version INTEGER NOT NULL DEFAULT 0')
        if 'origin' not in {row[1] for row in db.execute('PRAGMA table_info(definition_overrides)')}:
            db.execute("ALTER TABLE definition_overrides ADD COLUMN origin TEXT NOT NULL DEFAULT 'unknown_legacy'")
        learning.initialize(db)
        capture.initialize(db)
        books.initialize(db)
        weread.initialize(db)
        db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
    deduplicate_cards()
    replay_schedule()
    with connect() as db:
        refresh_progress(db)
    refresh_dictionary_cards()


KEPT_SNAPSHOTS = {'before-import', 'before-restore'}      # made by a button in the settings, so there can be many


def backup_learning_database(prefix):
    backup_dir = DATA_DIR / 'backups'
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup_path = backup_dir / f'{prefix}-{stamp}.sqlite3'
    temporary = backup_path.with_suffix('.tmp')
    try:
        with connect() as original, sqlite3.connect(temporary, factory=ClosingConnection) as snapshot:
            original.backup(snapshot)
            if snapshot.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise sqlite3.DatabaseError('Backup integrity check failed')
            snapshot.execute('SELECT id FROM cards LIMIT 1')
        temporary.replace(backup_path)
    finally:
        temporary.unlink(missing_ok=True)
    if prefix in KEPT_SNAPSHOTS:                  # the newest ten of a kind; the daily ones have their own rule
        same = re.compile(re.escape(prefix) + r'-\d{8}T\d+Z\.sqlite3')
        for old in sorted((path for path in backup_dir.iterdir() if same.fullmatch(path.name)), reverse=True)[10:]:
            try:
                old.unlink()
            except OSError:
                continue
    return backup_path


@contextmanager
def collection_lock():
    """Serialize snapshot and write across both Leaf and its maintenance scripts."""
    with sqlite3.connect(DATA_DIR / 'write-lock.sqlite3', timeout=LOCK_WAIT, factory=ClosingConnection) as lock:
        lock.execute('BEGIN IMMEDIATE')
        yield


class BackupFailure(Exception):
    pass


def daily_backup():
    prefix = f'daily-{study_day(now())}'
    folder = DATA_DIR / 'backups'
    if next(folder.glob(prefix + '-*.sqlite3'), None):
        return
    with connect() as db:
        if not any(db.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
                   for table in ('cards', 'definition_overrides')) and not db.execute(
                       "SELECT 1 FROM settings WHERE key!='schedule_version' LIMIT 1").fetchone():
            return
    try:
        backup_learning_database(prefix)
    except (OSError, sqlite3.Error) as error:
        raise BackupFailure(trouble.WHILE_SAVING.get(trouble.cause(error), '无法保存本地备份，请检查磁盘空间和数据目录后重试。')) from error
    for old in sorted(folder.glob('daily-*.sqlite3'), reverse=True)[14:]:
        try:
            old.unlink()
        except OSError:
            continue  # A locked older backup can be removed on a later day.


@contextmanager
def collection_write(*, snapshot=None, backup=True):
    with collection_lock():
        if snapshot:
            try:
                backup_learning_database(snapshot)
            except (OSError, sqlite3.Error) as error:
                raise BackupFailure(trouble.WHILE_SAVING.get(trouble.cause(error), '无法保存操作前的备份，请检查磁盘空间和数据目录后重试。')) from error
        elif backup:
            daily_backup()
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.execute("INSERT INTO settings VALUES('collection_revision','1') ON CONFLICT(key) "
                       "DO UPDATE SET value=CAST(value AS INTEGER)+1")


def first_answers(history):
    """The first graded answer of each study day: the ones the schedule is built on."""
    kept, seen = [], set()
    # Merged backups add older reviews under newer ids.
    for moment, row in sorted(((datetime.fromisoformat(r['created']), r) for r in history), key=lambda item: item[0]):
        day = study_day(moment)
        if row['mode'] != 'practice' and day not in seen:
            seen.add(day)
            kept.append(row)
    return kept


def replay_cards(db, card_ids):
    """Recompute these cards' current state by replaying their own review history."""
    model = current_scheduler(db)
    for card_id in card_ids:
        answers = first_answers(db.execute('SELECT rating,created,mode,prev_card_json FROM reviews WHERE card_id=? AND archived=0', (card_id,)))
        if not answers:
            continue
        start = answers[0]['prev_card_json']
        card = Card.from_json(start) if start else Card()
        card.card_id = Card.from_json(db.execute('SELECT card_json FROM cards WHERE id=?', (card_id,)).fetchone()[0]).card_id
        for answer in answers:
            moment = datetime.fromisoformat(answer['created']).astimezone(timezone.utc)
            card, _ = graded_review(card, Rating(answer['rating']), moment, model)
        db.execute('UPDATE cards SET card_json=?,due=? WHERE id=?', (card.to_json(), card.due.isoformat(), card_id))


def replay_schedule():
    """Rebuild schedules made before intervals were counted in study days (once).

    The review history is replayed as it is; only each card's current state changes."""
    with connect() as db:
        row = db.execute("SELECT value FROM settings WHERE key='schedule_version'").fetchone()
        reviewed = db.execute('SELECT 1 FROM reviews LIMIT 1').fetchone()
    if row and json.loads(row[0]) >= SCHEDULE_VERSION:
        return
    if reviewed:
        backup_learning_database('before-study-day-schedule')
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        replay_cards(db, [r[0] for r in db.execute('SELECT id FROM cards')])
        db.execute("INSERT INTO settings(key,value) VALUES('schedule_version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(SCHEDULE_VERSION),))


def study_progress(history):
    """What the graded answers say about a word.

    streak: study days in a row it was recalled. A misspelling still counts as recall
    when it was answered 费力想起. spelled: spelled without help within that streak.
    respell: the next review must ask for the spelling. failures: days it was forgotten;
    not knowing a word when it is first introduced is not forgetting."""
    streak, spelled, missed, since, failures = 0, False, False, None, 0
    for i, row in enumerate(first_answers(history)):
        known = i or (row['prev_card_json'] and Card.from_json(row['prev_card_json']).last_review)
        failures += bool(known and row['rating'] == 1)
        asked = row['mode'] == 'cloze'
        # Answers from before results were stored: 记得 is the only certain pass.
        passed = asked and row['rating'] > 1 and (row['result'] in SPELLED if row['result'] else row['rating'] >= DONE_RATING)
        streak = streak + 1 if row['rating'] >= REMEMBERED_RATING else 0
        spelled = passed or (spelled and streak > 0)
        missed = asked and not passed
        since = 0 if passed else None if not spelled else since + (not asked)
    respell = missed or (streak > 0 and (not spelled or since >= RESPELL_EVERY - 1))
    return {'streak':streak, 'spelled':spelled, 'respell':respell, 'failures':failures}


def is_learned(progress, typing):
    return progress['streak'] >= LEARNED_STREAK and (progress['spelled'] or not typing)


def refresh_progress(db, card_id=None):
    """Recompute cards.streak / spelled / failures from the reviews, for one card or all."""
    where, params = ('WHERE archived=0 AND card_id=?', (card_id,)) if card_id is not None else ('WHERE archived=0', ())
    histories = {card_id:[]} if card_id is not None else {}
    for row in db.execute(f'SELECT card_id,rating,created,mode,result,prev_card_json FROM reviews {where} ORDER BY id', params):
        histories.setdefault(row['card_id'], []).append(row)
    if card_id is None:
        db.execute('UPDATE cards SET streak=0,spelled=0,failures=0 WHERE streak!=0 OR spelled!=0 OR failures!=0')
    for key, history in histories.items():
        progress = study_progress(history)
        db.execute('UPDATE cards SET streak=?,spelled=?,failures=? WHERE id=?',
            (progress['streak'], int(progress['spelled']), progress['failures'], key))


# ----------------------------------------------------------------- settings

def get_settings(db=None):
    def read(conn):
        stored = {row['key']:json.loads(row['value']) for row in conn.execute('SELECT key,value FROM settings')}
        return {**DEFAULT_SETTINGS, **{k:v for k, v in stored.items() if k in DEFAULT_SETTINGS}}
    if db is not None:
        return read(db)
    with connect() as conn:
        return read(conn)


def update_settings(data):
    changes = {}
    if 'new_per_day' in data:
        value = data['new_per_day']
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100:
            raise ValueError('每日新词上限请填写 0 到 100 之间的整数。')
        changes['new_per_day'] = value
    if 'daily_minutes' in data:
        value = data['daily_minutes']
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 180:
            raise ValueError('每日学习时间请填写 0 到 180 之间的整数分钟。')
        changes['daily_minutes'] = value
    if 'retention' in data:
        value = data['retention']
        if not isinstance(value, (int, float)) or round(float(value), 2) not in RETENTION_CHOICES:
            raise ValueError('目标记住率只能选择 85%、90% 或 95%。')
        changes['retention'] = round(float(value), 2)
    if 'typing' in data:
        if not isinstance(data['typing'], bool):
            raise ValueError('拼写练习选项格式不正确。')
        changes['typing'] = data['typing']
    for key, label in (('daily_goal', '每日目标'), ('daily_minimum', '最低目标')):
        if key in data:
            value = data[key]
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= GOAL_LIMIT:
                raise ValueError(f'{label}请填写 1 到 {GOAL_LIMIT} 之间的整数。')
            changes[key] = value
    with collection_write() as db:
        merged = {**get_settings(db), **changes}
        if merged['daily_minimum'] > merged['daily_goal']:
            raise ValueError('最低目标不能高于每日目标。')
        db.executemany('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
            [(key, json.dumps(value)) for key, value in changes.items()])
        return get_settings(db)


# --------------------------------------------------------------- dictionary

def remember_encounter(db, card_id, context, source, created=None):
    if (context or source) and not db.execute(
            'SELECT 1 FROM encounters WHERE card_id=? AND context=? AND source=?',
            (card_id, context, source)).fetchone():
        db.execute('INSERT INTO encounters(card_id,context,source,created) VALUES(?,?,?,?)',
            (card_id, context, source, created or now().isoformat()))


def deduplicate_cards():
    """One normalized spelling per card; retain the most established schedule."""
    with connect() as db:
        rows = [dict(row) for row in db.execute('''SELECT c.*,
            (SELECT COUNT(*) FROM reviews r WHERE r.card_id=c.id) AS review_count,
            (SELECT MAX(created) FROM reviews r WHERE r.card_id=c.id) AS last_review
            FROM cards c''')]
    groups = {}
    for row in rows:
        groups.setdefault(normalize(row['word']), []).append(row)
    if any(len(group) > 1 or group[0]['word'] != word for word, group in groups.items()):
        backup_learning_database('before-word-deduplication')
        with connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for word, group in groups.items():
                keeper = max(group, key=lambda row: (row['review_count'], row['last_review'] or '', row['updated'], -row['id']))
                for row in group:
                    remember_encounter(db, keeper['id'], row['context'], row['source'], row['created'])
                    if row['id'] == keeper['id']:
                        continue
                    for encounter in db.execute('SELECT * FROM encounters WHERE card_id=?', (row['id'],)).fetchall():
                        remember_encounter(db, keeper['id'], encounter['context'], encounter['source'], encounter['created'])
                    db.execute('UPDATE reviews SET card_id=? WHERE card_id=?', (keeper['id'], row['id']))
                    db.execute('DELETE FROM cards WHERE id=?', (row['id'],))
                db.execute('UPDATE cards SET word=?,lookups=?,created=? WHERE id=?',
                    (word, sum(row['lookups'] for row in group), min(row['created'] for row in group), keeper['id']))
    with connect() as db:
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS one_card_per_word ON cards(lower(trim(word)))')


def normalize(value):
    if not isinstance(value, str):
        raise ValueError('请输入英文单词或短语。')
    return re.sub(r'\s+', ' ', value.strip().replace('’', "'")).strip(' .,;:!?“”"()[]').lower()


def lookup(query):
    """Find the ECDICT entry for a query; inflections resolve to their lemma."""
    word = normalize(query)
    if not word or len(word) > 120 or not re.search('[a-z]', word):
        raise ValueError('请输入英文单词或短语；长句请放入「阅读原句」。')
    db = lexicon()
    row = db.execute('SELECT * FROM words WHERE word=?', (word,)).fetchone()
    resolved = None
    if not row:
        row = db.execute('SELECT w.* FROM forms f JOIN words w ON w.word=f.word WHERE f.form=? ORDER BY w.rank LIMIT 1', (word,)).fetchone()
        if row:
            resolved = word
    if not row and word in CURATED:
        entry = CURATED[word]
        row = {'word':word, 'phonetic':'', 'translation':entry.get('summary', ''), 'definition':'', 'exchange':'', 'rank':999999}
    if not row:
        return {'found':False, 'query':word}
    item = dict(row)
    # ECDICT sometimes contains conjugations as full entries; prefer the base lemma
    # when a source entry explicitly identifies it using exchange type 0.
    for group in item['exchange'].split('/'):
        if group.startswith('0:'):
            base = db.execute('SELECT * FROM words WHERE word=?', (group[2:],)).fetchone()
            if base:
                resolved, item = word, dict(base)
            break
    meanings = []
    for line in item['translation'].splitlines():
        match = re.match(r'^(n|v|vt|vi|a|adj|adv|prep|pron|conj|interj|art|num|aux|pl)\.\s*(.*)', line.strip())
        pos, text = (match.group(1), match.group(2)) if match else ('', line.strip())
        if text:
            meanings.append({'key':str(len(meanings)), 'pos':pos, 'text':text})
    if not meanings:
        meanings = [{'key':'0', 'pos':'', 'text':item['translation']}]
    insight = CURATED.get(item['word'].lower())
    if insight and insight.get('senses'):
        meanings = [{'key':str(i), **sense} for i, sense in enumerate(insight['senses'])]
    elif insight and insight.get('summary'):
        meanings = [{'key':'0', 'pos':meanings[0]['pos'], 'text':insight['summary']}]
    return {'found':True, 'word':item['word'], 'phonetic':item['phonetic'],
            'meanings':meanings, 'insight':insight, 'resolved_from':resolved,
            'definition':item['definition'], 'exchange':item['exchange']}


def suggest(prefix):
    """Type-ahead: your own words first, then common dictionary words."""
    try:
        text = normalize(prefix)
    except ValueError:
        return []
    if not text or len(text) > 60 or not re.search('[a-z]', text):
        return []
    upper = text + '\uffff'
    with connect() as db:
        register_definition_resolver(db)
        own = [dict(r) for r in db.execute('''SELECT c.word, leaf_definition(c.word,d.meaning,c.meaning) AS gloss FROM cards c
            LEFT JOIN definition_overrides d ON d.word=c.word
            WHERE c.deleted_at IS NULL AND c.word COLLATE NOCASE>=? AND c.word COLLATE NOCASE<? ORDER BY length(c.word), c.word LIMIT 4''', (text, upper))]
        custom = dict(db.execute('SELECT word, meaning FROM definition_overrides WHERE word>=? AND word<?', (text, upper)))
    seen = {row['word'] for row in own}
    rows = lexicon().execute('''SELECT word, translation FROM words WHERE word>=? AND word<?
        ORDER BY (word=?) DESC, rank LIMIT 12''', (text, upper, text)).fetchall() if len(text) >= 2 else \
        lexicon().execute('SELECT word, translation FROM words WHERE word=?', (text,)).fetchall()
    found = [{'word':row['word'], 'gloss':row['gloss'], 'own':True} for row in own]
    for row in rows:
        if row['word'] in seen or not re.fullmatch(r"[a-z][a-z' .-]*", row['word']):
            continue
        line = re.sub(r'^(?:[a-z]+\.\s*)', '', (row['translation'] or '').split('\n')[0].strip())
        found.append({'word':row['word'], 'gloss':effective_meaning(row['word'], custom.get(row['word']), line), 'own':False})
        seen.add(row['word'])
        if len(found) >= 8:
            break
    for item in found:
        item['gloss'] = ' ｜ '.join(part.strip().replace('【常用】', '') for part in item['gloss'].splitlines() if part.strip())[:48]
    return found


def text_field(data, key, limit):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError('输入内容太长或格式不正确。')
    return value.strip()


def dictionary_explain(data, with_base=True):
    query = normalize(text_field(data, 'query', 120))
    context = text_field(data, 'context', 6000)
    source = text_field(data, 'source', 200)
    entry = lookup(query)
    learned = learner_entry(query, entry.get('word', ''))
    result = make_result(query, context, source, entry, CURATED.get(entry.get('word', '').lower()), entry.get('definition', ''), learned)
    with connect() as db:
        existing = db.execute('SELECT * FROM cards WHERE word=? COLLATE NOCASE', (query,)).fetchone()
        custom = db.execute('SELECT * FROM definition_overrides WHERE word=?', (query,)).fetchone()
    # Imported notes and personal entries can be useful even when neither bundled
    # dictionary contains the exact phrase. Do not silently drop these cards.
    if (not result['found'] or not result.get('can_save')) and (existing or custom):
        original = {}
        if existing and existing['explanation_json']:
            try:
                original = json.loads(existing['explanation_json'])
            except (ValueError, TypeError):
                pass
        base = result['explanation']
        base.update(original)
        base.update(valid_word=True, origin='personal', core_label='核心释义', warning='', lemma=query)
        base['core_meaning'] = original.get('dictionary_core_meaning') or original.get('core_meaning') or (
            existing['meaning'] if existing else custom['meaning'])
        result.update(found=True, can_save=True, explanation=base, lemma=query,
            dictionary_source='我的整理词条', source_kind='personal',
            sense_key='personal:' + hashlib.sha256(query.encode()).hexdigest()[:24])
    # A curated phrase neither dictionary lists is still a real entry.
    variants = phrase_variants(query)
    curated = '' if result['found'] else curated_definition(query, *variants)
    if curated:
        base = result['explanation']
        base.update(valid_word=True, origin='curated', core_label='核心释义', core_meaning=curated, warning='', lemma=query)
        result.update(found=True, can_save=True, lemma=query, dictionary_source='整理词条', source_kind='curated',
            sense_key='curated:' + hashlib.sha256(query.encode()).hexdigest()[:24])
    if result['found']:
        result['saved_card'] = compact_card(existing) if existing and not existing['deleted_at'] else None
        if data.get('save') is True and result.get('can_save'):
            saved, created, restored = collect(result, with_status=True)
            result['saved_card'] = compact_card(saved)
            result['newly_collected'] = created
            result['restored'] = restored
            with connect() as db:
                custom = db.execute('SELECT * FROM definition_overrides WHERE word=?', (query,)).fetchone()
        apply_core_definition(result['explanation'], custom, query, entry.get('word', ''), *variants)
        if result.get('saved_card'):
            result['saved_card']['meaning'] = result['explanation']['core_meaning']
        result['base_form'] = base_form(query) if with_base else None
        if result['base_form']:
            with connect() as db:
                held = db.execute('SELECT id FROM cards WHERE deleted_at IS NULL AND word=? COLLATE NOCASE', (result['base_form']['word'],)).fetchone()
            result['base_form']['saved_id'] = held['id'] if held else None
    return result


# ---------------------------------------------------------------- base forms
# Learn the base form, recognise its forms: frenzies -> frenzy (plural),
# caught wind of -> catch wind of, ostentatiously -> ostentatious + -ly.
INFLECTION_LABELS = {'p':'过去式', 'd':'过去分词', 'i':'现在分词', '3':'第三人称单数', 's':'复数', 'r':'比较级', 't':'最高级'}
FORM_OF = re.compile(r'(的(过去式|过去分词|现在分词|第三人称|复数|比较级|最高级|动名词|变体|异体|另一种拼写))|^(过去式|复数)')
# suffix, base endings to try, part of speech the base must have, label, explanation
DERIVATIONS = (
    ('ically', ('ic', 'ical'), 'adj', '-ly', '形容词加 -ly 变成副词，意思是“……地”'),
    ('ably', ('able',), 'adj', '-ly', '形容词加 -ly 变成副词，意思是“……地”'),
    ('ibly', ('ible',), 'adj', '-ly', '形容词加 -ly 变成副词，意思是“……地”'),
    ('ily', ('y',), 'adj', '-ly', '形容词加 -ly 变成副词，意思是“……地”'),
    ('ly', ('', 'e', 'le'), 'adj', '-ly', '形容词加 -ly 变成副词，意思是“……地”'),
    ('iness', ('y',), 'adj', '-ness', '形容词加 -ness 变成名词，表示这种性质或状态'),
    ('ness', ('',), 'adj', '-ness', '形容词加 -ness 变成名词，表示这种性质或状态'),
    ('ment', ('', 'e'), 'verb', '-ment', '动词加 -ment 变成名词，表示这个动作或结果'),
)
# Common words whose meaning drifted away from the apparent base.
PARTICLES = {'up', 'down', 'in', 'into', 'on', 'onto', 'off', 'out', 'of', 'to', 'for', 'with', 'at', 'by',
    'over', 'away', 'back', 'through', 'around', 'about', 'across', 'along', 'apart', 'aside', 'behind'}
NOT_DERIVED = {'scarcely', 'hardly', 'lately', 'nearly', 'shortly', 'barely', 'presently', 'readily', 'fairly',
    'directly', 'business', 'department', 'apartment', 'likely', 'early', 'only', 'supply', 'apply', 'reply'}


def learner_headword(word):
    doc = learner_entry(word)
    return doc if doc and doc['word'] == word else None


ECDICT_POS = {'adj':('a.', 'adj.'), 'verb':('v.', 'vt.', 'vi.')}


def has_pos(word, pos):
    """Whether a headword exists with this part of speech (learner corpus, then ECDICT)."""
    doc = learner_headword(word)
    if doc and any(sense['pos'] == pos for sense in doc['senses']):
        return True
    row = lexicon().execute('SELECT translation FROM words WHERE word=?', (word,)).fetchone()
    return bool(row) and any(line.strip().startswith(ECDICT_POS[pos]) for line in (row['translation'] or '').splitlines())


def frequency_rank(word):
    row = lexicon().execute('SELECT rank FROM words WHERE word=?', (word,)).fetchone()
    return row['rank'] if row and row['rank'] else 10 ** 7


def is_form_entry(doc):
    """True when an entry is only a form of another word (or has no everyday sense at all)."""
    main = [s for s in doc['senses'] if s['section'] == 'main']
    return not main or all(FORM_OF.search(s.get('gloss', '') + s.get('definition', '')[:30]) for s in main)


REGULAR_ENDINGS = (('ing', ('', 'e', '-1'), '现在分词'), ('ied', ('y',), '过去式和过去分词'), ('ed', ('', 'e', '-1'), '过去式和过去分词'),
    ('ies', ('y',), '复数或第三人称单数'), ('es', ('',), '复数或第三人称单数'), ('s', ('',), '复数或第三人称单数'))


def regular_base(word):
    """purring -> purr, when the dictionary's own lemma is missing or obscure."""
    for suffix, endings, label in REGULAR_ENDINGS:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            stem = word[:-len(suffix)]
            for ending in endings:
                candidate = stem[:-1] if ending == '-1' else stem + ending
                doc = learner_headword(candidate)
                if candidate != word and doc and not is_form_entry(doc):
                    return candidate, label
            return None
    return None


def inflection_of(word):
    """(base, label) when ECDICT records word as an inflected form of another word."""
    row = lexicon().execute('SELECT exchange FROM words WHERE word=?', (word,)).fetchone()
    parts = dict(part.split(':', 1) for part in (row['exchange'] if row else '').split('/') if ':' in part)
    base, codes = parts.get('0'), parts.get('1', '')
    if not base:
        # Some inflections are only listed in the forms table (shinnied -> shinny).
        options = [r[0] for r in lexicon().execute('SELECT word FROM forms WHERE form=? LIMIT 2', (word,))]
        base = options[0] if len(options) == 1 else None
    if not base or base == word:
        return None
    codes = [c for c in codes if c in INFLECTION_LABELS]
    label = '过去式和过去分词' if set(codes) >= {'p', 'd'} else '、'.join(dict.fromkeys(INFLECTION_LABELS[c] for c in codes)) or '变化形式'
    return base, label


def base_form(word):
    """Suggest the form worth learning first, or None when word already is one."""
    if not word or not re.fullmatch(r"[a-z][a-z' -]*", word):
        return None
    if ' ' in word:
        first, rest = word.split(' ', 1)
        found = inflection_of(first)
        if not found:
            return None
        base, label = found
        phrase = f'{base} {rest}'
        known = learner_entry(phrase) or lexicon().execute('SELECT 1 FROM words WHERE word=?', (phrase,)).fetchone()
        first_doc = learner_headword(first)
        pure_form = not first_doc or is_form_entry(first_doc)
        if not (known or pure_form or rest.split(' ')[0] in PARTICLES):
            return None  # "felt hat" is a hat made of felt, not a form of "feel hat"
        return {'word':phrase, 'kind':'phrase', 'label':f'{first} 是 {base} 的{label}', 'primary':True,
            'note':f'{word} 是短语 {phrase} 的变化形式（{first} 是 {base} 的{label}）。学原形短语，各种时态都能认出来。'}
    own = learner_headword(word)
    independent = bool(own) and not is_form_entry(own)
    found = inflection_of(word)
    if not found and own and is_form_entry(own):
        related = learner_entry(word, '')
        if related and related['word'] != word:
            found = related['word'], '变化形式'
    if found:
        base, label = found
        # The base must be a real headword; for words that are common in their own
        # right (bore, running) only point to a base that is more common still.
        base_doc = learner_headword(base)
        if not base_doc or is_form_entry(base_doc):
            found = regular_base(word)
            base, label = found if found else (base, label)
            base_doc = learner_headword(base) if found else None
        if base_doc and (not independent or frequency_rank(base) < frequency_rank(word)):
            return {'word':base, 'kind':'inflection', 'label':label, 'primary':not independent,
                'note':(f'{word} 是 {base} 的{label}。' + ('它本身也是常用词，可以按需要选择加入哪一个。' if independent
                        else f'建议学原形 {base}，变化形式自然就能认出来。'))}
    if word in NOT_DERIVED:
        return None
    for suffix, endings, pos, affix, meaning in DERIVATIONS:
        if not word.endswith(suffix) or len(word) - len(suffix) < 3:
            continue
        stem = word[:-len(suffix)]
        # gently -> gentle, not gent: of the valid bases, take the most common one.
        # -ment nouns often drift (garment is not "gar"); require a base at least
        # roughly as common as the noun. -ly and -ness are regular.
        limit = frequency_rank(word) * 3 if affix == '-ment' else float('inf')
        candidates = sorted((frequency_rank(c), c) for c in {stem + e for e in endings}
            if c != word and has_pos(c, pos) and frequency_rank(c) <= limit)
        if candidates:
            candidate = candidates[0][1]
            return {'word':candidate, 'kind':'derivation', 'label':f'{candidate} + {affix}', 'primary':True,
                'note':f'{word} = {candidate} + {affix}：{meaning}。学会 {candidate}，{word} 就能看懂。'}
        break
    return None


def compact_card(row):
    card = dict(row)
    card.pop('explanation_json', None)
    return card


def phrase_variants(query):
    """Other spellings a phrase may be curated under: its base form (puts up with ->
    put up with) and the same phrase with or without a leading a / the / be / to.
    A single word gets its other spelling (globalisation -> globalization)."""
    if ' ' not in query:
        return [SPELLING_VARIANTS[query]] if query in SPELLING_VARIANTS else []
    found = base_form(query)
    variants = []
    for phrase in [query] + ([found['word']] if found else []):
        lead, rest = phrase.split(' ', 1)
        bare = rest if lead in ('a', 'an', 'the', 'be', 'to') and ' ' in rest else phrase
        variants += [phrase, bare, 'a ' + bare, 'an ' + bare, 'the ' + bare, 'be ' + bare]
    return [v for v in dict.fromkeys(variants) if v != query]


def curated_definition(*words):
    """The curated core definition of the first listed word that has one."""
    return next((CORE_DEFINITIONS[w] for w in words if w and w in CORE_DEFINITIONS), '')


def definition_candidates(word):
    if word in CORE_DEFINITIONS:
        return (word,)
    lemma, variants = known_as(word)
    if curated_definition(lemma, *variants):
        return (word, lemma, *variants)
    return (word, lemma, *variants, learned_as(word, lemma))


# A search in the word book asks these for every word that has no curated definition. The dictionaries do not change
# while Leaf runs, so each word is looked up once.
@lru_cache(maxsize=32768)
def known_as(word):
    return lookup(word).get('word', ''), tuple(phrase_variants(word))


@lru_cache(maxsize=32768)
def learned_as(word, lemma):
    learned = learner_entry(word, lemma)
    return learned['word'] if learned else ''


def resolve_definition(personal, fallback, *candidates):
    if personal is not None:
        return personal
    return curated_definition(*candidates) or fallback


def effective_meaning(word, personal, fallback):
    if personal is not None:
        return personal
    try:
        return resolve_definition(None, fallback, *definition_candidates(word))
    except ValueError:
        return fallback  # Preserve legacy cards with an unsupported headword.


def plain_meaning(word):
    """The meaning of one word as text: yours, the curated one, or the dictionary's."""
    row = lexicon().execute('SELECT translation FROM words WHERE word=?', (word,)).fetchone()
    return effective_meaning(word, None, row['translation'] if row else '')


def register_definition_resolver(db):
    # The list and its count use the same effective text within this connection.
    db.create_function('leaf_definition', 3, lru_cache(maxsize=4096)(effective_meaning), deterministic=True)


def apply_core_definition(explanation, custom, *words):
    """Overlay curated and personal text at read time; keep the source and cards untouched.

    Personal text wins, then the curated core definition of the word (or of the
    lemma it resolved to), then the dictionary's own overview."""
    original = explanation.get('dictionary_core_meaning', explanation.get('core_meaning', ''))
    candidates = (*words, explanation.get('lemma', ''))
    original = resolve_definition(None, original, *candidates)
    explanation.update(dictionary_core_meaning=original,
        core_meaning=resolve_definition(custom['meaning'] if custom else None, original),
        custom_definition=bool(custom), custom_updated=custom['updated'] if custom else '',
        definition_origin=custom['origin'] if custom else ('curated' if curated_definition(*candidates) else 'dictionary'),
        gist=next((GISTS[w] for w in candidates if w and w in GISTS), ''))


class DefinitionConflict(ValueError):
    """A second window edited the same definition while this editor was open."""


def edit_definition(data):
    word = normalize(text_field(data, 'word', 120))
    if not word or not re.search('[a-z]', word):
        raise ValueError('请输入有效的英文单词或短语。')
    if 'meaning' not in data:
        raise ValueError('请提供要保存的释义。')
    meaning = None if data['meaning'] is None else text_field(data, 'meaning', 3000)
    if meaning == '':
        raise ValueError('请先写下释义，再保存。')
    expected = text_field(data, 'expected', 100)
    result = dictionary_explain({'query':word}, with_base=False)
    with collection_write() as db:
        if not result['found'] and not db.execute('SELECT 1 FROM cards WHERE word=?', (word,)).fetchone():
            raise ValueError('请先查询一个词，或从生词本中打开已有词汇。')
        previous = db.execute('SELECT * FROM definition_overrides WHERE word=?', (word,)).fetchone()
        if expected != (previous['updated'] if previous else ''):
            raise DefinitionConflict('其他窗口已修改这个词。你的输入仍在，请先复制，关闭后重新编辑。')
        stamp = now().isoformat()
        if meaning is None:
            db.execute('DELETE FROM definition_overrides WHERE word=?', (word,))
        else:
            db.execute("INSERT INTO definition_overrides(word,meaning,updated,origin) VALUES(?,?,?,'personal') "
                "ON CONFLICT(word) DO UPDATE SET meaning=excluded.meaning,updated=excluded.updated,origin='personal'",
                (word, meaning, stamp))
        if study_service.activated(db):
            db.execute('UPDATE cards SET state_version=state_version+1 WHERE word=?',(word,))
            selected = db.execute('''SELECT s.* FROM study_state s JOIN cards c ON c.id=s.card_id
                                     WHERE c.word=? AND s.target_key IS NOT NULL''', (word,)).fetchone()
            if selected:
                original = result.get('explanation',{}).get('dictionary_core_meaning','')
                options = dict(study_service.targets({'word':word,'meaning':meaning if meaning is not None else original}))
                if selected['target_key'] not in options:
                    state = dict(selected)
                    state.update(recall_streak=0, clean_spelled=0, example=None, target_since=stamp)
                    learning.put_state(db, selected['card_id'], state)
    return {'word':word, 'meaning':meaning, 'updated':stamp if meaning is not None else ''}


def refresh_dictionary_cards():
    """Upgrade dictionary text only; retain every scheduling and history field."""
    with connect() as db:
        rows = [dict(row) for row in db.execute("SELECT * FROM cards WHERE sense_key LIKE 'dict:%'")]
    updates = []
    for row in rows:
        try:
            previous = json.loads(row['explanation_json'])
        except (ValueError, TypeError):
            continue
        if previous.get('origin') != 'dictionary' or previous.get('presentation_version') == PRESENTATION_VERSION:
            continue
        entry = lookup(row['word'])
        learned = learner_entry(row['word'], entry.get('word', ''))
        if not entry['found'] and not learned:
            continue
        result = make_result(row['word'], row['context'], row['source'], entry,
            CURATED.get(entry.get('word', '').lower()), entry.get('definition', ''), learned)
        if not result.get('can_save'):
            continue
        explanation = result['explanation']
        meaning = explanation['context_meaning'] or explanation['core_meaning']
        updates.append((meaning, json.dumps(stored_explanation(explanation), ensure_ascii=False), row['id']))
    if updates:
        backup_learning_database('before-chinese-definitions')
        with connect() as db:
            db.executemany('UPDATE cards SET meaning=?,explanation_json=? WHERE id=?', updates)


def collect(result, *, with_status=False):
    """Add a looked-up word to the collection, or record another reading context."""
    explanation = result['explanation']
    meaning = (explanation['context_meaning'] if result['context'] else '') or explanation['core_meaning']
    stamp = now().isoformat()
    rich_json = json.dumps(stored_explanation(explanation), ensure_ascii=False)
    with collection_write() as db:
        existing = db.execute('SELECT * FROM cards WHERE word=? COLLATE NOCASE', (result['query'],)).fetchone()
        restored = bool(existing and existing['deleted_at'])
        if existing:
            card_id = existing['id']
            remember_encounter(db, card_id, existing['context'], existing['source'], existing['created'])
            db.execute('UPDATE cards SET sense_key=?,meaning=?,context=?,source=?,explanation_json=?,lookups=lookups+1,updated=?,deleted_at=NULL,state_version=state_version+? WHERE id=?',
                (result['sense_key'], meaning, result['context'], result['source'], rich_json, stamp, int(restored), card_id))
        else:
            card = Card()
            card_id = db.execute('INSERT INTO cards(word,sense_key,meaning,context,source,card_json,due,created,updated,explanation_json) VALUES(?,?,?,?,?,?,?,?,?,?)',
                (result['query'], result['sense_key'], meaning, result['context'], result['source'], card.to_json(), card.due.isoformat(), stamp, stamp, rich_json)).lastrowid
            learning.ensure_state(db, card_id)
        remember_encounter(db, card_id, result['context'], result['source'], stamp)
        saved = dict(db.execute('SELECT * FROM cards WHERE id=?', (card_id,)).fetchone())
        return (saved, existing is None, restored) if with_status else saved


def undo_collection(data):
    """Undo the original add only while the saved card is still untouched."""
    with collection_write() as db:
        removed = db.execute('''DELETE FROM cards WHERE id=:id AND created=:stamp AND updated=:stamp
            AND deleted_at IS NULL AND lookups=1 AND paused=0 AND card_json=:version
            AND NOT EXISTS(SELECT 1 FROM reviews WHERE card_id=cards.id)
            AND NOT EXISTS(SELECT 1 FROM encounters WHERE card_id=cards.id
                AND (context!=cards.context OR source!=cards.source OR created!=cards.created))''',
            {'id':int(data['id']), 'stamp':data['created'], 'version':data['version']}).rowcount
        if not removed:
            raise ReviewConflict('这个词已有其他改动，已保留在生词本中。')
    return {'ok':True}


# ------------------------------------------------------------------- review

TODAY_SQL = '''today AS (SELECT id,card_id,rating,mode,result,prev_card_json FROM reviews
        WHERE archived=0 AND created>=:low AND created<:high AND julianday(created) BETWEEN julianday(:start) AND julianday(:now)),
    latest AS (SELECT t.card_id,t.rating,t.result,t.id FROM today t WHERE t.id=(SELECT MAX(id) FROM today u WHERE u.card_id=t.card_id))'''


def today_params(current):
    start = day_start(study_day(current))
    return {'low':(start - timedelta(days=1)).isoformat(), 'high':(current + timedelta(days=1)).isoformat(),
        'start':start.isoformat(), 'now':current.isoformat(),
        'end':day_start(study_day(current) + timedelta(days=1)).isoformat(),
        'prior_high':(start + timedelta(days=1)).isoformat()}


def pace(db, current):
    """Average seconds a review word and a new word take over a day, repeats included.

    Measured on the last two weeks before today, so that today's plan does not move
    while it is being worked through."""
    start = day_start(study_day(current))
    totals = {}
    for row in db.execute('''SELECT card_id,created,duration_ms,mode,
        prev_card_json IS NULL OR json_extract(prev_card_json,'$.last_review') IS NULL AS first
        FROM reviews WHERE archived=0 AND created>=? AND created<? AND duration_ms>0''',
        ((start - timedelta(days=PACE_DAYS)).isoformat(), start.isoformat())):
        entry = totals.setdefault((row['card_id'], study_day(datetime.fromisoformat(row['created']))), [0, False, False])
        entry[0] += min(row['duration_ms'], PACE_CAP_MS) / 1000
        entry[1] |= bool(row['first'])
        entry[2] |= row['mode'] != 'practice'
    def mean(values, fallback):
        return sum(values) / len(values) if len(values) >= PACE_WORDS else fallback
    return (mean([t for t, new, graded in totals.values() if graded and not new], REVIEW_SECONDS),
        mean([t for t, new, graded in totals.values() if graded and new], NEW_SECONDS))


def new_allowance(settings, old_words, seconds):
    """New words for today: the cap, or what the time budget leaves after the reviews."""
    cap = settings['new_per_day']
    if not settings['daily_minutes']:
        return cap
    review, new = seconds
    room = int((settings['daily_minutes'] * 60 - old_words * review) / new)
    return min(cap, max(NEW_FLOOR, room))


def queue_counts(db, current, settings=None):
    """Today's task: due words not yet answered today, today's new words, and repeats."""
    settings = settings or get_settings(db)
    params = {**today_params(current), 'typing':int(settings['typing'])}
    row = db.execute(f'''WITH {TODAY_SQL} SELECT COUNT(*) AS total, SUM(c.paused=0) AS active,
        SUM(c.paused=0 AND {LEARNED_SQL}) AS mastered,
        SUM(c.paused=0 AND {SEEN_SQL} AND c.due<:end AND c.id NOT IN (SELECT card_id FROM today)) AS due_today,
        SUM(c.paused=0 AND NOT {SEEN_SQL}) AS new_total,
        SUM(c.paused=0 AND c.id IN (SELECT card_id FROM latest WHERE {OPEN_SQL})) AS repeats,
        MIN(CASE WHEN c.paused=0 AND {SEEN_SQL} AND c.due>=:end THEN c.due END) AS next_due
        FROM cards c WHERE c.deleted_at IS NULL''', params).fetchone()
    activity = db.execute(f'''WITH {TODAY_SQL} SELECT (SELECT COUNT(*) FROM today) AS attempts,
        (SELECT COUNT(*) FROM latest JOIN cards c ON c.id=latest.card_id WHERE c.deleted_at IS NULL AND NOT {OPEN_SQL}) AS finished,
        (SELECT COUNT(*) FROM latest) AS answered,
        (SELECT COUNT(*) FROM (SELECT DISTINCT card_id FROM today
            WHERE prev_card_json IS NULL OR json_extract(prev_card_json,'$.last_review') IS NULL) AS t
            WHERE NOT EXISTS (SELECT 1 FROM reviews old WHERE old.card_id=t.card_id AND old.archived=0
            AND old.created<:prior_high AND julianday(old.created)<julianday(:start))) AS introduced''',
        params).fetchone()
    new_today = activity['introduced']
    extra = extra_new_today(db, current)
    new_total = row['new_total'] or 0
    due_today, repeats = row['due_today'] or 0, row['repeats'] or 0
    seconds = pace(db, current)
    allowance = new_allowance(settings, due_today + max(0, activity['answered'] - new_today), seconds)
    new_left = min(new_total, max(0, allowance + extra - new_today))
    remaining = due_today + new_left + repeats
    finished = activity['finished']
    return {'total':row['total'], 'active':row['active'] or 0, 'mastered':row['mastered'] or 0,
        'due_today':due_today, 'repeats':repeats, 'new_left':new_left,
        'new_total':new_total, 'new_today':new_today, 'new_per_day':allowance, 'extra_new':extra,
        'minutes_left':round((due_today * seconds[0] + new_left * seconds[1] + repeats * 7) / 60),
        'attempts_today':activity['attempts'], 'finished':finished,
        # Today's task: words finished today plus everything still to do.
        'task_total':finished + remaining, 'remaining':remaining, 'due':remaining,
        'can_add_new':max(0, new_total - new_left), 'next_due':row['next_due']}


def extra_new_today(db, current):
    """New words added on top of the daily cap for the current study day only."""
    row = db.execute("SELECT value FROM settings WHERE key='extra_new'").fetchone()
    if not row:
        return 0
    value = json.loads(row['value'])
    return value.get('count', 0) if value.get('day') == str(study_day(current)) else 0


def add_new_today(data):
    """Add a bounded new-word batch, independent of goal progress; retries are idempotent."""
    count = data.get('count')
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= GOAL_LIMIT:
        raise ValueError('请填写要加学的新词数量。')
    request_id = text_field(data, 'request_id', 100)
    with collection_write() as db:
        current = now()
        day = str(study_day(current))
        if data.get('day', day) != day:
            raise ReviewConflict('已经进入新的学习日，已更新今天的安排。')
        previous = db.execute("SELECT value FROM settings WHERE key='extra_new'").fetchone()
        previous = json.loads(previous[0]) if previous else {}
        requests = previous.get('requests', []) if previous.get('day') == day else []
        if request_id and request_id in requests:
            return stats(db, current)
        queue = queue_counts(db, current)
        added = min(count, queue['can_add_new'])
        total = added + extra_new_today(db, current)
        if request_id:
            requests.append(request_id)
        db.execute("INSERT INTO settings(key,value) VALUES('extra_new',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps({'day':day, 'count':total, 'requests':requests}),))
    return stats()


@lru_cache(maxsize=None)
def learning_rank(word):
    """Corpus rank; a phrase is as rare as its rarest word, and never among the most common."""
    return max(8000, *map(frequency_rank, word.split())) if ' ' in word else frequency_rank(word)


def next_new_word(db, current):
    """Words collected this week come first, newest first; the rest from common to rare."""
    fresh = (current - timedelta(days=FRESH_DAYS)).isoformat()
    rows = db.execute(f'''SELECT c.id,c.word,c.created>=? AS fresh FROM cards c WHERE c.deleted_at IS NULL AND c.paused=0 AND NOT {SEEN_SQL}
        ORDER BY c.created DESC,c.id DESC''', (fresh,)).fetchall()
    if not rows:
        return None
    chosen = rows[0] if rows[0]['fresh'] else min(rows, key=lambda r: learning_rank(r['word']))
    return db.execute('SELECT * FROM cards WHERE id=?', (chosen['id'],)).fetchone()


def pick_next(db, current, last=None, focus=None, counts=None):
    """Next word of today's task. Returns (row, is_repeat).

    Order: repeats that have waited long enough, then due words, then new
    words; a repeat that has not waited long enough is shown only when
    nothing else is left, and never twice in a row while others remain.
    """
    counts = counts or queue_counts(db, current)
    params = {**today_params(current), 'new_left':counts['new_left']}
    repeats = [dict(r) for r in db.execute(f'''WITH {TODAY_SQL}
        SELECT latest.card_id,rating,latest.id AS last_id,(SELECT COUNT(*) FROM today t WHERE t.id>latest.id) AS since
        FROM latest JOIN cards c ON c.id=latest.card_id WHERE c.deleted_at IS NULL AND c.paused=0 AND {OPEN_SQL} ORDER BY latest.id''', params)]
    by_id = lambda card_id: db.execute('SELECT * FROM cards WHERE id=?', (card_id,)).fetchone()  # noqa: E731
    if focus:
        if any(r['card_id'] == focus for r in repeats):
            return by_id(focus), True
        row = db.execute(f'''WITH {TODAY_SQL} SELECT c.* FROM cards c WHERE c.id=:focus AND c.deleted_at IS NULL AND c.paused=0
            AND c.id NOT IN (SELECT card_id FROM today)
            AND (({SEEN_SQL} AND c.due<:end) OR (NOT {SEEN_SQL} AND :new_left>0))''',
            {**params, 'focus':focus}).fetchone()
        if row:
            return row, False
    ready = [r for r in repeats if r['since'] >= REPEAT_GAP.get(r['rating'], 3)]
    if ready:
        return by_id(ready[0]['card_id']), True
    row = db.execute(f'''WITH {TODAY_SQL} SELECT c.* FROM cards c WHERE c.deleted_at IS NULL AND c.paused=0 AND {SEEN_SQL}
        AND c.due<:end AND c.id NOT IN (SELECT card_id FROM today) ORDER BY c.due, c.id LIMIT 1''', params).fetchone()
    if row:
        return row, False
    if counts['new_left']:
        row = next_new_word(db, current)
        if row:
            return row, False
    waiting = [r for r in repeats if r['card_id'] != last] or repeats
    if waiting:
        return by_id(waiting[0]['card_id']), True
    return None, False


def word_forms(word, lemma=''):
    """Spellings to recognise a word in a sentence: corpus forms and ECDICT inflections."""
    found = [word]
    doc = learner_entry(word, lemma)
    found += learner_forms(doc)
    for target in dict.fromkeys([word, lemma, doc['word'] if doc else '']):
        if not target:
            continue
        row = lexicon().execute('SELECT exchange FROM words WHERE word=?', (target,)).fetchone()
        if row and row['exchange']:
            # ECDICT exchange codes: p past, d participle, i -ing, 3 third person,
            # s plural, r/t comparative/superlative. Other codes are not spellings.
            found += [part[2:] for part in row['exchange'].split('/')
                if part[:2] in ('p:', 'd:', 'i:', '3:', 's:', 'r:', 't:') and len(part) > 4]
    return [form for form in dict.fromkeys(f.strip() for f in found) if form and re.search('[A-Za-z]', form)]


def sentence_around(text, start, end):
    """The sentence of a longer passage that contains a match."""
    left = max(text.rfind(mark, 0, start) for mark in ('. ', '! ', '? ', '。', '\n'))
    right_candidates = [i for i in (text.find(mark, end) for mark in ('. ', '! ', '? ', '。', '\n')) if i != -1]
    left = 0 if left == -1 else left + 1
    right = min(right_candidates) + 1 if right_candidates else len(text)
    return left, right


def build_cloze(word, forms, pool, rotation):
    """Blank the word in one of several sentences; rotate sentences across reviews."""
    if not forms:
        return None
    pattern = re.compile(r"(?<![A-Za-z])(" + '|'.join(re.escape(f) for f in sorted(forms, key=len, reverse=True)) + r")(?![A-Za-z])", re.I)
    candidates = []
    for example in pool:
        text = ' '.join(example['text'].split())
        match = pattern.search(text)
        if not match:
            continue
        left, right = sentence_around(text, match.start(), match.end())
        if right - left > 320:
            left, right = max(0, match.start() - 150), min(len(text), match.end() + 150)
        sentence = text[left:right].strip()
        parts = pattern.split(sentence)
        # parts alternates text / matched form; keep the first match as the answer.
        segments = [{'text':part, 'blank':i % 2 == 1} for i, part in enumerate(parts) if part or i % 2 == 1]
        answer = next(seg['text'] for seg in segments if seg['blank'])
        candidates.append({'segments':segments, 'answer':answer, 'hint':example.get('hint', ''),
            'translation':example.get('translation', '') if right - left == len(text) else '',
            'source':example.get('source', ''), 'own':example.get('own', False)})
    if not candidates:
        return None
    choice = candidates[rotation % len(candidates)]
    # Any attested form of the word counts as "right word, other form".
    choice['accept'] = list(dict.fromkeys([choice['answer'], word, *forms]))
    return choice


def hide_word(text, word):
    """Blank out anything in a definition that gives the word away (avidly, parachute)."""
    parts = [part for part in word.lower().split() if len(part) > 3]
    stems = tuple(part[:max(3, len(part) - 2)] for part in parts) or (word.lower(),)
    def hide(match):
        token = match[0].lower()
        return '___' if token.startswith(stems) or any(part in token for part in parts) else match[0]
    return re.sub(r"[A-Za-z][A-Za-z'-]*", hide, text)


def hide_gist(text, word, forms):
    """The one-sentence gist for a spelling question. Beyond the word itself, hide the pieces it spells
    out (derm in epidermal) and close relatives (obscure for obscurity)."""
    answer = word.lower()
    def hide(match):
        token = match[0].lower()
        shared = len(os.path.commonprefix([token, answer]))
        return '___' if len(token) > 2 and (token in answer or shared >= max(5, .6 * len(answer))) else match[0]
    return re.sub(r"[A-Za-z][A-Za-z'-]*", hide, hide_word(mask_answer(text, forms), word))


def build_spelling(word, forms, core):
    """Spell a word from its meaning alone, when no sentence fits it.

    The first letter is given: synonyms make a meaning alone ambiguous."""
    lines = [hide_word(line['text'], word) for line in core_lines(core, [word, *forms])]
    if not lines:
        return None
    return {'segments':[{'text':word, 'blank':True}], 'answer':word, 'accept':list(dict.fromkeys([word, *forms])),
        'hint':'\n'.join(lines), 'translation':'', 'source':'', 'own':False, 'alone':True}


def same_meaning(data):
    """Whether a wrong answer is a real word that fits the meaning shown (try again, no penalty)."""
    with connect() as db:
        row = db.execute('SELECT word FROM cards WHERE id=? AND deleted_at IS NULL', (int(data['id']),)).fetchone()
    typed = normalize(text_field(data, 'typed', 120))
    if not row or not typed or typed == row['word'] or not re.search('[a-z]', typed):
        return {'synonym':False}
    base = base_form(typed)
    other = curated_definition(typed, *phrase_variants(typed), base['word'] if base else '')
    shown = text_field(data, 'hint', 3000)
    shared = set.union(set(), *(chinese_units(a['meaning'])[1] & chinese_units(b['meaning'])[1]
        for a in core_lines(shown, []) for b in core_lines(other, []) if not a['pos'] or not b['pos'] or a['pos'] == b['pos']))
    return {'synonym':bool(shared)}


SENSE_POS = ('名词', '动词', '形容词', '副词', '介词', '连词', '感叹词', '代词', '短语', '限定词', '数词', '前缀', '后缀')


def mask_answer(line, forms):
    """Hide the answer where a definition line spells it, e.g. a collocation （an avid reader）."""
    for form in sorted((f for f in forms if f), key=len, reverse=True):
        line = re.sub(r'(?<![A-Za-z])' + re.escape(form) + r'(?![A-Za-z])', '___', line, flags=re.I)
    return line


def core_lines(core, forms):
    """Lines of a core definition: display text (answer hidden), 【常用】 flag, part of speech, meaning."""
    lines = []
    for raw in str(core or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        body = line.replace('【常用】', '', 1)
        pos, _, meaning = body.partition('：')
        if pos not in SENSE_POS:
            pos, meaning = '', body
        lines.append({'text':mask_answer(line, forms), 'common':line.startswith('【常用】'), 'pos':pos, 'meaning':meaning})
    return lines


# Characters and pairs too general to show that two glosses mean the same thing.
WEAK_CHARS = set('的地得了着之某或与和及一个种些等是在被把让使令对于为人加过去式所以而也都很有出成上下中')
WEAK_PAIRS = {'令人', '使人', '让人', '难以', '可以', '一种', '一个', '某人', '某事', '某物', '东西', '事情', '进行',
    '表示', '用于', '状态', '过去', '出来', '起来', '一样', '非常', '自己', '他们', '我们', '这个', '那个',
    '一阵', '一次', '一段', '一些', '一下', '一点', '一般'}
GLOSS_PARTICLES = set('的地得了着之')


def chinese_units(text):
    """Content characters and character pairs of a Chinese gloss."""
    runs = re.findall(r'[\u4e00-\u9fff]+', text)
    chars = {ch for run in runs for ch in run} - WEAK_CHARS
    pairs = {run[i:i + 2] for run in runs for i in range(len(run) - 1)} - WEAK_PAIRS
    return chars, {pair for pair in pairs if not set(pair) <= WEAK_CHARS and not set(pair) & GLOSS_PARTICLES}


def sense_score(line, example):
    """How clearly an example sentence uses the sense written on one core-definition line.

    Strong evidence is a word the line shares with the gloss of the example's
    dictionary sense or with the example's translation: a shared character pair, or
    a one-character meaning (块, 团) found in the gloss. Stray shared characters only
    add weight; on their own they mislead (前景 and 眼前的景色). The part of speech must
    agree. Returns 0 unless there is strong evidence; 3 or more is a match."""
    if line['pos'] and example.get('pos') and line['pos'] != '短语' and example['pos'] != line['pos']:
        return 0
    chars, pairs = chinese_units(line['meaning'])
    gloss, translation = example.get('gloss', ''), example.get('translation', '')
    gloss_chars, gloss_pairs = chinese_units(gloss)
    _, text_pairs = chinese_units(translation)
    singles = {t for t in re.split(r'[，,；;、（）()\s/…·“”"]+', line['meaning']) if len(t) == 1 and '\u4e00' <= t <= '\u9fff' and t not in WEAK_CHARS}
    # A one-character meaning must be a whole gloss item (一团；一叠), not part of a word (配给).
    items = set(re.split(r'[，,；;、\s]+', gloss))
    strong = len(pairs & gloss_pairs) + len(pairs & text_pairs) + sum(t in items or '一' + t in items for t in singles)
    return 2 * strong + len(chars & gloss_chars) if strong else 0


def cloze_pool(core, pool, forms):
    """Sentences for a blank, each with the meaning it is used in.

    A blank must test the meaning shown above it, and that meaning should be one
    worth learning. Dictionary sentences are kept only when their sense clearly
    matches a 【常用】 line of the core definition (any line when none is tagged), and
    that line is the hint. The learner's own sentences show the whole core
    definition, since which sense they use is not known."""
    lines = core_lines(core, forms)
    target = {i for i, line in enumerate(lines) if line['common']} or set(range(len(lines)))
    kept, matched = [], []
    for example in pool:
        if example.get('own') or not lines:
            hint = '\n'.join(line['text'] for line in lines) or example.get('gloss', '')
            if hint:
                kept.append({**example, 'hint':hint})
            continue
        # The best line overall must be a target line: a sentence closer to a minor sense is not used.
        score, earlier = max((sense_score(line, example), -i) for i, line in enumerate(lines))
        if score >= 3 and -earlier in target:
            matched.append((example, -earlier, score))
    # Each line keeps only the dictionary sense(s) that fit it best: 可可粉 takes 可可粉, not 可可色.
    sense = lambda example: (example.get('pos'), example.get('gloss'))
    sense_best, line_best = {}, {}
    for example, i, score in matched:
        sense_best[sense(example)] = max(sense_best.get(sense(example), 0), score)
    for example, i, _ in matched:
        line_best[i] = max(line_best.get(i, 0), sense_best[sense(example)])
    kept += [{**example, 'hint':lines[i]['text']} for example, i, _ in matched if sense_best[sense(example)] == line_best[i]]
    return kept


def example_pool(card, encounters, explanation):
    pool = []
    for row in encounters:
        if row['context']:
            pool.append({'text':row['context'], 'source':row['source'] or '你的阅读', 'own':True})
    if card['context'] and not any(p['text'] == card['context'] for p in pool):
        pool.append({'text':card['context'], 'source':card['source'] or '你的阅读', 'own':True})
    if explanation:
        senses = [*(explanation.get('learner_senses') or []), *(explanation.get('more_main_senses') or []),
            *(explanation.get('supplementary_senses') or [])]
        for sense in senses:
            for example in sense.get('examples', [])[:2]:
                if example.get('text'):
                    pool.append({'text':example['text'], 'translation':example.get('translation', ''), 'gloss':sense.get('gloss', ''),
                        'pos':sense.get('pos_label', ''), 'source':'词典例句'})
        if explanation.get('example_en'):
            pool.append({'text':explanation['example_en'], 'translation':explanation.get('example_zh', ''), 'source':'词典例句'})
    return pool


def card_progress(fs, history, current, model, typing=True):
    graded = [r for r in history if r.get('mode') != 'practice']
    seen = fs.last_review is not None
    study = study_progress(history)
    return {'is_new':not seen, 'state':STATE_NAMES.get(fs.state, 'learning') if seen else 'new',
        'reviews':len(graded),
        'stability':round(fs.stability, 1) if fs.stability else None,
        'retrievability':recall_chance(fs, current, model) if seen else None,
        'leech':study['failures'] >= LEECH_FAILURES, **study, 'learned':is_learned(study, typing)}


def review_payload(row, repeat=False, *, include_legacy_spelling=True):
    current = now()
    card = dict(row)
    with connect() as db:
        history = [dict(r) for r in db.execute('SELECT id,rating,created,mode,result,prev_card_json FROM reviews WHERE card_id=? AND archived=0 ORDER BY id', (card['id'],))]
        encounters = [dict(r) for r in db.execute('SELECT context,source,created FROM encounters WHERE card_id=? ORDER BY created DESC,id DESC', (card['id'],))]
        custom = db.execute('SELECT * FROM definition_overrides WHERE word=?', (card['word'],)).fetchone()
        settings = get_settings(db)
        model = current_scheduler(db, settings)
    stored = None
    if card.get('explanation_json'):
        try:
            stored = json.loads(card['explanation_json'])
        except ValueError:
            stored = None
    explanation, phonetic = None, ''
    try:
        live = dictionary_explain({'query':card['word'], 'context':card['context'], 'source':card['source']}, with_base=False)
        if live['found']:
            explanation, phonetic = live['explanation'], live.get('phonetic', '')
    except ValueError:
        pass
    if explanation is None and stored:
        explanation = stored
        apply_core_definition(explanation, custom, card['word'])
    if explanation is None:
        explanation = {'core_meaning':card['meaning'], 'core_label':'当时记录的词义'}
        apply_core_definition(explanation, custom, card['word'])
    if not phonetic:
        found = lexicon().execute('SELECT phonetic FROM words WHERE word=?', (card['word'],)).fetchone()
        phonetic = found[0] if found else ''
    card.pop('explanation_json', None)
    card['meaning'] = explanation.get('core_meaning') or card['meaning']
    card.update(explanation=explanation, phonetic=phonetic, encounters=[e for e in encounters if e['context']],
        repeat=repeat)
    fs = Card.from_json(card['card_json'])
    card['progress'] = card_progress(fs, history, current, model, settings['typing'])
    # Receptive first, then productive. A repeat asks the same kind of question again.
    mode, cloze = 'recognize', None
    spelling = any(r['result'] for r in history[-1:]) if repeat else fs.last_review is not None and card['progress']['respell']
    if include_legacy_spelling and settings['typing'] and spelling:
        core = explanation.get('core_meaning', '')
        forms = word_forms(card['word'], explanation.get('lemma', ''))
        pool = cloze_pool(core, example_pool(card, encounters, explanation), forms)
        asked = sum(1 for r in history if r['mode'] == 'cloze')  # rotates the sentences
        cloze = build_cloze(card['word'], forms, pool, asked) or build_spelling(card['word'], forms, core)
        if cloze:
            cloze['hint'] = hide_word(cloze['hint'], card['word'])
            variants = [SPELLING_VARIANTS.get(form) for form in (card['word'], cloze['answer'].lower())]
            variants += [other for other, word in SPELLING_VARIANTS.items() if word == card['word']]
            cloze['accept'] = list(dict.fromkeys([*cloze['accept'], *filter(None, variants)]))
            mode = 'cloze'
    card['mode'], card['cloze'], card['typing'] = mode, cloze, settings['typing']
    # Same-day repeats leave card_json alone, so the version alone cannot tell them apart.
    card['last_review_id'] = max((r['id'] for r in history), default=None)
    return card


def review_next(last=None, focus=None):
    with connect() as db:
        db.execute('BEGIN')
        current = now()
        summary = stats(db, current)
        row, repeat = pick_next(db, current, last, focus, summary['queue'])
        epoch = collection_epoch(db)
    card = review_payload(row, repeat) if row else None
    if card:
        card['collection_epoch'] = epoch
    return {'card':card, 'stats':summary}


class ReviewConflict(ValueError):
    """The displayed card can no longer be rated; load the current queue."""


def rate(data):
    card_id = int(data['id'])
    if not isinstance(data.get('rating'), int) or isinstance(data.get('rating'), bool) or data['rating'] not in RATINGS:
        raise ValueError('请选择：不记得、费力想起或记得。')
    rating = Rating(data['rating'])
    mode = data.get('mode') if data.get('mode') in ('recognize', 'cloze') else 'recognize'
    result = data.get('result') if mode == 'cloze' and data.get('result') in SPELLING_RESULTS else None
    if result and result not in SPELLED and rating == Rating.Good:
        rating = Rating.Hard       # a word that was not spelled cannot be 记得
    repeat = False
    duration = data.get('duration_ms')
    duration = max(0, min(int(duration), 3_600_000)) if isinstance(duration, (int, float)) and not isinstance(duration, bool) else None
    with collection_write() as db:
        epoch = check_collection_epoch(db, data)
        if study_service.activated(db):
            raise ReviewConflict('学习模式已更新，请刷新页面。')
        row = db.execute('SELECT * FROM cards WHERE id=? AND deleted_at IS NULL AND paused=0', (card_id,)).fetchone()
        if not row:
            raise ReviewConflict('这个词已暂停或移到回收站，已为你更新复习列表。')
        if data.get('version') != row['card_json'] or (
            'state_version' in data and data['state_version'] != row['state_version']):
            raise ReviewConflict('这个词已经记录过本次回答，已为你更新复习列表。')
        answered = db.execute('SELECT MAX(id) FROM reviews WHERE card_id=? AND archived=0', (card_id,)).fetchone()[0]
        if 'last_review_id' in data and data['last_review_id'] != answered:
            raise ReviewConflict('这个词已经记录过本次回答，已为你更新复习列表。')
        reviewed_at = now()
        stamp = reviewed_at.isoformat()
        previous = Card.from_json(row['card_json'])
        params = today_params(reviewed_at)
        answered_today = db.execute(f'''WITH {TODAY_SQL} SELECT {OPEN_SQL} AS open FROM latest WHERE card_id=:card''',
            {**params, 'card':card_id}).fetchone()
        if answered_today:
            # Same-day repeat: consolidates the word for today; FSRS is untouched.
            if not answered_today['open']:
                raise ReviewConflict('这个词今天已经完成，已为你更新复习列表。')
            repeat, card, mode = True, previous, 'practice'
            log_json = json.dumps({'card_id':previous.card_id, 'rating':int(rating), 'review_datetime':stamp,
                'review_duration':duration, 'practice':True})
        else:
            if previous.last_review is None and queue_counts(db, reviewed_at)['new_left'] == 0:
                raise ReviewConflict('今天的新词名额已经用完，已更新复习列表。')
            if previous.last_review is not None and row['due'] >= params['end']:
                raise ReviewConflict('这个词还没到复习时间，系统会在到期后安排。')
            card, log = graded_review(previous, rating, reviewed_at, current_scheduler(db), duration)
            log_json = log.to_json()
            db.execute('UPDATE cards SET card_json=?,due=?,updated=? WHERE id=?', (card.to_json(), card.due.isoformat(), stamp, card_id))
        review_id = db.execute('''INSERT INTO reviews(card_id,rating,created,log_json,prev_card_json,prev_due,mode,duration_ms,result)
            VALUES(?,?,?,?,?,?,?,?,?)''', (card_id, int(rating), stamp, log_json, row['card_json'], row['due'], mode, duration, result)).lastrowid
        db.execute('UPDATE cards SET state_version=state_version+1 WHERE id=?', (card_id,))
        refresh_progress(db, card_id)
    slip = result in SPELLING_SLIP and rating != Rating.Again
    answer = {'due':card.due.isoformat(), 'review_id':review_id, 'card_id':card_id, 'review_version':card.to_json(),
        'state_version':row['state_version'] + 1, 'collection_epoch':epoch,
        'repeat':repeat, 'again_today':int(rating) < DONE_RATING and not slip}
    if data.get('include_next') is True:
        answer.update(review_next(last=card_id))
    else:
        answer['stats'] = stats()
    return answer


def undo_review(data):
    review_id = int(data['review_id'])
    with collection_write() as db:
        check_collection_epoch(db, data)
        if study_service.activated(db):
            raise ReviewConflict('学习模式已更新，请刷新页面。')
        row = db.execute('SELECT * FROM reviews WHERE id=(SELECT MAX(id) FROM reviews WHERE archived=0)').fetchone()
        if not row or row['id'] != review_id or not row['prev_card_json']:
            raise ReviewConflict('只能撤销刚才的最后一次评分。')
        current = db.execute('SELECT card_json,state_version FROM cards WHERE id=? AND deleted_at IS NULL AND paused=0', (row['card_id'],)).fetchone()
        if current is None or ('state_version' in data and data['state_version'] != current['state_version']) or (
                'card_id' in data and int(data['card_id']) != row['card_id']) or (
                'version' in data and data['version'] != current['card_json']):
            raise ReviewConflict('这次评分已发生变化，请刷新后查看当前记录。')
        db.execute('UPDATE cards SET card_json=?,due=?,updated=?,state_version=state_version+1 WHERE id=?',
            (row['prev_card_json'], row['prev_due'], now().isoformat(), row['card_id']))
        db.execute('DELETE FROM reviews WHERE id=?', (review_id,))
        refresh_progress(db, row['card_id'])
    return {'card_id':row['card_id'], 'stats':stats()}


def add_sentence(data):
    """Writing your own sentence is generative practice; it also feeds future cloze reviews."""
    card_id = int(data['id'])
    text = text_field(data, 'text', 500)
    if len(text) < 3 or not re.search('[A-Za-z]', text):
        raise ValueError('请用英文写一个包含这个词的句子。')
    with collection_write() as db:
        card = db.execute('SELECT word FROM cards WHERE id=? AND deleted_at IS NULL', (card_id,)).fetchone()
        if not card:
            raise ReviewConflict('这个词已经不在生词本里。')
        remember_encounter(db, card_id, text, OWN_SENTENCE)
        encounters = [dict(r) for r in db.execute('SELECT context,source,created FROM encounters WHERE card_id=? ORDER BY created DESC,id DESC', (card_id,))]
    forms = word_forms(card['word'])
    contains = bool(build_cloze(card['word'], forms, [{'text':text}], 0))
    return {'encounters':encounters, 'contains_word':contains}


# -------------------------------------------------------------- statistics

def daily_outcomes(rows, since=None, through=None):
    """Per study day: each word's latest rating that day, and the number of attempts.

    A word counts as remembered on a day when its last answer that day was a
    successful recall (费力想起 or 记得). Forgetting it later the same day takes it
    back out; recalling it after relearning puts it back in.
    """
    latest, attempts, last_at = {}, {}, {}
    for card_id, created, rating in rows:
        instant = datetime.fromisoformat(created)
        if (since is not None and instant < since) or (through is not None and instant > through):
            continue
        day = str(study_day(instant))
        key = (day, card_id)
        if key not in last_at or instant >= last_at[key]:
            latest.setdefault(day, {})[card_id] = rating
            last_at[key] = instant
        attempts[day] = attempts.get(day, 0) + 1
    return latest, attempts


def remembered(ratings):
    return sum(1 for rating in ratings.values() if rating >= REMEMBERED_RATING)


def outcomes_between(db, since, through):
    # ISO strings from older clients can carry a local offset. Widen the
    # indexed search by one day, then compare the exact instants in Python.
    rows = db.execute('''SELECT card_id,created,rating FROM reviews
        WHERE created>=? AND created<? ORDER BY id''',
        ((since - timedelta(days=1)).isoformat(), (through + timedelta(days=1)).isoformat()))
    return daily_outcomes(rows, since, through)


def stats(db=None, current=None):
    if db is None:
        with connect() as conn:
            conn.execute('BEGIN')
            return stats(conn, now())
    current = current or now()
    stamp = current.isoformat()
    today = study_day(current)
    days = [str(today - timedelta(days=i)) for i in reversed(range(7))]
    settings = get_settings(db)
    counts = queue_counts(db, current, settings)
    first_day = today - timedelta(days=6)
    latest, attempts = outcomes_between(db, day_start(first_day), current)
    # The first delayed answer of each word and day, whatever was asked: the same answers
    # the target retention is about. A misspelled word that was recognised is recalled.
    mature = {}
    since = current - timedelta(days=30)
    spelled = {}
    rows = db.execute('''SELECT card_id,rating,created,mode,result,json_extract(prev_card_json,'$.last_review') AS before FROM reviews r
        WHERE archived=0 AND created>=? AND created<? AND (mode IS NULL OR mode!='practice')
        AND json_extract(prev_card_json,'$.state')=2 ORDER BY id''',
        ((since - timedelta(days=1)).isoformat(), (current + timedelta(days=1)).isoformat()))
    for r in rows:
        moment = datetime.fromisoformat(r['created'])
        if not since <= moment <= current:
            continue
        key = (r['card_id'], study_day(moment))
        if not r['before'] or study_day(datetime.fromisoformat(r['before'])) >= key[1]:
            continue
        if r['mode'] == 'cloze':
            spelled.setdefault(key, r['result'] in SPELLED if r['result'] else r['rating'] >= DONE_RATING)
        if key not in mature or moment < mature[key][0]:
            mature[key] = (moment, r['rating'])
    forecast_rows = [r[0] for r in db.execute(f'''SELECT c.due FROM cards c WHERE c.deleted_at IS NULL AND c.paused=0 AND {SEEN_SQL}
        AND c.due>? AND c.due<?''', (stamp, day_start(today + timedelta(days=8)).isoformat()))]
    register_definition_resolver(db)
    recent = [dict(r) for r in db.execute('''SELECT c.id,c.word,leaf_definition(c.word,d.meaning,c.meaning) AS meaning,
        c.context,c.source,c.lookups,c.updated FROM cards c LEFT JOIN definition_overrides d ON d.word=c.word
        WHERE c.deleted_at IS NULL ORDER BY c.created DESC,c.id DESC LIMIT 6''')]
    week = {day:len(latest.get(day, {})) for day in days}
    week_recalled = {day:remembered(latest.get(day, {})) for day in days}
    week_attempts = {day:attempts.get(day, 0) for day in days}
    # Habit progress counts distinct words practised, independent of recall success.
    minimum, target = settings['daily_minimum'], settings['daily_goal']
    cursor = today if week[str(today)] >= minimum else today - timedelta(days=1)
    streak, period = 0, latest
    while True:
        if cursor < first_day:
            end = day_start(first_day) - timedelta(microseconds=1)
            first_day -= timedelta(days=28)
            period, _ = outcomes_between(db, day_start(first_day), end)
        if len(period.get(str(cursor), {})) < minimum:
            break
        streak += 1
        cursor -= timedelta(days=1)
    forecast = {str(today + timedelta(days=i)):0 for i in range(1, 8)}
    for due in forecast_rows:
        day = str(study_day(datetime.fromisoformat(due)))
        if day in forecast:
            forecast[day] += 1
    todays = latest.get(str(today), {})
    done = len(todays)
    breakdown = {'forgot':sum(r == 1 for r in todays.values()), 'hard':sum(r == 2 for r in todays.values()),
        'good':sum(r >= 3 for r in todays.values())}
    goal = {'target':target, 'minimum':minimum, 'done':done, 'reviewed':done,
        'recalled':remembered(todays), 'new_today':counts['new_today'],
        'old_today':max(0, done - counts['new_today']), **breakdown,
        'met_minimum':done >= minimum, 'met_goal':done >= target,
        'remaining':max(0, target - done), 'to_minimum':max(0, minimum - done)}
    return {'goal':goal, 'total':counts['total'], 'active':counts['active'], 'mastered':counts['mastered'],
        'due':counts['due'], 'queue':counts, 'reviewed_today':done,
        'review_attempts_today':week_attempts[str(today)], 'week':week, 'week_attempts':week_attempts, 'week_recalled':week_recalled, 'today':str(today), 'as_of':stamp, 'recent':recent,
        'day_ends_at':day_start(today + timedelta(days=1)).isoformat(),
        'next_due':counts['next_due'], 'streak':streak, 'forecast':forecast,
        'retention':{'target':settings['retention'], 'reviews':len(mature), 'rate':round(sum(rating > 1 for _, rating in mature.values()) / len(mature), 3) if mature else None},
        'spelling':{'reviews':len(spelled), 'rate':round(sum(spelled.values()) / len(spelled), 3) if spelled else None}}


# ------------------------------------------------------------------ library

LIBRARY_FILTERS = {
    'all':'1',
    'due':f'c.paused=0 AND {SEEN_SQL} AND c.due<:end',
    'new':f'c.paused=0 AND NOT {SEEN_SQL}',
    # 学习中: started but not yet learned.
    'learning':f'c.paused=0 AND {SEEN_SQL} AND NOT {LEARNED_SQL}',
    'mastered':f'c.paused=0 AND {LEARNED_SQL}',
    'struggling':'c.failures>=3',
    'paused':'c.paused=1',
    'active':'c.paused=0',
}
LIBRARY_ORDERS = {
    'recent':(('created', 'id'), 'DESC'), 'alpha':(('word', 'id'), 'ASC'),
    'due':(('paused', 'due', 'id'), 'ASC'), 'updated':(('updated', 'id'), 'DESC'),
}


def library(q='', status='all', *, brief=False, sort='recent', limit=2000):
    return _read_library(q, status, brief, sort, limit, paged=False)['cards']


def library_page(q='', status='all', *, sort='recent', limit=40, cursor=''):
    if not 1 <= limit <= 100:
        raise ValueError('每次可以读取 1 到 100 个词。')
    return _read_library(q, status, True, sort, limit, paged=True, cursor=cursor)


def _read_library(q, status, brief, sort, limit, *, paged, cursor=''):
    current = now()
    with connect() as db:
        settings = get_settings(db)
        modern = study_service.activated(db)
        model = current_scheduler(db, settings)
    typing = settings['typing']
    params = {'end':today_params(current)['end'], 'limit':limit + int(paged), 'typing':int(typing)}
    filters = LIBRARY_FILTERS
    learned = learning.LEARNED_SQL
    if modern:
        params['day'] = study_day(current).isoformat()
        filters = {**filters, 'mastered':f'c.paused=0 AND {learned}',
                   'learning':f'c.paused=0 AND {SEEN_SQL} AND NOT {learned}',
                   'struggling':f'{learning.FAILURES_SQL}>=3',
                   'due':f'c.paused=0 AND {SEEN_SQL} AND (c.due<:end OR (:typing=1 AND s.spell_day<=:day))'}
    where = ['c.deleted_at IS NOT NULL' if status == 'trash' else 'c.deleted_at IS NULL', filters.get(status, '1')]
    if q:
        params['q'] = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        where.append("(c.word LIKE :q ESCAPE '\\' OR leaf_definition(c.word,d.meaning,c.meaning) LIKE :q ESCAPE '\\' OR c.source LIKE :q ESCAPE '\\')")
    table = ' FROM cards c'
    if modern:
        table += ' LEFT JOIN study_state s ON s.card_id=c.id'
    joined = table + ' LEFT JOIN definition_overrides d ON d.word=c.word'
    count_sql = 'SELECT COUNT(*)' + (joined if q else table) + ' WHERE ' + ' AND '.join(where)
    keys, direction = LIBRARY_ORDERS.get(sort, LIBRARY_ORDERS['recent'])
    order = ['c.word COLLATE NOCASE' if k == 'word' else 'c.' + k for k in keys]
    if cursor:
        values = json.loads(cursor)
        if not isinstance(values, list) or len(values) != len(keys):
            raise ValueError('翻页位置无效，请刷新生词本。')
        for key, value in zip(keys, values):
            if key in ('id', 'paused'):
                if type(value) is not int or not 0 <= value < 2**63:
                    raise ValueError('翻页位置无效。')
            elif not isinstance(value, str) or len(value) > 200:
                raise ValueError('翻页位置无效。')
            params['after_' + key] = value
        after = ','.join(':after_' + key for key in keys)
        where.append(f"({','.join(order)}) {'>' if direction == 'ASC' else '<'} ({after})")
    if paged:
        fields = ['id', 'word', 'meaning', 'due', 'paused', 'card_json', 'streak', 'spelled', 'failures', 'deleted_at', *keys]
    else:
        fields = ['id', 'word', 'meaning', 'context', 'source', 'due', 'paused', 'created', 'updated', 'lookups', 'card_json', 'streak', 'spelled', 'failures']
    columns = ','.join('c.' + k for k in dict.fromkeys(fields)) if brief else 'c.*'
    counts = '' if paged else f', (SELECT COUNT(*) FROM reviews r WHERE r.card_id=c.id AND r.archived=0 AND {GRADED_SQL}) AS reviews'
    if modern:
        counts += f', {learned} AS modern_learned, s.spell_day, {learning.FAILURES_SQL} AS shown_failures'
    sql = (f'''SELECT {columns}, leaf_definition(c.word,d.meaning,c.meaning) AS effective_meaning {counts}
        {joined} WHERE {' AND '.join(where)}
        ORDER BY {', '.join(expr + ' ' + direction for expr in order)} LIMIT :limit''')
    with connect() as db:
        db.execute('BEGIN')
        register_definition_resolver(db)
        total = db.execute(count_sql, params).fetchone()[0] if paged else None
        rows = [dict(r) for r in db.execute(sql, params)]
    next_cursor = None
    if paged and len(rows) > limit:
        rows.pop()
        next_cursor = json.dumps([rows[-1][k] for k in keys], ensure_ascii=False)
    for row in rows:
        row['meaning'] = row.pop('effective_meaning')
        fs = Card.from_json(row['card_json'])
        seen = fs.last_review is not None
        row['state'] = STATE_NAMES.get(fs.state, 'learning') if seen else 'new'
        row['stability'] = round(fs.stability, 1) if fs.stability else None
        row['retrievability'] = recall_chance(fs, current, model) if seen else None
        row['learned'] = bool(row.pop('modern_learned')) if modern else is_learned(row, typing)
        if modern:
            row['failures'] = row.pop('shown_failures')
        if brief:
            del row['card_json']
    return {'cards':rows, 'total':total, 'next_cursor':next_cursor}


def card_detail(card_id, include_explanation=False):
    with connect() as db:
        db.execute('BEGIN')
        row = db.execute('SELECT * FROM cards WHERE id=?', (card_id,)).fetchone()
        if not row:
            return {'card':None, 'encounters':[], 'history':[]}
        encounters = [dict(r) for r in db.execute('''SELECT e.*,l.url FROM encounters e LEFT JOIN source_links l ON l.source=e.source
            WHERE e.card_id=? ORDER BY e.created DESC,e.id DESC''', (card_id,))]
        history = [dict(r) for r in db.execute('SELECT rating,created,mode,result,prev_card_json,archived FROM reviews WHERE card_id=? ORDER BY created,id', (card_id,))]
        settings = get_settings(db)
        epoch = collection_epoch(db)
        modern = study_service.activated(db)
        model = current_scheduler(db, settings)
        progress = study_service.progress(db,row,settings['typing']) if modern else None
        if modern:
            history.extend(dict(event) for event in db.execute('''SELECT rating,created,kind AS mode,outcome AS result,
                NULL AS prev_card_json,archived FROM study_events WHERE card_id=? AND reverted_at IS NULL
                AND outcome IS NOT 'skipped' ''',(card_id,)))
    card = compact_card(row)
    card['collection_epoch'] = epoch
    legacy = [event for event in history if not event['archived'] and event['mode'] not in study_backup.KINDS]
    card['progress'] = card_progress(Card.from_json(card['card_json']), legacy, now(), model, settings['typing'])
    if progress is not None:
        # The older ledger may establish a historical milestone without fresh measurements.
        older = card['progress']
        older.update(progress, reviews=older['reviews'] + progress['reviews'], legacy_learned=older['learned'])
    for answer in history:
        del answer['prev_card_json']
    detail = {'card':card, 'encounters':encounters, 'history':sorted(history,key=lambda event:event['created'])}
    if include_explanation:
        detail['result'] = dictionary_explain({'query':card['word'], 'context':card['context'], 'source':card['source']}, with_base=False)
        if not row['deleted_at']:
            detail['study'] = study_service.details(row)
    return detail


# ------------------------------------------------------------------ backups

def export_backup(version=1):
    with connect() as db:
        db.execute('BEGIN')
        payload = {'app':APP_ID, 'version':version, 'schedule':SCHEDULE_VERSION, 'exported':now().isoformat(), 'settings':get_settings(db)}
        if version == 2:
            payload['schema'] = SCHEMA_VERSION
            payload['learning'] = study_backup.read(db)
            payload['source_links'] = capture.links(db)
            payload['reading'] = books.export(db)
            row = db.execute("SELECT value FROM settings WHERE key='extra_new'").fetchone()
            payload['extra_new'] = json.loads(row[0]) if row else None
        for table in BACKUP_TABLES:
            payload[table] = [dict(r) for r in db.execute('SELECT * FROM ' + table)]
    return payload


def import_backup(data):
    if data.get('app') != APP_ID or data.get('version') != 1:
        raise ValueError('请选择从 Leaf 导出的备份文件。')
    cards, encounters, reviews = data.get('cards'), data.get('encounters', []), data.get('reviews', [])
    definitions = data.get('definition_overrides', [])
    if not isinstance(cards, list) or len(cards) > 20000 or not isinstance(encounters, list) or not isinstance(reviews, list) or not isinstance(definitions, list) or len(definitions) > 20000:
        raise ValueError('备份格式不正确或卡片过多。')
    with collection_write(snapshot='before-import') as db:
        return merge_backup(db, data, cards, encounters, reviews, definitions)


def merge_backup(db, data, cards, encounters, reviews, definitions, *, archive_conflicts=False):
    imported, mapping, added = 0, {}, []
    for row in cards:
        word, sense = normalize(text_field(row, 'word', 120)), text_field(row, 'sense_key', 180)
        if not word:
            raise ValueError('备份包含空单词。')
        existing = db.execute('SELECT id FROM cards WHERE word=? COLLATE NOCASE', (word,)).fetchone()
        # Merge without overwriting any local learning progress.
        if existing:
            mapping[row['id']] = existing['id']
            remember_encounter(db, existing['id'], text_field(row, 'context', 6000), text_field(row, 'source', 200), row.get('created'))
            continue
        card = Card.from_json(row['card_json'])
        created = datetime.fromisoformat(row['created']).astimezone(timezone.utc).isoformat()
        updated = datetime.fromisoformat(row['updated']).astimezone(timezone.utc).isoformat()
        rich = text_field(row, 'explanation_json', 30000)
        if rich and not isinstance(json.loads(rich), dict):
            raise ValueError('备份中的释义格式不正确。')
        new_id = db.execute('INSERT INTO cards(word,sense_key,meaning,context,source,card_json,due,paused,created,updated,lookups,explanation_json,deleted_at,state_version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (word, sense, text_field(row, 'meaning', 8000), text_field(row, 'context', 6000), text_field(row, 'source', 200), card.to_json(), card.due.isoformat(), int(bool(row.get('paused'))), created, updated, max(1, int(row.get('lookups', 1))), rich, row.get('deleted_at'), int(row.get('state_version', 0)))).lastrowid
        mapping[row['id']] = new_id
        added.append(new_id)
        remember_encounter(db, new_id, text_field(row, 'context', 6000), text_field(row, 'source', 200), created)
        imported += 1
    new_ids = set(added)
    for row in encounters:
        if row.get('card_id') in mapping:
            remember_encounter(db, mapping[row['card_id']], text_field(row, 'context', 6000), text_field(row, 'source', 200), datetime.fromisoformat(row['created']).isoformat())
    for row in reviews:
        if row.get('card_id') in mapping:
            Rating(int(row['rating']))
            json.loads(row['log_json'])
            values = (mapping[row['card_id']], int(row['rating']), datetime.fromisoformat(row['created']).astimezone(timezone.utc).isoformat(), row['log_json'])
            if not db.execute('SELECT 1 FROM reviews WHERE card_id=? AND rating=? AND created=? AND log_json=?', values).fetchone():
                before = row.get('prev_card_json') or None
                if before is not None:
                    before = Card.from_json(text_field(row, 'prev_card_json', 2000)).to_json()
                db.execute('INSERT INTO reviews(card_id,rating,created,log_json,mode,duration_ms,result,prev_card_json,prev_due,archived) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    values + (row.get('mode') if row.get('mode') in ('recognize', 'cloze', 'practice') else None,
                              row.get('duration_ms') if isinstance(row.get('duration_ms'), int) else None,
                              row.get('result') if row.get('result') in SPELLING_RESULTS else None,
                              before, Card.from_json(before).due.isoformat() if before else None,
                              int(bool(row.get('archived')) or (archive_conflicts and values[0] not in new_ids))))
    if data.get('schedule') != SCHEDULE_VERSION:
        replay_cards(db, added)    # exported before intervals were counted in study days
    refresh_progress(db)
    for row in definitions:
        word = normalize(text_field(row, 'word', 120))
        meaning = text_field(row, 'meaning', 3000)
        if not word or not re.search('[a-z]', word) or not meaning:
            raise ValueError('备份包含无效的个人释义。')
        stamp = datetime.fromisoformat(row['updated']).astimezone(timezone.utc).isoformat()
        # Explicit local edits take precedence when merging a backup.
        db.execute('INSERT OR IGNORE INTO definition_overrides(word,meaning,updated,origin) VALUES(?,?,?,?)',
                   (word, meaning, stamp, row.get('origin', 'unknown_legacy')))
    study_backup.merge(db, data.get('learning'), mapping, new_ids)
    capture.merge_links(db, data.get('source_links', []))
    books.merge(db, data.get('reading'))
    if study_service.activated(db):
        tomorrow = (study_day(now())+timedelta(days=1)).isoformat()
        for ident in new_ids:
            if not learning.state_for(db,ident):
                row = db.execute('SELECT card_json,spelled FROM cards WHERE id=?',(ident,)).fetchone()
                state = learning.ensure_state(db,ident)
                if Card.from_json(row['card_json']).last_review:
                    state.update(spell_day=tomorrow,spell_stage=int(bool(row['spelled'])))
                    learning.put_state(db,ident,state)
    return {'imported':imported}


def collection_revision(db):
    row = db.execute("SELECT value FROM settings WHERE key='collection_revision'").fetchone()
    return int(row[0]) if row else 0


def collection_epoch(db):
    row = db.execute("SELECT value FROM settings WHERE key='collection_epoch'").fetchone()
    return json.loads(row[0]) if row else ''


def check_collection_epoch(db, data):
    epoch = collection_epoch(db)
    if 'collection_epoch' in data and data['collection_epoch'] != epoch:
        raise ReviewConflict('备份导入后学习数据已更新，请重新打开题目。')
    return epoch


def backup_date(value):
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError('备份的日期缺少时区。')
    return moment


def reject_json_constant(value):
    raise ValueError('备份中有无效的数值。')


def parse_backup_json(value):
    return json.loads(value, parse_constant=reject_json_constant)


def validated_backup_card(value):
    raw = parse_backup_json(value)
    if not isinstance(raw, dict):
        raise ValueError('备份卡片格式无效。')
    card = Card.from_dict(raw)
    backup_date(raw['due'])
    if raw['last_review'] is not None:
        backup_date(raw['last_review'])
    if any(number is not None and not isfinite(number) for number in (card.stability, card.difficulty)):
        raise ValueError('备份卡片参数无效。')
    return card


def validate_backup(data):
    if not isinstance(data, dict) or data.get('app') != APP_ID or type(data.get('version')) is not int or data['version'] not in (1, 2):
        raise ValueError('请选择从 Leaf 导出的备份文件。')
    schema = data.get('schema', 0)
    if type(schema) is not int or not 0 <= schema <= SCHEMA_VERSION:
        raise ValueError('这份备份需要更新版本的 Leaf。')
    schedule = data.get('schedule', 0)
    if (type(schedule) is not int or not 0 <= schedule <= SCHEDULE_VERSION or
            (data['version'] == 2 and schedule != SCHEDULE_VERSION)):
        raise ValueError('这份备份需要更新版本的 Leaf。')
    for table, limit in BACKUP_TABLES.items():
        rows = data.get(table, [] if table != 'cards' else None)
        if not isinstance(rows, list) or len(rows) > limit or not all(isinstance(row, dict) for row in rows):
            raise ValueError('备份格式不正确或记录过多。')
        required_columns = set(BACKUP_COLUMNS[table])
        if table == 'definition_overrides' and schema < 3:
            required_columns.remove('origin')
        if data['version'] == 2 and (table not in data or any(not required_columns.issubset(row) for row in rows)):
            raise ValueError('完整备份缺少数据字段。')

    settings = data.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('备份设置格式不正确。')
    settings = {**DEFAULT_SETTINGS, **{k:v for k, v in settings.items() if k in DEFAULT_SETTINGS}}
    for key, low, high in (('new_per_day', 0, 100), ('daily_minutes', 0, 180),
                           ('daily_goal', 1, GOAL_LIMIT), ('daily_minimum', 1, GOAL_LIMIT)):
        if type(settings[key]) is not int or not low <= settings[key] <= high:
            raise ValueError('备份设置超出范围。')
    if (type(settings['typing']) is not bool or settings['retention'] not in RETENTION_CHOICES
            or settings['daily_minimum'] > settings['daily_goal']):
        raise ValueError('备份中的复习设置无效。')
    extra = data.get('extra_new')
    if extra is not None:
        if not isinstance(extra, dict) or not isinstance(extra.get('day'), str) or type(extra.get('count')) is not int or extra['count'] < 0:
            raise ValueError('备份中的加学记录无效。')
        if date.fromisoformat(extra['day']).isoformat() != extra['day']:
            raise ValueError('备份中的加学日期无效。')
        if not isinstance(extra.get('requests', []), list) or not all(isinstance(item, str) for item in extra.get('requests', [])):
            raise ValueError('备份中的加学请求无效。')

    ids, words = set(), set()
    for row in data['cards']:
        ident = row['id']
        word = normalize(text_field(row, 'word', 120))
        if type(ident) is not int or not 0 < ident < 2**63 or ident in ids or not word or word in words:
            raise ValueError('备份中有重复或无效的单词编号。')
        ids.add(ident)
        words.add(word)
        card = validated_backup_card(row['card_json'])
        backup_date(row['created'])
        backup_date(row['updated'])
        if data['version'] == 2 and backup_date(row['due']) != card.due:
            raise ValueError('备份中的复习日期不一致。')
        if row.get('deleted_at') is not None:
            backup_date(row['deleted_at'])
        text_field(row, 'sense_key', 180)
        text_field(row, 'meaning', 8000)
        text_field(row, 'context', 6000)
        text_field(row, 'source', 200)
        rich = text_field(row, 'explanation_json', 30000)
        if rich and not isinstance(parse_backup_json(rich), dict):
            raise ValueError('备份释义格式无效。')
        for field, default, maximum in (('paused', 0, 1), ('state_version', 0, 2**63-2), ('lookups', 1, 2**63-2)):
            value = row.get(field, default)
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError('备份卡片状态无效。')
        for field, maximum in (('streak', 2**63-1), ('spelled', 1), ('failures', 2**63-1)):
            value = row.get(field, 0)
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError('备份卡片进度无效。')
    for table in ('encounters', 'reviews'):
        seen = set()
        for row in data.get(table, []):
            ident = row.get('id')
            if (ident is not None or data['version'] == 2) and (type(ident) is not int or not 0 < ident < 2**63 or ident in seen):
                raise ValueError('备份中有重复或无效的记录编号。')
            if ident is not None:
                seen.add(ident)
            if type(row.get('card_id')) is not int or row['card_id'] not in ids:
                raise ValueError('备份记录找不到对应单词。')
            backup_date(row['created'])
            if table == 'encounters':
                text_field(row, 'context', 6000)
                text_field(row, 'source', 200)
                continue
            if type(row.get('rating')) is not int or row['rating'] not in (1,2,3,4):
                raise ValueError('备份评分无效。')
            if row.get('mode') not in (None,'recognize','cloze','practice') or row.get('result') not in (None,*SPELLING_RESULTS):
                raise ValueError('备份练习类型无效。')
            if type(row.get('archived', 0)) is not int or row.get('archived', 0) not in (0,1):
                raise ValueError('备份历史来源无效。')
            duration = row.get('duration_ms')
            if duration is not None and (type(duration) is not int or not 0 <= duration < 2**63):
                raise ValueError('备份练习耗时无效。')
            if not isinstance(parse_backup_json(row['log_json']), dict):
                raise ValueError('备份复习日志无效。')
            if row.get('prev_card_json'):
                validated_backup_card(row['prev_card_json'])
            if row.get('prev_due') is not None:
                backup_date(row['prev_due'])
    words = set()
    for row in data.get('definition_overrides', []):
        word = normalize(text_field(row, 'word', 120))
        if not re.search('[a-z]', word) or word in words or not text_field(row, 'meaning', 3000):
            raise ValueError('备份中的个人释义无效或重复。')
        if row.get('origin', 'unknown_legacy') not in ('unknown_legacy', 'personal'):
            raise ValueError('备份中的释义来源无效。')
        words.add(word)
        backup_date(row['updated'])
    study_backup.validate(data.get('learning'), ids, backup_date, validated_backup_card)
    capture.validate_links(data.get('source_links', []))
    books.validate(data.get('reading'))
    return settings


def decode_backup(raw):
    if len(raw) > BACKUP_FILE_LIMIT:
        raise ValueError('备份文件超过 64 MiB。')
    if raw.startswith(b'\x1f\x8b'):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                raw = stream.read(BACKUP_JSON_LIMIT + 1)
        except (OSError, EOFError) as error:
            raise ValueError('压缩备份损坏或未传完。') from error
    if len(raw) > BACKUP_JSON_LIMIT:
        raise ValueError('备份解压后超过 128 MiB。')
    data = parse_backup_json(raw.decode('utf-8-sig'))
    settings = validate_backup(data)
    return data, settings


def restore_backup_rows(db, payload):
    """Restore v2 snapshots exactly, including IDs and the original event order."""
    for table, columns in BACKUP_COLUMNS.items():
        db.executemany(f"INSERT INTO {table} ({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
                       ([row.get(column, 'unknown_legacy') if column == 'origin' else row[column]
                         for column in columns] for row in payload[table]))
    return {'imported':len(payload['cards'])}


_import_lock = threading.Lock()
_model_check = threading.Event()        # look at the memory model now
_pending_imports = {}


def preview_backup(raw):
    with _import_lock:
        data, settings = decode_backup(raw)
        words = {normalize(row['word']) for row in data['cards']}
        with connect() as db:
            db.execute('BEGIN')
            revision = collection_revision(db)
            existing = {row[0] for row in db.execute('SELECT word FROM cards')}
            changes = {key:value for key, value in get_settings(db).items() if value != settings[key]}
        pending = tempfile.TemporaryFile(dir=DATA_DIR)
        try:
            pending.write(raw)
            pending.seek(0)
        except OSError:
            pending.close()
            raise
        token = secrets.token_urlsafe(24)
        for entry in _pending_imports.values():
            entry[3].close()
        _pending_imports.clear()
        _pending_imports[token] = (DATA_DIR, revision, monotonic() + 600, pending, hashlib.sha256(raw).digest())
    return {'token':token, 'cards':len(words), 'reviews':len(data.get('reviews', [])), 'new':len(words-existing),
            'existing':len(words & existing), 'changed_settings':len(changes), 'version':data['version']}


def apply_backup(data):
    restore = data.get('restore')
    if type(restore) is not bool:
        raise ValueError('请选择合并或完整恢复。')
    with _import_lock:
        entry = _pending_imports.pop(text_field(data, 'token', 100), None)
        if entry is None:
            raise ReviewConflict('备份预览已失效，请重新选择文件。')
        directory, revision, expires, pending, checksum = entry
        with pending:
            if directory != DATA_DIR or monotonic() > expires:
                raise ReviewConflict('备份预览已过期，请重新选择文件。')
            raw = pending.read(BACKUP_FILE_LIMIT + 1)
        if hashlib.sha256(raw).digest() != checksum:
            raise ValueError('备份内容已改变，请重新选择文件。')
        payload, settings = decode_backup(raw)
        with collection_write(snapshot='before-restore' if restore else 'before-import') as db:
            if revision != collection_revision(db):
                raise ReviewConflict('预览后数据有新改动，请重新选择文件。')
            if restore:
                db.execute('DELETE FROM cards')
                db.execute('DELETE FROM definition_overrides')
                db.execute("DELETE FROM settings WHERE key NOT IN ('collection_revision','collection_epoch','schedule_version')")
                db.executemany('INSERT INTO settings(key,value) VALUES(?,?)',
                               [(key, json.dumps(value)) for key, value in settings.items()])
                if payload.get('extra_new') is not None:
                    db.execute("INSERT INTO settings VALUES('extra_new',?)", (json.dumps(payload['extra_new']),))
            if restore and payload['version'] == 2:
                result = restore_backup_rows(db, payload)
            else:
                result = merge_backup(db, payload, payload['cards'], payload.get('encounters', []), payload.get('reviews', []),
                                      payload.get('definition_overrides', []), archive_conflicts=not restore)
            if restore:
                study_backup.restore(db,payload.get('learning'))
                capture.merge_links(db, payload.get('source_links', []))
                books.merge(db, payload.get('reading'))
                _model_check.set()   # the parameters are not in the backup; they are fitted again from its answers
            db.execute("INSERT INTO settings VALUES('collection_epoch',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (json.dumps(secrets.token_hex(12)),))
    return {**result, 'restored':restore, 'settings':settings if restore else get_settings()}


def pack_backup(data):
    """A backup as one compressed file that another Leaf takes, or a ValueError."""
    validate_backup(data)
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > BACKUP_JSON_LIMIT:
        raise ValueError('备份内容超过可导入容量。')
    compressed = gzip.compress(raw, compresslevel=6)
    if len(compressed) > BACKUP_FILE_LIMIT:
        raise ValueError('压缩备份超过可导入容量。')
    return compressed


# ------------------------------------------------- the word lists of two computers

def sync_export():
    data = export_backup(2)
    del data['reading']        # words only: books and highlights stay where they are read
    return pack_backup(data)


def sync_merge(raw):
    """Add the words of the other computer. A word that is here already keeps its own progress. How many were new?"""
    data, _ = decode_backup(raw)
    data.pop('reading', None)
    count = 'SELECT COUNT(*) FROM cards WHERE deleted_at IS NULL'
    with collection_write(snapshot='before-import') as db:
        before = db.execute(count).fetchone()[0]
        merge_backup(db, data, data['cards'], data['encounters'], data['reviews'], data['definition_overrides'], archive_conflicts=True)
        db.execute("INSERT INTO settings VALUES('collection_epoch',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (json.dumps(secrets.token_hex(12)),))
        added = db.execute(count).fetchone()[0] - before
    _model_check.set()
    return added


def sync_explain(error):
    try:
        request_logger(DATA_DIR).error('sync %s', type(error).__name__)
    except OSError:
        pass
    if isinstance(error, (BackupFailure, ReviewConflict)) or type(error) is ValueError and str(error):
        return str(error)
    return trouble.WHILE_SAVING.get(trouble.cause(error), '生词没能合并，请重新启动 Leaf 后再试。')


# --------------------------------------------------------------------- HTTP

word_sync = sync.Sync({'app':APP_ID, 'sync':2, 'schema':SCHEMA_VERSION, 'schedule':SCHEDULE_VERSION}, sync_export, sync_merge, sync_explain)
study_service = learning.StudyService(sys.modules[__name__])
capture_service = capture.CaptureService(sys.modules[__name__])
bookshelf = books.Bookshelf(sys.modules[__name__])
weread_service = weread.Highlights(sys.modules[__name__])

SCRIPT = 'text/javascript; charset=utf-8'
ASSETS = {'/':('index.html', 'text/html; charset=utf-8'), '/app.js':('app.js', SCRIPT),
    '/capture':('capture.html', 'text/html; charset=utf-8'), '/capture.js':('capture.js', SCRIPT), '/capture.css':('capture.css', 'text/css; charset=utf-8'),
    '/passage.js':('passage.js', SCRIPT), '/marks.js':('marks.js', SCRIPT), '/wheel.js':('wheel.js', SCRIPT), '/card.js':('card.js', SCRIPT), '/reader.js':('reader.js', SCRIPT),
    '/connect.js':('connect.js', SCRIPT), '/sync.js':('sync.js', SCRIPT), '/window.js':('window.js', SCRIPT), '/motion.js':('motion.js', SCRIPT), '/groups.js':('groups.js', SCRIPT), '/pages.js':('pages.js', SCRIPT), '/shelf.js':('shelf.js', SCRIPT), '/translate.js':('translate.js', SCRIPT),
    '/reader.css':('reader.css', 'text/css; charset=utf-8'),
    '/install':('install.html', 'text/html; charset=utf-8'), '/install.js':('install.js', SCRIPT), '/install.css':('install.css', 'text/css; charset=utf-8'),
    '/pdf/pdf.min.mjs':('pdf/pdf.min.mjs', SCRIPT), '/pdf/pdf.worker.min.mjs':('pdf/pdf.worker.min.mjs', SCRIPT),
    '/review.js':('review.js', 'text/javascript; charset=utf-8'),
    '/requests.js':('requests.js', 'text/javascript; charset=utf-8'), '/speech.js':('speech.js', 'text/javascript; charset=utf-8'),
    '/study.js':('study.js', 'text/javascript; charset=utf-8'), '/style.css':('style.css', 'text/css; charset=utf-8'),
    '/favicon.svg':('favicon.svg', 'image/svg+xml')}


PDF_PART = re.compile(r'/pdf/(cmaps|standard_fonts)/([\w.-]+)')     # character maps and fonts for PDFs without their own


def pdf_part(kind, name):
    """From web/pdf, or from the one archive scripts/pack_web.py makes of them for the packaged program."""
    folder = BUNDLE / 'web' / 'pdf'
    if (folder / kind / name).is_file():
        return (folder / kind / name).read_bytes()
    try:
        with zipfile.ZipFile(folder / 'parts.zip') as archive:
            return archive.read(f'{kind}/{name}')
    except (OSError, KeyError):
        return None


@lru_cache(maxsize=48)
def asset(name):
    raw = (BUNDLE / 'web' / name).read_bytes()
    if not name.endswith('.html'):
        return raw
    return raw.replace(b'__CSRF_TOKEN__', TOKEN.encode()).replace(b'__BUILD__', BUILD_ID.encode()).replace(b'__VERSION__', VERSION.encode())


def model_summary():
    with connect() as db:
        report = model_report(db)
    if not report:
        return f'FSRS-6 · 通用参数（隔日复习满 {memory_model.MIN_EVENTS} 次后，按你的记录校准）'
    checked = f"{report['day']} 按 {report['events']:,} 次隔日复习检验"
    if 'parameters' in report:
        default, personal = report['loss']
        return f'FSRS-6 · 个人参数（{checked}，比通用参数准 {round((1 - personal / default) * 100)}%）'
    return f'FSRS-6 · 通用参数（{checked}，个人参数没有更准）'


def app_info():
    return {'entries':MANIFEST['entries'], 'data_dir':str(DATA_DIR), 'version':VERSION,
        'algorithm':model_summary(), 'offline':True, 'settings':get_settings(),
        'backup_file_limit':BACKUP_FILE_LIMIT,
        'dictionary':{'current':'开放学习词库修订版 + ECDICT 中文补充', 'learner':learner_info()}}


@lru_cache(maxsize=4)
def request_logger(directory):
    folder = directory / 'logs'
    folder.mkdir(exist_ok=True)
    logger = logging.Logger('leaf.requests')
    handler = RotatingFileHandler(folder / 'requests.log', maxBytes=2_000_000, backupCount=3, encoding='utf-8', delay=True)
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
    logger.addHandler(handler)
    return logger


class CaptureInbox:
    """The latest text the hotkey picked up, for the small window. The window waits here for the next one."""
    WAIT = 25

    def __init__(self):
        self.changed = threading.Condition()
        self.item = {'id':0, 'text':'', 'source':''}

    def put(self, text, source):
        with self.changed:
            self.item = {'id':self.item['id'] + 1, 'text':capture.clean_passage(text)[:6000], 'source':source}
            self.changed.notify_all()

    def after(self, data):
        seen = data.get('after')
        with self.changed:
            if seen is not None:
                self.changed.wait_for(lambda: self.item['id'] != seen, self.WAIT)
            return self.item


inbox = CaptureInbox()
_server = None    # the running server, for the routes and the tray icon


def desktop_helper():
    """The icon beside the clock: with the hotkey in the tray of Windows, for looking words up in the menu bar of a Mac."""
    global _desktop
    if _desktop is None and MENU_BAR:
        _desktop = menubar.Helper(page=app_url('/capture?in=menu'), open_leaf=open_leaf, quit_leaf=lambda: _server.shutdown(),
            put_away=lambda: put_away(_server), picture=BUNDLE / 'icons' / 'leaf.icns')
    if _desktop is None and hotkey.AVAILABLE:
        _desktop = hotkey.Helper(icon=(BUNDLE / 'icons' / 'leaf.ico').read_bytes(), on_text=inbox.put,
            open_card=lambda: open_app(app_url('/capture'), hotkey.WINDOW_SIZE), open_leaf=open_leaf,
            quit_leaf=lambda: _server.shutdown())
    return _desktop


_desktop = None


def app_url(path=''):
    return f'http://127.0.0.1:{_server.server_port}{path}'


def open_leaf():
    """From an icon: the window that is open comes forward, and only without one a new one opens.

    macOS lets no program choose among the windows of a browser, so there a new one opens every time.
    It takes over what the one before shows, and that one closes itself (`only` in window.js)."""
    if not (hotkey.AVAILABLE and _server.presence and hotkey.show_window(_server.presence.titles())):
        open_app(app_url())


def run_desktop(key):
    """The tray icon while Leaf stays on without a window, with the hotkey when there is a key. Returns why the key cannot be used."""
    helper = desktop_helper()
    error = helper.start(key) if key else ''
    if error or not key:
        if _stay:
            helper.start(None)
        else:
            helper.stop()
        helper.error = error
    return error


# Leaf stays on when its last window closes, and starts with the computer: both on until the owner switches them off.
# A double click on Leaf.app never reaches a second copy while the first one runs, so there it still ends with its window.
CAN_STAY = startup.AVAILABLE and not (FROZEN and sys.platform == 'darwin')
_stay = CAN_STAY
MENU_BAR = CAN_STAY and menubar.AVAILABLE


def program_command(*arguments):
    """This program with these arguments."""
    if FROZEN:
        return [str(Path(sys.executable).resolve()), *arguments]
    quiet = Path(sys.executable).with_name('pythonw.exe')
    return [str(quiet if quiet.exists() else sys.executable), str(Path(__file__).resolve()), *arguments]


def background_info():
    saved = connections.read(DATA_DIR)
    # Only the real collection starts with the computer; for another folder (tests) the choice is just kept.
    login = bool(startup.command()) if DATA_DIR == DEFAULT_DATA_DIR else saved.get('login', True) is True
    return {'available':CAN_STAY, 'stay':CAN_STAY and saved.get('stay', True) is True, 'login':CAN_STAY and login,
            'icon':'tray' if hotkey.AVAILABLE else 'menu' if MENU_BAR else ''}


def change_background(data):
    global _stay
    if not CAN_STAY:
        raise ValueError('从 Leaf.app 启动时不支持留在后台。')
    if not data or any(name not in ('stay', 'login') or type(value) is not bool for name, value in data.items()):
        raise ValueError('启动选项格式不正确。')
    if 'login' in data and DATA_DIR == DEFAULT_DATA_DIR:
        startup.set_command(program_command('--login') if data['login'] else [])
    connections.change(DATA_DIR, **data)
    if 'stay' in data:
        _stay = data['stay']
        if (hotkey.AVAILABLE or MENU_BAR) and _server and _server.presence:
            keys = connections.read(DATA_DIR).get('hotkey') or {}
            run_desktop(keys.get('key') if hotkey.AVAILABLE and keys.get('on') else None)
    return connection_info()


def keep_login():
    """Leaf starts with the computer unless that was switched off, and the entry follows the program when it moves.

    A Leaf of the Dock (build/Leaf.app) takes the place of the same Leaf run by Python itself, never the other way round."""
    if not CAN_STAY:
        return
    wanted, present = program_command('--login'), startup.command()
    if connections.read(DATA_DIR).get('login') is None:
        startup.set_command(wanted)
        connections.change(DATA_DIR, login=True)
    elif present and present != wanted and (FROZEN or '.app/' in wanted[0] and present[1:] == wanted[1:] or not all(Path(part).exists() for part in present if not part.startswith('--'))):
        startup.set_command(wanted)


def connection_info(_data=None):
    """What the settings page shows about the browser, the hotkey and WeRead."""
    saved = connections.read(DATA_DIR)
    keys = saved.get('hotkey') or {}
    active = _desktop.key if _desktop else None
    return {
        'browser':{'program':browser_link.registered(DATA_DIR), 'folder':str(browser_link.extension_folder(DATA_DIR)),
                   'version':browser_link.extension_version(DATA_DIR), 'seen':saved.get('extension'),
                   'browsers':[{'id':name, 'name':browser_link.NAMES[name], 'store':bool(browser_link.STORE[name]['page'])} for name in browser_link.browsers()]},
        'hotkey':{'available':hotkey.AVAILABLE, 'on':bool(keys.get('on')), 'key':keys.get('key', hotkey.DEFAULT_KEY),
                  'active':active, 'error':_desktop.error if _desktop else '',
                  'choices':[{'id':ident, 'label':label} for ident, (label, _, _) in hotkey.KEYS.items()]},
        'weread':{'key':bool(saved.get('weread_key'))},
        'background':background_info(),
    }


def write_instance():
    """Tell a later launch and the browser's host which Leaf is running, and how to reach it."""
    instance = {'pid':os.getpid(), 'port':_server.server_port, 'build':BUILD_ID, 'version':VERSION, 'token':TOKEN, 'capture_token':CAPTURE_TOKEN}
    try:
        instance_file().write_text(json.dumps(instance), encoding='utf-8')
    except OSError:
        pass


def connect_browser(data):
    global CAPTURE_TOKEN
    if data.get('on') is True:
        browser = data.get('browser')
        if browser is not None and browser not in browser_link.browsers():
            raise ValueError('这台电脑上没有找到这个浏览器。')
        browser_link.install(DATA_DIR)
        browser_link.connect(DATA_DIR, _server.server_port if _server else 49183)
        if browser:
            browser_link.open_page(browser, browser_link.STORE[browser]['page'] or app_url('/install?in=' + browser))
    elif data.get('on') is False:
        browser_link.disconnect(DATA_DIR)
        connections.change(DATA_DIR, extension=None)
        CAPTURE_TOKEN = secrets.token_urlsafe(32)    # what the extension still holds stops working now
        if _server:
            write_instance()
    else:
        raise ValueError('连接选项格式不正确。')
    return connection_info()


def show_extension(_data):
    browser_link.install(DATA_DIR)
    browser_link.show_folder(browser_link.extension_folder(DATA_DIR))
    return {'folder':str(browser_link.extension_folder(DATA_DIR))}


def change_hotkey(data):
    if not hotkey.AVAILABLE:
        raise ValueError('全局快捷键目前只支持 Windows。')
    current = {'on':False, 'key':hotkey.DEFAULT_KEY, **(connections.read(DATA_DIR).get('hotkey') or {})}
    if 'on' in data and type(data['on']) is not bool or data.get('key', current['key']) not in hotkey.KEYS:
        raise ValueError('快捷键选项格式不正确。')
    wanted = {'on':data.get('on', current['on']), 'key':data.get('key', current['key'])}
    if wanted['on']:
        error = run_desktop(wanted['key'])
        if error:
            if current['on']:
                run_desktop(current['key'])
            raise ValueError(error)
    elif _desktop:
        run_desktop(None)
    connections.change(DATA_DIR, hotkey=wanted)
    return connection_info()


def capture_ping(data):
    """The extension says hello after it found Leaf; the settings page shows that it works."""
    version = browser_link.clean_version(data.get('version'))
    browser = data.get('browser') if data.get('browser') in browser_link.NAMES else None
    seen = connections.read(DATA_DIR).get('extension') or {}
    where = {**(seen.get('in') or {}), **({browser:version} if browser else {})}
    latest = {'version':version, 'day':now().astimezone().date().isoformat(), 'in':where}
    if version and seen != latest:
        connections.change(DATA_DIR, extension=latest)
    return {'ok':True, 'version':VERSION, 'extension':browser_link.extension_version(DATA_DIR)}


CAPTURE_ROUTES = {
    '/api/capture-lookup':capture_service.lookup, '/api/capture-save':capture_service.save,
    '/api/capture-undo':undo_collection,
    '/api/capture-ping':capture_ping, '/api/capture-page':bookshelf.add_page,
}


class Handler(BaseHTTPRequestHandler):
    server_version = 'Leaf/' + VERSION

    def log_message(self, *args):
        pass

    def send(self, payload, status=200, mime='application/json; charset=utf-8', attachment=False, cache='no-store'):
        raw = json.dumps(payload, ensure_ascii=False).encode() if mime.startswith('application/json') else payload
        self.send_response(status)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', cache)
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(raw)))
        if attachment:
            extension = 'leafbackup' if mime == 'application/gzip' else 'json'
            self.send_header('Content-Disposition', f'attachment; filename="leaf-backup-{now():%Y%m%d}.{extension}"')
        try:
            self.end_headers()
            self.wfile.write(raw)
        except ConnectionError:
            self.close_connection = True       # the page was closed or reloaded meanwhile: nobody to answer, nothing wrong

    def send_file(self, path):
        """A book's own file, whole or the part asked for (PDF pages are read piece by piece)."""
        size = path.stat().st_size
        wanted = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range') or '')
        start = int(wanted[1]) if wanted else 0
        stop = min(size, int(wanted[2]) + 1) if wanted and wanted[2] else size
        if start >= stop:
            self.send_response(416)
            self.send_header('Content-Range', f'bytes */{size}')
            self.send_header('Content-Length', '0')
            return self.end_headers()
        self.send_response(206 if wanted else 200)
        for name, value in (('Content-Type', 'application/pdf' if path.suffix == '.pdf' else 'application/octet-stream'), ('Accept-Ranges', 'bytes'),
                            ('Content-Length', str(stop - start)), ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff')):
            self.send_header(name, value)
        if wanted:
            self.send_header('Content-Range', f'bytes {start}-{stop - 1}/{size}')
        self.end_headers()
        with path.open('rb') as stream:
            stream.seek(start)
            while start < stop:
                part = stream.read(min(1 << 18, stop - start))
                if not part:
                    break
                self.wfile.write(part)
                start += len(part)

    def trusted_host(self):
        return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

    def error(self, message, status, code, cause=None):
        request_id = secrets.token_hex(5)
        if cause:
            # Log frame locations, never exception messages, payloads or URL parameters.
            frames = ' > '.join(f'{Path(frame.filename).name}:{frame.lineno}:{frame.name}'
                                for frame in traceback.extract_tb(cause.__traceback__))
            path = urlsplit(self.path).path
            route = path if re.fullmatch(r'/api/[a-z-]{1,32}', path) else '/other'
            if route not in {'/api/info', '/api/settings', '/api/stats', '/api/review', '/api/card',
                             '/api/library', '/api/suggest', '/api/export', '/api/import', '/api/import-file', '/api/apply-backup',
                             '/api/explain', '/api/rate', '/api/undo', '/api/undo-collection', '/api/sentence',
                             '/api/same-meaning', '/api/definition', '/api/delete', '/api/restore', '/api/toggle',
                             '/api/speech', '/api/presence', '/api/extra-new', '/api/connections', '/api/browser-link', '/api/browser-folder',
                             '/api/hotkey', '/api/background', '/api/capture-next', '/api/capture-speech', '/api/capture-file', '/api/books', '/api/book-chapter',
                             '/api/book-image', '/api/book-import', '/api/book-place', '/api/book-delete', '/api/weread',
                             '/api/book', '/api/book-cover', '/api/book-file', '/api/book-search', '/api/book-words', '/api/book-marks', '/api/book-details',
                             '/api/book-url', '/api/book-text', '/api/book-mark', '/api/book-lookup', '/api/text-words', '/api/sync',
                             *CAPTURE_ROUTES}:
                route = '/other'
            try:
                request_logger(DATA_DIR).error('%s %s %s %s %s', request_id, self.command, route, type(cause).__name__, frames)
            except OSError:
                pass
            message += f'（编号 {request_id}）'
        return self.send({'error':message, 'code':code, 'request_id':request_id}, status)

    def do_GET(self):
        if not self.trusted_host():
            return self.send({'error':'Invalid host'}, 403)
        parsed = urlsplit(self.path)
        qs = parse_qs(parsed.query)
        arg = lambda key, default='': qs.get(key, [default])[0]  # noqa: E731
        path = parsed.path
        try:
            if path == '/api/health':
                return self.send({'app':APP_ID, 'version':VERSION, 'build':BUILD_ID})
            explanation = getattr(self.server, 'trouble', None)
            if explanation and (path == '/' or path.startswith('/api/')):
                if path == '/':
                    self.send(explanation, mime='text/html; charset=utf-8')
                    return self.server.told.set()
                return self.send({'error':'Leaf 没有启动成功。', 'code':'trouble'}, 503)
            if path == '/api/info':
                return self.send(app_info())
            if path == '/api/settings':
                return self.send(get_settings())
            if path == '/api/speech':
                return self.send(speech_status())
            if path == '/api/connections':
                return self.send(connection_info())
            if path == '/api/books':
                return self.send(bookshelf.shelf())
            if path == '/api/book-chapter':
                return self.send(bookshelf.chapter(arg('id'), int(arg('n', '0'))))
            if path == '/api/book':
                return self.send(bookshelf.open(arg('id')))
            if path in ('/api/book-image', '/api/book-cover'):
                raw, mime = bookshelf.image(arg('id'), arg('path')) if path == '/api/book-image' else bookshelf.cover(arg('id'))
                return self.send(raw, mime=mime, cache='private, max-age=86400')
            if path == '/api/book-file':
                return self.send_file(bookshelf.file(bookshelf.row(arg('id'))))
            if path == '/api/book-search':
                return self.send(bookshelf.search(arg('id'), arg('q')[:200]))
            if path == '/api/book-marks':
                return self.send(bookshelf.all_marks())
            if path == '/api/book-words':
                return self.send(bookshelf.words(arg('id')))
            if path == '/api/suggest':
                return self.send({'items':suggest(arg('q')[:60])})
            if path == '/api/card':
                return self.send(card_detail(int(arg('id', '0')), include_explanation=arg('explain') == '1'))
            if path == '/api/stats':
                return self.send(study_service.statistics() if arg('protocol') == '2' else stats())
            if path == '/api/library':
                return self.send(library_page(arg('q')[:200], arg('status', 'all'), sort=arg('sort', 'recent'),
                    limit=int(arg('limit', '40')), cursor=arg('cursor')))
            if path == '/api/review':
                last, focus = arg('last'), arg('focus')
                if arg('protocol') == '2':
                    return self.send(study_service.next(focus=int(focus) if focus.isdigit() else None, manual=arg('manual') == '1'))
                return self.send(review_next(int(last) if last.isdigit() else None, int(focus) if focus.isdigit() else None))
            if path == '/api/export':
                if arg('format') == 'leafbackup':
                    try:
                        compressed = pack_backup(export_backup(2))
                    except (ValueError, KeyError, TypeError):
                        return self.error('无法生成可导入的备份。请保留数据目录下 backups 文件夹中的 SQLite 快照。',
                                          422, 'backup_not_exportable')
                    return self.send(compressed, mime='application/gzip', attachment=True)
                return self.send(export_backup(), attachment=True)
            part = PDF_PART.fullmatch(path)
            piece = part and pdf_part(part[1], part[2])
            if piece:
                return self.send(piece, mime='application/octet-stream', cache='max-age=31536000, immutable')
            if path not in ASSETS:
                return self.send({'error':'Not found'}, 404)
            name, mime = ASSETS[path]
            # index.html links each asset with ?v=<build>, so those URLs never change content.
            cache = 'no-store' if name.endswith('.html') else ('max-age=31536000, immutable' if 'v' in qs else 'no-cache')
            self.send(asset(name), mime=mime, cache=cache)
        except (ValueError, TypeError):
            self.error('查询条件无效，请重新选择。', 400, 'invalid_input')
        except Exception as error:
            kind = trouble.cause(error)
            if kind in trouble.WHILE_READING:
                return self.error(trouble.WHILE_READING[kind], 503, kind, error)
            self.error('读取失败，请重试。', 500, 'internal_error', error)

    def refuse(self, reason):
        """Refuse a request. Closing with its body unread would reset the connection, and the page would never see the answer."""
        try:
            left = min(int(self.headers.get('Content-Length', '0')), 1 << 20)
        except ValueError:
            left = 0
        self.connection.settimeout(2)
        try:
            while left > 0 and (part := self.rfile.read(min(left, 1 << 16))):
                left -= len(part)
        except OSError:
            pass
        self.send({'error':reason}, 403)

    def do_POST(self):
        path = urlsplit(self.path).path
        origin, token = self.headers.get('Origin'), self.headers.get('X-Leaf-Token') or ''
        extension = origin in browser_link.ORIGINS
        if not self.trusted_host() or not secrets.compare_digest(token.encode(), (CAPTURE_TOKEN if extension else TOKEN).encode()):
            return self.refuse('Leaf 重新启动过，正在刷新这个窗口。')
        if extension and path not in CAPTURE_ROUTES and path not in ('/api/capture-speech', '/api/capture-file'):
            return self.refuse('Not allowed')
        if origin and not extension and origin not in (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}'):
            return self.refuse('Invalid origin')
        if getattr(self.server, 'trouble', None):
            return self.send({'error':'Leaf 没有启动成功。', 'code':'trouble'}, 503)
        if extension and self.server.presence:
            self.server.presence.hold()
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if path in ('/api/book-import', '/api/capture-file'):
                if not size:
                    raise ValueError('这个文件是空的，可能没有下载完。')
                if not 0 < size <= books.FILE_LIMIT:
                    raise ValueError(f'请选择不超过 {books.FILE_LIMIT >> 20} MB 的文件。')
                self.connection.settimeout(60)
                name = parse_qs(urlsplit(self.path).query).get('name', [''])[0]
                return self.send(bookshelf.add(self.rfile, size, name[:300]))
            if path == '/api/import-file':
                if not size:
                    raise ValueError('这个备份文件是空的，请选择另一份。')
                if not 0 < size <= BACKUP_FILE_LIMIT:
                    raise ValueError('请选择不超过 64 MiB 的 Leaf 备份文件。')
                self.connection.settimeout(30)
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError('备份文件未传完，请重试。')
                return self.send(preview_backup(raw))
            if size < 0 or size > 16_000_000:
                raise ValueError('文件或输入内容过大。')
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError('数据格式不正确。')
            routes = {
                '/api/explain':dictionary_explain, '/api/definition':edit_definition, '/api/undo-collection':undo_collection,
                '/api/rate':rate, '/api/same-meaning':same_meaning, '/api/undo':undo_review, '/api/sentence':add_sentence,
                '/api/settings':update_settings, '/api/import':import_backup, '/api/apply-backup':apply_backup, '/api/extra-new':add_new_today,
                '/api/day-plan':study_service.plan, '/api/study-answer':study_service.submit, '/api/study-undo':study_service.undo,
                '/api/study-hint':study_service.letter, '/api/study-exposure':study_service.expose,
                '/api/study-target':study_service.set_target, '/api/study-extra-new':study_service.add_new,
                '/api/study-timing':study_service.feedback, '/api/study-report-feedback':study_service.report_feedback,
                '/api/browser-link':connect_browser, '/api/browser-folder':show_extension, '/api/hotkey':change_hotkey, '/api/background':change_background, '/api/capture-next':inbox.after,
                '/api/book-place':bookshelf.place, '/api/book-delete':bookshelf.delete, '/api/book-details':bookshelf.details,
                '/api/book-url':bookshelf.add_url, '/api/book-text':bookshelf.add_text, '/api/book-mark':bookshelf.mark,
                '/api/book-lookup':bookshelf.looked_up, '/api/text-words':bookshelf.text_words, '/api/weread':weread_service.answer, '/api/sync':word_sync.answer,
                **CAPTURE_ROUTES,
            }
            if path in routes:
                return self.send(routes[path](data))
            if path in ('/api/speech', '/api/capture-speech'):
                if data.get('question_id'):   # a spelling question's own form, never sent to the page
                    data = {**data, 'word':study_service.spoken(data)}
                return self.send(pronounce(data), mime='audio/wav')
            if path == '/api/toggle':
                with collection_write() as db:
                    check_collection_epoch(db, data)
                    card_id = int(data['id'])
                    if not db.execute('UPDATE cards SET paused=1-paused,state_version=state_version+1 WHERE id=? AND deleted_at IS NULL', (card_id,)).rowcount:
                        raise ReviewConflict('这个词已经不在生词本里。')
                    paused = bool(db.execute('SELECT paused FROM cards WHERE id=?', (card_id,)).fetchone()[0])
                return self.send({'ok':True, 'paused':paused, 'stats':stats()})
            if path in ('/api/delete', '/api/restore'):
                deleting = path == '/api/delete'
                with collection_write() as db:
                    check_collection_epoch(db, data)
                    changed = db.execute('''UPDATE cards SET deleted_at=?,state_version=state_version+1
                        WHERE id=? AND (deleted_at IS NULL)=?''',
                        (now().isoformat() if deleting else None, int(data['id']), deleting)).rowcount
                    if not changed:
                        raise ReviewConflict('这个词的状态已改变，请刷新后重试。')
                return self.send({'ok':True, 'stats':stats()})
            if path == '/api/quit':
                self.send({'ok':True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if path == '/api/presence':
                client = text_field(data, 'client', 80)
                if not client or data.get('state') not in ('open', 'closed'):
                    raise ValueError('页面状态格式不正确。')
                launch.remember_window(DATA_DIR, data.get('window'))
                if self.server.presence:
                    self.server.presence.update(client, data['state'], text_field(data, 'title', 300))
                return self.send({'ok':True, 'build':BUILD_ID})
            if path == '/api/windows':
                return self.send({'titles':self.server.presence.titles() if self.server.presence else []})
            self.send({'error':'Not found'}, 404)
        except SpeechUnavailable as e:
            self.error(str(e), 503, 'speech_unavailable')
        except weread.Unavailable as e:
            self.error(str(e), 502, 'weread_unavailable')
        except BackupFailure as e:
            self.error(str(e), 503, 'backup_failed', e)
        except (ReviewConflict, DefinitionConflict) as e:
            self.error(str(e), 409, 'conflict')
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            self.error(str(e) if str(e) else '输入格式不正确。', 400, 'invalid_input')
        except Exception as error:
            kind = trouble.cause(error)
            if kind:
                return self.error(trouble.WHILE_SAVING[kind], 503, kind, error)
            self.error('操作未能完成，请刷新后查看当前状态。', 500, 'internal_error', error)


class Presence:
    """Stop the local service once nothing uses it any more.

    Each page reports itself open on load and every 20 seconds, and closed when
    it is closed (a keepalive request on pagehide). A reload closes and reopens
    within the grace period, so it does not stop the service. If a window
    vanishes without saying goodbye (crash, killed browser) the service stops
    after STALE seconds without a heartbeat.

    Without a window it goes on while `resident` says so (the owner's setting, on
    at first, or the global hotkey), for HOLD seconds after each card of the
    browser extension, and after a sign-in until the first window has been open.
    """
    GRACE = 6
    STALE = 30 * 60
    FIRST_PAGE = 3 * 60
    HOLD = 20 * 60
    WATCH = 30

    def __init__(self, stop, resident=lambda: False):
        self.stop, self.resident, self.clients, self.lock = stop, resident, {}, threading.Lock()
        self.names = {}
        self.first_page = self.until = monotonic() + self.FIRST_PAGE   # time for the first page to open
        self.timer = None
        threading.Thread(target=self._watch, daemon=True).start()

    def hold(self, seconds=None):
        with self.lock:
            self.until = max(self.until, monotonic() + (seconds or self.HOLD))

    def titles(self):
        """The titles of Leaf's own open windows, for a second start that brings one of them forward."""
        with self.lock:
            return [title for title in self.names.values() if title]

    def update(self, client, state, title=''):
        with self.lock:
            if state == 'open' and title:
                self.names[client] = title
            elif state != 'open':
                self.names.pop(client, None)
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if state == 'open':
                if not self.clients and (self.until <= self.first_page or self.until == float('inf')):
                    self.until = 0    # the first page is here: from now on it decides
                self.clients[client] = monotonic()
            else:
                self.clients.pop(client, None)
                if not self.clients:
                    self.timer = threading.Timer(self.GRACE, self._stop_if_unused)
                    self.timer.daemon = True
                    self.timer.start()

    def _unused(self):
        """No page, no recent card and no reason to stay. Call with the lock held."""
        return not self.clients and monotonic() >= self.until and not self.resident()

    def _stop_if_unused(self):
        with self.lock:
            self.timer = None
            unused = self._unused()
        if unused:
            self.stop()

    def pause(self, seconds):
        threading.Event().wait(seconds)

    def _watch(self):
        last = monotonic()
        while True:
            self.pause(self.WATCH)
            with self.lock:
                # The computer slept: its pages could not report, and this thread may wake before they do.
                asleep = monotonic() - last - self.WATCH
                last = monotonic()
                if asleep > self.WATCH:
                    self.clients = {client:seen + asleep for client, seen in self.clients.items()}
                cutoff = monotonic() - self.STALE
                for client in [c for c, seen in self.clients.items() if seen < cutoff]:
                    del self.clients[client]
                    self.names.pop(client, None)
                unused = self.timer is None and self._unused()
            if unused:
                self.stop()
                return


def compute_build_id():
    """Identifies this exact program, so a newer copy can replace an older running one."""
    if FROZEN:
        stat = Path(sys.executable).stat()
        return f'{VERSION}-{stat.st_size}-{int(stat.st_mtime)}'
    digest = hashlib.sha1()
    sources = (*(BUNDLE / 'server').glob('*.py'), *(BUNDLE / 'web').glob('*'), *(BUNDLE / 'vendor' / 'fsrs').glob('*.py'),
               CORE_LEDGER, VARIANTS_FILE, data_file('insights.json'), data_file('manifest.json'))
    for path in sorted(path for path in sources if path.is_file()):
        digest.update(path.read_bytes())
    return f'{VERSION}-{digest.hexdigest()[:10]}'


BUILD_ID = compute_build_id()


def instance_file():
    return DATA_DIR / 'instance.json'


def running_instances():
    """Where a running Leaf may have recorded its port and token (pre-1.6 builds used user_data)."""
    return (instance_file(), LEGACY_DATA_DIR / 'instance.json')


def probe(url):
    try:
        with urllib.request.urlopen(url + '/api/health', timeout=2) as response:
            return json.load(response)
    except Exception:
        return None


def stop_running_instance(url, port):
    """Ask an older Leaf on this port to quit; fall back to ending that Leaf process."""
    for recorded in running_instances():
        try:
            info = json.loads(recorded.read_text(encoding='utf-8'))
            if info.get('port') == port and info.get('token'):
                request = urllib.request.Request(url + '/api/quit', data=b'{}', headers={
                    'Content-Type':'application/json', 'X-Leaf-Token':info['token'], 'Host':f'127.0.0.1:{port}'})
                urllib.request.urlopen(request, timeout=3).close()
                return True
        except Exception:
            pass
    if sys.platform != 'win32':
        return False
    # Versions before 1.2 left no instance file. End only a process that is a
    # Leaf.exe listening on our port; its data is safe (SQLite commits atomically).
    script = (f"$p = Get-NetTCPConnection -State Listen -LocalPort {port} -ErrorAction SilentlyContinue | "
              "Select-Object -First 1 -ExpandProperty OwningProcess; "
              "if ($p) { $proc = Get-Process -Id $p -ErrorAction SilentlyContinue; "
              "if ($proc -and $proc.ProcessName -eq 'Leaf') { Stop-Process -Id $p -Force; 'stopped' } }")
    try:
        result = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
            capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return 'stopped' in result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def show_running(url, port):
    """Leaf is open already: bring its window forward instead of opening a second one. False when there is none to show."""
    if not hotkey.AVAILABLE:
        return False
    for recorded in running_instances():
        try:
            info = json.loads(recorded.read_text(encoding='utf-8'))
            if info.get('port') != port or not info.get('token'):
                continue
            request = urllib.request.Request(url + '/api/windows', data=b'{}', headers={
                'Content-Type':'application/json', 'X-Leaf-Token':info['token'], 'Host':f'127.0.0.1:{port}'})
            with urllib.request.urlopen(request, timeout=3) as response:
                return hotkey.show_window(json.load(response)['titles'])
        except Exception:
            continue
    return False


def bind_after_handover(port, attempts=40):
    for _ in range(attempts):
        try:
            return Server(('127.0.0.1', port), Handler)
        except OSError:
            threading.Event().wait(0.25)
    return None


class Server(ThreadingHTTPServer):
    daemon_threads = True
    presence = None
    trouble = None                     # a page (trouble.page) instead of Leaf: the collection cannot be used
    allow_reuse_address = False        # launch.claim says why
    request_queue_size = launch.QUEUE

    def __init__(self, *arguments, **options):
        self._ended = threading.Event()
        self._bell, self._ear = socket.socketpair()       # shutdown rings, serve_forever hears it
        super().__init__(*arguments, **options)

    def serve_forever(self, poll_interval=None):
        """Until shutdown. The standard loop looks for a shutdown several times a second, day and night;
        this one sleeps until there is a request, so an idle Leaf never wakes the processor."""
        self._ended.clear()
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(self, selectors.EVENT_READ)
                selector.register(self._ear, selectors.EVENT_READ)
                while True:
                    ready = {key.fileobj for key, _ in selector.select()}
                    if self._ear in ready:
                        self._ear.recv(64)
                        return
                    self._handle_request_noblock()
        finally:
            self._ended.set()

    def shutdown(self):
        """Ends serve_forever and waits for that. Not from its own thread."""
        try:
            self._bell.send(b'x')
        except OSError:                    # closed: it has ended already
            pass
        self._ended.wait()

    def server_close(self):
        super().server_close()
        self._bell.close()
        self._ear.close()

    @classmethod
    def on(cls, sock, handler):
        """A server on a port that launch.head_start has taken already."""
        server = cls(sock.getsockname(), handler, bind_and_activate=False)
        server.socket.close()
        server.socket = sock
        server.server_name, server.server_port = server.server_address = sock.getsockname()
        return server

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):       # a page that left in the middle
            super().handle_error(request, client_address)

    def server_bind(self):
        launch.claim(self.socket)
        # Skip HTTPServer's reverse DNS lookup (socket.getfqdn), which can stall startup.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def alert(message):
    """A native error dialog, for the packaged program that has no console."""
    try:
        if sys.platform == 'win32':
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, 'Leaf', 0x10)
        elif sys.platform == 'darwin':
            subprocess.run(['osascript', '-e', 'on run argv', '-e',
                            'display alert "Leaf" message (item 1 of argv) as critical', '-e', 'end run', message],
                           capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        pass


def keep_model_fresh():
    """Check the memory model a little after launch, then a few times a day; it is fitted once a month."""
    _model_check.wait(5)
    while True:
        _model_check.clear()
        try:
            study_service.refresh_model()
        except Exception as error:   # the current parameters stay in use
            try:
                request_logger(DATA_DIR).error('memory model %s', type(error).__name__)
            except OSError:
                pass
        _model_check.wait(6 * 3600)


def serve(server):
    """Answer until shutdown. With icons on a Mac the main thread belongs to macOS, and the server gets its own."""
    if not (MENU_BAR and server.presence):
        return server.serve_forever()
    helper = desktop_helper()

    def answer():
        try:
            server.serve_forever()
        finally:
            helper.end()
    threading.Thread(target=answer, daemon=True, name='leaf-server').start()
    # Control-C reaches Python only between two of its own steps, and there are none while macOS waits for a click.
    # So the signal rings this bell, which ends the server and with it the loop, and interrupts nothing by itself.
    ear, bell = socket.socketpair()
    bell.setblocking(False)
    signal.set_wakeup_fd(bell.fileno())
    before = signal.signal(signal.SIGINT, lambda *_: None)
    threading.Thread(target=lambda: ear.recv(1) and server.shutdown(), daemon=True).start()
    try:
        return helper.loop()
    finally:
        signal.signal(signal.SIGINT, before)
        signal.set_wakeup_fd(-1)


def start_connections(port):
    """At launch: the icon beside the clock and the hotkey, the start at sign-in, and the browser's link after Leaf has moved."""
    try:
        keys = connections.read(DATA_DIR).get('hotkey') or {}
        key = keys.get('key') if keys.get('on') and keys.get('key') in hotkey.KEYS else None
        if hotkey.AVAILABLE and (key or _stay) or MENU_BAR and _stay:
            run_desktop(key if hotkey.AVAILABLE else None)
        if DATA_DIR == DEFAULT_DATA_DIR:
            browser_link.refresh(DATA_DIR, port)
            keep_login()
    except OSError as error:
        request_logger(DATA_DIR).error('connections %s', type(error).__name__)


def put_away(server):
    """The last steps, after the server has stopped."""
    if _desktop:
        _desktop.stop()    # takes the icon beside the clock away
    server.server_close()
    try:
        if json.loads(instance_file().read_text(encoding='utf-8')).get('pid') == os.getpid():
            instance_file().unlink()
    except (OSError, ValueError):
        pass


def main():
    global DATA_DIR, _server, _stay
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=launch.PORT)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--data-dir')
    parser.add_argument('--exit-when-closed', action='store_true', help='with --no-browser: still stop when the last page closes (tests)')
    parser.add_argument('--background', action='store_true', help='no window: started by the browser extension')
    parser.add_argument('--login', action='store_true', help='no window, and wait for the first one: started at sign-in')
    # Older macOS passes -psn_… to apps opened from Finder.
    args = parser.parse_args([arg for arg in sys.argv[1:] if not arg.startswith('-psn_')])
    if args.data_dir:
        DATA_DIR = Path(args.data_dir).resolve()
    args.background |= args.login
    args.no_browser |= args.background
    url = f'http://127.0.0.1:{args.port}'
    try:
        server = Server.on(_early, Handler) if _early else Server(('127.0.0.1', args.port), Handler)
    except OSError:
        server = None
        running = probe(url)  # loopback only: is it Leaf, and which build?
        if running and running.get('app') == APP_ID:
            if running.get('build') != BUILD_ID and stop_running_instance(url, args.port):
                server = bind_after_handover(args.port)
            if server is None:
                if not args.no_browser and not show_running(url, args.port):
                    open_app(url)
                return
        if server is None:
            if args.background:
                raise SystemExit(1)   # nobody asked for a window: no dialog either
            alert(f'本地端口被其他程序占用。请关闭占用 {args.port} 端口的程序后重试。')
            raise SystemExit(1)
    _server = server                   # `fail` answers the open window with it
    initialize()
    write_instance()
    _stay = background_info()['stay']
    if not args.no_browser or args.exit_when_closed or args.background:
        # What happens when the last window closes: see Presence.
        server.presence = Presence(lambda: threading.Thread(target=server.shutdown, daemon=True).start(),
                                   resident=lambda: _stay or bool(_desktop and _desktop.key))
        if args.background:
            server.presence.hold(float('inf') if args.login else None)
        threading.Thread(target=start_connections, args=(args.port,), daemon=True).start()
    threading.Thread(target=keep_model_fresh, daemon=True).start()
    if FROZEN and sys.platform == 'win32':
        threading.Thread(target=launch.sweep_folders, args=(BUNDLE,), daemon=True).start()
    if not args.no_browser and not _early:
        open_app(url)                  # the port is open; the page waits the moment until it is served
    try:
        serve(server)
    except KeyboardInterrupt:
        pass
    finally:
        put_away(server)


def fail(error):
    """Leaf cannot start. Say why, and what to do: in the window that is open already, or else in a dialog."""
    details = ''
    for folder in (DATA_DIR, HOME):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'leaf-error.log').write_text(traceback.format_exc(), encoding='utf-8')
            details = f'错误详情保存在：\n{folder / "leaf-error.log"}'
            break
        except OSError:
            continue
    title, steps = trouble.explain(error, DATA_DIR)
    if details and not isinstance(error, trouble.Trouble):
        steps = [*steps, details]
    if _early and _server:
        _server.told, _server.trouble = threading.Event(), trouble.page(title, steps)
        threading.Thread(target=_server.serve_forever, kwargs={'poll_interval':.1}, daemon=True).start()
        if _server.told.wait(25):
            threading.Event().wait(5)          # its style and icon, too
            return True
    if FROZEN and sys.platform in ('win32', 'darwin') and not {'--background', '--login'} & set(sys.argv):
        alert(title + '\n\n' + '\n\n'.join(f'{n}. {step}' for n, step in enumerate(steps, 1)))
        return True
    return False


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        if not fail(error):
            raise
        raise SystemExit(1)
