"""Curated core definitions: what has been written, what is still pending, and how to apply a batch.

The ledger definitions/core.json records every curated definition and the batch
that produced it. AI agents (or people) write new batches in the simple text
format described in definitions/README.md; this tool checks and applies them.

    python scripts/definitions.py status
    python scripts/definitions.py pending                  # write definitions/inbox/pending-<date>.txt
    python scripts/definitions.py check FILE
    python scripts/definitions.py apply FILE [--force]     # back up, write to the collection, update the ledger
    python scripts/definitions.py forms                    # inflected / derived words that could become base forms
    python scripts/definitions.py convert definitions/base-forms.json   # replace them in the collection
    python scripts/definitions.py words --count 1000       # common dictionary words not curated yet -> inbox chunks
    python scripts/definitions.py audit FILE               # 【常用】 lines that match no dictionary sense
    python scripts/definitions.py gist-repair --tier B     # gists below their tier's standard -> inbox/gist-repair chunks
    python scripts/definitions.py gist-check FILE          # format, quality gates, stats, drift alarm (--calibrate: per round)
    python scripts/definitions.py gist-progress            # independent review and rework (definitions/GIST-REWORK.md): what is left, next command

All commands that read the collection accept --data-dir (default: Documents/tools data/Leaf).
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import gzip
import hashlib
import json
import random
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))
import app  # noqa: E402
from learner_dictionary import POS as LEARNER_POS  # noqa: E402

DEFS = ROOT / 'definitions'
LEDGER = DEFS / 'core.json'
LOG = DEFS / 'LOG.md'
INBOX = DEFS / 'inbox'
MARK = '【常用】'
POS = ('名词', '动词', '形容词', '副词', '介词', '连词', '感叹词', '代词', '短语', '限定词', '数词', '前缀', '后缀')
LINE = re.compile(r'^(%s)?(%s)：\S.*$' % (re.escape(MARK), '|'.join(POS)))
MAX_LINES, MAX_LINE = 6, 70


# ------------------------------------------------------------------ ledger and batch files

def load_ledger():
    return json.loads(LEDGER.read_text(encoding='utf-8')) if LEDGER.exists() else {}


def save_ledger(ledger):
    temporary = LEDGER.with_suffix('.json.tmp')
    try:
        temporary.write_text(json.dumps(dict(sorted(ledger.items())), ensure_ascii=False, indent=1) + '\n',
                             encoding='utf-8', newline='\n')
        temporary.replace(LEDGER)
    finally:
        temporary.unlink(missing_ok=True)


def parse_batch(path):
    """word|line||line   (blank lines and lines starting with # are ignored)"""
    entries, problems = {}, []
    for number, raw in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if '|' not in line:
            problems.append(f'第 {number} 行：缺少“|”分隔')
            continue
        word, body = line.split('|', 1)
        word = word.strip()
        if word != app.normalize(word):
            problems.append(f'第 {number} 行：词头应写成小写原样 “{app.normalize(word)}”')
        if not body.strip():
            problems.append(f'{word}：还没有写释义')
            continue
        if word in entries:
            problems.append(f'{word}：重复出现')
        entries[word] = '\n'.join(part.strip() for part in body.split('||'))
        problems += [f'{word}：{p}' for p in check_text(entries[word])]
    return entries, problems


def check_text(text):
    problems = []
    lines = text.split('\n')
    if not 1 <= len(lines) <= MAX_LINES:
        problems.append(f'应写 1–{MAX_LINES} 行，现在 {len(lines)} 行')
    for line in lines:
        if not LINE.match(line):
            problems.append(f'格式应为“【常用】词性：释义”或“词性：释义”：{line}')
        if len(line) > MAX_LINE:
            problems.append(f'这一行太长（{len(line)} 字）：{line}')
    common = [line.startswith(MARK) for line in lines]
    if not common[0]:
        problems.append('第一行必须是最常用的意思，并以【常用】开头')
    if common != sorted(common, reverse=True):
        problems.append('标【常用】的行要排在其他行前面')
    return problems


# ------------------------------------------------------------------ collection helpers

def use_data_dir(path):
    if path:
        app.DATA_DIR = Path(path).resolve()
    app.initialize()


def collection(db):
    app.register_definition_resolver(db)
    return {row['word']:dict(row) for row in db.execute('''SELECT c.id, c.word, leaf_definition(c.word,d.meaning,c.meaning) AS meaning,
        d.meaning AS personal, d.origin FROM cards c LEFT JOIN definition_overrides d ON d.word=c.word WHERE c.deleted_at IS NULL''')}


def log(line):
    if not LOG.exists():
        LOG.write_text('# 释义批次记录\n\n每次应用批次都会在这里追加一行。\n\n', encoding='utf-8', newline='\n')
    with LOG.open('a', encoding='utf-8', newline='\n') as handle:
        handle.write(line + '\n')


# ------------------------------------------------------------------ commands

def cmd_status(args):
    use_data_dir(args.data_dir)
    ledger = load_ledger()
    with app.connect() as db:
        words = collection(db)
    curated = [w for w in words if w in ledger]
    edited = [w for w in curated if words[w]['personal'] is not None]
    pending = sorted(w for w in words if w not in ledger)
    batches = {}
    for entry in ledger.values():
        batches[entry['batch']] = batches.get(entry['batch'], 0) + 1
    print(f'生词本 {len(words)} 个词：已整理 {len(curated)}，待整理 {len(pending)}，有本地释义覆盖 {len(edited)}')
    print('台账批次：' + '，'.join(f'{name} {count} 条' for name, count in sorted(batches.items())))
    if pending:
        print('待整理：' + ' '.join(pending[:40]) + (' …' if len(pending) > 40 else ''))
    if edited:
        print('有本地释义覆盖（apply 时会保留）：' + ' '.join(edited[:40]))


def cmd_pending(args):
    use_data_dir(args.data_dir)
    ledger = load_ledger()
    with app.connect() as db:
        words = collection(db)
    pending = sorted(w for w in words if w not in ledger)
    if not pending:
        print('没有待整理的词。')
        return
    INBOX.mkdir(parents=True, exist_ok=True)
    out = Path(args.out) if args.out else INBOX / f'pending-{datetime.now():%Y-%m-%d}.txt'
    lines = ['# 待整理的核心释义。按 definitions/README.md 的规则，在每个“词|”后面写释义。',
             '# 写完运行：python scripts/definitions.py check 本文件 ；没问题再 apply。', '']
    for word in pending:
        hint = app.base_form(word)
        doc = app.learner_entry(word)
        senses = '; '.join(f"{s['pos']}:{s['gloss']}" for s in (doc['senses'] if doc else []) if s['section'] == 'main')[:200]
        lines.append(f"# {word} | 现在：{' '.join(words[word]['meaning'].split())[:80]} | 词典：{senses or '无'}"
                     + (f" | 原形建议：{hint['word']}（{hint['label']}）" if hint else ''))
        lines.append(f'{word}|')
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'{len(pending)} 个词待整理，已写入 {out}')


CHUNK_HEADER = '''# 词典核心释义：第 {part} 块，{count} 个词（按词频排序，越靠前越常用）。
# 在每个“词|”后面写释义，规则见 definitions/README.md 的“释义写法”，要点：
# - 一行一个意思：【常用】词性：释义；行之间用 || 分开。词性只用：名词 动词 形容词 副词 介词 连词 感叹词 代词 短语 限定词 数词 前缀 后缀
# - 最常用的意思写第一行并标【常用】；其他也常用的也标【常用】；不常用的放后面不标。所有【常用】行在前。
# - 简洁准确，每行一般 25 字以内（上限 70）；1–4 行为宜（上限 6）。生僻、专业、过时的义项不写。
# - 关键搭配放括号：（prompt sb to do）（on the verge of）。不规则动词在最常用那行注明变化：（go-went-gone）。
# - 意思没变的派生词在原形下加一行：副词：quickly 快地（加 -ly）。
# - “# ”行只是参考：词典义项（词性:短释义）可能有窄义、错误，甚至缺了最基本的意思（如 the 的冠词用法），以你对英语的了解为准；
#   ECDICT 释义也只作参考。中文自己组织，不确定的意思宁可不写。
# 示例：
# prompt|【常用】动词：促使，导致（prompt sb to do）||【常用】形容词：迅速的，及时的||【常用】名词：提示；（AI）提示词||动词：提示，提词
'''
POS_SHORT = {'noun':'名', 'verb':'动', 'adj':'形', 'adv':'副', 'conj':'连', 'prep':'介', 'pron':'代', 'det':'限',
    'intj':'叹', 'phrase':'短', 'num':'数', 'prefix':'前缀', 'suffix':'后缀'}


def dictionary_candidates(max_rank):
    """Common dictionary lemmas without a curated definition, most frequent first.

    Skips inflections (ECDICT exchange 0:) and words without a learner entry or with
    only proper-name senses. Derived words (really, development) are common words in
    their own right here and get their own definition."""
    ledger = load_ledger()
    skip = DEFS / 'skip.json'
    left_out = set(json.loads(skip.read_text(encoding='utf-8'))['words']) if skip.exists() else set()
    db = app.lexicon()
    rows = db.execute('SELECT word, exchange, translation, rank FROM words WHERE rank<=? ORDER BY rank, word', (max_rank,)).fetchall()
    picked, skipped = [], {'no-entry':[], 'names':[]}
    for word, exchange, translation, rank in rows:
        if word in ledger or word in left_out or word != word.lower() or not re.fullmatch(r"[a-z][a-z'-]*[a-z]|[a-z]", word):
            continue
        lemma = next((g[2:] for g in (exchange or '').split('/') if g.startswith('0:')), '')
        if lemma and lemma.lower() != word:
            continue
        doc = app.learner_entry(word)
        if not doc or doc['word'] != word:
            skipped['no-entry'].append(word)
            continue
        senses = [s for s in doc['senses'] if s['pos'] != 'name' and not s.get('proper')]
        main = [s for s in senses if s['section'] == 'main'] or senses
        if not main:
            skipped['names'].append(word)
            continue
        picked.append((word, rank, main, ' '.join((translation or '').replace('\\n', ' ').split())))
    return picked, skipped


def listed_words(path):
    """Words of a round list (definitions/rounds/) still without a definition.

    Unlike dictionary_candidates this accepts words the learner dictionary lacks:
    their hint is the ECDICT line alone."""
    ledger, left_out = load_ledger(), set(json.loads((DEFS / 'skip.json').read_text(encoding='utf-8'))['words'])
    picked = []
    for word in Path(path).read_text(encoding='utf-8').splitlines():
        word = word.strip()
        if not word or word.startswith('#') or word in ledger or word in left_out:
            continue
        doc = app.learner_entry(word)
        senses = [s for s in doc['senses'] if s['pos'] != 'name'] if doc and doc['word'] == word else []
        row = app.lexicon().execute('SELECT translation, rank FROM words WHERE word=?', (word,)).fetchone()
        picked.append((word, row[1] if row else 0, [s for s in senses if s['section'] == 'main'] or senses,
                       ' '.join((row[0] if row else '').replace('\\n', ' ').split())))
    return picked


