# Leaf — notes for AI agents

Leaf is an offline English → Chinese reading dictionary with FSRS vocabulary review, used by one person on Windows and macOS. Python standard-library HTTP server (`app.py`) + vanilla JS front end (`web/`), packaged into `Leaf.exe` (Windows) or `Leaf.app` (macOS) with PyInstaller. Replies and UI text are in Chinese.

## Ground rules

- **The personal data** (word list, review history, settings, backups) lives in `Documents/tools data/Leaf` (`paths.DEFAULT_DATA_DIR`), outside the repository. Builds before 1.6 kept it in `user_data/` beside the program; the first launch copies that folder over once (`migrate_legacy_data`) and leaves it as a backup. Never commit either, or anything generated from them except through the definitions workflow below; `user_data/` is git-ignored.
- **Test against a copy of the data**, never the real collection: `python app.py --no-browser --port 49195 --data-dir <temp copy>`. Scripts that change the collection (`scripts/definitions.py apply / convert`) back it up first to `backups/` in the data folder.
- Big read-only dictionaries live in `data/` beside `Leaf.exe` / `Leaf.app`; they are not bundled into the program.
- Work on `main`; push when the owner asks. Commit messages in English.

## Updating core definitions (the most common request)

Curated core definitions are tracked in **`definitions/`** — read **`definitions/README.md`** first. In short:

1. `python scripts/definitions.py status` — which words are already curated (ledger `definitions/core.json`) and which are new.
2. `python scripts/definitions.py pending` — writes the new words, with hints, to `definitions/inbox/`.
3. Write `definitions/batches/<date>-<name>.txt` following the format rules (one sense per line, `【常用】` on common senses first, base forms, Chinese).
4. `python scripts/definitions.py check <file>` then `apply <file>`; commit the batch, `core.json` and `LOG.md`.

Words the owner edited by hand in the app are kept unless `--force` is given.

**One-sentence gists** (`definitions/gist.json`, shown above the senses): the only standard is `definitions/GIST-REWORK.md` §3 (what passes) and §6 (how to write). An independent reviewer, never the writer, must pass the exact wording before `gist-apply` accepts it. New collection words: `python scripts/definitions.py gist-pending --scope collection`, then write, `gist-check`, `gist-review --batch-file`, `gist-verdict`, `gist-apply`; `gist-progress` says what is next.

The ledger is bundled into the exe and shown for every word it covers, collected or not (personal edits win). Common dictionary words not yet curated: `python scripts/definitions.py words --count N` writes 250-word chunks with hints to `definitions/inbox/`; write the batch, `check`, `audit`, `apply`.

## Layout

| Path | What |
|---|---|
| `app.py` | Server: lookup, base forms (`base_form`), collection, daily review task (`queue_counts`, `pick_next`, `rate`), stats, backups, window presence / single instance |
| `dictionary_engine.py`, `learner_dictionary.py`, `learner_corrections.py` | Dictionary presentation from Open Dictionary (learner) + ECDICT |
| `learning.py`, `study_backup.py` | Review protocol, queues, history, new-word plans, and portable review state |
| `memory_model.py` | Personal FSRS-6 parameters in pure Python: replay, fit, and the held-out check that decides whether they are used |
| `web/` | `index.html`, `app.js` (UI), `review.js` (study session), `study.js`, `requests.js`, `speech.js`, `style.css` |
| `offline_speech.py`, `paths.py` | Offline speech (Windows System.Speech, macOS `say`); program / dictionary / personal-data locations (source and frozen) |
| `definitions/` | Curated definitions: ledger `core.json`, `batches/`, `base-forms.json`, `LOG.md`, `history/` (text before the first rewrite) |
| `scripts/definitions.py` | status / pending / check / apply / forms / convert |
| `scripts/build_learner.py`, `build_dictionary.py` | Rebuild `data/learner.sqlite3` / `data/dictionary.sqlite3` (not needed to run) |
| `reviews/` | Audit records of the learner dictionary and the one-off word import |
| `tests/` | `python -m unittest discover -s tests` and `node --test tests/test_requests.cjs tests/test_study.cjs`; `python tests/packaged_smoke.py` runs the built exe |

## Review model (keep consistent)

