"""Study-day planning and separate recall and spelling records."""
from bisect import bisect_right
from datetime import date, timedelta
from hashlib import sha256
from functools import lru_cache
from math import isfinite
from statistics import median
from time import monotonic
import json
import secrets
import threading
import unicodedata
from uuid import UUID

import memory_model

PROTOCOL = 'separated-v2'
MAX_ATTEMPTS = 3
GAPS = {1: 3, 2: 5}
SPELL_GAP = 3   # a missed spelling comes back after this many other words
PASS = ('exact','variant','corrected')   # corrected: fixed a near miss after "almost" with no other help
INTERVALS = (3, 7, 14, 30, 60)
PACE = {'new':24, 'meaning_due':9, 'spelling_check':20, 'meaning_practice':10}
STRETCH = 1.25      # reviews may run this far past the daily minutes; the rest waits for the next days
UPKEEP_DAYS = 30
MODEL_DAYS = 30     # how often the memory model is fitted again
STRONG_DAYS = 21    # 阶段达标: the word is expected to last this many days
# The formula's estimate, the last formal answer recalled, and (with spelling on) one clean spelling.
LEARNED_SQL = f'''(json_extract(c.card_json,'$.stability')>={STRONG_DAYS} AND COALESCE(s.recall_streak,0)>0
    AND (COALESCE(s.clean_spelled,0)=1 OR :typing=0))'''
