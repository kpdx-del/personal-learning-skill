# 个人学习系统 · Personal Learning Skill

把课程资料、真实作答和下次该练的题放在同一个本地学习库里。你可以在 Codex 里说“开始今天的复习”，也可以把纸笔作答拍照交给它，按原题的评分标准批改。学习库以 SQLite 保存记录，自动生成 Obsidian 或其他 Markdown 编辑器能打开的看板、复习队列和各科错题档案。

## 期末复习与可打印习题册

本仓库还提供可独立安装的 [exam-review](skills/exam-review/SKILL.md)。把整个 `skills/exam-review` 目录复制到 Codex 的个人技能目录后，可说「用 $exam-review 按老师的考纲生成分章习题册、评分卷和一页公式提要」。

默认使用「青墨 A4 练习纸」：微软雅黑正文、深青色小标题，每道题单独一页。你可以说「换成黑白宋体，增大字号，放宽答题横线」，也可以自行编辑 JSON，修改颜色、字体、页边距、正文行距和横线间距。首次试用可直接运行[原创示例和模板说明](skills/exam-review/references/chapter-packs.md)。

制作[分章详解册](skills/exam-review/references/answer-navigation.md)时，每页顶部可按章节或学生册页码查题。题头按知识点列出已核实的 PPT 页码，电子版点开原页后可返回对应解析。打印版保留相同的正文页码，便于纸笔练习时对照。

需要次日复测时，可以说“按复习清单里的错题出一份考纲内提高难度的复测卷”。[复测模式](skills/exam-review/references/chapter-packs.md#次日复测)把知识点与对应题号放在学生卷前页，后面每题标明考点，解析和评分另存。Obsidian 复习清单按学科折叠显示错因与记录，保留作答笔记入口。

## 在 Codex 里使用

1. 下载或克隆本仓库，将整个 [personal-learning](skills/personal-learning) 文件夹复制到 `~/.codex/skills/`。设置了 `CODEX_HOME` 时使用其下的 `skills/`。新会话中可用 `$personal-learning` 调用。
2. 告诉它“用个人学习系统，在我的文档目录新建学习库，先建数学和英语两科”。选一个单独的数据目录。建库与日常复习只需 Python 3.10+。
3. 将自己的目标和材料填入学科课程路线。说“根据这份笔记问我一道题”。有了实际作答，再记录表现。以后说“开始今天的复习”就能接着练。

| 你想做的事 | 系统如何配合 |
| --- | --- |
| 学会一个概念、独立解题 | 从已有尝试接着问，每次给一个提示。明确要完整解析时直接给。 |
| 完成工程交付 | 接手实现和验证，交代实测结果、假设与待实测项。 |
| 自己练判断，把其他工作交给 AI | 例如由 AI 绘制左右轮转速曲线，你来判断小车跑偏的原因。 |
| 记错题、备考或检验迁移能力 | 记录首错步骤、真实错因、复测日期和学习者证据，以独立表现更新等级。 |
| 出卷、批改纸笔作业 | 选已有空白卷，或从题库按五种方式组卷。学生卷、评分卷分别生成；根据核实后的照片转录和分步得分记账。 |

## 从命令行试用

以下命令在仓库根目录运行。在仓库旁创建一个独立学习库，命令中的路径也可以换成其他绝对路径。

```text
python -X utf8 -B skills/personal-learning/scripts/study.py --vault "../我的学习库" init 数学 英语
python -X utf8 -B skills/personal-learning/scripts/study.py --vault "../我的学习库" learn refresh
```

### 在 Obsidian 里练习

- **已有仓库**。把上面命令的 `--vault` 换成现有仓库内的新子目录，例如 `../我的笔记/课程学习`。在 Obsidian 文件列表打开 `课程学习/DASHBOARD.md`，右键添加书签。
- **新建独立仓库**。在 Obsidian 选择“打开本地文件夹为仓库”，选中刚建的学习库。左侧书签有“学习看板”和“今日复习”。注册后也可使用建库命令输出的看板链接。[Obsidian 仓库说明](https://obsidian.md/help/manage-vaults)
- **开始作答**。先登记一个真实知识点，再从看板或复习清单点“打开笔记”。在“独立作答”写下解法，在“订正与复测”接着写。回复 Codex“我写好了，请看这页”即可继续。刷新看板会保留手写的内容。[学习库使用说明](skills/personal-learning/assets/使用说明.md)
- **按星复习**。在看板点学科旁的“星标知识点与公式”，从三星往下看。每条公式可以单独定级，公式下方列出适用条件和题源。在作答页先看星级，写完再点开公式核对。
- **复盘纸卷**。批改后从看板的“错题”进入错误档案，点开学生卷、原答照片和该题的评分细则。所有这些入口使用库内相对链接，整库移动后仍可使用。

想试纸卷时，在自己的 Python 虚拟环境里安装可选依赖，再导入随附的三个原创或改编示例。以下命令能生成一份 15 分钟的 A4 学生卷和配套评分卷。输出的卷号可用于交卷和重练。

```text
python -m pip install -r skills/personal-learning/requirements-papers.txt
python -X utf8 -B skills/personal-learning/scripts/study.py --vault "../我的学习库" paper import 数学 "../我的学习库/examples/示例题包.json"
python -X utf8 -B skills/personal-learning/scripts/study.py --vault "../我的学习库" paper make 数学 章节专项 --chapter "导数与可微性" --count 1 --minutes 15
```

| 想了解什么 | 打开 |
| --- | --- |
| 学习、交付与混合模式怎样切换 | [Skill 入口](skills/personal-learning/SKILL.md) |
| 从提问、提示到独立复测 | [教学约定](skills/personal-learning/assets/LEARNING_RULES.md) |
| 登记实际作答、查看指标、修改时区或启用 Windows 提醒 | [学习库使用说明](skills/personal-learning/assets/使用说明.md) |
| 拆题入库、组卷、照片批改、错题变式 | [题库与纸卷](skills/personal-learning/assets/题库与纸卷.md) |

## 数据和验证

每位使用者从新库开始。新库中的 Git 忽略规则默认排除本人的资料、答卷和学习记录。命令行在本机读写文件。选择把材料交给带模型的客户端时，按该客户端的设置处理。更新 Skill 时替换安装目录，备份时复制自己的数据目录。

维护者可先安装纸卷依赖与[分章练习依赖](skills/exam-review/requirements.txt)，再在仓库根目录运行 `python -X utf8 -B -m unittest discover -s tests -v`。测试使用临时库和原创示例，不会向日常学习库写入记录。

## 许可证

项目采用 [GNU Affero General Public License v3.0 only](LICENSE)。纸卷模块调用 [PyMuPDF](https://github.com/pymupdf/PyMuPDF)、[Matplotlib](https://github.com/matplotlib/matplotlib) 与 [Pillow](https://github.com/python-pillow/Pillow)，依赖通过可选安装清单提供。
