# Leaf — notes for AI agents

Leaf is an English reader (books, PDFs, web articles) with an offline English → Chinese dictionary and FSRS vocabulary review, used by one person on Windows and macOS. Python standard-library HTTP server (`app.py`) + vanilla JS front end (`web/`), packaged into `Leaf.exe` (Windows) or `Leaf.app` (macOS) with PyInstaller. Replies and UI text are in Chinese.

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
| `web/` | `index.html`, `app.js` (UI), `review.js` (study session), `study.js`, `requests.js`, `speech.js`, `style.css` (tokens, layout); `card.js` + `passage.js` (word card, sentence finding), `marks.js` (rules of highlights, no page needed), `shelf.js` (first screen, 我的划线, WeRead highlights), `reader.js` + `reader.css`, `pages.js` (PDF pages), `translate.js` (the browser's own translator), `window.js` (Leaf's own window comes back where it was left: localStorage for the page, `window` in `connections.json` for `launch.open_app`), `connect.js`, `capture.*` (the hotkey's window), `install.*` (the extension guide), `pdf/` (PDF.js, unmodified) |
| `capture.py` | The word card for reading (`lookup`, `save`), cleaning of passages and links, table `source_links` |
| `books.py`, `book_formats.py`, `kindle.py` | Shelf, reading place and time, highlights, search, looked-up words (tables `books`, `book_days`, `book_marks`, `book_titles`, `book_lookups`; files in `books/` of the data folder); every format becomes the same plain blocks; MOBI/AZW3 |
| `weread.py` | WeRead highlights through the official gateway (table `weread_done`) |
| `browser_link.py`, `extension/` | Native-messaging host that starts Leaf for the browser; the unpacked Edge/Chrome extension |
| `hotkey.py`, `connections.py` | Windows global hotkey, tray icon and small window; per-computer settings in `connections.json` |
| `trouble.py` | What the owner reads when the collection is empty, damaged, locked, newer or cannot be written: the cause, the newest usable backup and the steps. Leaf never starts an empty collection where backups with words exist, and `fail` in `app.py` shows the text in the window that is open already |
| `launch.py` | First moments of an ordinary start: takes the port and opens the window before the slow imports; `QUEUE`: how many requests may wait (the default 5 made pages stall for half a second or fail) |
| `offline_speech.py`, `paths.py` | Offline speech (Windows System.Speech, macOS `say`); program / dictionary / personal-data locations (source and frozen) |
| `definitions/` | Curated definitions: ledger `core.json`, `batches/`, `base-forms.json`, `LOG.md`, `history/` (text before the first rewrite) |
| `scripts/definitions.py` | status / pending / check / apply / forms / convert |
| `scripts/pack_web.py` | `build/web` for packaging: `pdf/cmaps` and `pdf/standard_fonts` become `pdf/parts.zip`, so the exe unpacks 180 files fewer (`pdf_part` reads either) |
| `scripts/build_extension.py`, `docs/extension-store.md` | Zip and texts for the browsers' extension stores |
| `docs/reading-experience.md` | How the reader's interactions were compared and chosen |
| `scripts/build_learner.py`, `build_dictionary.py` | Rebuild `data/learner.sqlite3` / `data/dictionary.sqlite3` (not needed to run) |
| `reviews/` | Audit records of the learner dictionary and the one-off word import |
| `tests/` | `python -m unittest discover -s tests` and `node --test tests/test_requests.cjs tests/test_study.cjs tests/test_reading.cjs tests/test_window.cjs`; `python tests/packaged_smoke.py` runs the built exe; `node tests/service_gone.mjs` stops Leaf behind an open window; `node tests/baseline.mjs` plays every screen, key and mouse move in a real browser and compares the controls with `tests/baseline.json` (`--write` accepts a wanted change, `--shots DIR` keeps pictures) |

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

## Collecting while reading (keep consistent)

- One card for every place: `web/card.js` and `web/passage.js` are **copied** into `extension/` (a test compares them). Edit the `web/` files, then copy. Raise `version` in `extension/manifest.json` with every change to the extension: a loaded copy reloads itself once when the folder holds a newer version.
- A card is a lookup (`study_lookups`). Looking up is only looking: the meanings are plain text, never buttons, and nothing asks the reader to choose one. One button 「加入生词本」 (key `S`) right under the word, and in the bubble, saves the word with its sentence; the reviews then go by the core meaning, and the word's sheet (`studyTargetHTML`) is the only place to pick one sense or bind its sentence. A word already collected keeps its schedule, and the card offers 「把这句话也存进去」.
- `extension/` is bundled into the program; `browser_link.install` copies it to `extension/` in the data folder (on connect, and at launch while connected), and the browser loads it from there. Its ID is fixed by `key` in the manifest; Leaf accepts that origin and the store IDs in `browser_link.STORE` only. The extension gets `CAPTURE_TOKEN`, which opens `CAPTURE_ROUTES`, `/api/capture-speech` and `/api/capture-file` only; never give it the page token.
- Browsers refuse `edge://extensions` from outside and never install an unpacked extension silently, so 装到 Edge opens the guide `/install?in=edge` in that browser. With a store page in `STORE`, it opens that page instead.
- `browser_link.serve_host` runs before the heavy imports in `app.py` and must write nothing but messages to stdout. Leaf writes the registry entries only when the owner presses 连接浏览器, and removes them on 断开.
- `Presence`: card activity keeps the server for 20 minutes (`HOLD`), the hotkey keeps it until quit.
- WeRead's web reader draws text on a canvas: `weread-page.js` records the letters in the page's own world and rebuilds lines, paragraphs and punctuation. A double click on an English word is kept from WeRead's own dictionary panel; everything else stays WeRead's.
- Network, only on the owner's action: `weread.py` (only `i.weread.qq.com`) and `books.fetch_page` (the address the owner typed). `translate.js` uses the browser's on-device translator and asks before its one download. The WeRead key is the owner's: stored with DPAPI in `connections.json`, never logged, exported or shown.
- The new tables are additive and `SCHEMA_VERSION` is unchanged, so 1.6 can open the same data.

## The reader (keep consistent)

- A book is a list of chapters of blocks (`{k, h, …}`); `h` is escaped text with a few inline tags written by `book_formats.py`, never the file's own markup. A place is chapter, block and character offset; `TextMap` in `reader.js` and `books.py` count the same way (a line break is one character, a picture none). Raise `PARSER` when blocks change.
- Marks, saved words and search hits are drawn with the CSS Custom Highlight API; the text itself does not change (except for hints). Words have no underline: the word being looked up is dark letters on amber (`--spot`, `--ink`), collected words are green (`--known`), on every paper.
- **A click is a word, a drag is a passage** (点查词，拖划线), and the two never mix. A drag never looks anything up and never writes to `book_lookups` or the collection; a highlight never asks to be reviewed; a click on a word inside a highlight looks the word up. Only a slip inside one word, and a double click, count as a click (`LeafMarks.snap`). The bar over a passage (`#selection-bar`, state `bar` in `reader.js`) leads with 划线; 查短语 is there for a few words, on request. Highlights have three pens, blue, purple and pink (`--pen-*` line, `--wash-*` ground), always with an underline; never offer amber or green, the colours of words (old marks in them are still drawn). A highlight is changed from its dot in the margin (`drawPins`), a sheet when it has a note. Overlapping highlights become one and 撤销 brings the old ones back (`replaces` in `books.mark`); a sentence that runs over a page's end is joined by drawing on (`goesOn`), and a drag never takes text of a page that is not shown. `book_titles` keeps the name of a removed book whose highlights stay. All of them, over all books: `/api/book-marks`, the tab 我的划线.
- At 125 % Chromium selects nothing in about one drag of twenty, on any page: `chosen()` then takes the passage from the points where the button went down and up.
- One lookup, two places: the bubble beside the word (short, above the word, leaves by itself after saving) follows the card in the right panel, which holds everything. A single click looks up in books; web pages use a double click.
- Controls, three and three: left click looks up, left drag marks a passage; right click is `putAway()`, one layer at a time, and never leaves the book; the right button held and drawn sideways turns the page, which follows the hand (`take` / `pull` / `letGo`). Keys `A` `S` `D`: previous page, keep, next page (`S` keeps what is open: a word goes to the collection, a passage is highlighted). Wheel, Space, arrows, PageUp/Down, Home/End and `Esc` (= right click) stay as silent conventions. Do not add letter keys: everything else has a button. While something is open, a click on the margin only closes it. `heldBack()` keeps the book open when Edge's own mouse gesture (right-drag = Back) fires during a drag.
- The panel stays beside the page at every width until the owner closes it; below 640 px it lies under the page.
- The paper reaches past its text to the edge of the sheet (padding in `layout()`), so a page drawn aside slides out there; the column gap must stay at least that wide or the next page peeks in. `--end` keeps the last page reachable.
- Look: opaque sheets on a darker desk (`--desk`, `--sheet`, `--edge`, `--shadow`, `--gloss`; corners `--radius-l` / 14 / 11 / 9), no blur. Three greens, so that nothing glows on a dark page: `--accent` for words and thin lines, `--bar` for charts and progress, `--solid` with `--on-solid` for whole faces such as buttons. Dim only the faces, never the words: a green word as grey as the labels hides what matters (2.1.1 did that). Three strengths of text, `--text` for what is read, `--text-2` for what explains it, `--text-3` for labels; on dark pages measure APCA (at least 75, 75 and 60), because the older ratio passes text that is hard to read. In the bubble and the card only the one button and the saved state are green. Brightness alone is not emphasis: on every screen one thing leads by size and weight (the first common meaning), the gist has its own colour (`--gist` on `--accent-soft`), and labels, English patterns in brackets, the dictionary's long text and statistics step back. `senseLinesHTML` (full) and `oneLineHTML` (lists) draw every definition; no tag that repeats on each line. The owner chose this look (2.1.3, from 1.0): neutral greys with no green in them, a fresh green for words and lines, deep green buttons; an answer or a lookup lies in one card (`.surface`), with green section labels (`.label`), one bordered box per sense, the part of speech as a small chip and the example in a grey block. Fonts: Georgia (`--font-head`) for words and titles, the sans font (`--font-en`) for English sentences, Sitka (`--font-page`) only for the page of a book. `card.js`, `popup.css` and the night paper carry the same colours by hand. A colour change is shown to the owner in a local build before it is released. The bubble's shadow (`--fall`) falls away from the word, or it would dull the amber.
- Words only looked up go to `book_lookups`; the first screen offers today's to pick from. Reading never forces a decision.
- The page has a strict CSP: no inline scripts or style attributes; sizes are set from `data-w` / `data-h` by `applySizes`.

## Build and release

```powershell
.\pack          # build.ps1 via pack.cmd: installs PyInstaller if missing, builds Leaf.exe, runs tests/packaged_smoke.py
.\pack -Test    # also runs the unit and node tests first; -NoSmoke skips the smoke test
```

On macOS `./pack.sh` (`--test`, `--no-smoke`) does the same for `Leaf.app`, with PyInstaller in `build/mac-venv`; `Leaf.command` starts the source version. This Windows machine cannot run them: the `macos` job in `.github/workflows/leaf-checks.yml` (pull requests, or run it by hand with `gh workflow run leaf-checks.yml`) runs the tests and builds and smoke-tests `Leaf.app`.

**Release** (when the owner asks): raise `VERSION`, write `docs/releases/v<version>.md`, push `main`, then push the tag `v<version>`. `.github/workflows/release.yml` builds both programs from the tag, unpacks each download in an empty folder and smoke-tests it there, and prepares a draft; look at it, then `gh release edit v<version> --draft=false --latest`. The Windows zip holds `Leaf.exe` and `data/`; the Mac app carries the dictionaries inside (`pack.sh --with-data`), because macOS starts a fresh download from another place.

`Leaf.exe` stops when its last window closes, and a newer build replaces an older running one on launch, so the owner only needs to close and reopen the window after a rebuild. `build.ps1` renames a running `Leaf.exe` aside (`Leaf.old-*.exe`, deleted on a later build once unlocked) and restores it if packaging or the smoke test fails. The onefile exe spawns a child process: stop test instances with `taskkill /T`, not just the parent.