def cmd_words(args):
    if args.list:
        picked = listed_words(args.list)
        print(f'{args.list}：待整理 {len(picked)}')
    else:
        picked, skipped = dictionary_candidates(args.max_rank)
        print(f'词频前 {args.max_rank}：待整理 {len(picked)}；跳过 '
              f'主词典无词条 {len(skipped["no-entry"])}，只有专名义项 {len(skipped["names"])}')
    chosen = picked[:args.count]
    if not chosen:
        return
    INBOX.mkdir(parents=True, exist_ok=True)
    parts = [chosen[i:i + args.chunk] for i in range(0, len(chosen), args.chunk)]
    for number, part in enumerate(parts, 1):
        lines = [CHUNK_HEADER.format(part=number, count=len(part))]
        for word, rank, main, translation in part:
            senses, seen = [], set()
            for s in sorted(main, key=lambda s: s['priority'] != 'core')[:8]:
                key = (s['pos'], s['gloss'])
                if s['gloss'] and key not in seen:
                    seen.add(key)
                    senses.append(POS_SHORT.get(s['pos'], s['pos']) + ':' + s['gloss'])
            lines.append(f"# {word} | 词典：{'；'.join(senses)[:160]} | ECDICT：{translation[:90]}")
            lines.append(f'{word}|')
        out = INBOX / f'{args.name}-{number}.txt'
        out.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
        print(f'{out.relative_to(ROOT)}：{len(part)} 个词（{part[0][0]} … {part[-1][0]}）')


def cmd_audit(args):
    """Flag 【常用】 lines that share no meaning with any dictionary sense of the word."""
    entries, problems = parse_batch(args.file)
    flagged = 0
    for word, text in entries.items():
        doc = app.learner_entry(word)
        senses = [s for s in (doc['senses'] if doc else []) if s['section'] == 'main']
        entry = app.lexicon().execute('SELECT translation FROM words WHERE word=?', (word,)).fetchone()
        refs = [{'pos':LEARNER_POS.get(s['pos'], ''), 'gloss':s['gloss'] + '；' + s['definition'][:60]} for s in senses]
        if entry:
            refs.append({'gloss':entry[0] or ''})
        lines = app.core_lines(text, [word])
        weak = [line['text'] for line in lines if line['common'] and max((app.sense_score(line, ref) for ref in refs), default=0) < 3]
        if weak:
            flagged += 1
            print(f'{word}：' + ' / '.join(weak))
    print(f'{len(entries)} 条中 {flagged} 条有【常用】行和词典义项对不上，请核对（不一定是错）。')


def cmd_check(args):
    entries, problems = parse_batch(args.file)
    print(f'{len(entries)} 条释义')
    if problems:
        print('\n'.join(problems))
        raise SystemExit(1)
    print('格式检查通过')


def cmd_apply(args):
    entries, problems = parse_batch(args.file)
    if problems:
        print('\n'.join(problems))
        raise SystemExit('格式有问题，没有应用。')
    use_data_dir(args.data_dir)
    batch = args.batch or Path(args.file).stem
    original = load_ledger()
    ledger = dict(original)
    snapshot = 'before-definitions-' + re.sub(r'[^A-Za-z0-9-]', '', batch)[:40]
    applied, kept, absent = [], [], []
    with app.collection_write(snapshot=snapshot) as db:
        words = collection(db)
        overrides = {row[0] for row in db.execute('SELECT word FROM definition_overrides')}
        for word, text in entries.items():
            ledger[word] = {'text':text, 'batch':batch}
            if word in overrides:
                if not args.force:
                    kept.append(word)
                    continue
                db.execute('DELETE FROM definition_overrides WHERE word=?', (word,))
            if word not in words:
                absent.append(word)
            else:
                applied.append(word)
        save_ledger(ledger)
    log(f'- {datetime.now():%Y-%m-%d} `{batch}`：{len(entries)} 条（生词本 {len(applied)}，保留本地覆盖 {len(kept)}，不在生词本 {len(absent)}）')
    print(f'台账更新 {len(entries)} 条，重启或重新打包后生效。保留本地覆盖 {len(kept)} 条 {kept[:20]}。')


def cmd_forms(args):
    use_data_dir(args.data_dir)
    with app.connect() as db:
        words = collection(db)
    mapping = json.loads((DEFS / 'base-forms.json').read_text(encoding='utf-8')) if (DEFS / 'base-forms.json').exists() else {}
    keep = set(mapping.get('keep', {}))
    rows = []
    for word in sorted(words):
        hint = app.base_form(word)
        if hint and hint['primary'] and word not in keep:
            rows.append((word, hint['word'], hint['label'], hint['word'] in words))
    for word, base, label, held in rows:
        print(f'{word} -> {base}  （{label}{"，原形已在生词本，会合并" if held else ""}）')
    print(f'{len(rows)} 个词可以换成原形。确认后写进 definitions/base-forms.json 的 "convert"，再运行 convert。')


def merge_card(db, surface, base):
    """Replace the card for `surface` by its base form, keeping schedule, history and contexts."""
    rows = {r['word']:dict(r) for r in db.execute('''SELECT c.*,
        (SELECT COUNT(*) FROM reviews r WHERE r.card_id=c.id AND archived=0) +
        (SELECT COUNT(*) FROM study_events e WHERE e.card_id=c.id AND scheduled=1 AND archived=0 AND reverted_at IS NULL) AS review_count,
        (SELECT MAX(created) FROM reviews r WHERE r.card_id=c.id) AS last_review
        FROM cards c WHERE c.word IN (?, ?)''', (surface, base))}
    old = rows.get(surface)
    if not old:
        return 'missing'
    held = rows.get(base)
    if held:
        keeper = max((old, held), key=lambda r: (r['deleted_at'] is None, r['review_count'], r['last_review'] or '', r['word'] == base))
        other = held if keeper is old else old
        for e in db.execute('SELECT * FROM encounters WHERE card_id=?', (other['id'],)).fetchall():
            app.remember_encounter(db, keeper['id'], e['context'], e['source'], e['created'])
        app.remember_encounter(db, keeper['id'], other['context'], other['source'], other['created'])
        db.execute('UPDATE reviews SET card_id=? WHERE card_id=?', (keeper['id'], other['id']))
        db.execute('UPDATE study_events SET card_id=?,archived=1 WHERE card_id=?',(keeper['id'],other['id']))
        for table in ('study_exposure','study_lookups'):
            db.execute(f'INSERT OR IGNORE INTO {table} SELECT ?,day FROM {table} WHERE card_id=?',(keeper['id'],other['id']))
        db.execute('DELETE FROM cards WHERE id=?', (other['id'],))
        db.execute('UPDATE cards SET word=?, lookups=?, created=?, explanation_json=?, state_version=state_version+1 WHERE id=?',
            (base, keeper['lookups'] + other['lookups'], min(keeper['created'], other['created']), '', keeper['id']))
        result = 'merged'
    else:
        db.execute("UPDATE cards SET word=?, sense_key=?, explanation_json='', state_version=state_version+1 WHERE id=?",
            (base, 'base:' + base, old['id']))
        result = 'renamed'
    # Keep a personal definition under its original spelling, even after card conversion.
    return result


def cmd_convert(args):
    plan = json.loads(Path(args.file).read_text(encoding='utf-8'))
    convert = plan.get('convert', {})
    use_data_dir(args.data_dir)
    results = {}
    with app.collection_write(snapshot='before-base-forms') as db:
        for surface, base in convert.items():
            results[surface] = merge_card(db, surface, base)
    # The converted forms are no longer study words; their base forms carry the definitions now.
    ledger = load_ledger()
    for surface, result in results.items():
        if result != 'missing':
            ledger.pop(surface, None)
    save_ledger(ledger)
    counts = {kind:sum(1 for v in results.values() if v == kind) for kind in ('renamed', 'merged', 'missing')}
    log(f'- {datetime.now():%Y-%m-%d} 换成原形：改名 {counts["renamed"]}，合并 {counts["merged"]}，已不在生词本 {counts["missing"]}')
    print(f'改名 {counts["renamed"]}，合并 {counts["merged"]}，已不在生词本 {counts["missing"]}')
    print('接着用 apply 写入这些原形的释义（例如 definitions/batches/2026-11-27-base-forms.txt）。')


# ------------------------------------------------------------------ one-sentence gists (definitions/gist.json)

GIST = DEFS / 'gist.json'
GIST_MAX = 90
# The writing standard for each tier lives in TIER_CARDS below (full text: definitions/GIST-REPAIR.md §2).


def load_gists():
    return json.loads(GIST.read_text(encoding='utf-8')) if GIST.exists() else {}


def cmd_gist_pending(args):
    """Words without a gist, as chunk files in the format and under the rules of GIST-REWORK.md §3 and §6.

    They join the queue QN: like the owner's first words (Q1), every one of them needs an independent pass."""
    ledger, gists, queues = load_ledger(), load_gists(), load_queues()
    if args.scope == 'collection':
        use_data_dir(args.data_dir)
        with app.connect() as db:
            words = sorted(collection(db))
    else:
        words = sorted(ledger, key=lambda w: (' ' in w, app.frequency_rank(w), w))
    missing = [w for w in words if w not in gists]
    verdicts, last = load_verdicts(), {w: t for path in rework_batches() for w, _, t in batch_rows(path)}
    refused = {w: v for w, t in last.items() if (v := verdict_of(w, t, verdicts)) and v[0] != 'P'}
    waiting = [w for w in missing if w in last and w not in refused]        # with a reviewer, or on its way there
    todo = [w for w in missing if w in ledger and w not in waiting][:args.count or None]
    REPAIR_INBOX.mkdir(parents=True, exist_ok=True)
    for old in REPAIR_INBOX.glob(f'{REWORK_PREFIX}{NEW_QUEUE}-*.txt'):
        old.unlink()
    source = load_source()
    fault = lambda w: f'毛病：上次写的“{last[w]}”没过：{" ".join(refused[w]).strip()}' if w in refused else '毛病：新词，还没写'   # noqa: E731
    rows = ['|'.join((w, stars(ledger[w]['text']), '旧：（原来没有）', fault(w), f'资料：{source_note(w, source, hook=True) or "无"}')) for w in todo]
    names = write_chunks(NEW_QUEUE, rows, args.chunk)
    print(f'{len(todo)} 个词待写一句话释义' + (f'，写到 {REPAIR_INBOX}：{"、".join(names)}' if names else '。'))
    if waiting:
        print(f'另有 {len(waiting)} 个写好了还没应用，看 gist-progress。')
    if bare := [w for w in missing if w not in ledger]:
        print(f'还有 {len(bare)} 个词连核心释义都没有，先走 pending → check → apply：{"、".join(bare[:20])}')
    if names:
        print(CHUNK_HELP)