- The active UI uses the separated-v2 protocol in `learning.py` and keeps older mixed records in `reviews`. The old API serves compatibility tests and rejects scoring after adoption of separated-v2.
- Only an accepted meaning_due event updates FSRS-6. Each word gets at most one per local study day (04:00 cutoff). Use `graded_review` and `recall_chance` to preserve study-day arithmetic. Meaning practice never changes FSRS.
- Spelling uses its own due day and stages. Failed independent spelling is due the next study day. Same-day exposure makes spelling practice ineligible for stage advancement. Exact spelling and attested spelling variants pass. Alternate inflections are tracked separately. A near miss (typo) on the first try gets one more look, with the answer still hidden and nothing recorded; fixing it then passes as `corrected` (stage advances, but it is not a clean spelling). The question's pronunciation is served by `/api/speech` from the question ID, so the word never reaches the page first; listening is allowed and recorded in the event prompt (`audio`). The question shows the word's gist with the answer, its pieces and close relatives masked (`hide_gist`); the full gist comes back with the graded answer. Feedback shows a letter diff and plays the answer; retyping is optional.
- The daily plan reserves time for old words first. Automatic new-word allowance can be zero and stays fixed for an existing daily plan. `choose_new`: words collected in the last 7 days first, one place in four for older ones, most common first in both groups. User-requested extra learning is idempotent: the learner picks the number (1 to 100) and the most common unstudied words come first (`choose_common`).
- Backlog: when more is due than the daily minutes times `STRETCH` (1.25), the plan keeps what fits, longest overdue first, and gives the other cards `deferred_day` = tomorrow (`held` in `queue`: deferred without an event today). No automatic new words until nothing is held. `study-extra-new` with `held: true` releases some the same day. The order was simulated and hardly matters; no time limit (0) means nothing is held.
- Lookups: `study_lookups` keeps the days the learner looked a collected word up (search or word sheet; showing a review question is only `study_exposure`). A due word looked up today is not checked until tomorrow, a question already open becomes `meaning_practice`, and FSRS counts the elapsed days from the lookup (`graded_review(..., seen=)`), so a refreshed answer cannot stretch the interval. A lookup alone never changes a due date.
- Memory model: every 30 days, in the background, `refresh_model` fits FSRS-6 to the learner's own formal answers and stores the report in the `memory_model` setting. The fitted parameters are used only if they predict better on words left out of the fit and no worse on later days; otherwise the defaults are used. `current_scheduler(db)` is the only way to get the scheduler. When the parameters change, `reestimate` recomputes each strength from its history; a due date may move closer (never to today) but never away. The setting is not in backups: it is fitted again after a restore. `python scripts/evaluate_fsrs.py <snapshot>` prints the same report.
- Same-day practice allows at most 3 submissions per word. Wrong and hard recall wait for 3 and 5 distinct other words respectively, a missed spelling returns as spelling_practice after `SPELL_GAP` (3) other words, or the user can opt into another practice from the completion screen. Outstanding practice can resume the next study day.
- Monthly observations are not FSRS targets. Stage completion (阶段达标, `LEARNED_SQL`) is an estimated strength of at least `STRONG_DAYS` (21) with the last formal check recalled, and a clean spelling since the last lapse when spelling is enabled. Forgotten counts add the older `cards.failures` and `known_failures`. Legacy milestone flags describe historical evidence only.
- Validated explicit example binding is necessary for assessed sentence cloze. Otherwise use the selected core meaning (or default common meaning) and the initial-letter cue. Possible synonym matches never prove equivalence.
- Question state lives on the server and expires on study-day rollover. Submitted event IDs and request IDs are persistent. Undo restores the previous FSRS and auxiliary state and marks the event reverted. Seeing an answer cannot be undone.
- Migrations, backups and imports preserve the older rows and current scheduler state. Additional tables are described in `study_backup.py`. Exercise data changes only on disposable copies.
- Versioned assets (/app.js?v=<build>) are cached as immutable. Restart app.py after edits.

## Build and release

```powershell
.\pack          # build.ps1 via pack.cmd: installs PyInstaller if missing, builds Leaf.exe, runs tests/packaged_smoke.py
.\pack -Test    # also runs the unit and node tests first; -NoSmoke skips the smoke test
```

On macOS `./pack.sh` (`--test`, `--no-smoke`) does the same for `Leaf.app`, with PyInstaller in `build/mac-venv`; `Leaf.command` starts the source version. This Windows machine cannot run them: the `macos` job in `.github/workflows/leaf-checks.yml` (pull requests, or run it by hand with `gh workflow run leaf-checks.yml`) runs the tests and builds and smoke-tests `Leaf.app`.

`Leaf.exe` stops when its last window closes, and a newer build replaces an older running one on launch, so the owner only needs to close and reopen the window after a rebuild. `build.ps1` renames a running `Leaf.exe` aside (`Leaf.old-*.exe`, deleted on a later build once unlocked) and restores it if packaging or the smoke test fails. The onefile exe spawns a child process: stop test instances with `taskkill /T`, not just the parent.
