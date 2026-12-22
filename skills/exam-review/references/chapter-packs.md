# 分章习题册与自定义模板

做分章详解或给现有答案册增加导航时，先按[分章详解与课件跳转](answer-navigation.md)整理题目和课件页的对应关系。下方命令生成基础纸卷，带原页跳转的电子册另按该流程编排和检验。

默认使用 **青墨 A4 练习纸**。学生卷每题独占一页并留连续手写区，评分卷按步骤给分，公式提要单独成册。默认正文是 11.8 pt 微软雅黑，标题用微软雅黑粗体，公式用 STIX。正文为深蓝灰色，小标题为深青色，左右页边距 48 pt，答题横线间距 26 pt。

你可以直接对 Codex 说：“换成黑白宋体，页边距放宽一点，答题横线用 32 pt。”也可以复制[默认模板](../assets/default-theme.json)，按下表修改并在生成时传入 `--theme`。未指定的项目沿用默认值。

| 想改什么 | JSON 字段 | 单位或写法 |
| --- | --- | --- |
| 主题名 | `name` | 生成后显示的名称 |
| 正文与公式颜色、小标题、注释、横线 | `ink`、`accent`、`muted`、`rule` | 六位十六进制颜色，例如 `#176568` |
| 中文字体 | `body_font`、`heading_font` | 已安装的 Windows 字体文件名，如 `simsun.ttc`、`simhei.ttf`；也可给模板旁的相对路径或绝对路径。使用 ReportLab 支持的 TrueType 字体 |
| 数学字体 | `math_fontset` | Matplotlib MathText 字体组，如 `stix`、`dejavuserif`、`cm` |
| 主标题、小标题、正文、独立公式字号 | `title_pt`、`heading_pt`、`body_pt`、`formula_pt` | pt |
| 左右页边距、答题横线间距 | `margin_pt`、`answer_line_pt` | pt，72 pt 等于 1 英寸 |
| 正文行距 | `line_height` | 字号倍数，默认 1.65；较高的分式会自动增加行高 |

例如，[黑白宋体 · 宽行](../assets/print-theme.json) 保留相同题目、分值和公式，改用宋体正文、黑体标题，把页边距调为 56 pt，横线调为 32 pt。喜欢这个效果可以直接使用。若需更多配色灵感，可选用 Anthropic 的 [theme-factory](https://github.com/anthropics/skills/tree/main/skills/theme-factory)，再将选好的颜色和本机字体填进模板。

## 在 Windows 试用

使用 Python 3.11 或更高版本。在安装包的 `exam-review` 目录中运行以下 PowerShell 命令。生成 PDF 所需的 Python 依赖在 [requirements.txt](../requirements.txt) 中。要同时生成逐页 PNG，请安装 Poppler 并让 `pdftoppm` 可在命令行中运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/chapter_pack.py assets/example.json --out out/default
.\.venv\Scripts\python.exe scripts/chapter_pack.py assets/example.json --theme assets/print-theme.json --out out/print --preview out/print-preview --reuse
```

第二条生成命令首次运行时登记校验记录；相同输入再次执行会校验并复用已有成品。更改题稿、模板或字体后会重新生成。每次生成会输出模板名称。先看学生卷的手写区域，再检查评分卷与提要的公式和换行。大字号或宽边距导致一页放不下时，按报错调整字号或拆分该页内容。

## 如何填写自己的题目

复制[原创示例题稿](../assets/example.json)。`questions` 保存题干、出处、建议时间和分步答案；题目分值由 `answer` 内各步的 `points` 相加。题干和答案可用 `[[变量]]` 或 `[[变量:.2f]]` 引用 `values`；`computed` 按顺序对已有变量做四则运算或乘方。数学片段用美元符号包围，长公式单独成段。

`answer_pages` 按题号编排评分卷，每道题出现一次。`sheet_pages` 的每组小节占一页提要。题目附图时，`figure.file` 指向题稿旁或相对位置的 PDF，`page` 从 1 起算，`box` 为从左上角起算的归一化裁切坐标，`width` 为印刷宽度（pt）。从教材改编的题目应保留原题号、页码和改动说明。

## 次日复测

在技能目录用[复测示例](../assets/retest-example.json)试印。示例沿用上面的匀速运动练习，把直接求位置改成反推起点、辨析实验记录。真实出卷时用本班考纲和最新作答替换模拟内容。

```powershell
.\.venv\Scripts\python.exe scripts/chapter_pack.py assets/retest-example.json --out out/retest --preview out/retest-preview --reuse
```

1. 先查复习清单和错因，按同一知识点合并多次失误。对照考纲核实知识点、要求深度和已学范围，按复习预算分配题数。没写过的原题另列，已经口答的知识点可以独立复测。
2. 在题稿顶层加入 `mode` 字段并设为 `"retest"`。给每个 `sheet_pages` 小节填写唯一 `id`（如 `K1`）、简短纯文字 `title` 与 `body`。正文写要点或回忆问题，不放本卷解法。`scope` 写练习范围与用时说明。
3. 每题的 `topics` 采用编号数组，如 `["K1", "K2"]`。`source` 写题目来源和考纲位置，印在学生卷。`challenge` 写相对上次新增的推理步骤，只印在评分卷。沿用 `answer_pages` 安排解析，按题号顺排。
4. 脚本检查编号、覆盖、出处和难度说明是否齐全。出题者逐题对照考纲和原作答，确认增加了有效判断，且无超纲要求。没有范围依据的题先留待核实。自编、改编和原题分清来源。
5. 学生习题册先列知识点与对应题号，再另起页逐题标注知识点并留手写区。解析与评分另存一份，附学生卷页码。逐页查看预览，试算答案，核对总时长与分值。先交付学生卷，作答后再对照评分卷。实际题稿、答题证据和私人路径只保存在本地学习库。

常规分章题稿省略 `mode` 即可继续生成原来的三份 PDF。生成器只排版已核实的题稿。次日定时任务需在执行时读取最新记录、拟题再调用生成器。