# Words forgotten: the count kept before spelling was separated plus the one kept since.
FAILURES_SQL = '(c.failures+COALESCE(s.known_failures,0))'
LIVE = 'archived=0 AND reverted_at IS NULL'
ACTIVE = 'deleted_at IS NULL AND paused=0'
TABLES = {
    'study_state': ('card_id','card_uuid','spell_day','spell_stage','repair_day','deferred_day','target_key','example',
                    'target_since','recall_streak','clean_spelled','known_failures'),
    'study_events': ('id','request_uuid','question_id','card_id','day','created','kind','rating','outcome',
                     'scheduled','eligible','assisted','exposed','archived','reverted_at','target_key','prompt',
                     'before','recall_ms','feedback_ms','copy_ms','receipt'),
    'study_exposure': ('card_id','day'),    # its meaning was on screen that day (kept two days)
    'study_lookups': ('card_id','day'),     # looked up by the learner that day (kept)
    'study_plans': ('day','ids','pace','requests','automatic'),
}
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS study_state(
        card_id INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE, card_uuid TEXT NOT NULL UNIQUE,
        spell_day TEXT, spell_stage INTEGER NOT NULL DEFAULT 0 CHECK(spell_stage BETWEEN 0 AND 5),
        repair_day TEXT, deferred_day TEXT, target_key TEXT, example TEXT, target_since TEXT,
        recall_streak INTEGER NOT NULL DEFAULT 0, clean_spelled INTEGER NOT NULL DEFAULT 0,
        known_failures INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS study_events(
        id INTEGER PRIMARY KEY AUTOINCREMENT, request_uuid TEXT NOT NULL UNIQUE, question_id TEXT NOT NULL UNIQUE,
        card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE, day TEXT NOT NULL, created TEXT NOT NULL,
        kind TEXT NOT NULL, rating INTEGER CHECK(rating BETWEEN 1 AND 3), outcome TEXT,
        scheduled INTEGER NOT NULL, eligible INTEGER NOT NULL, assisted INTEGER NOT NULL, exposed INTEGER NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0, reverted_at TEXT, target_key TEXT, prompt TEXT NOT NULL,
        before TEXT NOT NULL, recall_ms INTEGER, feedback_ms INTEGER, copy_ms INTEGER, receipt TEXT NOT NULL)""",
    """CREATE UNIQUE INDEX IF NOT EXISTS study_one_grade ON study_events(card_id,day)
        WHERE scheduled=1 AND archived=0 AND reverted_at IS NULL""",
    'CREATE INDEX IF NOT EXISTS study_events_day ON study_events(day,id)',
    'CREATE INDEX IF NOT EXISTS study_events_card ON study_events(card_id,id)',
    """CREATE TABLE IF NOT EXISTS study_exposure(
        card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE, day TEXT NOT NULL,
        PRIMARY KEY(card_id,day)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS study_lookups(
        card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE, day TEXT NOT NULL,
        PRIMARY KEY(card_id,day)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS study_plans(
        day TEXT PRIMARY KEY, ids TEXT NOT NULL, pace TEXT NOT NULL, requests TEXT NOT NULL, automatic INTEGER NOT NULL)""",
)


def initialize(db):
    for statement in SCHEMA:
        db.execute(statement)


def key(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def clean(value):
    return ' '.join(unicodedata.normalize('NFKC',value).replace('’', "'").replace('‘', "'").split()).casefold()


def edit_distance(left, right):
    row = list(range(len(right)+1))
    for a in left:
        previous, row[0] = row[0], row[0]+1
        for i,b in enumerate(right,1):
            row[i], previous = min(row[i]+1,row[i-1]+1,previous+(a!=b)),row[i]
    return row[-1]


def masked(answer, count):
    result = []
    for char in answer:
        if char.isalpha():
            result.append(char if count > 0 else '·')
            count -= 1
        else:
            result.append(char)
    return ''.join(result)


def state_for(db, ident):
    return db.execute('SELECT * FROM study_state WHERE card_id=?',(ident,)).fetchone()


def ensure_state(db, ident):
    db.execute('INSERT OR IGNORE INTO study_state(card_id,card_uuid) VALUES(?,?)',(ident,secrets.token_hex(16)))
    return dict(state_for(db,ident))


def put_state(db, ident, state):
    fields = TABLES['study_state'][2:]
    sql = ','.join(f'{field}=?' for field in fields)
    db.execute(f'UPDATE study_state SET {sql} WHERE card_id=?', (*[state[field] for field in fields],ident))


def uuid_arg(value):
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError('请求编号无效，请重新加载。') from error


def duration(value):
    if type(value) not in (int,float) or value<0 or (type(value) is float and not isfinite(value)):
        return None
    return int(min(600_000,value))


def choose_common(rows, count, rank, exclude=()):
    """Extra words the learner asks for: the most common first."""
    excluded = set(exclude)
    available = [row for row in rows if row['id'] not in excluded]
    return [row['id'] for row in sorted(available, key=lambda row:(rank(row['word']),row['id']))[:count]]


def choose_new(rows, count, cutoff, rank):
    """The day's automatic new words: collected this week first, with one place in four for older ones.
    Within both groups the most common word comes first."""
    ordered = sorted(rows, key=lambda row:(rank(row['word']),row['id']))
    old = iter([row for row in ordered if row['created']<cutoff])
    fresh = iter([row for row in ordered if row['created']>=cutoff])
    output = []
    for i in range(count):
        first, second = (old,fresh) if i%4 == 0 else (fresh,old)
        row = next(first,None) or next(second,None)
        if row is None:
            break
        output.append(row['id'])
    return output


class StudyService:
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        self.questions = {}

    def days(self, moment):
        day = self.app.study_day(moment)
        return day.isoformat(), (day+timedelta(days=1)).isoformat()

    def activated(self, db):
        return db.execute("SELECT 1 FROM settings WHERE key='learning_protocol'").fetchone() is not None

    def activate(self, db, moment):
        if self.activated(db):
            return
        _, tomorrow = self.days(moment)
        rows = db.execute('SELECT id,card_json,spelled FROM cards WHERE id NOT IN (SELECT card_id FROM study_state)')
        for row in rows:
            card = self.app.Card.from_json(row['card_json'])
            due = None
            if card.last_review:
                due = max(tomorrow,self.app.study_day(card.due).isoformat()) if row['spelled'] else tomorrow
            db.execute('INSERT INTO study_state(card_id,card_uuid,spell_day,spell_stage) VALUES(?,?,?,?)',
                       (row['id'],secrets.token_hex(16),due,int(bool(row['spelled']))))
        for row in db.execute(f"WITH {self.app.TODAY_SQL} SELECT card_id FROM latest WHERE {self.app.OPEN_SQL}",
                              self.app.today_params(moment)):
            db.execute('UPDATE study_state SET repair_day=? WHERE card_id=? AND repair_day IS NULL',(tomorrow,row[0]))
        db.execute("INSERT INTO settings VALUES('learning_protocol',?)",(json.dumps(PROTOCOL),))

    def pace(self, db, moment):
        today,_ = self.days(moment)
        start = (self.app.study_day(moment)-timedelta(days=14)).isoformat()
        rows = db.execute(f"""SELECT MAX(CASE WHEN json_extract(receipt,'$.new')=1 THEN 4
            WHEN kind='meaning_due' THEN 3 WHEN kind='spelling_check' THEN 2 ELSE 1 END) AS priority,
            SUM(recall_ms+COALESCE(feedback_ms,0)+COALESCE(copy_ms,0))/1000.0 AS seconds
            FROM study_events WHERE day>=? AND day<? AND {LIVE} AND recall_ms>0
            AND outcome IS NOT 'skipped' GROUP BY card_id,day""",(start,today))
        types = ('meaning_practice','spelling_check','meaning_due','new')
        samples = {kind:[] for kind in types}
        for row in rows:
            samples[types[row[0]-1]].append(row[1])
        return {kind:max(1,median(values)) if len(values)>=30 else PACE[kind] for kind,values in samples.items()}

    def queue(self, db, moment):
        app = self.app
        today,_ = self.days(moment)
        settings = app.get_settings(db)
        params = app.today_params(moment)
        plan = db.execute('SELECT * FROM study_plans WHERE day=?',(today,)).fetchone()
        legacy = {r[0] for r in db.execute(f'WITH {app.TODAY_SQL} SELECT card_id FROM latest',params)}
        exposed = {r[0] for r in db.execute('SELECT card_id FROM study_exposure WHERE day=?',(today,))}
        looked = {r[0] for r in db.execute('SELECT card_id FROM study_lookups WHERE day=?',(today,))}
        events = {}
        for row in db.execute(f"""SELECT id,card_id,kind,rating,scheduled,outcome,json_extract(receipt,'$.new') AS new
            FROM study_events WHERE day=? AND {LIVE} ORDER BY id""",(today,)):
            events.setdefault(row['card_id'],[]).append(row)
        last_attempt = {ident:max(row['id'] for row in history if row['outcome']!='skipped')
                        for ident,history in events.items() if any(row['outcome']!='skipped' for row in history)}
        recent_attempts = sorted(last_attempt.values())
        active = db.execute(f"""SELECT c.id,c.word,c.created,c.due,json_extract(c.card_json,'$.last_review') IS NOT NULL AS seen,
            s.spell_day,s.repair_day,s.deferred_day FROM cards c LEFT JOIN study_state s ON s.card_id=c.id
            WHERE c.deleted_at IS NULL AND c.paused=0 ORDER BY c.due,c.id""")
        groups = {kind:[] for kind in ('repeat','meaning_due','spelling_check','meaning_practice','new')}
        new, waiting, held, seen_today = [], [], [], set()
        blocked, deferred, finished = set(), set(), set()
        for row in active:
            ident = row['id']
            history = events.get(ident,[])
            answered = [event for event in history if event['outcome'] != 'skipped']
            meaning = next((event for event in reversed(answered) if event['rating'] is not None),None)
            last = answered[-1] if answered else None
            missed = bool(settings['typing'] and last and last['kind'].startswith('spelling') and last['outcome'] not in PASS)
            attempts = len(answered)+int(ident in legacy)
            due = row['seen'] and row['due'] < params['end'] and ident not in legacy and not any(e['scheduled'] for e in history)
            spelling = settings['typing'] and row['spell_day'] and row['spell_day']<=today
            if spelling and (due or ident in exposed):
                blocked.add(ident)
            if row['deferred_day'] and row['deferred_day']>today:
                deferred.add(ident)
                if not history:   # put off by the plan, not by the learner
                    held.append(ident)
            elif attempts>=MAX_ATTEMPTS:
                (deferred if meaning and meaning['rating']<3 else finished).add(ident)
            elif missed:
                # Another go at the spelling once a few other words have passed; it is practice, not a check.
                distinct = len(recent_attempts)-bisect_right(recent_attempts,last['id'])
                (groups['repeat'] if distinct>=SPELL_GAP else waiting).append((ident,'spelling_practice'))
            elif meaning and meaning['rating'] in GAPS:
                distinct = len(recent_attempts)-bisect_right(recent_attempts,meaning['id'])
                distinct -= int(last_attempt[ident]>meaning['id'])
                (groups['repeat'] if distinct>=GAPS[meaning['rating']] else waiting).append((ident,'meaning_practice'))
            elif due and ident in looked:
                seen_today.add(ident)   # the answer was just on screen, so the check waits for tomorrow
            elif due:
                groups['meaning_due'].append((ident,'meaning_due'))
            elif spelling and ident not in blocked:
                groups['spelling_check'].append((ident,'spelling_check'))
            elif row['repair_day'] and row['repair_day']<=today and not meaning and ident not in legacy:
                groups['meaning_practice'].append((ident,'meaning_practice'))
            elif not row['seen'] and not history and ident not in legacy:
                new.append(row)
            elif attempts:
                finished.add(ident)
        pace = json.loads(plan['pace']) if plan else self.pace(db,moment)
        budget = settings['daily_minutes']*60
        if budget and not plan:
            # After a break far more is due than a day holds: keep what fits, longest overdue first.
            room = budget*STRETCH
            for kind in ('meaning_due','spelling_check','meaning_practice'):
                fits = []
                for task in groups[kind]:
                    if room>0:
                        fits.append(task)
                        room -= pace[kind]
                    else:
                        held.append(task[0])
                groups[kind] = fits
        deferred |= seen_today.union(held)
        cost = sum(len(group)*pace['meaning_practice' if kind=='repeat' else kind]
                   for kind,group in groups.items())+len(waiting)*pace['meaning_practice']
        cap = 0 if held else settings['new_per_day']
        count = cap if not budget else min(cap,max(0,int((budget-cost)//pace['new'])))
        cutoff = (moment-timedelta(days=7)).isoformat()
        ids = json.loads(plan['ids']) if plan else choose_new(new,count,cutoff,app.learning_rank)
        available = {row['id'] for row in new}
        groups['new'] = [(ident,'meaning_due') for ident in ids if ident in available]
        ready = [task for group in groups.values() for task in group]
        ready_ids = {ident for ident,_ in ready}
        manual = waiting + [(ident,'spelling_practice') for ident in sorted(blocked-ready_ids-deferred)
                            if len(events.get(ident,())) + int(ident in legacy) < MAX_ATTEMPTS
                            and not any(e['kind'].startswith('spelling') for e in events.get(ident,()))]
        waiting_ids = {ident for ident,_ in waiting}
        finished -= ready_ids | deferred | blocked
        new_today = sum(any(e['new'] for e in group) for group in events.values())
        summary = {'ready_tasks':len(ready),'ready_words':len(ready_ids),'remaining':len(ready),
            'scheduled_words':len(finished|ready_ids|deferred|blocked|waiting_ids),'finished':len(finished),
            'finished_words':len(finished),'deferred_words':len(deferred|waiting_ids),
            'held_words':len(held),'looked_up_words':len(seen_today),
            'blocked_spelling_words':len(blocked),'manual_tasks':len(manual),'due_today':len(groups['meaning_due']),
            'spelling_due':len(groups['spelling_check']),'repeats':len(groups['repeat'])+len(groups['meaning_practice']),
            'new_left':len(groups['new']),'new_today':new_today,'new_total':len(new),'can_add_new':len(available-set(ids)),
            'new_per_day':plan['automatic'] if plan else len(ids),'extra_new':len(ids)-plan['automatic'] if plan else 0,
            'minutes_left':round((cost+len(groups['new'])*pace['new'])/60),'due':len(ready),
            'task_total':len(finished|ready_ids),'next_due':None,
            'seconds':{'new':pace['new'],'review':pace['meaning_due'],'upkeep':self.upkeep(db,settings,pace)}}
        return {'ready':ready,'manual':manual,'ids':ids,'pace':pace,'new':new,'cutoff':cutoff,'summary':summary,
                'held':held,'looked':seen_today}

    def upkeep(self, db, settings, pace):
        """Seconds of review a new word brings over its first month when it is recalled from then on."""
        parameters = self.app.current_scheduler(db,settings).parameters
        day, history, seconds = 0, [(0,0,1)], 0
        while True:
            gap = memory_model.interval(parameters,memory_model.replay(parameters,history)[1],settings['retention'])
            day += gap
            if day>UPKEEP_DAYS:
                break
            history.append((day,gap,3))
            seconds += pace['meaning_due']
        if settings['typing']:
            day = 2   # the day after the first successful recall
            for gap in INTERVALS:
                if day<=UPKEEP_DAYS:
                    seconds += pace['spelling_check']
                day += gap
        return round(seconds)

    def plan(self, data):
        now = self.app.now()
        day,tomorrow = self.days(now)
        with self.app.connect() as db:
            if db.execute('SELECT 1 FROM study_plans WHERE day=?',(day,)).fetchone():
                return {'ok':True}
        with self.app.collection_write() as db:
            self.activate(db,now)
            if not db.execute('SELECT 1 FROM study_plans WHERE day=?',(day,)).fetchone():
                queue = self.queue(db,now)
                if queue['new'] or queue['ready']:
                    db.execute('INSERT INTO study_plans VALUES(?,?,?,?,?)',
                               (day,json.dumps(queue['ids']),json.dumps(queue['pace']),'[]',len(queue['ids'])))
                    self.hold(db,queue['held'],tomorrow)
        return {'ok':True}

    def hold(self, db, idents, day):
        for ident in idents:
            ensure_state(db,ident)
            db.execute('UPDATE study_state SET deferred_day=? WHERE card_id=?',(day,ident))

    def add_new(self, data):
        """More for today, as many as the learner asks: words put off by the plan, or new words."""
        count, request = data.get('count'),uuid_arg(data.get('request_id'))
        if type(count) is not int or not 1<=count<=100:
            raise ValueError('请选择要加学的词数。')
        with self.app.collection_write() as db:
            now = self.app.now()
            day,_ = self.days(now)
            if data.get('day')!=day:
                raise self.app.ReviewConflict('学习日已更新，请重新加载。')
            plan = db.execute('SELECT * FROM study_plans WHERE day=?',(day,)).fetchone()
            requests = json.loads(plan['requests']) if plan else []
            if request not in requests:
                queue = self.queue(db,now)
                ids = queue['ids']
                if data.get('held') is True:
                    if not plan:
                        raise self.app.ReviewConflict('今天的计划还没排好，请重新加载。')
                    self.hold(db,queue['held'][:count],None)
                else:
                    ids = ids+choose_common(queue['new'],count,self.app.learning_rank,ids)
                db.execute("""INSERT INTO study_plans VALUES(?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET
                              ids=excluded.ids,requests=excluded.requests""",
                           (day,json.dumps(ids),json.dumps(queue['pace']),json.dumps(requests+[request]),
                            plan['automatic'] if plan else len(queue['ids'])))
        return self.statistics()

    def targets(self, card):
        return list({key(card['word'],line['pos'],clean(line['meaning'])): line
                     for line in self.app.core_lines(card['meaning'],[]) if line['meaning'].strip()}.items())

    def examples(self, card, target):
        forms = self.app.word_forms(card['word'],card['explanation'].get('lemma',''))
        return [{'key':key(target,example['text'],example.get('source','')),'text':example['text'],
                 'source':example.get('source','')}
                for example in self.app.example_pool(card,card['encounters'],card['explanation'])
                if self.app.build_cloze(card['word'],forms,[example],0)]

    def options(self, card, state):
        selected = state['target_key'] if state else None
        values = [{'key':ident,'text':line['text'],'pos':line['pos']} for ident,line in self.targets(card)]
        target = next((option for option in values if option['key']==selected),None)
        return values,target,bool(selected and not target)

    def details(self, row):
        with self.app.connect() as db:
            state = state_for(db,row['id'])
        card = self.app.review_payload(row, include_legacy_spelling=False)
        options,target,invalid = self.options(card,state)
        return {'options':options,'selected':target,'needs_review':invalid,
                'spell_day':state['spell_day'] if state else None,'example':state['example'] if state else None,
                'examples':self.examples(card,target['key']) if target else []}

    def set_target(self, data):
        with self.app.collection_write() as db:
            self.app.check_collection_epoch(db,data)
            row = db.execute('SELECT * FROM cards WHERE id=? AND deleted_at IS NULL',(int(data['id']),)).fetchone()
            if not row or row['state_version']!=data.get('state_version'):
                raise self.app.ReviewConflict('这个词有更新，请重新打开。')
            card = self.app.review_payload(row,include_legacy_spelling=False)
            chosen = data.get('key') or None
            if chosen is not None and chosen not in dict(self.targets(card)):
                raise self.app.ReviewConflict('释义已更新，请重新选择。')
            example = data.get('example') or None
            if example and (not chosen or example not in {item['key'] for item in self.examples(card,chosen)}):
                raise self.app.ReviewConflict('例句已更新，请重新选择。')
            state = ensure_state(db,row['id'])
            changed = state['target_key']!=chosen
            state.update(target_key=chosen,example=example)
            if changed:
                state.update(target_since=self.app.now().isoformat(),recall_streak=0,clean_spelled=0,known_failures=0)
            if changed and self.app.Card.from_json(row['card_json']).last_review:
                _,tomorrow = self.days(self.app.now())
                state.update(spell_stage=0,spell_day=tomorrow,repair_day=tomorrow)
            put_state(db,row['id'],state)
            db.execute('UPDATE cards SET state_version=state_version+1 WHERE id=?',(row['id'],))
        return {'ok':True}

    def spelling_prompt(self, card, state, target):
        app = self.app
        word = card['word']
        forms = app.word_forms(word,card['explanation'].get('lemma',''))
        text = target['text'] if target else next(
            (line['text'] for line in app.core_lines(card['meaning'],[]) if line['common']),card['meaning'])
        cloze = None
        if target and state and state['example']:
            chosen = next((item for item in self.examples(card,target['key']) if item['key']==state['example']),None)
            if chosen:
                cloze = app.build_cloze(word,forms,[{**chosen,'hint':text}],0)
        prompt = cloze or app.build_spelling(word,forms,text or '写出之前收录的英文词')
        prompt.setdefault('alone',False)
        prompt['hint'] = app.hide_word(app.mask_answer(prompt['hint'],forms),word)
        prompt['full_gist'] = card['explanation'].get('gist','')   # stays on the server until the answer is in
        prompt['gist'] = app.hide_gist(prompt['full_gist'],word,forms)
        return prompt

    def next(self, *, focus=None, manual=False):
        app = self.app
        now = app.now()
        day,_ = self.days(now)
        with app.connect() as db:
            db.execute('BEGIN')
            queue = self.queue(db,now)
            tasks = queue['manual'] if manual and queue['manual'] else queue['ready']
            task = next((item for item in tasks if item[0]==focus),tasks[0] if tasks else None)
            row = db.execute('SELECT * FROM cards WHERE id=?',(task[0],)).fetchone() if task else None
            state = state_for(db,task[0]) if task else None
            epoch = app.collection_epoch(db)
            stats = self.statistics(db,now,queue,lightweight=True)
        if row is None:
            return {'card':None,'stats':stats}
        card = app.review_payload(row,include_legacy_spelling=False)
        _,target,invalid = self.options(card,state)
        kind = task[1]
        spelling = kind.startswith('spelling')
        prompt = self.spelling_prompt(card,state,target) if spelling else None
        token = secrets.token_urlsafe(24)
        handle = {'id':row['id'],'word':row['word'],'version':row['state_version'],'epoch':epoch,
                  'day':day,'kind':kind,'prompt':prompt,'target':target,'expires':monotonic()+7200,
                  'hints':0,'assisted':False,'issued':monotonic()}
        with self.lock:
            self.questions[token] = handle
            while len(self.questions)>512:
                self.questions.pop(next(iter(self.questions)))
        common = {'id':row['id'],'question_id':token,'state_version':row['state_version'],'collection_epoch':epoch,
                  'task_kind':kind,'protocol_version':PROTOCOL,'study_day':day,'repeat':kind.endswith('practice'),
                  'mode':'cloze' if spelling else 'recognize'}
        if spelling:
            answer = prompt['answer']
            public = {name:prompt[name] for name in ('hint','gist','alone','source')}
            public.update(placeholder=masked(answer,int(prompt['alone'])),letters=sum(ch.isalpha() for ch in answer),
                          segments=[{'blank':s['blank'],'text':'' if s['blank'] else s['text']} for s in prompt['segments']])
            card = {**common,'cloze':public}
        else:
            card.update(common,target=target,target_needs_review=invalid)
        return {'card':card,'stats':stats}

    def question(self, data):
        token = data.get('question_id')
        with self.lock:
            item = self.questions.get(token) if isinstance(token,str) else None
        if (not item or item['expires']<monotonic() or item['day']!=self.days(self.app.now())[0] or
                item['epoch']!=data.get('collection_epoch') or item['version']!=data.get('state_version')):
            raise self.app.ReviewConflict('这道题已过期，请重新加载。')
        return token,item

    def expose(self, data):
        token = data.get('question_id')
        item = self.question(data)[1] if token else None
        if item and data.get('source')=='clue':
            with self.lock:
                item['assisted'] = True
            return {'ok':True}
        if item and item['prompt']:
            return {'ok':True}
        word = item['word'] if item else self.app.normalize(self.app.text_field(data,'word',120))
        tables = ('study_exposure',) if item else ('study_exposure','study_lookups')
        day,_ = self.days(self.app.now())
        with self.app.connect() as db:
            known = db.execute('SELECT id FROM cards WHERE word=? AND deleted_at IS NULL',(word,)).fetchone()
            missing = [table for table in tables if known and not db.execute(
                f'SELECT 1 FROM {table} WHERE card_id=? AND day=?',(known['id'],day)).fetchone()]
        if missing:
            with self.app.collection_write(backup=False) as db:
                if item:
                    self.app.check_collection_epoch(db,data)
                for table in missing:
                    db.execute(f'INSERT OR IGNORE INTO {table} SELECT id,? FROM cards WHERE word=?',(day,word))
                db.execute('DELETE FROM study_exposure WHERE day<?',((date.fromisoformat(day)-timedelta(days=2)).isoformat(),))
        return {'ok':True}

    def last_lookup(self, db, ident, day):
        """The day the word was last looked up, no later than `day`."""
        found = db.execute('SELECT MAX(day) FROM study_lookups WHERE card_id=? AND day<=?',(ident,day)).fetchone()[0]
        return date.fromisoformat(found) if found else None

    def spoken(self, data):
        """The form a spelling question asks for, for its pronunciation button, without sending it to the page."""
        _,item = self.question(data)
        with self.lock:
            item['audio'] = True
        return item['prompt']['answer'] if item['prompt'] else item['word']

    def letter(self, data):
        _,item = self.question(data)
        if not item['prompt']:
            raise ValueError('这不是拼写题。')
        with self.lock:
            item['hints'] += 1
            count = item['hints']
        prompt = item['prompt']
        return {'placeholder':masked(prompt['answer'],count+int(prompt['alone']))}

    def spelling_result(self, item, typed):
        app = self.app
        prompt = item['prompt']
        answer,text = clean(prompt['answer']),clean(typed)
        if item['hints']:
            return 'hint','no_match'
        if text==answer:
            return 'exact','no_match'
        variants = app.SPELLING_VARIANTS
        if text and variants.get(text,text)==variants.get(answer,answer):
            return 'variant','no_match'
        if text and text in {clean(form) for form in prompt['accept']}:
            return 'inflection','no_match'
        if text and len(text)<=120 and any('a'<=ch<='z' for ch in text):
            if app.lookup(text).get('found') or app.learner_entry(text):
                synonym = app.same_meaning({'id':item['id'],'typed':typed,'hint':prompt['hint'][:3000]})
                return 'wrong','possible' if synonym['synonym'] else 'no_match'
        if text and edit_distance(text,answer)<=(2 if len(answer)>=9 else 1):
            return 'typo','no_match'
        return 'wrong','no_match'

    def submit(self, data):
        receipt = self.record(data)
        with self.lock:
            item = self.questions.get(data.get('question_id'))
        if 'answer' in receipt and item and item['prompt']:
            return {**receipt,'gist':item['prompt']['full_gist']}
        return receipt

    def record(self, data):
        app = self.app
        request = uuid_arg(data.get('request_uuid'))
        moment = app.now()
        day,tomorrow = self.days(moment)
        action = data.get('action','answer')
        if action not in ('answer','defer','report'):
            raise ValueError('请选择有效操作。')
        if action=='report' and data.get('reason') not in ('ambiguous','wrong_example','other'):
            raise ValueError('请选择题目问题。')
        if action=='answer' and data.get('second_look') is True:
            # A near miss on the first try gets one more look before it is graded; nothing is recorded yet.
            _,item = self.question(data)
            with self.lock:
                look = item.get('second_look')
            if item['prompt'] is not None and not item.get('answered') and look in (None,request):
                if self.spelling_result(item,app.text_field(data,'typed_answer',160))[0]=='typo':
                    with self.lock:
                        item['second_look'] = request
                    return {'retry':True}
        with app.collection_write() as db:
            epoch = app.check_collection_epoch(db,data)
            old = db.execute('SELECT * FROM study_events WHERE request_uuid=?',(request,)).fetchone()
            if old:
                if old['reverted_at'] or old['archived'] or old['question_id']!=data.get('question_id'):
                    raise app.ReviewConflict('这次回答已经失效。')
                receipt = json.loads(old['receipt'])
                if receipt['collection_epoch']!=epoch:
                    raise app.ReviewConflict('学习数据已经更新。')
                if old['outcome']=='skipped' and receipt['outcome']!='skipped':
                    raise app.ReviewConflict('这道题已标记为不合适。')
                return receipt
            token,item = self.question(data)
            if db.execute('SELECT 1 FROM study_events WHERE question_id=?',(token,)).fetchone():
                raise app.ReviewConflict('这道题已提交，请重新加载。')
            row = db.execute(f'SELECT * FROM cards WHERE id=? AND {ACTIVE}',(item['id'],)).fetchone()
            if not row or row['state_version']!=item['version']:
                raise app.ReviewConflict('这道题已更新，请重新加载。')
            attempts = db.execute(f"""SELECT COUNT(*) FROM study_events WHERE card_id=? AND day=? AND {LIVE}
                                       AND outcome IS NOT 'skipped'""",(row['id'],day)).fetchone()[0]
            params = app.today_params(moment)
            legacy = db.execute(f'WITH {app.TODAY_SQL} SELECT 1 FROM today WHERE card_id=:card LIMIT 1',
                                {**params,'card':row['id']}).fetchone()
            attempts += int(bool(legacy))
            if attempts>=MAX_ATTEMPTS:
                raise app.ReviewConflict('这个词今天的练习已经结束。')
            state = ensure_state(db,row['id'])
            before = {'card':{name:row[name] for name in ('card_json','due','updated')},'state':state.copy()}
            fs = app.Card.from_json(row['card_json'])
            settings = app.get_settings(db)
            end = app.today_params(moment)['end']
            kind = item['kind']
            spelling = item['prompt'] is not None
            exposed = bool(db.execute('SELECT 1 FROM study_exposure WHERE card_id=? AND day=?',(row['id'],day)).fetchone())
            if spelling and not settings['typing']:
                raise app.ReviewConflict('拼写练习已关闭。')
            if kind=='spelling_check' and (exposed or row['due']<end):
                kind = 'spelling_practice'
            if kind=='meaning_due' and fs.last_review and (
                    row['due']>=end or self.app.study_day(fs.last_review).isoformat()==day):
                raise app.ReviewConflict('词义排期已更新。')
            looked = self.last_lookup(db,row['id'],day)
            if kind=='meaning_due' and fs.last_review and looked and looked.isoformat()==day:
                kind = 'meaning_practice'   # looked up while the question was open: the check waits for tomorrow
            rating,outcome,scheduled,eligible = None,None,False,False
            assisted = bool(item['assisted'] or item['hints'])
            is_new = fs.last_review is None
            synonym = 'no_match'
            if action!='answer':
                outcome = 'skipped'
                state['deferred_day'] = tomorrow
                if spelling:
                    state['spell_day'] = tomorrow
                    if action=='report':
                        state['example'] = None
                elif not is_new:
                    state['repair_day'] = tomorrow
            elif spelling:
                typed = app.text_field(data,'typed_answer',160)
                outcome,synonym = self.spelling_result(item,typed)
                if item.get('second_look') and outcome in ('exact','variant'):
                    outcome = 'corrected'
                eligible = kind=='spelling_check'
                if eligible:
                    stage = min(state['spell_stage']+1,len(INTERVALS)) if outcome in PASS else 0
                    delay = INTERVALS[stage-1] if stage else 1
                    state.update(spell_stage=stage,spell_day=(date.fromisoformat(day)+timedelta(days=delay)).isoformat())
                    if stage and outcome!='corrected':   # a fixed near miss passes, but is not a clean spelling
                        state['clean_spelled'] = 1
                else:
                    state['spell_day'] = max(tomorrow,state['spell_day'] or tomorrow)
            else:
                rating = data.get('recall_rating')
                if type(rating) is not int or rating not in (1,2,3):
                    raise ValueError('请选择词义回忆评分。')
                rating = 1 if assisted else rating
                scheduled = kind=='meaning_due'
                eligible = scheduled and not is_new
                state['repair_day'] = tomorrow if rating<3 else None
                if (rating>=2 and state['spell_day'] is None) or (state['spell_day'] and state['spell_day']<=day):
                    state['spell_day'] = tomorrow
                if attempts+1>=MAX_ATTEMPTS and rating<3:
                    state['deferred_day'] = tomorrow
                if scheduled:
                    fs,_ = app.graded_review(fs,app.Rating(rating),moment,app.current_scheduler(db,settings),
                                             duration(data.get('recall_ms')),seen=looked)
                    if rating>=2:
                        state['recall_streak'] += 1
                    else:
                        state.update(recall_streak=0,clean_spelled=0,known_failures=state['known_failures']+int(eligible))
            if action=='answer':
                db.execute('INSERT OR IGNORE INTO study_exposure VALUES(?,?)',(row['id'],day))
            put_state(db,row['id'],state)
            version = row['state_version']+1
            db.execute('UPDATE cards SET card_json=?,due=?,updated=?,state_version=? WHERE id=?',
                       (fs.to_json() if scheduled else row['card_json'],fs.due.isoformat() if scheduled else row['due'],
                        moment.isoformat(),version,row['id']))
            receipt = {'card_id':row['id'],'question_id':token,'kind':kind,'rating':rating,'outcome':outcome,
                       'new':is_new and scheduled,'state_version':version,'collection_epoch':epoch,
                       'due':fs.due.isoformat(),'eligible':eligible,'spelling_due':state['spell_day'],'synonym':synonym}
            if spelling and action=='answer':
                receipt['answer'] = item['prompt']['answer']
                receipt['again'] = outcome not in PASS and attempts+1<MAX_ATTEMPTS
            prompt = {'target':item['target'],'hint':item['prompt']['hint'] if spelling else '',
                      'format':('base' if item['prompt']['alone'] else 'sentence') if spelling else 'meaning',
                      'reason':data.get('reason') if action=='report' else None}
            if spelling:
                prompt.update(audio=bool(item.get('audio')),second_look=bool(item.get('second_look')))
            app_time = int((monotonic()-item['issued'])*1000)+1000
            timings = [duration(data.get(field)) for field in ('recall_ms','feedback_ms','copy_ms')]
            timings = [value if value is not None and value<=app_time else None for value in timings]
            db.execute("""INSERT INTO study_events(request_uuid,question_id,card_id,day,created,kind,rating,outcome,
                scheduled,eligible,assisted,exposed,target_key,prompt,before,recall_ms,feedback_ms,copy_ms,receipt)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (request,token,row['id'],day,moment.isoformat(),kind,rating,outcome,int(scheduled),int(eligible),
                 int(assisted),int(exposed),item['target']['key'] if item['target'] else None,
                 json.dumps(prompt,ensure_ascii=False),json.dumps(before),*timings,json.dumps(receipt,ensure_ascii=False)))
        with self.lock:
            item['answered'] = True
        return receipt

    def undo(self, data):
        with self.app.collection_write() as db:
            self.app.check_collection_epoch(db,data)
            event = db.execute(f'SELECT * FROM study_events WHERE {LIVE} ORDER BY id DESC LIMIT 1').fetchone()
            if not event or event['question_id']!=data.get('question_id'):
                raise self.app.ReviewConflict('只能撤销最近一次练习。')
            row = db.execute(f'SELECT * FROM cards WHERE id=? AND {ACTIVE}',(event['card_id'],)).fetchone()
            if not row or row['state_version']!=data.get('state_version'):
                raise self.app.ReviewConflict('词条已经有更新，无法撤销这次练习。')
            old = json.loads(event['before'])
            card = old['card']
            db.execute('UPDATE cards SET card_json=?,due=?,updated=?,state_version=state_version+1 WHERE id=?',
                       (card['card_json'],card['due'],card['updated'],row['id']))
            put_state(db,row['id'],old['state'])
            db.execute('UPDATE study_events SET reverted_at=? WHERE id=?',(self.app.now().isoformat(),event['id']))
        return {'ok':True,'card_id':row['id']}


    def feedback(self, data):
        with self.app.collection_write(backup=False) as db:
            self.app.check_collection_epoch(db,data)
            db.execute(f"""UPDATE study_events SET feedback_ms=?,copy_ms=? WHERE question_id=?
                AND kind IN ('spelling_check','spelling_practice') AND {LIVE}""",
                       (duration(data.get('feedback_ms')),duration(data.get('copy_ms')),data.get('question_id')))
        return {'ok':True}

    def report_feedback(self, data):
        app = self.app
        moment = app.now()
        day,tomorrow = self.days(moment)
        with app.collection_write() as db:
            app.check_collection_epoch(db,data)
            event = db.execute(f'SELECT * FROM study_events WHERE question_id=? AND {LIVE}',
                               (data.get('question_id'),)).fetchone()
            if not event or not event['kind'].startswith('spelling') or event['day']!=day:
                raise app.ReviewConflict('这道题已更新，请重新加载。')
            row = db.execute(f'SELECT state_version FROM cards WHERE id=? AND {ACTIVE}',(event['card_id'],)).fetchone()
            if not row or row['state_version']!=data.get('state_version'):
                raise app.ReviewConflict('这道题已更新，请重新加载。')
            state = json.loads(event['before'])['state']
            state.update(spell_day=tomorrow,example=None,deferred_day=tomorrow)
            put_state(db,event['card_id'],state)
            db.execute('UPDATE cards SET state_version=state_version+1 WHERE id=?',(event['card_id'],))
            prompt = json.loads(event['prompt'])
            prompt['reason'] = 'ambiguous'
            db.execute("""UPDATE study_events SET outcome='skipped',eligible=0,prompt=?
                WHERE id=?""",(json.dumps(prompt,ensure_ascii=False),event['id']))
        return {'ok':True}

    def attempts(self, db, first, last, moment):
        """Merge display history while keeping spelling out of recall totals."""
        start = self.app.day_start(date.fromisoformat(first))
        stop = min(moment,self.app.day_start(date.fromisoformat(last)+timedelta(days=1))-timedelta(microseconds=1))
        old,counts = self.app.outcomes_between(db,start,stop)
        rows = db.execute(f"""SELECT day,card_id,rating FROM study_events WHERE day BETWEEN ? AND ?
            AND {LIVE} AND outcome IS NOT 'skipped' AND created<=? ORDER BY id""",(first,last,moment.isoformat()))
        for row in rows:
            day = old.setdefault(row['day'],{})
            if row['rating'] is not None or row['card_id'] not in day:
                day[row['card_id']] = row['rating']
            counts[row['day']] = counts.get(row['day'],0)+1
        return old,counts

    def days_with_practice(self, db, first, last, moment):
        app = self.app
        start = app.day_start(first)
        end = min(moment,app.day_start(last+timedelta(days=1))-timedelta(microseconds=1))
        to_day = lru_cache(maxsize=2048)(lambda stamp:app.study_day(app.datetime.fromisoformat(stamp)).isoformat())
        db.create_function('leaf_study_day',1,to_day,deterministic=True)
        rows = db.execute(f"""WITH studied AS (
            SELECT leaf_study_day(created) AS day,card_id FROM reviews
            WHERE created>=:low AND created<:high AND julianday(created) BETWEEN julianday(:start) AND julianday(:end)
            UNION ALL SELECT day,card_id FROM study_events WHERE day BETWEEN :first AND :last
            AND created<=:end AND {LIVE} AND outcome IS NOT 'skipped')
            SELECT day,COUNT(DISTINCT card_id) FROM studied GROUP BY day""",
            {'low':(start-timedelta(days=1)).isoformat(),'high':(end+timedelta(days=1)).isoformat(),
             'start':start.isoformat(),'end':end.isoformat(),'first':first.isoformat(),'last':last.isoformat()})
        return dict(rows)

    def statistics(self, db=None, moment=None, queue=None, *, lightweight=False):
        app = self.app
        moment = moment or app.now()
        if db is None:
            with app.connect() as conn:
                conn.execute('BEGIN')
                return self.statistics(conn,moment,lightweight=lightweight)
        day,tomorrow = self.days(moment)
        settings = app.get_settings(db)
        queue = queue or self.queue(db,moment)
        counts = queue['summary']
        base = {'today':day,'as_of':moment.isoformat(),'day_ends_at':app.today_params(moment)['end']}
        earliest = (date.fromisoformat(day)-timedelta(days=6)).isoformat()
        history,attempts = self.attempts(db,day if lightweight else earliest,day,moment)
        answers = list(history.get(day,{}).values())
        done,target,minimum = len(answers),settings['daily_goal'],settings['daily_minimum']
        goal = {'target':target,'minimum':minimum,'done':done,'reviewed':done,
                'recalled':sum(value in (2,3,4) for value in answers),'new_today':counts['new_today'],
                'old_today':max(0,done-counts['new_today']),'forgot':answers.count(1),'hard':answers.count(2),
                'good':sum(value in (3,4) for value in answers),'met_goal':done>=target,'met_minimum':done>=minimum,
                'remaining':max(0,target-done),'to_minimum':max(0,minimum-done)}
        totals = db.execute('SELECT COUNT(*),SUM(paused=0) FROM cards WHERE deleted_at IS NULL').fetchone()
        counts.update(total=totals[0],active=totals[1] or 0,attempts_today=attempts.get(day,0))
        base.update(total=counts['total'],active=counts['active'],queue=counts,goal=goal,due=counts['due'],
                    reviewed_today=done,review_attempts_today=counts['attempts_today'])
        if lightweight:
            return base
        app.register_definition_resolver(db)
        base['recent'] = [dict(row) for row in db.execute('''SELECT c.id,c.word,
            leaf_definition(c.word,d.meaning,c.meaning) AS meaning FROM cards c
            LEFT JOIN definition_overrides d ON d.word=c.word WHERE c.deleted_at IS NULL
            ORDER BY c.created DESC,c.id DESC LIMIT 6''')]
        today = date.fromisoformat(day)
        base['forecast'] = {(today+timedelta(days=i)).isoformat():0 for i in range(1,8)}
        base['next_due'] = None
        mastered = 0
        held = set(queue['held'])
        for row in db.execute(f'''SELECT c.id,c.due, json_extract(c.card_json,'$.last_review') AS seen,
                s.spell_day,s.repair_day,s.deferred_day,{LEARNED_SQL} AS learned FROM cards c
                LEFT JOIN study_state s ON s.card_id=c.id WHERE c.deleted_at IS NULL AND c.paused=0''',
                {'typing':int(settings['typing'])}):
            if not row['seen']:
                continue
            due = app.study_day(app.datetime.fromisoformat(row['due'])).isoformat()
            future = [value for value in (due,row['repair_day'],row['spell_day'] if settings['typing'] else None,
                                          tomorrow if row['id'] in queue['looked'] or row['id'] in held else row['deferred_day'])
                      if value and value>day]
            if future:
                when = min(future)
                if when in base['forecast'] and row['id'] not in held:
                    base['forecast'][when] += 1
                stamp = app.day_start(date.fromisoformat(when)).isoformat()
                base['next_due'] = min(base['next_due'],stamp) if base['next_due'] else stamp
            mastered += row['learned'] or 0
        # Words put off fill the room left on the coming days, as the plan will do.
        waiting,room = len(held),int(settings['daily_minutes']*60*STRETCH//queue['pace']['meaning_due'])
        for label,count in base['forecast'].items():
            added = min(waiting,max(0,room-count))
            base['forecast'][label] += added
            waiting -= added
        base['mastered'] = counts['mastered'] = mastered
        counts['next_due'] = base['next_due']
        days = [(today-timedelta(days=i)).isoformat() for i in reversed(range(7))]
        base['week'] = {key:len(history.get(key,{})) for key in days}
        base['week_attempts'] = {key:attempts.get(key,0) for key in days}
        base['week_recalled'] = {key:sum(value in (2,3,4) for value in history.get(key,{}).values()) for key in days}
        deadline = (date.fromisoformat(day)-timedelta(days=29)).isoformat()
        legacy_rows = db.execute('''SELECT COUNT(*) FROM reviews WHERE archived=0
            AND created>=? AND created<=? AND mode IS NOT 'practice'
            AND json_extract(prev_card_json,'$.last_review') IS NOT NULL''',
            (app.day_start(date.fromisoformat(deadline)).isoformat(),moment.isoformat())).fetchone()
        base['legacy_retention'] = {'reviews':legacy_rows[0]}
        for name,kind,condition in (('retention','meaning_due','rating>=2'),
                                    ('spelling','spelling_check',f"outcome IN {PASS}")):
            result = db.execute(f"""SELECT COUNT(*),SUM({condition}) FROM study_events
                WHERE kind=? AND day BETWEEN ? AND ? AND eligible=1 AND {LIVE}""",(kind,deadline,day)).fetchone()
            base[name] = {'reviews':result[0],'rate':round(result[1]/result[0],3) if result[0] else None}
        base['retention']['target'] = settings['retention']
        base['spelling']['inflection'] = db.execute(f"""SELECT COUNT(*) FROM study_events WHERE day BETWEEN ? AND ?
            AND eligible=1 AND outcome='inflection' AND {LIVE}""",(deadline,day)).fetchone()[0]
        base['invalid_tasks'] = db.execute(f"""SELECT COUNT(*) FROM study_events WHERE day BETWEEN ? AND ?
            AND json_extract(prompt,'$.reason') IS NOT NULL AND {LIVE}""",(deadline,day)).fetchone()[0]
        streak = 0
        cursor = date.fromisoformat(day)
        if done<minimum:
            cursor -= timedelta(days=1)
        daily_counts = base['week']
        while True:
            label = cursor.isoformat()
            if label<earliest:
                first = cursor-timedelta(days=27)
                earliest = first.isoformat()
                daily_counts = self.days_with_practice(db,first,cursor,moment)
            if daily_counts.get(label,0)<minimum:
                break
            streak += 1
            cursor -= timedelta(days=1)
        base['streak'] = streak
        return base

    def progress(self, db, row, typing):
        """The word's standing, counting the answers from before spelling was separated as well."""
        state = state_for(db,row['id'])
        reviews = db.execute(f'SELECT COUNT(*) FROM study_events WHERE card_id=? AND scheduled=1 AND {LIVE}',(row['id'],)).fetchone()[0]
        streak,spelled,failures = (state['recall_streak'],bool(state['clean_spelled']),state['known_failures']) if state else (0,False,0)
        strength = self.app.Card.from_json(row['card_json']).stability or 0
        return {'streak':streak,'spelled':spelled,'failures':failures+row['failures'],'reviews':reviews,
                'learned':strength>=STRONG_DAYS and streak>0 and (spelled or not typing),'goal_days':STRONG_DAYS}

    # ------------------------------------------------------------- memory model

    def histories(self, db):
        """Every word's formal answers, first one a day, for words whose record goes back to the start:
        {card id: [(study day number, days since the word was last seen, rating)]}."""
        app = self.app
        answers = {}
        for row in db.execute("""SELECT card_id,rating,created,mode,prev_card_json IS NULL
                OR json_extract(prev_card_json,'$.last_review') IS NULL AS first FROM reviews WHERE archived=0"""):
            if row['mode']!='practice':
                created = app.datetime.fromisoformat(row['created'])
                answers.setdefault(row['card_id'],[]).append((created,app.study_day(created),row['rating'],row['first']))
        for row in db.execute(f"""SELECT card_id,rating,created,day,json_extract(receipt,'$.new') AS first
                FROM study_events WHERE scheduled=1 AND {LIVE}"""):
            answers.setdefault(row['card_id'],[]).append(
                (app.datetime.fromisoformat(row['created']),date.fromisoformat(row['day']),row['rating'],row['first']))
        lookups = {}
        for row in db.execute('SELECT card_id,day FROM study_lookups ORDER BY day'):
            lookups.setdefault(row['card_id'],[]).append(date.fromisoformat(row['day']).toordinal())
        result = {}
        for ident,rows in answers.items():
            rows.sort(key=lambda row:row[0])
            if not rows[0][3]:
                continue
            history = []
            for _,day,rating,_ in rows:
                number = day.toordinal()
                if history and history[-1][0]>=number:
                    continue
                seen = max([history[-1][0] if history else number]+[d for d in lookups.get(ident,()) if d<number])
                history.append((number,number-seen if history else 0,rating))
            result[ident] = history
        return result

    def refresh_model(self):
        """Once a month, fit the memory model to the learner's own answers and use it if it predicts better."""
        app = self.app
        today = app.study_day(app.now())
        with app.connect() as db:
            report = app.model_report(db)
            if report and (today-date.fromisoformat(report['day'])).days<MODEL_DAYS:
                return report
            histories = self.histories(db)
        report = memory_model.evaluate(histories.values())
        if report['status']=='waiting':
            return report
        report['day'] = today.isoformat()
        with app.collection_write() as db:
            before = app.current_scheduler(db).parameters
            db.execute("INSERT INTO settings VALUES('memory_model',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (json.dumps(report),))
            scheduler = app.current_scheduler(db)
            if scheduler.parameters!=before:
                self.reestimate(db,scheduler)
        return report

    def reestimate(self, db, scheduler):
        """Each word's strength under new parameters, from its own answers. A review can come sooner
        because of it (never today, whose plan is set), but is not pushed back."""
        app = self.app
        today = app.study_day(app.now()).toordinal()
        for ident,history in self.histories(db).items():
            row = db.execute('SELECT card_json FROM cards WHERE id=?',(ident,)).fetchone()
            card = app.Card.from_json(row['card_json'])
            if not card.last_review or app.study_day(card.last_review).toordinal()!=history[-1][0]:
                continue
            _,card.stability,card.difficulty = memory_model.replay(scheduler.parameters,history)
            due = max(today+1,history[-1][0]+memory_model.interval(scheduler.parameters,card.stability,scheduler.desired_retention))
            if due<app.study_day(card.due).toordinal():
                card.due = app.day_start(date.fromordinal(due))+timedelta(hours=12)
            db.execute('UPDATE cards SET card_json=?,due=? WHERE id=?',(card.to_json(),card.due.isoformat(),ident))