def parse_gists(path):
    """word|sentence or word|-   (blank lines and # lines are ignored; "!word note" flags the sense list)"""
    ledger, tiers, entries, problems, warnings, flags = load_ledger(), load_tiers(), {}, [], [], []
    three = Path(path).name.startswith(REWORK_PREFIX)
    for number, raw in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('!'):
            flags.append(line[1:].strip())
            continue
        word, _, text = line.partition('|')
        word, text, hook = word.strip(), text.strip(), None
        if three and text != HIDE:      # word|hook|sentence (GIST-REWORK.md §6); the hook is checked, never shown
            hook, bar, text = (part.strip() for part in text.partition('|'))
            if not bar:
                problems.append(f'{word}：应写成“词|抓手|一句话”')
                continue
        if '|' not in line or not text or text == '?':
            problems.append(f'第 {number} 行：{word} 还没有写一句话释义')
        elif word in entries:
            problems.append(f'{word}：重复出现')
        elif word not in ledger:
            problems.append(f'{word}：不在核心释义台账里')
        elif text != HIDE and (len(text) > GIST_MAX or not re.search(r'[\u4e00-\u9fff]', text) or '|' in text):
            problems.append(f'{word}：应是一句中文，最多 {GIST_MAX} 字（现在 {len(text)} 字）')
        else:
            entries[word] = text
            info = tiers.get(word, {})
            found = gist_problems(word, text, ledger[word]['text'], tier_of(word, tiers))
            found += hook_problems(word, hook, text, ledger[word]['text'], info.get('multi')) if hook is not None else []
            for problem in found:
                (warnings if problem.startswith('提示') else problems).append(f'{word}：{problem}')
    if flags:
        REPAIR_INBOX.mkdir(parents=True, exist_ok=True)
        with (INBOX / 'core-flags.txt').open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(''.join(f'{flag}\t（{Path(path).name}）\n' for flag in flags))
    return entries, problems, warnings


def unknown_english(text, word):
    """English words in a gist that neither dictionary knows (catches invented synonyms)."""
    found = []
    for token in re.findall(r"[A-Za-z][A-Za-z'-]+", text):
        token = token.lower()
        if token in word.split() or token in ('sb', 'sth', 'do', 'doing'):
            continue
        if not app.lookup(token).get('found') and not app.learner_entry(token):
            found.append(token)
    return found


def cmd_gist_check(args):
    if args.calibrate:
        return gist_calibrate()
    entries, problems, warnings = parse_gists(args.file)
    for word, text in entries.items():
        unknown = unknown_english(text, word) if text != HIDE else []
        if unknown:
            print(f'提示 {word}：词库里没有 {unknown}，请核对')
    print('\n'.join(warnings))
    if Path(args.file).name.startswith(REWORK_PREFIX):
        problems += check_rework(args.file, entries, args.chunk)
    problems += gist_stats(entries)
    print('\n'.join(problems) if problems else f'通过：{len(entries)} 条。')
    if problems:
        raise SystemExit(1)


def gist_stats(entries):
    """Numbers for the report, five random lines to read against the rubric, and the drift alarm."""
    import random, statistics
    if not entries:
        return []
    tiers = load_tiers()
    written = [t for t in entries.values() if t != HIDE]
    hidden = len(entries) - len(written)
    median = statistics.median(len(t) for t in written) if written else 0
    print(f'统计：{len(entries)} 条，中位 {median:.0f} 字，隐藏 {hidden} 条（{hidden * 100 // len(entries)}%）')
    for word in random.sample(sorted(entries), min(5, len(entries))):
        print(f'  抽样 {word}|{entries[word]}')
    found = []
    full = [w for w in entries if tier_of(w, tiers) in FULL_TIERS]
    if len(full) >= 20:
        lengths = [len(entries[w]) for w in full if entries[w] != HIDE]
        if lengths and statistics.median(lengths) < DRIFT_MEDIAN:
            found.append(f'漂移报警：完整标准的词中位只有 {statistics.median(lengths):.0f} 字（基线 45，下限 {DRIFT_MEDIAN}）。重读 GIST-REPAIR.md §2 再写。')
        if sum(entries[w] == HIDE for w in full if tier_of(w, tiers) == 'B') > 0.05 * len(full):
            found.append('B 层隐藏超过 5%')
    return found


def cmd_gist_apply(args):
    entries, problems, _ = parse_gists(args.file)
    if problems:
        print('\n'.join(problems))
        raise SystemExit('没有通过检查，没有应用。')
    if not Path(args.file).name.startswith(REWORK_PREFIX):
        raise SystemExit(f'批次文件名要以 {REWORK_PREFIX} 开头、每行写“词|抓手|一句话”，并且先送审。没有应用。')
    batch = args.batch or Path(args.file).stem
    gists, verdicts = load_gists(), load_verdicts()        # only wordings an independent reviewer passed
    held = [w for w, t in entries.items() if t != HIDE and (verdict_of(w, t, verdicts) or ('',))[0] != 'P']
    entries = {w: t for w, t in entries.items() if w not in held}
    print(f'没有合格判定，不应用 {len(held)} 条：{held}' if held else '全部有合格判定。')
    if not entries:
        return
    replaced = sum(word in gists for word in entries)
    gists.update({word:{'text':text, 'batch':batch} for word, text in entries.items()})
    save_gists(gists)
    log(f'- {datetime.now():%Y-%m-%d} 一句话 `{batch}`：{len(entries)} 条（替换 {replaced}）')
    print(f'一句话释义更新 {len(entries)} 条（替换 {replaced}），共 {len(gists)} 条。重启或重新打包后生效。')


# ------------------------------------------------------------------ gist quality gates (definitions/GIST-REPAIR.md)
# A gist must tell the reader something the sense list does not: its core picture, the
# difference from the everyday synonym, how the senses grow from one core. These gates
# measure that with Chinese character pairs (bigrams): how many of the gist's pairs are
# new compared with the sense list, and what share of them merely repeat it. They were
# calibrated on the first rounds of gists (round 1: 98% pass; round 4 onwards: about 0%).

TIERS_FILE = DEFS / 'gist-tiers.json'
REPAIR_INBOX = INBOX / 'gist-repair'
HIDE = '-'   # a gist of "-" means: this word needs none, show nothing
HAN = re.compile(r'[\u4e00-\u9fff]')
TIER_RULES = {   # minimum length, minimum new bigrams, maximum repeated share, may hide with "-"
    'A': (25, 10, 0.6, False), 'B': (25, 10, 0.6, False), 'C': (18, 6, 0.6, True),
    'D': (22, 10, 0.6, True), 'E': (15, 5, 0.7, True), 'P1': (15, 5, 0.7, True), 'P2': (15, 5, 0.7, True),
}
FULL_TIERS = ('A', 'B', 'D')
DRIFT_MEDIAN = 35          # median length below this in a full-standard chunk means the style is drifting


def bigrams(text):
    plain = ''.join(HAN.findall(re.sub(r'（[^）]*）|\([^)]*\)', '', text)))
    return {plain[i:i + 2] for i in range(len(plain) - 1)}


def gist_measure(text, senses):
    mine, theirs = bigrams(text), bigrams(senses.replace(MARK, ''))
    return len(mine - theirs), (len(mine & theirs) / len(mine) if mine else 1.0)


def load_tiers():
    return json.loads(TIERS_FILE.read_text(encoding='utf-8')) if TIERS_FILE.exists() else {}


def tier_of(word, tiers):
    return tiers.get(word, {}).get('tier') or ('P1' if ' ' in word else 'B')


def gist_problems(word, text, senses, tier):
    """Why this gist falls short of its tier's standard (empty list = it passes)."""
    shortest, fresh, repeated, may_hide = TIER_RULES[tier]
    if text == HIDE:
        return [] if may_hide else [f'{tier} 层的词不能隐藏，要按完整标准写']
    found = []
    new, share = gist_measure(text, senses)
    if len(text) < shortest:
        found.append(f'太短（{len(text)} 字，{tier} 层至少 {shortest}）')
    if new < fresh:
        found.append(f'新内容太少（{new} 组新字，至少 {fresh}）——别复述释义列表')
    if share > repeated:
        found.append(f'和释义列表重合 {share:.0%}（最多 {repeated:.0%}）')
    if FILLER.search(text):
        found.append('“同一个来源”是套话，读者看不懂')
    return found


