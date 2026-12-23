# 核心释义：写法与流程（给 AI 和人看）

“核心释义”由人工或 AI 逐条整理。这个目录记录**整理过哪些词、用的什么写法**，下次只需要整理新增的词。

台账 `core.json` 会打包进 Leaf.exe：**查任何词**（收没收进生词本都一样）时，只要台账里有这个词（或它的原形），就显示整理过的释义；你在 App 里自己改写的释义仍然优先。所以整理分两种：生词本里的新词（下面的“四步”），和词典里还没整理的常用词（见“整理词典常用词”）。

## 文件

| 文件 | 作用 |
|---|---|
| `core.json` | **台账**：所有整理过的词 → `{"text": 释义, "batch": 批次名}`。判断“上次弄了哪些”以它为准。 |
| `batches/*.txt` | 每一批写好的释义原文（可复用、可审阅）。文件名就是批次名，如 `2026-11-27-base-forms`。 |
| `base-forms.json` | 生词本里“变形 / 派生词 → 原形”的处理清单：`convert` 已换成原形，`keep` 刻意保留原词并写明原因。 |
| `skip.json` | 词典常用词里刻意不写的词（只有人名、地名意思的），`words` 命令会跳过。 |
| `variants.json` | 拼写变体 → 台账里的词（globalisation → globalization）。变体没有自己的释义时，显示对应词的释义。 |
| `gist.json`、`gist-batches/` | 一句话释义台账和每批原文，见“一句话释义”。 |
| `LOG.md` | 每次应用批次自动追加一行记录。 |
| `inbox/` | `pending` 命令生成的待整理清单（来自本机生词本，不提交到 Git）。 |

第一批 916 条在 `batches/2026-11-23-core.txt`，改写前的旧释义存档在 `history/2026-11-23-previous.json`。

## 下次让 AI 整理新词：四步

```bash
python scripts/definitions.py status        # 看看有多少新词待整理、哪些被手动改过
python scripts/definitions.py pending       # 生成 definitions/inbox/pending-日期.txt
```

1. 把 `inbox/pending-日期.txt` 交给 AI，让它按下面的规则在每个 `词|` 后面写释义，并另存为 `definitions/batches/日期-简短说明.txt`（例如 `2026-12-10-new-words.txt`）。每个词上面的 `#` 注释行给出了现在的释义、词典义项和原形建议，可作参考。
2. 检查格式：`python scripts/definitions.py check definitions/batches/文件名.txt`
3. 应用：`python scripts/definitions.py apply definitions/batches/文件名.txt`
   - 会先自动备份学习数据 `文档/tools data/Leaf/learning.sqlite3`。台账更新后，重启源码版或重新打包 `Leaf.exe` 即可使用新释义。
   - App 里的个人释义和来源不明的旧版释义默认保留。`--force` 会移除对应的本地覆盖，让词条使用新台账。
   - 更新 `core.json` 和 `LOG.md`，把批次文件一起提交到 Git。

## 整理词典常用词（不在生词本里的）

```bash
python scripts/definitions.py words --count 1000      # 按词频取下一批未整理的原形，每 250 个一块写到 inbox/
```

每块文件开头写好了规则，每个词上面有词典义项和 ECDICT 释义作参考（常用虚词的词典义项常缺基本意思，以对英语的了解为准）。把释义写成 `definitions/batches/日期-dict-N.txt`，然后 `check`、`audit`（列出和词典义项对不上的【常用】行，供核对，常有误报）、`apply`（这些词不在生词本，只记入台账）。重新打包后生效。

按清单分轮补词：`rounds/` 里是各轮词表，`python scripts/definitions.py words --count N --list definitions/rounds/round-1-exam.txt` 取其中还没写的词（主词典没有词条的也能取）。

如果新词里有变形或派生词（frenzies、ostentatiously…），先运行 `python scripts/definitions.py forms` 看建议，把确认要换的写进 `base-forms.json` 的 `convert`，运行 `python scripts/definitions.py convert definitions/base-forms.json`，再为这些原形写释义并 apply。

## 一句话释义（gist）

释义列表下面的义项告诉你“有哪些意思”，一句话释义告诉你“这个词到底在描绘什么、什么时候用它而不用近义词”。台账是 `gist.json`（`{词: {"text", "batch"}}`），打包进 Leaf.exe，查词和复习时显示在释义列表上方，标签“一句话释义”；它和个人改写的释义并存，不进数据库，拼写题不显示。

**标准只有一份：[GIST-REWORK.md](GIST-REWORK.md) §3（判定四问）和 §6（写法、范例）。** 写和审用同一套规则，生成的文件头里都带着，读文件要连文件头一起读。

**没有独立审查者的“合格”，就应用不了。** `gist-apply` 只收 `rework2-` 开头的批次，而且逐条查 `gist-review.tsv`：判定按文字记，改一个字就要重审。审的人不能是写的人，提示词在 GIST-REWORK.md §4.1；每份审查文件混了 10 条已知答案，抓不出来整份作废。

