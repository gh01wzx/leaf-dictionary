# Leaf

[中文](#中文) · [English](#english)

## 中文

Leaf 是一款英文阅读器（Windows 和 macOS）：左边读书，点一下不认识的词，旁边就是中文意思；想记住就点“加入生词本”，词和原句一起存下，按 FSRS-6 提醒复习。词典、书和生词都在本机，无需账号。只有三件事会联网，而且都要你先动手：粘贴一个网址来读、第一次用整句翻译（浏览器下载一次模型）、打开“微信读书划线”。

- **下载**：[Releases](https://github.com/gh01wzx/leaf-dictionary/releases/latest) 里有 Windows 和 Mac（Apple 芯片）的打包版，词库已经在里面。
- **启动**：Windows 双击 `Leaf.exe`（用 `.\pack` 生成，`data/` 词库和 `program-…` 文件夹要和它放在一起；想放到桌面，请建快捷方式）。Mac 在仓库目录运行 `./start`：第一次会把 Python 下载到 `build/python`，不装进系统，然后自动打开 Leaf。运行时程序坞里有 Leaf 的图标；想让它一直在那里，右键点图标，选“选项 → 在程序坞中保留”，以后点它就能启动。从程序坞启动或开机启动时，macOS 会问一次能否访问“文稿”文件夹（生词本在里面），选择允许。
- **留在后台、开机启动**：关掉窗口后 Leaf 留在后台，开机时自动启动，两项都默认打开，可以在“设置 → 启动和退出”里关掉。要让窗口回来，Windows 双击右下角的图标，Mac 点程序坞里的 Leaf。Leaf 只有一个窗口：再打开一次，会回到原来的窗口，或者由新窗口接着显示原来的内容。Mac 屏幕右上角的叶子图标是查词小窗，在哪个软件里都能点开查词和收词。从 `Leaf.app` 打开时没有这两项，关掉窗口就退出。
- **查词**：打开 Leaf 就是查词页，输入单词查询，按 `S` 收录，可保存原句、编辑释义，也可以按建议收录原形。
- **读书**：把文件拖进窗口就能读。支持 EPUB、PDF、MOBI、AZW3、FB2、DOCX、TXT、HTML、Markdown，也可以粘贴网址或文字。有 DRM 的书打不开，扫描版 PDF 没有文字，点不了词。
  - 点一个词，词旁出现两三条短释义，右侧三分之一的栏里是完整释义、原句和例句。想记住就点“加入生词本”（或按 `S`），不用选意思。正在查的词是黄底，生词本里的词是绿底。
  - **划线**：左键按住拖过一段话，点“划线”（或按 `S`），也可以写笔记、翻译、复制、朗读。划线和学词互不相干：拖动不会查词，划过的内容不进生词本，也不进复习；划线里的词照样能点着查。有蓝、紫、粉三种笔色，页边的小圆点用来改颜色、写笔记和删除。首页“我的划线”收着每本书的划线，可以搜索、跳回原处、整本复制成 Markdown。
  - **三个动作**：左键点词，查；右键点一下，收起；右键按住左右拖，翻页。**三个键**：`A` 上一页，`S` 留下（词进生词本，话划上线），`D` 下一页。滚轮、空格、方向键和 `Esc` 照常能用。
  - `Aa` 里可以改字号、字体、行距、栏宽、纸张颜色，在翻页和滚动之间切换，关掉词旁小卡，或在难词上方直接标中文。中间的分隔线可以拖。右栏在小窗口里也一直在，右上角的按钮把它收起；窗口很窄时它在正文下面。
  - 只查没加入的词记在“生词”里，按查过的次数排；读完回到首页再挑。
  - 交互为什么这样选：[读一晚上书](docs/reading-experience.md)。
- **在别处收词**：在“设置 → 网页与收词”里打开。
  - **网页和微信读书网页版**（浏览器扩展，支持 Edge、Chrome、Brave、Vivaldi、Opera、Firefox，Mac 上还有 Arc）：电脑上装了哪些浏览器，就有哪些“装到 …”按钮，点了会在那个浏览器里打开三步说明，约一分钟，只装一次。Firefox 只长期保留 Mozilla 签过名的扩展，退出后要再装一次；Safari 要求苹果付费开发者的签名，暂时不支持。之后双击单词就能查和收，链接和按钮上的词按住 `Alt` 点；点工具栏的 Leaf 图标（或 `Alt+Shift+L`）把整篇文章送进阅读器。不用先打开 Leaf。
  - **其他软件**（Windows，比如 WPS 里的 PDF）：打开全局快捷键，选中一个词或一整句，按 `Alt+Q`。从托盘图标可以退出。
  - **微信读书划线**：填入自己的微信读书 Key，读取手机上划的线。Key 加密保存在本机（Mac 上存进钥匙串），不进备份。
- 在书外按 `R` 开始**复习**，空格翻看词义并自动朗读，按 `1`–`3` 评分；点错了按卡片上方的“撤销上一个”或 `Ctrl+Z`。词义和拼写分别排期，先复习到期词，再按每日预算安排新词。隔几天没学、到期的词太多时，会分到后面几天，清完再加新词。学完后可以自己选数量再加新词，从最常用的开始，页面会提示以后每天多花多少时间。到期的词当天在 Leaf 里查过，改到明天再考。隔日复习满 400 次后，每 30 天用你自己的记录校准一次算法参数，检验更准才换上。拼写题同时给出词义和一句话释义，可按 `Alt+P` 听读音；差一个字母时先让你再看一眼，拼错的词隔几个词后再拼一次。学习日从本机凌晨 4 点开始。
- **两台电脑同步生词本**：连同一个 Wi-Fi，都打开“设置 → 同步与备份”，一台显示同步码，另一台输入。两边的生词合在一起，直接在两台电脑之间加密传送，不经过任何服务器；两边都有的词各自保留自己的复习进度，删除不会传过去，书和划线不同步。
- 生词本、复习记录、个人释义、设置和自动备份保存在 `文档/tools data/Leaf/`（Windows：`C:\Users\用户名\Documents\tools data\Leaf`，Mac：`~/Documents/tools data/Leaf`），第一次启动时自动创建，以后直接读取。1.6 之前保存在程序旁的 `user_data/`，新版第一次启动时会自动复制过去，旧文件夹原样保留作备份。设置支持导出 `.leafbackup` **备份**和导入旧 JSON。合并保留本机已有词的排期、个人释义和设置。完整恢复用备份替换这些学习数据。

词库以 Open Dictionary 为主，由 ECDICT 补充。参见[数据许可](licenses/)、[词库审校](docs/reviews/README.md)和[核心释义维护](definitions/README.md)。

## English

Leaf is an English reader for Chinese speakers, on Windows and macOS. Read on the left, click a word you do not know, and its Chinese meaning appears beside it; press 加入生词本 and the word is saved with its sentence and scheduled for review with FSRS-6. The dictionary, the books, and the vocabulary stay on your computer, without an account. Three things go online, each only when you ask: opening a web address, the first whole-sentence translation (the browser downloads its model once), and WeRead highlights.

- **Download** the packaged version for Windows or macOS (Apple silicon) from [Releases](https://github.com/gh01wzx/leaf-dictionary/releases/latest); the dictionaries are included.
- **Start Leaf** with `Leaf.exe` on Windows (built by `.\pack`; the `data/` and `program-…` folders stay next to it, so make a shortcut for the desktop). On a Mac run `./start` in the repository: the first time it downloads a Python of its own into `build/python`, installs nothing on the system, and opens Leaf. Leaf has its icon in the Dock while it runs; right-click it and choose Options → Keep in Dock to start Leaf from there. Started from the Dock or at sign-in, macOS asks once whether Leaf may access the Documents folder, where the word list is; allow it.
- **Background and sign-in**: Leaf stays on when its window closes and starts with the computer. Both are on at first and can be switched off under 设置 → 启动和退出. To get the window back, double-click the tray icon on Windows, or click Leaf in the Dock of a Mac. Leaf has one window: opened again, it is the same one, or a new one that goes on where the old one was. The leaf in the menu bar of a Mac opens a small window to look up and save a word at any time. `Leaf.app` has neither: it ends with its window.
- **Look up a word** by typing it. Press `S` to save it. You can keep the source sentence, edit the definition, or save the suggested base form.
- **Read**: drop a file into the window. Leaf opens EPUB, PDF, MOBI, AZW3, FB2, DOCX, TXT, HTML, and Markdown, and also a web address or pasted text. Books with DRM cannot be opened, and a scanned PDF has no text to click.
  - Click a word: a few short meanings appear beside it, and the panel on the right third shows the full entry, the sentence, and examples. Press 加入生词本 (or `S`) to save the word. The word being looked up is amber; saved words are green. Drag over a few words to look up a phrase, or over a passage to highlight, annotate, or translate it.
  - **Three mouse moves**: left click looks up, right click puts away what is open, and holding the right button while dragging sideways turns the page. **Three keys**: `A` previous page, `S` save the word, `D` next page. The wheel, Space, arrows, and `Esc` work as usual.
  - `Aa` changes size, font, spacing, width, and paper, switches between pages and scrolling, hides the card beside the word, or prints meanings above hard words. The divider can be dragged.
  - Words you only looked up are kept under 生词, most looked-up first, to pick from after reading.
  - How these interactions were chosen: [an evening of reading](docs/reading-experience.md) (Chinese).
- **Collect words elsewhere**: switch these on under 设置 → 网页与收词.
  - **Web pages and WeRead's web reader** (extension for Edge, Chrome, Brave, Vivaldi, Opera and Firefox, and Arc on a Mac): every one of these browsers on your computer has its 装到 … button; press it and follow the three steps that open in that browser. It takes about a minute, once. Firefox keeps only extensions signed by Mozilla, so there it is needed again after Firefox was closed. Safari asks for the signature of a paid Apple developer account and is not supported yet. Then double-click any word, or hold `Alt` and click a word on a link or button. The Leaf toolbar icon (or `Alt+Shift+L`) sends the whole article to the reader. Leaf starts by itself.
  - **Other programs** (Windows, for example a PDF in WPS): turn on the global hotkey, select a word or a sentence, and press `Alt+Q`. Quit Leaf from its tray icon.
  - **WeRead highlights**: enter your own WeRead key to read what you highlighted on your phone. The key is stored encrypted on this computer (in the keychain on a Mac) and is never part of a backup.
- **Review** with `R` (outside a book), reveal the meaning with Space, rate recall with `1`–`3`, and undo with `Ctrl+Z`. Meaning recall and spelling have separate schedules. In spelling, `Alt+P` plays the word; a near miss gets one more look, and a missed word comes back a few words later. Due reviews come first, then new words based on the daily time budget. After a break the backlog is spread over the next days before new words resume. A due word you looked up in Leaf today is checked tomorrow instead. Once there are 400 delayed reviews, Leaf fits the FSRS parameters to your own answers every 30 days and uses them only if they predict better. The study day starts at 4 a.m. local time.
- Vocabulary, review history, custom definitions, settings, and automatic backups stay in `Documents/tools data/Leaf/` (Windows: `C:\Users\<you>\Documents\tools data\Leaf`, Mac: `~/Documents/tools data/Leaf`), created on first launch. Builds before 1.6 kept them in `user_data/` next to the program; the first launch of 1.6 copies that folder over and leaves the original untouched as a backup. Use Settings to export a `.leafbackup` **backup** or import legacy JSON. Merging preserves local schedules, custom definitions, and settings. A full restore replaces the local learning data with the backup.

Leaf uses Open Dictionary, with ECDICT as a fallback. See the [data licenses](licenses/), [dictionary audits](docs/reviews/README.md), and [definition maintenance guide](definitions/README.md).

## 开发与测试 · Development and testing

在 PowerShell 中启动独立测试实例。

Start an isolated test instance in PowerShell.

```powershell
python server/app.py --no-browser --port 49195 --data-dir "$env:TEMP\leaf-test-data"
```

一条命令打包：生成 `Leaf.exe` 并在临时数据上做冒烟测试；正在运行的旧版会先改名让开，失败时自动恢复旧版。加 `-Test` 先跑全部回归测试，加 `-NoSmoke` 跳过冒烟测试。也可以直接双击 `pack.cmd`。

Build with one command: it packages `Leaf.exe` and smoke-tests it on disposable data. A running copy is renamed aside first, and the previous build comes back if anything fails. Add `-Test` to run the regression tests first, or `-NoSmoke` to skip the smoke test. Double-clicking `pack.cmd` works too.

```powershell
.\pack
```

Mac 上平时用 `./start` 就够了。要生成 `Leaf.app` 也是一条命令（PyInstaller 装在 `build/mac-venv`，不动系统 Python）。第一次打开时 macOS 会询问能否访问“文稿”文件夹，选择允许。

On a Mac `./start` is enough for daily use. One command also builds `Leaf.app` (PyInstaller goes into `build/mac-venv`, leaving the system Python alone). On first launch macOS asks whether Leaf may access the Documents folder; allow it.

```bash
./scripts/pack.sh
```

单独运行回归测试。Mac 自带的 Python 太旧，先运行过一次 `./start`，再把 `python` 换成 `build/python/bin/python3`。

Run the regression tests on their own. The Python that comes with macOS is too old: run `./start` once, then use `build/python/bin/python3` for `python`.

```powershell
python -m unittest discover -s tests
node --test tests/test_requests.cjs tests/test_study.cjs tests/test_reading.cjs tests/test_window.cjs tests/test_wheel.cjs
```

[代码结构与约定 · Project layout and conventions](AGENTS.md)
