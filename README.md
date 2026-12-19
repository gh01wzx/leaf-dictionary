# Leaf

[中文](#中文) · [English](#english)

## 中文

Leaf 是一款 Windows 离线英汉阅读词典，支持 FSRS-6 生词复习。无需账号或网络。

- 在仓库目录运行 `python app.py`（Python 3.11+）即可**启动**。也可以按下方命令打包，再双击 `Leaf.exe`，并将 `data/` 词库和它放在同一目录。
- 输入单词或粘贴原文后点词**查询**。按 `S` 收录，可保存原句、编辑释义，也可以按建议收录原形。
- 按 `R` 开始**复习**，空格翻看词义，按 `1`–`3` 评分，`Ctrl+Z` 撤销。词义和拼写分别排期，先复习到期词，再按每日预算安排新词。学习日从本机凌晨 4 点开始。
- 生词本、复习记录、个人释义和设置保存在本机 `user_data/learning.sqlite3`。设置支持导出 `.leafbackup` **备份**和导入旧 JSON。合并保留本机已有词的排期、个人释义和设置。完整恢复用备份替换这些学习数据。

词库以 Open Dictionary 为主，由 ECDICT 补充。参见[数据许可](licenses/)、[词库审校](reviews/README.md)和[核心释义维护](definitions/README.md)。

## English

Leaf is an offline English–Chinese reading dictionary for Windows with FSRS-6 vocabulary review. It works without an account or an internet connection.

- **Start Leaf** by running `python app.py` from the repository (Python 3.11+). You can also build `Leaf.exe` with the commands below, then open it with the `data/` dictionary folder alongside it.
- **Look up a word** by typing it or clicking it in a pasted passage. Press `S` to save it. You can keep the source sentence, edit the definition, or save the suggested base form.
- **Review** with `R`, reveal the meaning with Space, rate recall with `1`–`3`, and undo with `Ctrl+Z`. Meaning recall and spelling have separate schedules. Due reviews come first, then new words based on the daily time budget. The study day starts at 4 a.m. local time.
- Vocabulary, review history, custom definitions, and settings stay in `user_data/learning.sqlite3`. Use Settings to export a `.leafbackup` **backup** or import legacy JSON. Merging preserves local schedules, custom definitions, and settings. A full restore replaces the local learning data with the backup.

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

单独运行回归测试。

Run the regression tests on their own.

```powershell
python -m unittest discover -s tests
node --test tests/test_requests.cjs tests/test_study.cjs
```

[代码结构与约定 · Project layout and conventions](AGENTS.md)
