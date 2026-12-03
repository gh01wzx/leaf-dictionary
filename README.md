# Leaf 1.5 · 阅读词典

英语 → 中文的离线阅读词典，带科学的生词复习。双击 **Leaf.exe** 即可使用：免费、不需要账号，不联网，也不调用任何模型。

> 仓库里没有打包好的 exe。克隆后可以直接 `python app.py`（Python 3.11+），或运行 `build.ps1` 自己打包（需要 `pip install pyinstaller`）。
> Leaf.exe 要和旁边的 `data`（只读词库）、`user_data`（你的生词本）文件夹放在一起。

## 怎么用

- **查词**：边输入边出候选，↑↓ 选择、回车查询，生词本里的词排在前面。可以先贴一段原文，点句中的词查询，收录时一并保存原句。
- **收录**：点“加入生词本”或按 `S`。查到变形或派生词时会建议收录原形，例如 frenzies → frenzy、went → go、ostentatiously → ostentatious（+ -ly）；也可以“仍收录”原词。
- **我的释义**：任何词都能用自己的话改写，一行一个意思，常用的放上面，行首写 `【常用】` 会显示标签；随时可恢复原释义。
- **复习**：按 `R` 开始。先回忆，空格翻开答案，再按 `1` 不记得、`2` 费力想起、`3` 记得；`Ctrl+Z` 撤销评分。
- **每日目标**：默认目标 30 个、最低 8 个，按当天学过的不同词数计算，在设置里可调。达到最低目标的天数计入连续天数。
- **生词本**：搜索、排序、按状态筛选；点开一个词可看完整释义、复习记录，或暂停、移除。
- **退出**：关掉窗口就会退出。下次打开的总是最新版本。

## 复习怎样安排

- 看英文回忆词义，按翻开答案前的表现评分。每个词每天只有第一次正式词义评分影响 FSRS-6。
- 拼写有独立日期。失败后下一学习日再查。同日看过答案后的拼写可以练习，独立成功率只统计合格的检查。
- 先给到期词义、拼写和补练留出时间，再安排新词。预算已用完时自动新词可以为零，仍可主动加学。待学较久的词有保留名额。
- 一个词每天最多提交三次。间隔不够或今天没练完，可以留待下一学习日。
- 默认学习日从本机凌晨 4 点起算。当天启动后的自动新词安排固定，学习时间和自动新词上限从下一学习日开始生效。
- 生词本可以选一个重点义项，并确认用于填空的例句。阶段达标反映最近的回忆和拼写证据，旧版达标记录仍可查看。

## 数据

- 生词本、复习记录、个人释义和设置都在 `user_data/learning.sqlite3`，只存在这台电脑上，不在 Git 仓库里。
- 设置里可以导出 `.leafbackup` 文件，也能导入旧版 JSON。选择“合并备份”可补充词汇和历史，已有词保留本机排期、个人释义及设置。选择“完整恢复”会用备份替换词汇、学习记录和学习设置。
- 每个学习日首次改动已有数据前，Leaf 会保留一份 SQLite 快照。迁移、导入和批量修改前也会保存快照，位置在 `user_data/backups/`。移除的词可以在生词本的“回收站”恢复，原句和学习进度会随词保留。

## 词库

学习词库收录 84,236 条中文词条，基于 Open Dictionary v2.0（Wiktionary / Wiktextract）并做过本地修订；缺词时用 ECDICT 补充，界面会标出来源。审校记录见 [reviews/](reviews/README.md)，数据按 CC BY-SA 4.0 共享，许可见 `licenses/`。

生词本的核心释义是逐条整理的，记录和以后让 AI 继续整理新词的方法见 [definitions/README.md](definitions/README.md)。

## 开发

```powershell
python app.py --no-browser --port 49195 --data-dir <数据副本>   # 用副本测试，不碰真实生词本
python -m unittest discover -s tests
node --test tests/test_requests.cjs tests/test_study.cjs
powershell -ExecutionPolicy Bypass -File build.ps1
python tests/packaged_smoke.py
```

代码结构和约定见 [AGENTS.md](AGENTS.md)（给 AI 助手看，Claude Code 通过 `CLAUDE.md` 读取）。
