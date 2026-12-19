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

All commands that read the collection accept --data-dir (default: Documents/tools data/Leaf).
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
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
        db.execute('INSERT OR IGNORE INTO study_exposure SELECT ?,day FROM study_exposure WHERE card_id=?',
                   (keeper['id'],other['id']))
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
GIST_INBOX = INBOX / 'gist'
GIST_MAX = 90
GIST_HEADER = """# 一句话释义：在每个“词|”后面写一句中文（30–60 字为宜，上限 90），让人真正理解、会用这个词。
# 要讲清：核心画面（这个词到底在描绘什么）；和最常用的英文近义词的区别（比 X 更…／只说…用 X）；
# 多义词各义项怎样从同一个核心引申出来（词根能一下讲通时点一句）；明显的语体和感情色彩（书面、贬义…）。
# 各义项来源不同就直说是两个来源，不硬凑。不复述释义列表，不写例句和发音。拿不准写 ?。
# “|”后面是现在的释义列表，只作参考。示例：
# parching|热得把水分都烤干——重点在“干”：烈日、热风把土地晒裂，把人烤得口干舌燥；只说温度高用 hot。
# oblige|词根意思是“捆住”：被法律、规矩或情理捆住，就是不得不（be obliged to）；你帮了别人，对方就欠你人情，所以也指帮忙、成全；I'm obliged 即“承您的情”。
# peer|名词和动词来源不同：名词核心是“同一层级的人”——同龄人、同行，英国贵族原指彼此平级的上议院成员；动词是眯着眼、探着头费力地看，比 look 更吃力。
"""


def load_gists():
    return json.loads(GIST.read_text(encoding='utf-8')) if GIST.exists() else {}


def cmd_gist_pending(args):
    """Words without a gist, as chunk files: the collection first, then the ledger by frequency."""
    ledger, gists = load_ledger(), load_gists()
    if args.scope == 'collection':
        use_data_dir(args.data_dir)
        with app.connect() as db:
            words = sorted(collection(db))
    else:
        rank = lambda w: (' ' in w, app.frequency_rank(w), w)
        words = sorted(ledger, key=rank)
    todo = [w for w in words if w not in gists and w in ledger][:args.count or None]
    GIST_INBOX.mkdir(parents=True, exist_ok=True)
    name = args.name or f'{args.scope}-{datetime.now():%Y-%m-%d}'
    for part, start in enumerate(range(0, len(todo), args.chunk), 1):
        chunk = todo[start:start + args.chunk]
        lines = [GIST_HEADER] + [f"{w}|{' ｜ '.join(l.replace(MARK, '') for l in ledger[w]['text'].splitlines())}" for w in chunk]
        (GIST_INBOX / f'{name}-{part:02d}.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'{len(todo)} 个词待写一句话释义，已写入 {GIST_INBOX}（每块 {args.chunk} 个）。')


def parse_gists(path):
    """word|sentence   (blank lines and lines starting with # are ignored)"""
    ledger, entries, problems = load_ledger(), {}, []
    for number, raw in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        word, _, text = line.partition('|')
        word, text = word.strip(), text.strip()
        if '|' not in line or not text or text == '?':
            problems.append(f'第 {number} 行：{word} 还没有写一句话释义')
        elif word in entries:
            problems.append(f'{word}：重复出现')
        elif word not in ledger:
            problems.append(f'{word}：不在核心释义台账里')
        elif len(text) > GIST_MAX or not re.search(r'[\u4e00-\u9fff]', text) or '|' in text:
            problems.append(f'{word}：应是一句中文，最多 {GIST_MAX} 字（现在 {len(text)} 字）')
        else:
            entries[word] = text
    return entries, problems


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
    entries, problems = parse_gists(args.file)
    for word, text in entries.items():
        unknown = unknown_english(text, word)
        if unknown:
            print(f'提示 {word}：词库里没有 {unknown}，请核对')
    print('\n'.join(problems) if problems else f'格式正确：{len(entries)} 条。')
    if problems:
        raise SystemExit(1)


def cmd_gist_apply(args):
    entries, problems = parse_gists(args.file)
    if problems:
        print('\n'.join(problems))
        raise SystemExit('格式有问题，没有应用。')
    batch = args.batch or Path(args.file).stem
    gists = load_gists()
    replaced = sum(word in gists for word in entries)
    gists.update({word:{'text':text, 'batch':batch} for word, text in entries.items()})
    temporary = GIST.with_suffix('.json.tmp')
    try:
        temporary.write_text(json.dumps(dict(sorted(gists.items())), ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')
        temporary.replace(GIST)
    finally:
        temporary.unlink(missing_ok=True)
    log(f'- {datetime.now():%Y-%m-%d} 一句话 `{batch}`：{len(entries)} 条（替换 {replaced}）')
    print(f'一句话释义更新 {len(entries)} 条（替换 {replaced}），共 {len(gists)} 条。重启或重新打包后生效。')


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
    p.add_argument('--count', type=int, default=3000); p.add_argument('--chunk', type=int, default=300); p.add_argument('--name'); p.add_argument('--data-dir')
    p = sub.add_parser('gist-check'); p.add_argument('file')
    p = sub.add_parser('gist-apply'); p.add_argument('file'); p.add_argument('--batch')
    args = parser.parse_args(argv)
    {'status':cmd_status, 'pending':cmd_pending, 'check':cmd_check, 'apply':cmd_apply,
     'forms':cmd_forms, 'convert':cmd_convert, 'words':cmd_words, 'audit':cmd_audit,
     'gist-pending':cmd_gist_pending, 'gist-check':cmd_gist_check, 'gist-apply':cmd_gist_apply}[args.command](args)


if __name__ == '__main__':
    main()