def build_tiers():
    """Tier and multi-etymology flag for every ledger word -> definitions/gist-tiers.json."""
    import csv, sqlite3
    ledger, gists, old = load_ledger(), load_gists(), load_tiers()
    collected = {w for w, e in gists.items() if 'collection' in e['batch']} | {w for w, e in old.items() if e.get('tier') == 'A'}
    tagged = set()
    with (ROOT / 'data' / 'ecdict.csv').open(encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            if row['tag'].strip() or row['collins'] not in ('', '0') or row['oxford'] == '1':
                tagged.add(row['word'].lower())
    learner = sqlite3.connect(app.data_file('learner.sqlite3'))
    in_learner = {word for word, in learner.execute('SELECT word FROM entries') if word in ledger}
    learner.close()
    multi = {w for w, item in load_source().items() if is_multi(item)}
    tiers = {}
    for word, entry in ledger.items():
        rank, senses = app.frequency_rank(word), len(entry['text'].splitlines())
        if word in collected:
            tier = 'A'
        elif ' ' in word:
            tier = 'P1' if word in in_learner or word in tagged else 'P2'
        elif word in tagged or rank <= 15000:
            tier = 'B' if senses > 1 or rank <= 8000 else 'C'
        else:
            tier = 'D' if senses > 1 else 'E'
        tiers[word] = {'tier': tier, 'rank': rank} | ({'multi': 1} if word in multi else {})
    save_tiers(tiers)
    return tiers


def save_tiers(tiers):
    TIERS_FILE.write_text(json.dumps(dict(sorted(tiers.items())), ensure_ascii=False, separators=(',', ':')).replace('},"', '},\n"') + '\n',
                          encoding='utf-8', newline='\n')


TIER_CARDS = {
'full': """# 一句话释义（{tier} 层，完整标准）。标准全文：definitions/GIST-REPAIR.md §2。每行写成“词|一句话”，25–70 字（上限 90）。
# 四项至少做到两项：①核心画面（这个词到底在描绘什么）②和最常用近义词的区别（比 X 更…／只说…用 X）
# ③多义词各义项怎样从同一个核心引申出来；带 ⚑多源 的必须说明是几个来源，不硬凑 ④明显的语体、感情色彩。
# 不复述释义列表（门槛会拦）；词源没把握就写用法画面，不编词源、不编比喻；不写例句和发音。
# 发现释义列表缺常用义或有错：另起一行“!词 问题”。
# 好例 parching|热得把水分都烤干——重点在“干”：烈日、热风把土地晒裂，把人烤得口干舌燥；只说温度高用 hot。
# 好例 oblige|词根意思是“捆住”：被法律、规矩或情理捆住，就是不得不（be obliged to）；你帮了别人，对方就欠你人情，所以也指帮忙、成全。
# 坏例 befriend|与……交朋友。 →应写：主动去和人交朋友，尤其是向孤单、落难、陌生的人伸出手；比 make friends with 更有“我先示好”的意味。
# 坏例 bunt|短打触击。 →应写：棒球里不挥大棒，只把球棒横着轻轻一碰，让球滚不远——掩护跑垒的牺牲打；也指用头、角轻顶。
""",
'C': """# 一句话释义（C 层，常用单义词，简版）。标准全文：definitions/GIST-REPAIR.md §2。每行“词|一句话”，18–50 字。
# 至少做到一项：和最常用近义词的区别（比 X 更…／只说…用 X）、核心画面、易混词（X 是…）。不复述释义列表。
# 常用词原则上不写 -。词源没把握不写。发现释义有错：另起一行“!词 问题”。
# 好例 tryst|恋人之间秘密的幽会；比 date 更有偷偷摸摸、浪漫的味道。
# 好例 grove|一小片树林，常指整齐种植的果树林（an olive grove）；比 forest 小得多。
# 坏例 befriend|与……交朋友。（复述，门槛会拦）
""",
'E': """# 一句话释义（E 层，低频单义词）。标准全文：definitions/GIST-REPAIR.md §2。每行“词|一句话”，15–45 字，或“词|-”表示不需要。
# 词根词缀能把意思讲通就做词形拆解；有鲜明画面就写画面；有常用近义词可比就比。都没有、写了只能复述释义的，写 -。
# 拆解必须准确，没把握就写 -。发现释义有错：另起一行“!词 问题”。
# 好例 endocrinologist|endo- 内 + crine 分泌 + -logist 专家：看激素、甲状腺、糖尿病这类“体内分泌”问题的医生。
# 好例 appendectomy|appendix 阑尾 + -ectomy 切除：割阑尾的手术。
# 坏例 bunt|短打触击。（复述，应写 - 或讲清画面）
""",
'P': """# 一句话释义（短语）。标准全文：definitions/GIST-REPAIR.md §2。每行“词|一句话”，15–50 字，或“词|-”表示不需要。
# 习语：先讲字面画面，再讲怎么引申成现在的意思；短语动词：讲小品词带来的方向感（up 完成、off 离开…）或和单个动词的区别。
# 字面就能看懂、写了只能复述释义的（a band of, a bit of），写 -。不复述释义列表。发现释义有错：另起一行“!词 问题”。
# 好例 a blessing in disguise|字面是“乔装打扮的福气”：一开始看着是倒霉事，后来才发现反倒是好事。
# 好例 pull through|像被一把拉过难关：重病、危机中挺过来；比 recover 更强调熬过最危险的时刻。
# 坏例 a band of|一群。（应写 -）
""",
}


def tier_card(tier):
    return TIER_CARDS['full'].format(tier=tier) if tier in FULL_TIERS else TIER_CARDS['P' if tier.startswith('P') else tier]


def needs_repair(word, gists, ledger, tiers):
    entry = gists.get(word)
    if not entry:
        return True
    if entry['text'] == HIDE:
        return entry['batch'].startswith('cleanup')   # hidden by the script, not judged by a writer yet
    return bool(gist_problems(word, entry['text'], ledger[word]['text'], tier_of(word, tiers)))


def cmd_gist_repair(args):
    """Chunk files of words whose gist misses its tier's standard, most frequent first."""
    if args.failed:
        return failed_chunks(args)
    ledger, gists = load_ledger(), load_gists()
    tiers = build_tiers() if args.rebuild_tiers or not TIERS_FILE.exists() else load_tiers()
    if args.cleanup:
        return gist_cleanup(ledger, gists, tiers)
    wanted = [t for t in args.tier.split(',')]
    prefix = 'repair'
    if args.list:   # acceptance rework: words listed in a file ('#' comments, 'word|note'), until a rework- batch covers them
        prefix = 'rework'
        listed = {l.split('|')[0].strip() for l in Path(args.list).read_text(encoding='utf-8').splitlines()
                  if l.strip() and not l.startswith('#')}
        todo = sorted((w for w in listed if w in ledger and tier_of(w, tiers) in wanted
                       and not gists.get(w, {}).get('batch', '').startswith('rework-')),
                      key=lambda w: (tiers.get(w, {}).get('rank', 10 ** 7), w))
    else:
        hidden = lambda w: args.visible and gists.get(w, {}).get('text') == HIDE   # noqa: E731
        todo = sorted((w for w in ledger if tier_of(w, tiers) in wanted and not hidden(w) and needs_repair(w, gists, ledger, tiers)),
                      key=lambda w: (tiers.get(w, {}).get('rank', 10 ** 7), w))
    total = len(todo)
    if args.count == 0:   # --count 0: only report how many are left, leave the inbox alone
        print(f'{args.tier} 层待修 {total} 条（只统计，没有写块文件）。')
        return
    todo = todo[:args.count]
    REPAIR_INBOX.mkdir(parents=True, exist_ok=True)
    for old in REPAIR_INBOX.glob(f'{args.tier.replace(",", "+")}-*.txt'):
        old.unlink()
    start = len(list((DEFS / 'gist-batches').glob(f'{prefix}-{args.tier.replace(",", "+")}-*.txt'))) + 1
    for part, first in enumerate(range(0, len(todo), args.chunk), start):
        chunk = todo[first:first + args.chunk]
        lines = [tier_card(tier_of(chunk[0], tiers))]
        for w in chunk:
            senses = ' ｜ '.join(l.replace(MARK, '') for l in ledger[w]['text'].splitlines())
            senses = senses if len(senses) <= 80 else senses[:79] + '…'
            lines.append(f"{w}|{senses}" + ('|⚑多源' if tiers.get(w, {}).get('multi') else ''))
        (REPAIR_INBOX / f'{args.tier.replace(",", "+")}-{part:03d}.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'{args.tier} 层待修 {total} 条；写出 {len(todo)} 条到 {REPAIR_INBOX}（每块 {args.chunk}，编号从 {start:03d} 起）。')
    print(f'读块文件时连文件头一起读；写到 definitions/gist-batches/{prefix}-<层>-<编号>.txt，再 gist-check、gist-apply。')


REVIEW_CARD = """# 独立审查：一句话释义。你没有参与写作，只按下面的评分表判断，不按个人风格偏好改。标准全文：definitions/GIST-REPAIR.md §2。
# 用户要的：读完这一句，能分清这个词什么时候用、各义项是怎么来的、记得住。释义列表本身不评。
# 每行“层|词|一句话|释义列表”。每条按 5 项打 0/1：①不是复述释义列表 ②有核心画面或引申链 ③近义词、易混词对比恰当且正确
# ④事实正确（词源、用法、语体；凭故事得名的说法没加“据说”算错，拿不准就判 0 并写明）⑤读完能判断什么时候该用。
# 合格：A/B/D 层 ①④ 必须是 1，②③⑤ 至少两项是 1；C/E/P1/P2 层 ①④ 必须是 1，再加任意一项。
# 多义词（释义列表里有 ｜ 分隔的几项）只把义项列一遍、不讲怎么引申的，② 判 0。
# “-”表示隐藏：这个词其实有值得讲的画面、引申或易混点（如字面看不懂的习语），判不合格，理由写“不该隐藏”。
# 输出：只列不合格的，每行“词|不合格的项目编号|一句话理由”；最后按层写“层 不合格 X / 共 Y”。
"""


def cmd_gist_sample(args):
    """Review file for an independent reviewer: random gists per tier, or every entry of a written batch."""
    ledger, gists, tiers = load_ledger(), load_gists(), load_tiers()
    if args.batch_file:
        words = [l.split('|')[0] for l in Path(args.batch_file).read_text(encoding='utf-8').splitlines() if '|' in l and not l.startswith(('#', '!'))]
        rows = [w for w in words if w in gists and w in ledger]
        name = Path(args.batch_file).stem
    else:
        rng, rows = random.Random(args.seed), []
        for tier in args.tier.split(','):
            pool = sorted(w for w, e in gists.items() if w in ledger and tier_of(w, tiers) == tier
                          and (args.with_hidden or e['text'] != HIDE) and e['batch'].startswith(args.prefix))
            rows += rng.sample(pool, min(args.count, len(pool)))
        name = f'sample-{datetime.now():%Y-%m-%d}-s{args.seed}'
    lines = [REVIEW_CARD]
    for w in rows:
        senses = ' ｜ '.join(l.replace(MARK, '') for l in ledger[w]['text'].splitlines())
        lines.append(f"{tier_of(w, tiers)}|{w}|{gists[w]['text']}|{senses}")
    out = INBOX / 'review' / f'{name}.txt'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'写出 {len(rows)} 条到 {out}。交给独立审查者时只给这个文件，不给写作上下文。')


def gist_cleanup(ledger, gists, tiers):
    """Hide gists in tiers E and P2 that only repeat the sense list (no AI involved)."""
    batch = f'cleanup-{datetime.now():%Y-%m-%d}'
    hidden = 0
    for word, entry in gists.items():
        if tier_of(word, tiers) in ('E', 'P2') and entry['text'] != HIDE and word in ledger:
            new, share = gist_measure(entry['text'], ledger[word]['text'])
            if share >= 0.8 and new < 4:
                gists[word] = {'text': HIDE, 'batch': batch}
                hidden += 1
    save_gists(gists)
    log(f'- {datetime.now():%Y-%m-%d} 一句话清理 `{batch}`：E 层和 P2 层只复述释义的 {hidden} 条改为隐藏')
    print(f'隐藏了 {hidden} 条只复述释义的一句话释义（E 层、P2 层）。')


def save_gists(gists):
    temporary = GIST.with_suffix('.json.tmp')
    try:
        temporary.write_text(json.dumps(dict(sorted(gists.items())), ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')
        temporary.replace(GIST)
    finally:
        temporary.unlink(missing_ok=True)


def gist_calibrate():
    ledger, gists, tiers = load_ledger(), load_gists(), load_tiers()
    from collections import defaultdict
    rounds = defaultdict(lambda: [0, 0])
    for word, entry in gists.items():
        if ' ' in word or entry['text'] == HIDE or word not in ledger:
            continue
        m = re.search(r'round-(\d+)', entry['batch'])
        key = 'r1' if 'collection' in entry['batch'] else (f"r{min(int(m[1]), 9)}" if m else entry['batch'].rsplit('-', 1)[0])
        ok = not gist_problems(word, entry['text'], ledger[word]['text'], tier_of(word, tiers))
        rounds[key][0] += ok
        rounds[key][1] += 1
    for key, (ok, total) in sorted(rounds.items()):
        print(f'{key}: {ok}/{total} 通过（{ok * 100 // total}%）')


# ------------------------------------------------------------------ screening and rework (definitions/GIST-REWORK.md)
# Review and writing are separate: independent reviewers judge numbered files that contain hidden
# control entries with known answers; only a text whose exact wording passed is applied, and
# progress is computed from those verdicts, never claimed by the writer. The rules shown to the
# reviewer and the writer are cut from GIST-REWORK.md (<!-- 卡:名字 --> marks), so they cannot drift.

PLAN = DEFS / 'GIST-REWORK.md'
REWORK = DEFS / 'rework'
CONTROLS = REWORK / 'controls.txt'
QUEUES = REWORK / 'queues.tsv'
HARD = REWORK / 'hard.txt'
VERDICTS = DEFS / 'gist-review.tsv'
BATCHES = DEFS / 'gist-batches'
SOURCE = INBOX / 'source.json'
REVIEW_INBOX = INBOX / 'review'
ARCHIVE = ROOT / 'downloads' / 'open-dictionary-v2' / 'distribution.jsonl.gz'

FULL_QUEUES = ('Q1', 'Q2', 'Q3', 'Q4', 'Q5')
SAMPLE_QUEUES = ('Q6C', 'Q6D', 'Q6E', 'Q6P1', 'Q6P2')
NEW_QUEUE = 'QN'     # words added after the queues were frozen; every one is reviewed, under the rules of Q1
GATE_SIZE, GATE_FAILURES = 303, 4     # 303 read, at most 4 confirmed failures: 95% sure that fewer than 3% are bad
CODES = ('P', 'F', 'R', 'L', 'W', 'N')
FACT_OK, WRITE, SKIP = '事实可', '要写', '不写'
CONTRAST = re.compile(r'比 ?[A-Za-z]|比喻|像|不同于|区别|别和|不是|相对|相反|英式叫|美式叫|英国叫|美国叫|据说|源自|来自|词根|拉丁|希腊|法语|字面|\+|—')
ORIGIN_CLAIM = re.compile('词根|拉丁|希腊|法语|意大利语|西班牙语|德语|荷兰语|古英语|阿拉伯|梵语|北欧语|来自|源自|原指|本义|得名|命名|据说')
FILLER = re.compile(r'^同一个来源')
TWO_SOURCES = re.compile(r'[两几三四]个(不同的)?来源|两回事|[三几]回事|另有来源|另一个?来源|来源不同|来源各不相同')
REWORK_PREFIX = 'rework2-'
SECOND = 'mix-'    # second reviews; the reviewer sees the file name, so it must not give that away
HOOKS = ('核', '源', '比', '拆', '画')


def plan_card(name):
    text = PLAN.read_text(encoding='utf-8')
    found = re.search(rf'<!-- 卡:{name} -->\n(.*?)<!-- /卡:{name} -->', text, re.S)
    if not found:
        raise SystemExit(f'{PLAN.name} 里找不到“卡:{name}”的标记。')
    return found[1].replace('\\|', '|').strip()


def text_hash(text):
    return hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]


def stars(text):
    """The complete sense list on one line; ★ marks the common senses."""
    return '｜'.join(l.replace(MARK, '★') for l in text.splitlines())


# --- etymology source

def build_source():
    ledger, found = load_ledger(), {}
    with gzip.open(ARCHIVE, 'rt', encoding='utf-8') as handle:
        for line in handle:
            entry = json.loads(line)
            word = entry['normalized_headword'].lower()
            if word not in ledger:
                continue
            item = found.setdefault(word, {'ety': [], 'note': [], 'hook': [], 'groups': []})
            item['ety'] += [{'id': e['etymology_id'], 'pos': e['pos_members'], 'text': e['text']} for e in entry['etymologies']]
            item['note'] += [entry['etymology_note']] if entry.get('etymology_note') else []
            item['hook'] += [entry['memory_hook']] if entry.get('memory_hook') else []
            item['groups'] += [{'id': g['etymology_id'], 'proper': bool(g['proper_name']), 'priority': [m['priority'] for m in g['meanings']]}
                               for g in entry['pos_groups']]
    return found


def load_source():
    if not SOURCE.exists():
        raise SystemExit('还没有词源资料，先运行 python scripts/definitions.py gist-source --build')
    return json.loads(SOURCE.read_text(encoding='utf-8'))


def live_sources(item):
    """Etymologies with text behind an everyday, non-name sense."""
    everyday = {g['id'] for g in item['groups'] if not g['proper'] and {'core', 'common'} & set(g['priority'])}
    return [e for e in item['ety'] if e['text'] and e['id'] in everyday]


def is_multi(item):
    return len({e['id'] for e in live_sources(item)}) > 1


def source_note(word, source, hook=False, limit=160, most=4):
    item = source.get(word)
    if not item:
        return ''
    flat = lambda t: re.sub(r'\s+', ' ', t).replace('|', '/').strip()   # noqa: E731
    live = live_sources(item)
    ordered = (live + [e for e in item['ety'] if e['text'] and e not in live])[:most]
    parts = ['⚑多个来源'] if is_multi(item) else []
    parts += [f'词源{i}：{flat(e["text"])[:limit]}' for i, e in enumerate(ordered, 1)]
    parts += [f'说明：{flat(t)}' for t in item['note']]
    parts += [f'联想：{flat(t)}' for t in item['hook']] if hook else []
    return '；'.join(parts)


def cmd_gist_source(args):
    if args.build:
        source = build_source()
        SOURCE.parent.mkdir(parents=True, exist_ok=True)
        SOURCE.write_text(json.dumps(source, ensure_ascii=False, separators=(',', ':')), encoding='utf-8', newline='\n')
        tiers = load_tiers()
        for word, info in tiers.items():
            info.pop('multi', None)
            if word in source and is_multi(source[word]):
                info['multi'] = 1
        save_tiers(tiers)
        flagged = Counter(tier_of(w, tiers) for w, i in tiers.items() if i.get('multi'))
        print(f'词源资料 {len(source)} 个词，其中 {sum(any(e["text"] for e in i["ety"]) for i in source.values())} 个有词源原文。'
              f'⚑ 多个来源 {sum(flagged.values())}：{dict(flagged.most_common())}')
    for word in args.words:
        print(f'{word}：{source_note(word, load_source(), hook=True, limit=2000, most=20) or "没有收录"}')


# --- queues, verdicts, state

def cmd_gist_queues(args):
    if not args.freeze:
        print('\n'.join(f'{q} {n}' for q, n in sorted(Counter(q for q, _ in load_queues().values()).items())))
        return
    if QUEUES.exists():
        raise SystemExit(f'{QUEUES} 已经冻结过，不重算。')
    ledger, gists, tiers = load_ledger(), load_gists(), load_tiers()
    queues = {}
    for word, entry in gists.items():
        tier, many = tier_of(word, tiers), len(ledger[word]['text'].splitlines()) > 1
        if entry['text'] == HIDE:
            queue = 'Q4'
        elif tier == 'C':
            queue = 'Q6C' if CONTRAST.search(re.sub(r'（[^）]*）', '', entry['text'])) else 'Q5'
        elif tier == 'P1':
            queue = 'Q2' if many else 'Q6P1'
        else:
            queue = {'A': 'Q1', 'B': 'Q3'}.get(tier, f'Q6{tier}')
        queues.setdefault(queue, []).append(word)
    lines = ['# 词\t队列\t顺序（2026-12-22 冻结，不重算；见 GIST-REWORK.md §5）']
    for queue in sorted(queues):
        words = sorted(queues[queue], key=lambda w: (tiers.get(w, {}).get('rank', 10 ** 7), w))
        lines += [f'{w}\t{queue}\t{i}' for i, w in enumerate(words, 1)]
        print(f'{queue} {len(words)}')
    REWORK.mkdir(parents=True, exist_ok=True)
    QUEUES.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'合计 {len(lines) - 1}，写入 {QUEUES}')


def load_queues():
    """word -> (queue, position)"""
    if not QUEUES.exists():
        raise SystemExit('队列还没有冻结，先运行 python scripts/definitions.py gist-queues --freeze')
    rows = (l.split('\t') for l in QUEUES.read_text(encoding='utf-8').splitlines() if l and not l.startswith('#'))
    found = {word: (queue, int(order)) for word, queue, order in rows}
    late = {w for w in load_gists() if w not in found} | {w for path in rework_batches() for w, _, _ in batch_rows(path) if w not in found}
    return found | {word: (NEW_QUEUE, order) for order, word in enumerate(sorted(late), 1)}


def load_verdicts():
    """(word, hash) -> [(code, reason, review file)] in the order they were given; the last one counts.

    The word controls of the triage are hidden entries themselves, and too few to leave ten for a file that
    also asks about them. Their answers are settled, so they count as verdicts and are never sent out."""
    found = {(c['word'], text_hash(HIDE)): [(WRITE if c['answer'] == 'Y' else SKIP, '答案已定', CONTROLS.name)]
             for c in load_controls()['分拣-单词']} if CONTROLS.exists() else {}
    if VERDICTS.exists():
        for line in VERDICTS.read_text(encoding='utf-8').splitlines():
            if line and not line.startswith('#'):
                word, mark, code, reason, name, _ = line.split('\t')
                found.setdefault((word, mark), []).append((code, reason, name))
    return found


def verdict_of(word, text, verdicts):
    """The last full verdict on this exact wording: (code, reason) or None. A facts-only pass is not a full verdict."""
    given = [v for v in verdicts.get((word, text_hash(text)), []) if v[0] != FACT_OK]
    return given[-1][:2] if given else None


def load_hard():
    return {l.split('|')[0] for l in HARD.read_text(encoding='utf-8').splitlines() if l and not l.startswith('#')} if HARD.exists() else set()


def state_of(word, gists, verdicts, hard):
    entry = gists[word]
    if entry['text'] == HIDE and entry['batch'].startswith(REWORK_PREFIX):
        return '合格'
    verdict = verdict_of(word, entry['text'], verdicts)
    if verdict and verdict[0] in ('P', SKIP):
        return '合格'
    return '难词' if word in hard else '待重写' if verdict else '未审'


def rework_batches():
    return sorted(p for p in BATCHES.glob(f'{REWORK_PREFIX}*.txt') if not p.name.endswith('.dispute.txt'))


def batch_rows(path):
    """(word, hook, sentence) for each entry line of a rework batch."""
    for raw in Path(path).read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if line and not line.startswith(('#', '!')) and '|' in line:
            fields = [f.strip() for f in line.split('|', 2)]
            yield (fields[0], fields[1], fields[2]) if len(fields) == 3 else (fields[0], '', fields[1])


def open_rewrites(gists, verdicts):
    """Written but not settled: {batch name: {'review': [...], 'apply': [...]}}. Texts that failed do not count."""
    found, newest = {}, {}
    for path in rework_batches():
        for word, _, text in batch_rows(path):
            newest[word] = (path, text)
    for word, (path, text) in newest.items():
        settled = word in gists and text == gists[word]['text'] and (text != HIDE or gists[word]['batch'].startswith(REWORK_PREFIX))
        if settled:
            continue
        verdict = verdict_of(word, text, verdicts)
        step = 'apply' if text == HIDE or (verdict and verdict[0] == 'P') else None if verdict else 'review'
        if step:
            found.setdefault(path.stem, {'review': [], 'apply': []})[step].append(word)
    return found


def open_reviews():
    """Review files that were written but whose verdicts are not in yet: [(name, key)]"""
    folder = REVIEW_INBOX / 'keys'
    keys = [(p.name[:-len('.key.json')], json.loads(p.read_text(encoding='utf-8'))) for p in sorted(folder.glob('*.key.json'))] if folder.exists() else []
    return [(name, key) for name, key in keys if not key['done']]


# --- review files

def load_controls():
    section, found = '', {'审查': [], '分拣': [], '分拣-单词': []}
    for line in CONTROLS.read_text(encoding='utf-8').splitlines():
        if line.startswith('#') or not line.strip():
            continue
        if line.startswith('['):
            section = line.strip('[]')
            continue
        fields = line.split('|')
        found[section].append({'answer': fields[0], 'word': fields[1], 'text': fields[2], 'senses': fields[3]} if section == '审查'
                              else {'answer': fields[0], 'word': fields[1], 'text': HIDE, 'senses': fields[2]})
    return found


def draw_controls(rows, kind, rng):
    """Known answers to mix in: phrases into phrase files, words into word files, never a word already in the file."""
    taken, phrases = {r['word'] for r in rows}, sum(' ' in r['word'] for r in rows) * 2 > len(rows)
    if kind == 'triage':
        pool, bad, good, want = load_controls()['分拣' if phrases else '分拣-单词'], 'Y', 'N', (10, 10)
    else:
        pool, bad, good, want = load_controls()['审查'], ('F' if kind == 'facts' else 'FRLW'), 'P', ((4, 5) if kind == 'facts' else (5, 5))
        if kind == 'facts':
            pool = [c for c in pool if c['answer'] != 'P' or ORIGIN_CLAIM.search(c['text'])]
        else:
            pool = [c for c in pool if (' ' in c['word']) == phrases]
    pool = [c for c in pool if c['word'] not in taken]
    return (rng.sample([c for c in pool if c['answer'] in bad], want[0]) + rng.sample([c for c in pool if c['answer'] in good], want[1]))


REVIEW_FORMAT = """每行：编号|词|一句话|释义列表|资料。
- 释义列表用“｜”隔开，★ = 常用义。释义列表本身不评。
- “资料”摘自词典，只有句子讲到来历、或这个词有多个来源（⚑）时才附；词源是英文原文，每个来源只截取开头一段。

输出：每个编号一行，写“编号 P”，或“编号 代码 理由”（理由 15 字以内）。例如：
12 P
13 L 没讲“升值”怎么来的
每个编号都要有，按顺序写，不写别的内容。"""

FACTS_FORMAT = """这次只查一件事：句子里讲的来历，和资料对得上吗？别的问题（写得好不好、有没有讲全）一律不管。

每行：编号|词|一句话|释义列表|资料。词源是英文原文，每个来源只截取开头一段；⚑ = 词典里有多个来源。

输出：每个编号一行，对得上写“编号 P”，对不上写“编号 F 理由”（理由 15 字以内）。每个编号都要有，不写别的内容。"""

TRIAGE_FORMAT = """只回答一个问题：这一条要不要配一句话讲解？不写讲解。

每行：编号|词|释义列表（★ = 常用义）。

输出：只写“该写”的编号，一行一个；最后一行写“共 N 条”。不写别的内容。"""


def write_review(name, rows, kind, ask_n=False, controls=None):
    """One review file plus its answer key (kept in keys/, never given to the reviewer)."""
    source, ledger = load_source(), load_ledger()
    rng = random.Random(name)
    rows = [{'word': w, 'text': t, 'senses': stars(ledger[w]['text'])} for w, t in rows]
    mixed = rows + (draw_controls(rows, kind, rng) if controls is None else controls)
    rng.shuffle(mixed)
    if kind == 'triage':
        head = TRIAGE_FORMAT + '\n\n' + plan_card('分拣')
    elif kind == 'facts':
        head = FACTS_FORMAT + '\n\n' + re.search(r'\*\*一问.*?(?=\*\*二问)', plan_card('判定'), re.S)[0].strip()
    else:
        rules = plan_card('判定')
        extra = plan_card('加问') if ask_n else ''
        head = '逐条判断下面这些“一句话释义”合不合格。\n\n' + rules.replace('### 每个代码的样子', (extra.replace('只对 Q1（生词本）加一问', '再加一问') + '\n\n' if extra else '') + '### 每个代码的样子') + '\n\n' + REVIEW_FORMAT
    lines = [head, '', '=' * 20]
    for number, row in enumerate(mixed, 1):
        if kind == 'triage':
            lines.append(f"{number}|{row['word']}|{row['senses']}")
            continue
        claim = ORIGIN_CLAIM.search(row['text'])
        note = source_note(row['word'], source) if claim or is_multi(source.get(row['word'], {'ety': [], 'groups': []})) else ''
        lines.append(f"{number}|{row['word']}|{row['text']}|{row['senses']}|{note or ('（词典没有收录来历）' if claim else '')}")
    key = {'kind': kind, 'ask_n': ask_n, 'done': False, 'voids': 0,
           'rows': [{'word': r['word'], 'hash': text_hash(r['text'])} | ({'answer': r['answer']} if 'answer' in r else {}) for r in mixed]}
    (REVIEW_INBOX / 'keys').mkdir(parents=True, exist_ok=True)
    path = REVIEW_INBOX / f'{name}.txt'
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    save_key(name, key)
    print(f'  {path}（{len(mixed)} 条）')


def save_key(name, key):
    (REVIEW_INBOX / 'keys' / f'{name}.key.json').write_text(json.dumps(key, ensure_ascii=False), encoding='utf-8', newline='\n')


def fresh_name(stem):
    """stem-001, stem-002 …, never reusing a name that has a key or a recorded verdict."""
    used = {v[2] for given in load_verdicts().values() for v in given}
    number = 1
    while f'{stem}-{number:03d}' in used or (REVIEW_INBOX / 'keys' / f'{stem}-{number:03d}.key.json').exists():
        number += 1
    return f'{stem}-{number:03d}'


def cmd_gist_review(args):
    if args.exam:
        return write_exam()
    gists, queues, verdicts, hard = load_gists(), load_queues(), load_verdicts(), load_hard()
    waiting = {(r['word'], r['hash']) for _, key in open_reviews() for r in key['rows'] if 'answer' not in r}
    idle = lambda w: (w, text_hash(gists[w]['text'])) not in waiting   # noqa: E731
    in_queue = lambda q: sorted((w for w in queues if queues[w][0] == q and w in gists), key=lambda w: queues[w][1])   # noqa: E731
    kind, size = 'review', 190
    if args.triage:
        kind, size, stem = 'triage', 1000, 'triage'
        rows = [(w, HIDE) for w in in_queue('Q4') if gists[w]['text'] == HIDE and state_of(w, gists, verdicts, hard) == '未审' and idle(w)]
    elif args.queue:
        if args.queue == 'Q4' or args.queue not in FULL_QUEUES + SAMPLE_QUEUES + (NEW_QUEUE,):
            raise SystemExit('--queue 可以是 Q1 Q2 Q3 Q5 Q6C Q6D Q6E Q6P1 Q6P2 QN；Q4 用 --triage。')
        stem = f'again-{args.queue}' if args.again else args.queue
        if args.again:      # a group that missed its final sample is read again, passed or not, once per wording
            read = {key for key, given in verdicts.items() if any(v[2].startswith('again-') for v in given)}
            due = lambda w: (w, text_hash(gists[w]['text'])) not in read   # noqa: E731
        else:
            due = lambda w: state_of(w, gists, verdicts, hard) == '未审'   # noqa: E731
        only = {l.strip() for l in Path(args.words).read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')} if args.words else None
        rows = [(w, gists[w]['text']) for w in in_queue(args.queue) if gists[w]['text'] != HIDE and (only is None or w in only)
                and due(w) and idle(w)]
    elif args.batch_file:
        stem, rows = 'batch', []
        for path in args.batch_file:
            _, problems, _ = parse_gists(path)
            if problems:
                raise SystemExit(f'{path} 没有通过 gist-check，先改好再送审。')
            rows += [(w, t) for w, _, t in batch_rows(path) if t != HIDE and not verdict_of(w, t, verdicts) and (w, text_hash(t)) not in waiting]
        stem = 'batch-' + Path(args.batch_file[0]).stem.removeprefix(REWORK_PREFIX)
    elif args.sample:
        group, _, count = args.sample.partition(':')
        tiers = load_tiers()
        pool = [w for w, e in gists.items() if e['text'] != HIDE and (queues.get(w, ('',))[0] if group.startswith('Q') else tier_of(w, tiers)) == group]
        if args.words:      # what is left of a group after the entries sharing a feature were all read again
            only = {l.strip() for l in Path(args.words).read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')}
            pool = [w for w in pool if w in only]
        if args.unreviewed:
            pool = [w for w in pool if state_of(w, gists, verdicts, hard) == '未审' and idle(w)]
        if not pool:
            raise SystemExit(f'没有叫 {group} 的组，或者已经全审过了。')
        stem = f'sample-{group}-s{args.seed}'
        rows = [(w, gists[w]['text']) for w in random.Random(args.seed).sample(sorted(pool), min(int(count or GATE_SIZE), len(pool)))]
    elif args.dispute:
        path = Path(args.dispute)
        stem = SECOND + path.name.split('.')[0].removeprefix(REWORK_PREFIX)
        batch = path.with_name(path.name.replace('.dispute.txt', '.txt'))
        written = {w: t for w, _, t in batch_rows(batch)} if path.name.endswith('.dispute.txt') and batch.exists() else {}
        words = [l.split('|')[0].strip() for l in path.read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')]
        if written and len(words) > 10:
            raise SystemExit(f'一块最多申诉 10 条，现在 {len(words)} 条。')
        rows = [(w, written.get(w) or gists[w]['text']) for w in words]
        settled = [w for w, t in rows if any(v[2].startswith(SECOND) for v in verdicts.get((w, text_hash(t)), []))]
        if settled:
            raise SystemExit(f'二审已经定了，不能再申诉：{settled}')
    elif args.facts:
        kind, stem, source = 'facts', 'facts', load_source()
        rows = [(w, gists[w]['text']) for q in SAMPLE_QUEUES for w in in_queue(q)
                if ORIGIN_CLAIM.search(gists[w]['text']) and any(e['text'] for e in source.get(w, {'ety': []})['ety'])
                and not verdicts.get((w, text_hash(gists[w]['text']))) and idle(w)]
    else:
        raise SystemExit('说明要审什么：--queue / --triage / --batch-file / --sample / --dispute / --facts / --exam')
    rows = rows[:args.count] if args.count else rows
    if not rows:
        print('没有需要送审的条目。')
        return
    # The extra question for the owner's own words needs its own files; phrases and words are triaged apart.
    asks = lambda w: queues.get(w, ('',))[0] in ('Q1', NEW_QUEUE)   # noqa: E731
    groups = [[r for r in rows if ' ' in r[0]], [r for r in rows if ' ' not in r[0]]] if kind == 'triage' else [[r for r in rows if asks(r[0])], [r for r in rows if not asks(r[0])]]
    print(f'{len(rows)} 条，每个文件交给一个新的审查者（提示词见 GIST-REWORK.md §4.1）：')
    for group in filter(None, groups):
        parts = -(-len(group) // size)            # equal parts, so the last file is not a handful of entries
        for part in range(parts):
            write_review(fresh_name(stem), group[part * len(group) // parts:(part + 1) * len(group) // parts], kind, kind == 'review' and asks(group[0][0]))


def write_exam():
    """Files of known answers only, to test the reviewers before the real work (GIST-REWORK.md §11)."""
    controls, rng = load_controls(), random.Random(20261222)
    bad, good = ([c for c in controls['审查'] if (c['answer'] == 'P') == ok] for ok in (False, True))
    rng.shuffle(bad), rng.shuffle(good)
    for part in range(3):
        write_review(fresh_name('Q0'), [], 'exam', controls=bad[part * 19:(part + 1) * 19] + good[part * 21:(part + 1) * 21])
    for name in ('分拣', '分拣-单词'):
        write_review(fresh_name('triage-Q0'), [], 'triage', controls=controls[name])


# --- verdicts

def read_verdicts(name, key):
    """{number: (code, reason)} from the reviewer's file, plus everything wrong with its form."""
    path, problems, given = REVIEW_INBOX / f'{name}.out.txt', [], {}
    if not path.exists():
        raise SystemExit(f'还没有 {path}')
    lines = [l.strip() for l in path.read_text(encoding='utf-8-sig').splitlines() if l.strip()]
    total = len(key['rows'])
    if key['kind'] == 'triage':
        tail = re.fullmatch(r'共\s*(\d+)\s*条', lines[-1]) if lines else None
        numbers = lines[:-1] if tail else lines
        if not tail or int(tail[1]) != len(numbers):
            problems.append('最后一行的“共 N 条”缺失或对不上')
        for line in numbers:
            if not line.isdigit() or not 1 <= int(line) <= total or int(line) in given:
                problems.append(f'看不懂或重复的编号：{line[:40]}')
            else:
                given[int(line)] = (WRITE, '')
        return {n: given.get(n, (SKIP, '')) for n in range(1, total + 1)}, problems
    codes = ('P', 'F') if key['kind'] == 'facts' else CODES if key['ask_n'] else CODES[:-1]
    for line in lines:
        match = re.fullmatch(r'(\d+)[\s|]+([A-Z])(?:[\s|:：]+(.*))?', line)
        if not match or match[2] not in codes:
            problems.append(f'看不懂的一行：{line[:40]}')
            continue
        number, code, reason = int(match[1]), match[2], (match[3] or '').replace('\t', ' ').strip()
        if not 1 <= number <= total:
            problems.append(f'没有编号 {number}')
        elif number in given:
            problems.append(f'编号 {number} 写了两次')
        elif code == 'L' and not reason:
            problems.append(f'编号 {number}：L 没写缺哪个义项')
        elif code == 'N' and not re.search(r'[A-Za-z]{2}', reason):
            problems.append(f'编号 {number}：N 没写出那个词')
        given[number] = (code, reason)
    missing = [n for n in range(1, total + 1) if n not in given]
    if missing:
        problems.append(f'缺 {len(missing)} 个编号：{missing[:10]}')
    return given, problems


def grade(key, given):
    """How the reviewer did on the known answers: (caught, bad total, wrongly failed, good total, missed)."""
    caught = bad = wrong = good = 0
    missed = []
    for number, row in enumerate(key['rows'], 1):
        if 'answer' not in row:
            continue
        code = given[number][0]
        failed = code == WRITE if key['kind'] == 'triage' else code not in ('P', 'N')
        if row['answer'] in ('P', 'N'):
            good, wrong = good + 1, wrong + failed
        else:
            bad, caught = bad + 1, caught + failed
        if failed == (row['answer'] in ('P', 'N')):
            missed.append(f"{row['word']}（答案 {row['answer']}，判 {' '.join(given[number]).strip()}）")
    return caught, bad, wrong, good, missed


def cmd_gist_verdict(args):
    path = REVIEW_INBOX / 'keys' / f'{args.name}.key.json'
    if not path.exists():
        raise SystemExit(f'没有叫 {args.name} 的审查文件。')
    key = json.loads(path.read_text(encoding='utf-8'))
    if key['done']:
        raise SystemExit(f'{args.name} 已经收过了。')
    given, problems = read_verdicts(args.name, key)
    exam = all('answer' in r for r in key['rows'])
    if not problems:
        caught, bad, wrong, good, missed = grade(key, given)
        need, allow = {'triage': (0.8, 0.2), 'facts': (0.75, 0.2)}.get(key['kind'], (0.8, 0.2))
        if exam:
            facts = [n for n, r in enumerate(key['rows'], 1) if r['answer'] == 'F']
            print(f'试考 {args.name}：不合格的抓到 {caught}/{bad}，合格的误判 {wrong}/{good}'
                  + (f'；F 类抓到 {sum(given[n][0] not in ("P", "N") for n in facts)}/{len(facts)}' if key['kind'] == 'exam' else ''))
            print('\n'.join('  错：' + m for m in missed))
            save_key(args.name, key | {'done': True})
            return
        if caught < need * bad or wrong > allow * good:
            problems.append(f'已知答案的条目：不合格的抓到 {caught}/{bad}，合格的误判 {wrong}/{good}')
            problems += ['  ' + m for m in missed]
    if problems:
        key['voids'] += 1
        out = REVIEW_INBOX / f'{args.name}.out.txt'
        out.replace(REVIEW_INBOX / f'{args.name}.void{key["voids"]}.txt')
        save_key(args.name, key)
        print('\n'.join(problems[:20]))
        raise SystemExit(f'作废第 {key["voids"]} 次，没有记录。' + ('同一个文件作废 3 次：停下，见 GIST-REWORK.md §9。' if key['voids'] >= 3 else '换一个新的审查者重审。'))
    today, lines, codes = f'{datetime.now():%Y-%m-%d}', [], Counter()
    for number, row in enumerate(key['rows'], 1):
        if 'answer' in row:
            continue
        code, reason = given[number]
        code = FACT_OK if key['kind'] == 'facts' and code == 'P' else code
        codes[code] += 1
        lines.append('\t'.join((row['word'], row['hash'], code, reason, args.name, today)))
    if not VERDICTS.exists():
        VERDICTS.write_text('# 词\t文字哈希\t代码\t理由\t审查文件\t日期（只由 gist-verdict 追加，不手改）\n', encoding='utf-8', newline='\n')
    with VERDICTS.open('a', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines) + '\n')
    save_key(args.name, key | {'done': True})
    fine = codes['P'] + codes[FACT_OK] + codes[SKIP]
    print(f'收下 {args.name}：{len(lines)} 条，合格 {fine}（{fine * 100 // len(lines)}%），其余 {dict((codes - Counter({c: codes[c] for c in ("P", FACT_OK, SKIP)})).most_common())}；'
          f'已知答案抓到 {caught}/{bad}、误判 {wrong}/{good}，作废过 {key["voids"]} 次')
    failed = [r['word'] for n, r in enumerate(key['rows'], 1) if 'answer' not in r and given[n][0] not in ('P', SKIP)]
    if args.name.startswith('sample-') and failed:
        second = REVIEW_INBOX / f'{args.name}.fails.txt'
        second.write_text('\n'.join(failed) + '\n', encoding='utf-8', newline='\n')
        print(f'不合格的要二审：gist-review --dispute {second}')
    note_hard_words()


def note_hard_words():
    """Three different rewrites refused -> definitions/rework/hard.txt, and the queue stops offering the word."""
    refused, hard = {}, load_hard()
    for (word, _), given in load_verdicts().items():
        if any(v[2].startswith('batch-') for v in given) and given[-1][0] not in ('P', FACT_OK):
            refused.setdefault(word, []).append(f'{given[-1][0]} {given[-1][1]}'.strip())
    new = {w: r for w, r in refused.items() if len(r) >= 3 and w not in hard}
    if new:
        if not HARD.exists():
            HARD.write_text('# 重写三次都没过审的词：词|每次的理由。留给 owner 或最高强度处理。\n', encoding='utf-8', newline='\n')
        with HARD.open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(''.join(f'{w}|{"；".join(r)}\n' for w, r in new.items()))
        print(f'记入难词：{sorted(new)}')


# --- progress

def gate_of(group, verdicts):
    """Sampling gate of one group, by its newest sample: (read, awaiting second review, confirmed failures)."""
    recorded = VERDICTS.read_text(encoding='utf-8') if VERDICTS.exists() else ''
    names = re.findall(rf'\t(sample-{group}-s\d+)-\d+\t', recorded)
    read = waiting = confirmed = 0
    for given in verdicts.values():
        index = next((i for i, v in enumerate(given) if names and v[2].rsplit('-', 1)[0] == names[-1]), None)
        if index is None:
            continue
        read += 1
        if given[index][0] != 'P':
            second = [v[0] for v in given if v[2].startswith(SECOND)]      # a wording settled in an earlier sample is not disputed again
            waiting += not second
            confirmed += bool(second) and second[-1] != 'P'
    return read, waiting, confirmed


def cmd_gist_progress(args):
    gists, queues, verdicts, hard = load_gists(), load_queues(), load_verdicts(), load_hard()
    counts = {q: Counter() for q in FULL_QUEUES + SAMPLE_QUEUES + (NEW_QUEUE,)}
    for word, (queue, _) in queues.items():
        if word in gists:
            counts[queue][state_of(word, gists, verdicts, hard)] += 1
    print('队列\t总数\t合格\t待重写\t未审\t难词')
    for queue, c in counts.items():
        if queue == NEW_QUEUE:
            continue
        gate = ''
        if queue in SAMPLE_QUEUES and (g := gate_of(queue, verdicts))[0]:
            gate = f'\t抽 {g[0]}，等二审 {g[1]}，确认不合格 {g[2]}（最多 {GATE_FAILURES}）'
        print(f'{queue}\t{sum(c.values())}\t{c["合格"]}\t{c["待重写"]}\t{c["未审"]}\t{c["难词"]}{gate}')
    for tier in TIER_RULES:
        if (g := gate_of(tier, verdicts))[0]:
            print(f'终验 {tier} 层：抽 {g[0]}，等二审 {g[1]}，确认不合格 {g[2]}（最多 {GATE_FAILURES}）')
    new, unwritten = counts[NEW_QUEUE], sum(q == NEW_QUEUE and w not in gists for w, (q, _) in queues.items())
    print(f'生词本新词，还没审 {new["未审"] + new["待重写"] + new["难词"] + unwritten} 条（冻结队列以后加的 {sum(new.values()) + unwritten} 条，合格 {new["合格"]}）')
    print('下一步：' + next_step(counts, gists, verdicts))


def next_step(counts, gists, verdicts):
    tool = 'python scripts/definitions.py '
    waiting = open_reviews()
    ready = [n for n, _ in waiting if (REVIEW_INBOX / f'{n}.out.txt').exists()]
    if ready:
        return f'{tool}gist-verdict {ready[0]}' + (f'（另有 {len(ready) - 1} 份等收审）' if len(ready) > 1 else '')
    if waiting:
        return f'把 {len(waiting)} 份审查文件交给审查者：{"、".join(n for n, _ in waiting[:8])}{"…" if len(waiting) > 8 else ""}（{REVIEW_INBOX}）'
    rewrites = open_rewrites(gists, verdicts)
    for step, command in (('review', 'gist-review --batch-file'), ('apply', 'gist-apply')):
        names = [n for n in sorted(rewrites) if rewrites[n][step]]
        if names:
            paths = [f'definitions/gist-batches/{n}.txt' for n in names]
            return f'{tool}{command} {" ".join(paths) if step == "review" else paths[0]}'
    for stage in ((NEW_QUEUE,), ('Q1', 'Q2'), ('Q3',), ('Q4',), ('Q5',)):
        unread = [q for q in stage if counts[q]['未审']]
        rewrite = [q for q in stage if counts[q]['待重写']]
        read_first = stage in (('Q1', 'Q2'), ('Q4',))      # small, or cheap to sort: judge everything, then rewrite
        if unread and (read_first or not rewrite):
            return tool + ('gist-review --triage' if stage == ('Q4',) else f'gist-review --queue {unread[0]} --count 3070')
        if rewrite:
            return f'{tool}gist-repair --failed --queue {",".join(rewrite)} --count 1000'
    for queue in SAMPLE_QUEUES + tuple(TIER_RULES):
        if gate_of(queue, verdicts)[1]:
            return f'{queue} 抽样里不合格的 {gate_of(queue, verdicts)[1]} 条送二审：{tool}gist-review --dispute definitions/inbox/review/sample-{queue}-….fails.txt'
    for queue in SAMPLE_QUEUES:
        if gate_of(queue, verdicts)[0] < min(GATE_SIZE, sum(counts[queue].values())):
            return f'{tool}gist-review --sample {queue}:{GATE_SIZE} --seed <没用过的数>'
    rewrite = [q for q in SAMPLE_QUEUES if counts[q]['待重写']]
    if rewrite:
        return f'{tool}gist-repair --failed --queue {",".join(rewrite)} --count 1000'
    return '按 GIST-REWORK.md §8 看五组抽样是否过关，再做来历专审（gist-review --facts）和终验。'


# --- rewriting

def hook_problems(word, hook, text, senses, multi):
    """The hook names what the sentence is built on, decided before writing it (GIST-REWORK.md §6)."""
    kind, _, value = hook.replace('：', ':', 1).partition(':')
    value = value.strip()
    if kind not in HOOKS or not value:
        return [f'抓手“{hook}”看不懂，应是 {"/".join(HOOKS)} 加冒号加内容']
    found = []
    if len(senses.splitlines()) > 1 and kind not in ('核', '源'):
        found.append('多义词的抓手只能用 核 或 源')
    if kind in ('核', '画'):
        if len(value) > 14:
            found.append(f'抓手太长（{len(value)} 字，最多 14）')
        if value not in text:
            found.append(f'句子里没有抓手“{value}”')
    elif kind == '源':
        if len([v for v in value.split('/') if v.strip()]) < 2:
            found.append('源 至少写两项，用 / 隔开')
        if not TWO_SOURCES.search(text):
            found.append('句子没说明是两个来源（两个来源／两回事／另有来源）')
    elif kind == '比':
        if not re.search(rf'(?<![A-Za-z]){re.escape(value)}(?![A-Za-z])', text):
            found.append(f'句子里没有对比词 {value}')
        elif not app.lookup(value).get('found') and not app.learner_entry(value):
            found.append(f'词典里查不到对比词 {value}')
        elif app.frequency_rank(value) > app.frequency_rank(word):
            found.append(f'提示：对比词 {value} 比 {word} 还少见')
    elif kind == '拆':
        absent = [p for p in value.split('+') if p.strip() not in text]
        if absent:
            found.append(f'句子里没有构词零件 {absent}')
    if multi and kind != '源':
        found.append('提示：词典里有几个来源（⚑），确认它们真的出自同一个核心')
    return found


def check_rework(path, entries, chunk):
    """Checks for a finished chunk: nothing missing, nothing resubmitted unchanged, not too much hidden."""
    problems, verdicts, queues, tiers = [], load_verdicts(), load_queues(), load_tiers()
    if chunk:
        wanted = {l.split('|')[0] for l in Path(chunk).read_text(encoding='utf-8').split('=' * 20, 1)[-1].splitlines() if '|' in l}
        written = {w for w, _, _ in batch_rows(path)}
        if wanted - written:
            problems.append(f'漏了 {len(wanted - written)} 个词：{sorted(wanted - written)[:20]}')
        if written - wanted:
            problems.append(f'多了块里没有的词：{sorted(written - wanted)[:20]}')
    hidden = [w for w, t in entries.items() if t == HIDE]
    if len(hidden) > 10:
        problems.append(f'隐藏了 {len(hidden)} 条，每块最多 10 条')
    problems += [f'{w}：只有 C 层单义词和 Q4 的条目可以写 -' for w in hidden if tier_of(w, tiers) != 'C' and queues.get(w, ('',))[0] != 'Q4']
    for word, text in entries.items():
        verdict = verdict_of(word, text, verdicts) if text != HIDE else None
        if verdict and verdict[0] != 'P':
            problems.append(f'{word}：和没过审的那版一字不差（{" ".join(verdict).strip()}）')
    run, last = [], None
    for word, text in entries.items():
        run = run + [word] if text[:4] == last else [word]
        last = text[:4]
        if len(run) == 5 and text != HIDE:
            print(f'提示：从 {run[0]} 起连续 5 条都用“{last}”开头，换换说法')
    return problems


CHUNK_HELP = '一次读一块、写一块，存成 definitions/gist-batches/<同名>.txt，再 gist-check <批次文件> --chunk <块文件>，然后 gist-review --batch-file 送审、gist-apply。'


def write_chunks(queue, rows, size):
    """rework2-<queue>-NNN.txt files with the writing card, the examples and the review rules on top."""
    examples = plan_card('范例').strip('`\n').splitlines()
    picked = [re.sub(r'\s+（[^（）]*）$', '', l) for l in examples if l.split('|')[0] in ('vent', 'obscurity', 'mint', 'box office', 'essentially', 'pay through the nose')]
    head = '\n\n'.join(('每行：词|释义（★ = 常用义）|旧：原来的句子|毛病：审查者的代码和理由|资料。每行写成“词|抓手|一句话”，要隐藏的写“词|-”。',
                        plan_card('写法'), '范例：\n' + '\n'.join(picked), '写完会由另一个人按下面的规则审：\n\n' + plan_card('判定') + '\n\n' + plan_card('加问')))
    taken = [int(m[1]) for p in rework_batches() if (m := re.fullmatch(rf'{REWORK_PREFIX}{queue}-(\d+)', p.stem))]
    names = []
    for part, first in enumerate(range(0, len(rows), size), max(taken, default=0) + 1):
        path = REPAIR_INBOX / f'{REWORK_PREFIX}{queue}-{part:03d}.txt'
        path.write_text('\n'.join([head, '', '=' * 20] + rows[first:first + size]) + '\n', encoding='utf-8', newline='\n')
        names.append(path.name)
    return names


def failed_chunks(args):
    """Chunk files of refused gists: full senses, the old sentence, what the reviewer objected to, the sources."""
    ledger, gists, queues, verdicts, hard, source = load_ledger(), load_gists(), load_queues(), load_verdicts(), load_hard(), load_source()
    busy = {w for steps in open_rewrites(gists, verdicts).values() for words in steps.values() for w in words}
    attempts = {}
    for path in rework_batches():
        for word, _, text in batch_rows(path):
            attempts[word] = text
    wanted = args.queue.split(',') if args.queue else (NEW_QUEUE,) + FULL_QUEUES + SAMPLE_QUEUES
    names = {q: i for i, q in enumerate(wanted)}
    todo = sorted((w for w, (q, _) in queues.items() if q in names and w in gists and w not in busy and state_of(w, gists, verdicts, hard) == '待重写'),
                  key=lambda w: (names[queues[w][0]], queues[w][1]))
    total, todo = len(todo), todo[:args.count]
    REPAIR_INBOX.mkdir(parents=True, exist_ok=True)
    for old in REPAIR_INBOX.glob(f'{REWORK_PREFIX}*.txt'):
        old.unlink()
    written = []
    for queue in wanted:
        rows = []
        for w in (w for w in todo if queues[w][0] == queue):
            text = gists[w]['text']
            row = [w, stars(ledger[w]['text']), '旧：（原来没有）' if text == HIDE else f'旧：{text}', '毛病：' + ' '.join(verdict_of(w, text, verdicts)).strip()]
            if w in attempts and attempts[w] != text and (refused := verdict_of(w, attempts[w], verdicts)):
                row.append(f'上次重写：{attempts[w]}（没过：{" ".join(refused).strip()}）')
            rows.append('|'.join(row + [f'资料：{source_note(w, source, hook=True) or "无"}']))
        written += write_chunks(queue, rows, args.chunk)
    print(f'待重写 {total} 条，写出 {len(todo)} 条到 {REPAIR_INBOX}：{"、".join(written)}')
    print(CHUNK_HELP)


def main(argv=None):
    # Output is Chinese; a piped Windows console defaults to a code page that cannot print it.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('status', 'pending', 'forms'):
        p = sub.add_parser(name)
        p.add_argument('--data-dir')
        if name == 'pending':
            p.add_argument('--out')
    p = sub.add_parser('check'); p.add_argument('file')
    p = sub.add_parser('apply'); p.add_argument('file'); p.add_argument('--batch'); p.add_argument('--force', action='store_true'); p.add_argument('--data-dir')
    p = sub.add_parser('convert'); p.add_argument('file'); p.add_argument('--data-dir')
    p = sub.add_parser('words'); p.add_argument('--count', type=int, default=0); p.add_argument('--max-rank', type=int, default=20000); p.add_argument('--list')
    p.add_argument('--chunk', type=int, default=250); p.add_argument('--name', default=f'dictionary-{datetime.now():%Y-%m-%d}')
    p = sub.add_parser('audit'); p.add_argument('file')
    p = sub.add_parser('gist-pending'); p.add_argument('--scope', choices=('collection', 'ledger'), default='ledger')
    p.add_argument('--count', type=int, default=3000); p.add_argument('--chunk', type=int, default=100); p.add_argument('--data-dir')
    p = sub.add_parser('gist-check'); p.add_argument('file', nargs='?'); p.add_argument('--calibrate', action='store_true')
    p.add_argument('--chunk', help='the gist-repair chunk this batch answers: report missing and extra words')
    p = sub.add_parser('gist-repair'); p.add_argument('--tier', default='B'); p.add_argument('--count', type=int, default=None)
    p.add_argument('--chunk', type=int, default=100); p.add_argument('--rebuild-tiers', action='store_true'); p.add_argument('--cleanup', action='store_true')
    p.add_argument('--list', help='rework only the words listed in this file (stage 7 acceptance)')
    p.add_argument('--visible', action='store_true', help='skip entries the cleanup script hid; only fill shown but weak gists')
    p.add_argument('--failed', action='store_true', help='rewrite chunks for gists an independent reviewer refused'); p.add_argument('--queue')
    p = sub.add_parser('gist-source'); p.add_argument('words', nargs='*'); p.add_argument('--build', action='store_true')
    p = sub.add_parser('gist-queues'); p.add_argument('--freeze', action='store_true')
    p = sub.add_parser('gist-review'); p.add_argument('--queue'); p.add_argument('--count', type=int); p.add_argument('--batch-file', nargs='+')
    p.add_argument('--again', action='store_true', help='with --queue: read entries that passed before once more')
    p.add_argument('--sample', metavar='GROUP:N'); p.add_argument('--seed', type=int, default=1); p.add_argument('--dispute')
    p.add_argument('--words', help='with --queue or --sample: only the words in this file, one per line'); p.add_argument('--unreviewed', action='store_true', help='with --sample: draw only from entries nobody has reviewed')
    for flag in ('facts', 'triage', 'exam'):
        p.add_argument(f'--{flag}', action='store_true')
    p = sub.add_parser('gist-verdict'); p.add_argument('name')
    p = sub.add_parser('gist-progress')
    p = sub.add_parser('gist-apply'); p.add_argument('file'); p.add_argument('--batch')
    p = sub.add_parser('gist-sample'); p.add_argument('--tier', default='A,B,C,D,E,P1,P2'); p.add_argument('--count', type=int, default=40)
    p.add_argument('--seed', type=int, default=1); p.add_argument('--prefix', default='', help='only gists whose batch name starts with this, e.g. repair-P2')
    p.add_argument('--with-hidden', action='store_true', help='also sample gists hidden with "-"')
    p.add_argument('--batch-file', help='review every entry of this written batch file instead of a random sample')
    args = parser.parse_args(argv)
    {'status':cmd_status, 'pending':cmd_pending, 'check':cmd_check, 'apply':cmd_apply,
     'forms':cmd_forms, 'convert':cmd_convert, 'words':cmd_words, 'audit':cmd_audit,
     'gist-pending':cmd_gist_pending, 'gist-check':cmd_gist_check, 'gist-apply':cmd_gist_apply, 'gist-repair':cmd_gist_repair, 'gist-sample':cmd_gist_sample,
     'gist-source':cmd_gist_source, 'gist-queues':cmd_gist_queues, 'gist-review':cmd_gist_review, 'gist-verdict':cmd_gist_verdict, 'gist-progress':cmd_gist_progress}[args.command](args)


if __name__ == '__main__':
    main()
