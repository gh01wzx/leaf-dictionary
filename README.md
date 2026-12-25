# Leaf

[中文](#中文) · [English](#english)

## 中文

Leaf 是一款离线英汉阅读词典（Windows 和 macOS），支持 FSRS-6 生词复习。无需账号或网络。

- **启动**：Windows 双击 `Leaf.exe`（用 `.\pack` 生成），Mac 双击 `Leaf.app`（用 `./pack.sh` 生成）或 `Leaf.command`；也可以在仓库目录运行 `python app.py`。需要 Python 3.11+，`data/` 词库要和程序放在同一目录。
- 输入单词或粘贴原文后点词**查询**。按 `S` 收录，可保存原句、编辑释义，也可以按建议收录原形。
- 按 `R` 开始**复习**，空格翻看词义并自动朗读，按 `1`–`3` 评分；点错了按卡片上方的“撤销上一个”或 `Ctrl+Z`。词义和拼写分别排期，先复习到期词，再按每日预算安排新词。隔几天没学、到期的词太多时，会分到后面几天，清完再加新词。学完后可以自己选数量再加新词，从最常用的开始，页面会提示以后每天多花多少时间。到期的词当天在 Leaf 里查过，改到明天再考。隔日复习满 400 次后，每 30 天用你自己的记录校准一次算法参数，检验更准才换上。拼写题同时给出词义和一句话释义，可按 `Alt+P` 听读音；差一个字母时先让你再看一眼，拼错的词隔几个词后再拼一次。学习日从本机凌晨 4 点开始。
- 生词本、复习记录、个人释义、设置和自动备份保存在 `文档/tools data/Leaf/`（Windows：`C:\Users\用户名\Documents\tools data\Leaf`，Mac：`~/Documents/tools data/Leaf`），第一次启动时自动创建，以后直接读取。1.6 之前保存在程序旁的 `user_data/`，新版第一次启动时会自动复制过去，旧文件夹原样保留作备份。设置支持导出 `.leafbackup` **备份**和导入旧 JSON。合并保留本机已有词的排期、个人释义和设置。完整恢复用备份替换这些学习数据。

词库以 Open Dictionary 为主，由 ECDICT 补充。参见[数据许可](licenses/)、[词库审校](reviews/README.md)和[核心释义维护](definitions/README.md)。

## English

Leaf is an offline English–Chinese reading dictionary for Windows and macOS with FSRS-6 vocabulary review. It works without an account or an internet connection.

- **Start Leaf** with `Leaf.exe` on Windows (built by `.\pack`) or `Leaf.app` on a Mac (built by `./pack.sh`, or double-click `Leaf.command`), or run `python app.py` from the repository. Python 3.11+ is required, and the `data/` dictionary folder stays next to the program.
- **Look up a word** by typing it or clicking it in a pasted passage. Press `S` to save it. You can keep the source sentence, edit the definition, or save the suggested base form.
- **Review** with `R`, reveal the meaning with Space, rate recall with `1`–`3`, and undo with `Ctrl+Z`. Meaning recall and spelling have separate schedules. In spelling, `Alt+P` plays the word; a near miss gets one more look, and a missed word comes back a few words later. Due reviews come first, then new words based on the daily time budget. After a break the backlog is spread over the next days before new words resume. A due word you looked up in Leaf today is checked tomorrow instead. Once there are 400 delayed reviews, Leaf fits the FSRS parameters to your own answers every 30 days and uses them only if they predict better. The study day starts at 4 a.m. local time.
- Vocabulary, review history, custom definitions, settings, and automatic backups stay in `Documents/tools data/Leaf/` (Windows: `C:\Users\<you>\Documents\tools data\Leaf`, Mac: `~/Documents/tools data/Leaf`), created on first launch. Builds before 1.6 kept them in `user_data/` next to the program; the first launch of 1.6 copies that folder over and leaves the original untouched as a backup. Use Settings to export a `.leafbackup` **backup** or import legacy JSON. Merging preserves local schedules, custom definitions, and settings. A full restore replaces the local learning data with the backup.

Leaf uses Open Dictionary, with ECDICT as a fallback. See the [data licenses](licenses/), [dictionary audits](reviews/README.md), and [definition maintenance guide](definitions/README.md).

## 开发与测试 · Development and testing

在 PowerShell 中启动独立测试实例。

Start an isolated test instance in PowerShell.

```powershell
python app.py --no-browser --port 49195 --data-dir "$env:TEMP\leaf-test-data"
```

一条命令打包：生成 `Leaf.exe` 并在临时数据上做冒烟测试；正在运行的旧版会先改名让开，失败时自动恢复旧版。加 `-Test` 先跑全部回归测试，加 `-NoSmoke` 跳过冒烟测试。也可以直接双击 `pack.cmd`。

Build with one command: it packages `Leaf.exe` and smoke-tests it on disposable data. A running copy is renamed aside first, and the previous build comes back if anything fails. Add `-Test` to run the regression tests first, or `-NoSmoke` to skip the smoke test. Double-clicking `pack.cmd` works too.

```powershell
.\pack
```

Mac 上同样一条命令，生成 `Leaf.app`（PyInstaller 装在 `build/mac-venv`，不动系统 Python）。第一次打开时 macOS 会询问能否访问“文稿”文件夹，选择允许。

On a Mac the same one command builds `Leaf.app` (PyInstaller goes into `build/mac-venv`, leaving the system Python alone). On first launch macOS asks whether Leaf may access the Documents folder; allow it.

```bash
./pack.sh
```

单独运行回归测试。

Run the regression tests on their own.

```powershell
python -m unittest discover -s tests
node --test tests/test_requests.cjs tests/test_study.cjs
```

[代码结构与约定 · Project layout and conventions](AGENTS.md)
