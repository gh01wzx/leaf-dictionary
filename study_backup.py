"""Portable snapshot support for the separated review protocol."""
from datetime import date
import json

from learning import INTERVALS, PROTOCOL, TABLES, ensure_state, put_state, state_for, uuid_arg

LIMITS = {'study_state':100_000,'study_events':500_000,'study_exposure':300_000,'study_lookups':500_000,
          'study_plans':100_000}
ADDED = {'study_lookups'}   # tables that backups made before them do not have
KINDS = {'meaning_due','meaning_practice','spelling_check','spelling_practice'}
OUTCOMES = {None,'exact','variant','corrected','inflection','typo','wrong','hint','skipped'}


def read(db):
    active = db.execute("SELECT value FROM settings WHERE key='learning_protocol'").fetchone()
    return {'protocol':json.loads(active[0]) if active else None,
            **{table:[dict(row) for row in db.execute('SELECT * FROM '+table)] for table in TABLES}}


def day(value):
    if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
        raise ValueError('备份学习日无效。')


def json_value(row, field, kind):
    value = json.loads(row[field])
    if not isinstance(value,kind):
        raise ValueError('备份学习状态无效。')
    return value


def validate(payload, ids, backup_date, card_validator):
    if payload is None:
        return
    if not isinstance(payload,dict) or payload.get('protocol') not in (None,PROTOCOL):
        raise ValueError('备份使用了未知的学习模式。')
    seen = {table:set() for table in TABLES}
    requests,questions,grades = set(),set(),set()
    for table,fields in TABLES.items():
        rows = payload.get(table,[] if table in ADDED else None)
        if not isinstance(rows,list) or len(rows)>LIMITS[table]:
            raise ValueError('备份学习记录数量无效。')
        for row in rows:
            if not isinstance(row,dict) or not set(fields).issubset(row):
                raise ValueError('备份缺少学习记录字段。')
            if 'card_id' in fields and (type(row['card_id']) is not int or row['card_id'] not in ids):
                raise ValueError('备份学习记录找不到对应单词。')
            if 'day' in fields:
                day(row['day'])
            if table=='study_state':
                unique = row['card_id']
                uuid_arg(row['card_uuid'])
                if type(row['spell_stage']) is not int or not 0<=row['spell_stage']<=len(INTERVALS):
                    raise ValueError('备份拼写阶段无效。')
                for field in ('spell_day','repair_day','deferred_day'):
                    if row[field] is not None:
                        day(row[field])
                for field in ('target_key','example'):
                    if row[field] is not None and (not isinstance(row[field],str) or len(row[field])!=64):
                        raise ValueError('备份义项无效。')
            elif table=='study_events':
                unique = row['id']
                if type(unique) is not int or not 0<unique<2**63 or row['kind'] not in KINDS or row['outcome'] not in OUTCOMES:
                    raise ValueError('备份练习事件无效。')
                request = uuid_arg(row['request_uuid'])
                question = row['question_id']
                if request in requests or not isinstance(question,str) or question in questions:
                    raise ValueError('备份练习事件重复。')
                requests.add(request)
                questions.add(question)
                rating = row['rating']
                if rating is not None and (type(rating) is not int or rating not in (1,2,3)):
                    raise ValueError('备份评分无效。')
                if row['kind'].startswith('spelling') and rating is not None or row['scheduled'] and (
                        row['kind']!='meaning_due' or rating is None):
                    raise ValueError('备份练习与评分不一致。')
                for field in ('scheduled','eligible','assisted','exposed','archived'):
                    if type(row[field]) is not int or row[field] not in (0,1):
                        raise ValueError('备份练习标记无效。')
                if row['scheduled'] and not row['archived'] and not row['reverted_at']:
                    grade = row['card_id'],row['day']
                    if grade in grades:
                        raise ValueError('备份包含重复的每日正式评分。')
                    grades.add(grade)
                backup_date(row['created'])
                if row['reverted_at'] is not None:
                    backup_date(row['reverted_at'])
                for field in ('recall_ms','feedback_ms','copy_ms'):
                    if row[field] is not None and (type(row[field]) is not int or not 0<=row[field]<=600_000):
                        raise ValueError('备份复习耗时无效。')
                json_value(row,'prompt',dict)
                json_value(row,'receipt',dict)
                before = json_value(row,'before',dict)
                card_validator(before['card']['card_json'])
                backup_date(before['card']['due'])
                backup_date(before['card']['updated'])
                if not set(TABLES['study_state'][2:]).issubset(before['state']):
                    raise ValueError('备份撤销状态无效。')
            elif table in ('study_exposure','study_lookups'):
                unique = row['card_id'],row['day']
            else:
                unique = row['day']
                plan_ids = json_value(row,'ids',list)
                if not all(type(ident) is int and ident>0 for ident in plan_ids):
                    raise ValueError('备份计划无效。')
                pace = json_value(row,'pace',dict)
                if set(pace)!={'new','meaning_due','spelling_check','meaning_practice'} or any(
                        type(value) not in (int,float) or not 0<value<=3600 for value in pace.values()):
                    raise ValueError('备份学习速度无效。')
                for request in json_value(row,'requests',list):
                    uuid_arg(request)
                if type(row['automatic']) is not int or not 0<=row['automatic']<=len(plan_ids):
                    raise ValueError('备份计划名额无效。')
            if unique in seen[table]:
                raise ValueError('备份包含重复的学习记录。')
            seen[table].add(unique)


def insert(db, table, values):
    fields = tuple(values)
    db.execute(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
               tuple(values.values()))


def restore(db, payload):
    db.execute('DELETE FROM study_plans')
    if payload is None:
        return
    for table,columns in TABLES.items():
        db.executemany(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                       ([row[column] for column in columns] for row in payload.get(table,[])))
    if payload['protocol']:
        db.execute("INSERT INTO settings VALUES('learning_protocol',?)",(json.dumps(payload['protocol']),))


def merge(db, payload, mapping, new_ids):
    if not payload:
        return
    for row in payload['study_state']:
        ident = mapping[row['card_id']]
        if ident not in new_ids:
            continue
        current = ensure_state(db,ident)
        put_state(db,ident,row)
        collision = db.execute('SELECT 1 FROM study_state WHERE card_uuid=? AND card_id!=?',(row['card_uuid'],ident)).fetchone()
        if not collision and row['card_uuid']!=current['card_uuid']:
            db.execute('UPDATE study_state SET card_uuid=? WHERE card_id=?',(row['card_uuid'],ident))
    for source in payload['study_events']:
        if db.execute('SELECT 1 FROM study_events WHERE request_uuid=? OR question_id=?',
                      (source['request_uuid'],source['question_id'])).fetchone():
            continue
        target = mapping[source['card_id']]
        row = {field:source[field] for field in TABLES['study_events'] if field!='id'}
        row.update(card_id=target,archived=int(bool(source['archived']) or target not in new_ids))
        insert(db,'study_events',row)
    for table in ('study_exposure','study_lookups'):
        for source in payload.get(table,[]):
            db.execute(f'INSERT OR IGNORE INTO {table} VALUES(?,?)',(mapping[source['card_id']],source['day']))
