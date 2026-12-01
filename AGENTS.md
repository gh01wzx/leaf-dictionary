# Leaf — notes for AI agents

Leaf is an offline English → Chinese reading dictionary with FSRS vocabulary review, used by one person on Windows. Python standard-library HTTP server (`app.py`) + vanilla JS front end (`web/`), packaged into `Leaf.exe` with PyInstaller. Replies and UI text are in Chinese.

## Ground rules

- **Never commit `user_data/`** (the personal word list, review history and backups) or anything generated from it except through the definitions workflow below. It is git-ignored.
- **Test against a copy of the data**, never the real collection: `python app.py --no-browser --port 49195 --data-dir <temp copy>`. Scripts that change the collection (`scripts/definitions.py apply / convert`) back it up first to `user_data/backups/`.
- Big read-only dictionaries live in `data/` beside `Leaf.exe`; they are not bundled into the exe.
- Work on `main`; push when the owner asks. Commit messages in English.

## Updating core definitions (the most common request)

Curated core definitions are tracked in **`definitions/`** — read **`definitions/README.md`** first. In short:

1. `python scripts/definitions.py status` — which words are already curated (ledger `definitions/core.json`) and which are new.
2. `python scripts/definitions.py pending` — writes the new words, with hints, to `definitions/inbox/`.
3. Write `definitions/batches/<date>-<name>.txt` following the format rules (one sense per line, `【常用】` on common senses first, base forms, Chinese).
4. `python scripts/definitions.py check <file>` then `apply <file>`; commit the batch, `core.json` and `LOG.md`.

Words the owner edited by hand in the app are kept unless `--force` is given.

The ledger is bundled into the exe and shown for every word it covers, collected or not (personal edits win). Common dictionary words not yet curated: `python scripts/definitions.py words --count N` writes 250-word chunks with hints to `definitions/inbox/`; write the batch, `check`, `audit`, `apply`.

## Layout

| Path | What |
|---|---|
| `app.py` | Server: lookup, base forms (`base_form`), collection, daily review task (`queue_counts`, `pick_next`, `rate`), stats, backups, window presence / single instance |
| `dictionary_engine.py`, `learner_dictionary.py`, `learner_corrections.py` | Dictionary presentation from Open Dictionary (learner) + ECDICT |
| `web/` | `index.html`, `app.js` (UI), `study.js` and `requests.js` (pure helpers, tested in Node), `speech.js`, `style.css` |
| `offline_speech.py`, `paths.py` | Windows speech; app / data / user-data locations (source and frozen) |
| `definitions/` | Curated definitions: ledger `core.json`, `batches/`, `base-forms.json`, `LOG.md`, `history/` (text before the first rewrite) |
| `scripts/definitions.py` | status / pending / check / apply / forms / convert |
| `scripts/build_learner.py`, `build_dictionary.py` | Rebuild `data/learner.sqlite3` / `data/dictionary.sqlite3` (not needed to run) |
| `reviews/` | Audit records of the learner dictionary and the one-off word import |
| `tests/` | `python -m unittest discover -s tests` and `node --test tests/test_requests.cjs tests/test_study.cjs`; `python tests/packaged_smoke.py` runs the built exe |

## Review model (keep consistent)

- FSRS-6 with **no minute-level learning steps**; only the first answer of a word each study day updates FSRS. Same-day repeats (answers 不记得 / 费力想起 come back after 3 / 5 other words until 记得) are stored with `mode='practice'`.
- **Elapsed time is counted in study days** (`in_study_days`), never raw 24-hour periods: py-fsrs truncates to whole days, so 22:00 → 16:00 next day would count as a same-day repeat and add almost no stability. Grade with `graded_review` and read recall with `recall_chance`; never call py-fsrs directly. Due dates are study days everywhere too, including the library filter and `Study.daysUntil` in the page.
- Today's task = words due before the end of the study day (04:00 local) + today's new words + repeats. Nothing waits for a clock time.
- Three answers: 1 不记得, 2 费力想起, 3 记得.
- Spelling (`study_progress`, derived from the reviews): after one recall the next review is a spelling question (`mode='cloze'`), and stays one until it is spelled; then every fourth review. `reviews.result` stores the outcome: `correct` / `form` pass; `close` / `hint` (copied out, done for today) and `wrong` (spelled again today) do not. A misspelling is at most 费力想起, not forgetting. Words without a fitting sentence are spelled from meaning + first letter (`build_spelling`).
- 学会 = recalled on 3 study days in a row with at least one clean spelling in that streak (`cards.streak`, `cards.spelled`; recomputed by `refresh_progress`, also at start-up). No stability threshold.
- New words: `new_allowance` = what `daily_minutes` leaves after the day's reviews at the owner's measured pace (`pace`, earlier days only, so the plan stays fixed during the day), between 5 and the cap `new_per_day`. Order (`next_new_word`): collected in the last 7 days first, then by frequency.
- Daily goal / minimum count distinct words practised today (not 记得 answers). Graded counts skip `mode='practice'` rows; 常忘 counts days a known word was forgotten, not the first time a new word is met. History is read in order of `created` (`first_answers`): merged backups give old reviews new ids.
- Cloze (`cloze_pool`): a dictionary sentence is used only when its sense clearly matches a 【常用】 core line (shared Chinese words with the sense gloss / translation, same part of speech, best-fitting sense per line), and that line is the hint. Own sentences and sentence-less spelling questions show the whole core definition. Never pair a hint with a sentence of another sense.
- Versioned assets (`/app.js?v=<build>`) are cached as immutable; restart `app.py` after editing `web/` so the build id changes.

## Build and release

```bash
python -m unittest discover -s tests
node --test tests/test_requests.cjs tests/test_study.cjs
powershell -ExecutionPolicy Bypass -File build.ps1   # needs: pip install pyinstaller
python tests/packaged_smoke.py
```

`Leaf.exe` stops when its last window closes, and a newer build replaces an older running one on launch, so the owner only needs to close and reopen the window after a rebuild. If `Leaf.exe` is locked during a build, rename it aside first (Windows allows renaming a running exe).