生词本加了新词以后：

```bash
python scripts/definitions.py gist-pending --scope collection   # 还没有一句话的词，写成 inbox/gist-repair/rework2-QN-NNN.txt
# 每行写成“词|抓手|一句话”，存成 definitions/gist-batches/rework2-QN-NNN.txt
python scripts/definitions.py gist-check definitions/gist-batches/rework2-QN-001.txt --chunk definitions/inbox/gist-repair/rework2-QN-001.txt
python scripts/definitions.py gist-review --batch-file definitions/gist-batches/rework2-QN-001.txt   # 审查文件写到 inbox/review/，每个文件交给一个新的审查者
python scripts/definitions.py gist-verdict batch-QN-001-001     # 收审；没过的改了再送
python scripts/definitions.py gist-apply definitions/gist-batches/rework2-QN-001.txt
python scripts/definitions.py gist-progress                     # 各队列的进度，“生词本新词，还没审”单独一行，最后一行是下一步该跑的命令
```

没过审又还没应用的新词，再跑一次 `gist-pending` 会带着审查者的理由重新列出来。词要先有核心释义（`core.json`）才能写一句话，没有的会单独提醒。做完提交 `gist.json`、`gist-review.tsv`、批次文件和 `LOG.md`，重新打包生效。

想抽查现有的：`gist-review --sample A:303 --seed <没用过的数>`（层或队列都行，加 `--unreviewed` 只抽没审过的），过关标准见 GIST-REWORK.md §8。各词的层级和“多个来源”标记在 `gist-tiers.json`，冻结的队列在 `rework/queues.tsv`，写了三次都没过的词记在 `rework/hard.txt`。写成 `词|-` 表示这个词不需要一句话，App 里不显示。`!词 问题` 这样的行会收进 `inbox/core-flags.txt`，用来记释义列表本身的问题。以前的做法和分层标准的来历见 [GIST-REPAIR.md](GIST-REPAIR.md)，已不再使用。

## 释义写法（必须遵守，`check` 会检查）

一条释义 = 若干行，每行一个意思。批次文件里一行写一个词：`词|第一行||第二行||第三行`。

```
prompt|【常用】动词：促使，导致（prompt sb to do）||【常用】形容词：迅速的，及时的||【常用】名词：提示；（AI）提示词||动词：提示，提词||副词：promptly 迅速地；准时地（加 -ly）
```

App 里显示为：

```
[常用] 动词：促使，导致（prompt sb to do）
[常用] 形容词：迅速的，及时的
[常用] 名词：提示；（AI）提示词
       动词：提示，提词
       副词：promptly 迅速地；准时地（加 -ly）
```

规则：

1. **一行一个意思**，格式 `词性：释义`。词性只用：名词、动词、形容词、副词、介词、连词、感叹词、代词、短语、限定词、数词、前缀、后缀。用全角冒号“：”。
2. **常用的放上面并标注**：最常见的意思写在第一行，行首加 `【常用】`；其他也很常见的意思同样加 `【常用】`；不常用的放在后面、不加标注。第一行必须是 `【常用】`，所有 `【常用】` 行都排在普通行前面。
3. **简洁准确**：每行一般 25 字以内（上限 70 字），用常见、易懂的中文对应词，意思相近的用“，”或“；”并在一行；差别明显的分成两行（例如 bore 的“使厌烦”和“钻孔”）。
4. **只写值得记的义项**，1–4 行为宜（上限 6 行）。生僻、专业、过时的义项留给词典的“更多常用义 / 专业用法”，不要写进来。
5. **关键搭配放括号**：`（be riveted）`、`（on the verge of）`、`（prompt sb to do）`。
6. **学原形**：词头用原形（frenzy 而不是 frenzies，ostentatious 而不是 ostentatiously）。
   - 派生词在原形下面加一行，写出派生形式和构词：`副词：ostentatiously 炫耀地，招摇地（加 -ly）`、`名词：forthrightness 直率（加 -ness）`。
   - 不规则动词在最常用那行注明变化：`（lie-lay-lain）`、`（strike-struck-struck）`。
   - 意思已经变了的派生词保留原词（见 `base-forms.json` 的 `keep`，例如 interment、utterly）。
7. 词头小写、与生词本里的写法完全一致；短语照写（`catch wind of`）。
8. 中文要自己组织，不要整段照抄商业词典；不确定的意思宁可不写。

## 给 AI 的提示词（可直接复制）

> 请阅读 `definitions/README.md`，按其中“释义写法”为 `definitions/inbox/pending-日期.txt` 里的每个词写核心释义，输出到 `definitions/batches/日期-new-words.txt`，然后运行 `python scripts/definitions.py check` 修正所有问题，再运行 `apply`，最后运行测试并提交。
