# Leaf 1.3 · 阅读词典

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

- **今日任务**：今天到期的词加上今天的新词（默认 10 个），打开就能学完，不用等到某个时间点。学完还想学，可以一组组加学新词。
- **当场再练**：答“不记得”隔 3 个词再出现，答“费力想起”隔 5 个词再出现，答“记得”才算完成。
- **按天安排间隔**：使用 FSRS-6，不设分钟级学习步骤。每个词每天只有第一次回答交给 FSRS；当天的再练只巩固，不改变下次复习时间。
- **会用而不只是认得**：熟悉的词交替练“看句子写出这个词”，例句在你的原句、你的造句和词典例句之间轮换。词典例句只用和【常用】释义同一个意思的句子，上方提示的就是那一行释义。可在设置里关闭。
- **学习日**从本机凌晨 4 点开始。目标记住率默认 90%，可选 85% / 95%。复习页的“隔天回忆成功率”只看间隔至少一天的看词回忆。

依据：[py-fsrs](https://github.com/open-spaced-repetition/py-fsrs)、[Anki 的 desired retention 说明](https://docs.ankiweb.net/deck-options.html#desired-retention)，以及检索练习和间隔练习的研究（出处见设置页“复习是怎样安排的”）。

## 数据

- 生词本、复习记录、个人释义和设置都在 `user_data/learning.sqlite3`，只存在这台电脑上，不在 Git 仓库里。
- 设置里可以导出 / 导入完整备份；合并时本机已有的进度和个人释义优先。升级和批量修改前会自动备份到 `user_data/backups/`。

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
