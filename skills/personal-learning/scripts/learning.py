"""本地学习记录与间隔复习。各 Markdown 视图可由同一份记录重建。"""
import argparse
import json
import os
import re
import sqlite3
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from itertools import groupby
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import vault_notes

DAYS = (0, 1, 3, 7, 14, 30)
KINDS = {"回忆": 1, "解释": 2, "解题": 3, "迁移": 4}
RESULTS = ("通过", "错误", "提示")
LEVELS = ("待评估", "L1 了解", "L2 理解", "L3 掌握", "L4 迁移")
EMPTY = "暂无数据"
BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")


def named_zone(name):
    if name == "Asia/Shanghai":
        zone = BEIJING
    elif name == "UTC":
        zone = timezone.utc
    else:
        try:
            zone = ZoneInfo(name)
        except ZoneInfoNotFoundError:
            raise ValueError(f"无法读取时区 {name}，请检查名称并为当前 Python 安装 tzdata") from None
    return zone


def settings(root):
    cfg = json.loads((root / "settings.json").read_text(encoding="utf-8-sig"))
    alarm = datetime.strptime(cfg["reminder_time"], "%H:%M").time()
    return named_zone(cfg.get("study_timezone", "Asia/Shanghai")), named_zone(cfg["timezone"]), alarm


def connect(root):
    db = sqlite3.connect(root / "learning.sqlite3", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS topics (
            id INTEGER PRIMARY KEY, subject TEXT NOT NULL, title TEXT NOT NULL,
            source TEXT NOT NULL, created TEXT NOT NULL, exam TEXT,
            UNIQUE(subject, title)
        );
        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY, topic INTEGER NOT NULL REFERENCES topics(id),
            day TEXT NOT NULL, kind TEXT NOT NULL, result TEXT NOT NULL,
            evidence TEXT NOT NULL, mistake TEXT NOT NULL, cause TEXT NOT NULL,
            UNIQUE(topic, day, kind, result, evidence, mistake, cause)
        );
        CREATE TABLE IF NOT EXISTS reminders (day TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS core_topics (topic INTEGER PRIMARY KEY REFERENCES topics(id));
        CREATE TABLE IF NOT EXISTS topic_material (
            topic INTEGER PRIMARY KEY REFERENCES topics(id),
            lower_stars INTEGER NOT NULL CHECK(lower_stars BETWEEN 0 AND 2),
            formula TEXT NOT NULL, condition TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS error_details (
            attempt INTEGER PRIMARY KEY REFERENCES attempts(id), judgment TEXT NOT NULL,
            prevention TEXT NOT NULL
        );
    """)
    return db


@dataclass
class State:
    due: date
    stage: int = 0
    level: int = 0
    errors: int = 0
    last: date | None = None
    redo: date | None = None
    failed_on: date | None = None
    last_pass: date | None = None
    result: str = "待首考"


def apply_attempt(s, a):
    day = date.fromisoformat(a["day"])
    kind = KINDS[a["kind"]]
    repeat = s.failed_on == day
    if a["result"] != "通过":
        s.errors += 1
        s.level = min(s.level, kind - 1)
        s.stage = 1
        s.due = day + timedelta(days=1)
        s.redo = day
        s.failed_on = day
    elif repeat:
        # 当天订正只关闭重练；次日独立复测才能恢复等级。
        s.redo = None
    else:
        if kind < 4 or s.level >= 3:
            s.level = max(s.level, kind)
        s.last_pass = day
        if day >= s.due:
            following = min(s.stage + 1, len(DAYS) - 1)
            gap = DAYS[following] - DAYS[s.stage] if following > s.stage else 30
            s.stage = following
            s.due = day + timedelta(days=gap)
        s.redo = None
    s.last = day
    s.result = a["result"]


def overdue(due, today):
    return due < today


def course_route(folder):
    named = folder / f"{folder.name}课程路线.md"
    return named if named.is_file() else folder / "课程路线.md"


def subjects(root):
    return sorted(p.name for p in (root / "subjects").iterdir() if p.is_dir() and course_route(p).is_file())


def nonblank(value):
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("必填内容不能为空")
    return value


def formula_body(value):
    value = nonblank(value)
    for delimiter in ("$$", "$"):
        if value.startswith(delimiter) and value.endswith(delimiter):
            value = value[len(delimiter):-len(delimiter)].strip()
            break
    if not value or re.search(r"(?<!\\)\$", value):
        raise argparse.ArgumentTypeError("请给出一段 LaTeX 公式，或用一对 $$ 包住整段")
    return value


def atomic_text(path, body):
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.is_file() and path.read_text(encoding="utf-8") == body:
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(body)
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def cell(value):
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def table(headers, rows, empty=EMPTY):
    def line(values):
        return "| " + " | ".join(cell(v) for v in values) + " |"
    rows = list(rows)
    if not rows:
        return empty + "\n"
    return "\n".join([line(headers), line(["---"] * len(headers)), *(line(r) for r in rows)]) + "\n"


def ratio(n, d):
    return f"{100*n/d:.0f}%（{n}/{d}）" if d else EMPTY


def page(title, today, body):
    return f"# {title}\n\n截至 {today} · 自动生成。通过学习脚本更新记录。\n\n{body.rstrip()}\n"


@dataclass
class Item:
    topic: sqlite3.Row
    state: State
    attempts: list
    mistakes: list
    week_before: int | None
    retention: list
    repeats: int

    def exam_left(self, today):
        return (date.fromisoformat(self.topic["exam"]) - today).days if self.topic["exam"] else None

    def priority(self, today):
        exam = self.exam_left(today)
        return (not overdue(self.state.due, today), self.state.errors < 2,
                not self.topic["core"], exam is None or not 0 <= exam <= 14, self.state.due,
                exam if exam is not None and exam >= 0 else 10**6, self.topic["id"])


def collect(db, today):
    attempts = defaultdict(list)
    for a in db.execute("""SELECT a.*, d.judgment, d.prevention FROM attempts a
                           LEFT JOIN error_details d ON d.attempt=a.id WHERE day<=? ORDER BY day,a.id""", (today.isoformat(),)):
        attempts[a["topic"]].append(a)
    items = []
    cutoff = today - timedelta(days=7)
    for t in db.execute("""SELECT t.*, c.topic IS NOT NULL AS core,
                               CASE WHEN c.topic IS NOT NULL THEN 3 ELSE COALESCE(m.lower_stars, 0) END AS stars,
                               COALESCE(m.formula, '') AS formula, COALESCE(m.condition, '') AS condition
                           FROM topics t LEFT JOIN core_topics c ON c.topic=t.id
                           LEFT JOIN topic_material m ON m.topic=t.id
                           WHERE created<=? ORDER BY subject,t.id""", (today.isoformat(),)):
        s = State(date.fromisoformat(t["created"]))
        before = None
        mistakes, retention = [], []
        repeats = 0
        history = attempts[t["id"]]
        for a in history:
            day = date.fromisoformat(a["day"])
            if s.last_pass and s.last_pass < day and day >= s.due and s.last != day:
                retention.append(a["result"] == "通过")
            if a["result"] != "通过":
                repeats += int(s.errors > 0)
                mistakes.append(a)
            apply_attempt(s, a)
            if day <= cutoff:
                before = s.level
        items.append(Item(t, s, history, mistakes, before, retention, repeats))
    return items


def task_rows(due, today, root, directory):
    for i in due:
        t, s = i.topic, i.state
        exam = i.exam_left(today)
        flags = []
        if overdue(s.due, today):
            flags.append(f"逾期 {(today-s.due).days} 天")
        if s.errors >= 2:
            flags.append("重复失误")
        if t["core"]:
            flags.append("核心知识")
        if exam is not None and 0 <= exam <= 14:
            flags.append(f"距考试 {exam} 天")
        if s.redo == today:
            action = "遮住解析，重做首错步骤；次日换题复测"
        elif s.level >= 3:
            action = "换情境完成迁移题，说明方法适用条件"
        elif s.level == 2:
            action = "闭卷独立解题，保留完整过程"
        else:
            action = "闭卷回忆并解释，再独立尝试一道题"
        note = vault_notes.link(directory, vault_notes.answer_note(root, t), "打开笔记")
        yield (t["id"], t["subject"], vault_notes.starred_title(t), s.due, "、".join(flags) or "今日", action, note)


TASK_COLS = ("编号", "学科", "知识点", "复测日期", "优先依据", "行动", "独立作答")


def daily_list(due, today, root):
    return "\n\n".join(
        f"- **{subject} · {cell(title)}**　〔{number}〕 · {note}\n"
        f"  - {action}\n  - {flags} · 复测 {when}"
        for number, subject, title, when, flags, action, note in task_rows(due, today, root, root))


def folded(title, lines):
    return f"> [!note]- {title}\n" + "\n".join(f"> - {line}" for line in lines)


def topic_summary(i, root):
    t, s = i.topic, i.state
    note = vault_notes.link(root, vault_notes.answer_note(root, t), "打开笔记")
    details = [note, f"{LEVELS[s.level]} · 上次考核 {s.last or '—'} · {s.result} · 累计失误 {s.errors} 次",
               f"**来源**　{cell(vault_notes.reference(root, root, t['source']))}"]
    for a in reversed(i.mistakes):
        details.extend([f"**{a['day']} · {a['result']}**　{cell(a['mistake'])}",
                        f"**错因**　{cell(a['cause'])}"])
    return folded(f"{s.due} · {cell(vault_notes.starred_title(t))}　〔{t['id']}〕", details)


def error_notes(group, root, folder, evidence):
    notes = []
    for i in group:
        note = vault_notes.link(folder, vault_notes.answer_note(root, i.topic), "作答笔记")
        for n, a in enumerate(reversed(i.mistakes)):
            index = len(i.mistakes) - n
            title = f"{a['day']} · {cell(vault_notes.starred_title(i.topic))}　〔{i.topic['id']}〕· 记录 {index} · {a['result']}"
            notes.append(folded(title, [
                note,
                f"**错误现象**　{cell(a['mistake'])}",
                f"**原始判断**　{cell(a['judgment'] or '历史未单列')}",
                f"**根本原因**　{cell(a['cause'])}",
                f"**预防措施**　{cell(a['prevention'] or '历史未单列')}",
                f"**当次证据**　{cell(evidence(a, folder))}"]))
    return "\n\n".join(notes) or EMPTY


def render(root, db, today, export=False):
    items = collect(db, today)
    paper_links = vault_notes.graded_evidence(root, db)

    def evidence(attempt, directory):
        original = attempt["evidence"]
        if links := paper_links.get(attempt["id"]):
            return original + " · " + links
        return vault_notes.reference(root, directory, original)

    grouped = defaultdict(list)
    for i in items:
        grouped[i.topic["subject"]].append(i)
    due = sorted((i for i in items if i.state.due <= today or i.state.redo == today),
                 key=lambda i: i.priority(today))
    empty = "今日无待办" if items else EMPTY
    queue = ["[返回学习看板](./DASHBOARD.md)", "## 每日复习清单", daily_list(due, today, root) or empty, "## 全部条目"]
    if items:
        queue.append("日期为下次复测日。展开知识点查看错因、考核结果和来源。")
    else:
        queue.append(EMPTY)
    for name, group in grouped.items():
        queue.append(f"### {name} · {len(group)} 项")
        queue.extend(topic_summary(i, root) for i in sorted(group, key=lambda i: i.state.due))
    atomic_text(root / "REVIEW_QUEUE.md", page("跨学科复习队列", today, "\n\n".join(queue)))
    progress, metrics, distribution, change = [], [], [], []
    navigation = []
    for name in subjects(root):
        group = grouped[name]
        folder = root / "subjects" / name
        mastery = ratio(sum(i.state.level >= 3 for i in group), len(group))
        route = course_route(folder)
        for i in group:
            vault_notes.ensure_answer_note(root, i.topic, route)
        entry = "- " + vault_notes.link(root, route, name)
        entry += " · " + vault_notes.link(root, folder / "知识档案.md", "星标知识点与公式")
        entry += " · " + vault_notes.link(root, folder / "错误档案.md", "错题")
        catalog = folder / "question_bank" / "目录.md"
        if catalog.is_file():
            entry += " · " + vault_notes.link(root, catalog, "题库与已发卷")
        navigation.append(entry)
        progress.append((name, len(group) if group else EMPTY, mastery))
        retention = [r for i in group for r in i.retention]
        n_errors = sum(i.state.errors for i in group)
        first_solves = []
        for i in group:
            seen = set()
            failed_day = None
            for a in i.attempts:
                if a["day"] != failed_day and a["kind"] in ("解题", "迁移") and a["day"] not in seen:
                    first_solves.append(a["result"] == "通过")
                    seen.add(a["day"])
                if a["result"] != "通过":
                    failed_day = a["day"]
        metrics.append((name, ratio(sum(retention), len(retention)),
                        ratio(sum(i.repeats for i in group), n_errors), ratio(sum(first_solves), len(first_solves))))
        distribution.append((name, *(sum(i.state.level == n for i in group) if group else EMPTY for n in range(5))))
        paired = [i for i in group if i.week_before is not None]
        delta = [i.state.level - i.week_before for i in paired]
        week = (f"上升 {sum(d>0 for d in delta)} · 持平 {delta.count(0)} · 下降 {sum(d<0 for d in delta)}"
                if paired else EMPTY)
        change.append((name, week, len(paired) if paired else "—"))
        atomic_text(folder / "学习进度.md", page(name + " · 学习进度", today,
                    f"已登记知识点的 L3+ 比例：{mastery}\n\n近七日同项等级变化：{week}\n\n"
                    + vault_notes.link(folder, route, "查看课程路线与原资料")))
        cards = []
        ranked = sorted(group, key=lambda i: -i.topic["stars"])
        for stars, entries in groupby(ranked, key=lambda i: i.topic["stars"]):
            cards.append("## " + ("未标星", "一星", "二星", "三星")[stars])
            cards.extend(vault_notes.knowledge_entry(root, i.topic, LEVELS[i.state.level], i.state.due)
                         for i in entries)
        atomic_text(folder / "知识档案.md", page(name + " · 知识档案", today, "\n\n".join(cards) or EMPTY))
        atomic_text(folder / "错误档案.md", page(name + " · 错误档案", today,
                    error_notes(group, root, folder, evidence)))
        atomic_text(folder / "独立考核记录.md", page(name + " · 独立考核记录", today,
                    table(("编号", "知识点", "日期", "考核类型", "结果", "作答证据"), (
                        (i.topic["id"], i.topic["title"], a["day"], a["kind"], a["result"], evidence(a, folder))
                        for i in group for a in i.attempts))))
    if due:
        late = sum(overdue(i.state.due, today) for i in due)
        daily = f"今天有 {len(due)} 项复习，其中 {late} 项逾期。\n\n"
        daily += daily_list(due[:5], today, root)
    else:
        daily = "今天没有到期的复习。" if items else "还没有登记知识点。选择下面的学科即可开始。"
    dash = "## 今日复习\n\n" + daily.rstrip() + "\n\n[查看完整复习清单](./REVIEW_QUEUE.md)"
    dash += "\n\n## 选择学科\n\n" + "\n".join(navigation)
    if items:
        statistics = "\n".join((
            "## 各学科进度\n", table(("学科", "已登记知识点数", "已登记点中达到 L3+"), progress),
            "## 掌握分布\n", table(("学科", *LEVELS), distribution),
            "## 考核指标\n", table(("学科", "知识留存率", "重复错误率", "独立解题成功率"), metrics),
            "## 每周能力变化\n", table(("学科", "与七天前相比", "可比较知识点"), change),
            "百分比括号中为分子/分母。[查看指标定义](./使用说明.md#指标口径)。"))
        dash += "\n\n> [!info]- 查看学习统计\n" + "\n".join("> " + line for line in statistics.splitlines())
    else:
        dash += "\n\n学习统计：暂无数据。"
    dash += "\n\n[使用说明](./使用说明.md) · [教学规则](./LEARNING_RULES.md) · [题库与纸卷](./题库与纸卷.md)"
    atomic_text(root / "DASHBOARD.md", page("学习看板", today, dash))
    if export:
        archive = root / "archives"
        archive_tasks = table(TASK_COLS, task_rows(due, today, root, archive), empty)
        atomic_text(archive / f"{today}-每日清单.md", page("每日复习清单", today, archive_tasks))
    return len(due)


def parser(root):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="登记真实知识点，建立 D0 复习")
    add.add_argument("subject", choices=subjects(root))
    add.add_argument("title", type=nonblank)
    add.add_argument("--source", required=True, type=nonblank)
    add.add_argument("--exam", type=date.fromisoformat, help="此重点关联的考试日期")
    add.add_argument("--date", type=date.fromisoformat)
    add.add_argument("--stars", type=int, choices=range(4), default=0, help="重要程度，0 为未标星")
    mark = sub.add_parser("mark", help="设置知识点或公式的星级，0 表示取消星标")
    mark.add_argument("id", type=int)
    mark.add_argument("stars", type=int, choices=range(4))
    for command in (add, mark):
        formula = command.add_mutually_exclusive_group()
        formula.add_argument("--formula", type=formula_body, help="一段 LaTeX 公式")
        if command is mark:
            formula.add_argument("--clear-formula", action="store_const", const="", dest="formula")
        command.add_argument("--condition", type=nonblank, help="公式的适用条件")
    assess = sub.add_parser("assess", help="追加一次真实考核")
    assess.add_argument("id", type=int)
    assess.add_argument("kind", choices=KINDS)
    assess.add_argument("result", choices=RESULTS)
    assess.add_argument("--evidence", required=True, type=nonblank)
    assess.add_argument("--mistake", type=nonblank)
    assess.add_argument("--cause", type=nonblank)
    assess.add_argument("--judgment", type=nonblank)
    assess.add_argument("--prevent", type=nonblank)
    assess.add_argument("--date", type=date.fromisoformat)
    exam = sub.add_parser("exam", help="设置重点考试日或取消重点")
    exam.add_argument("id", type=int)
    dates = exam.add_mutually_exclusive_group(required=True)
    dates.add_argument("--date", type=date.fromisoformat)
    dates.add_argument("--clear", action="store_true")
    core = sub.add_parser("core", help="标记或撤销核心知识点")
    core.add_argument("id", type=int)
    core.add_argument("flag", choices=("on", "off"))
    gen = sub.add_parser("refresh", help="重新生成看板和队列")
    gen.add_argument("--export", action="store_true", help="另存当日清单")
    sub.add_parser("tick", help="任务计划程序入口，按设定时区每日提醒")
    return cli


def mark_topic(db, topic_id, stars, formula, condition):
    row = db.execute("""SELECT COALESCE(m.formula, '') AS formula, COALESCE(m.condition, '') AS condition FROM topics t
                        LEFT JOIN topic_material m ON m.topic=t.id WHERE t.id=?""", (topic_id,)).fetchone()
    if row is None:
        raise ValueError("找不到这个知识点编号")
    expression = row["formula"] if formula is None else formula
    if condition and not expression:
        raise ValueError("请先登记公式，再填写适用条件")
    scope = row["condition"] if expression == row["formula"] else ""
    if condition is not None:
        scope = condition
    # 三星沿用已有核心知识点记录，旧库与原来的复习、组卷优先级共用同一标记。
    if stars == 3:
        db.execute("INSERT OR IGNORE INTO core_topics(topic) VALUES(?)", (topic_id,))
    else:
        db.execute("DELETE FROM core_topics WHERE topic=?", (topic_id,))
    db.execute("""INSERT INTO topic_material(topic,lower_stars,formula,condition) VALUES(?,?,?,?)
                  ON CONFLICT(topic) DO UPDATE SET lower_stars=excluded.lower_stars,
                  formula=excluded.formula, condition=excluded.condition""",
               (topic_id, stars if stars < 3 else 0, expression, scope))


def record(db, args, today):
    if args.command == "mark":
        mark_topic(db, args.id, args.stars, args.formula, args.condition)
        return
    if args.command == "core":
        if not db.execute("SELECT 1 FROM topics WHERE id=?", (args.id,)).fetchone():
            raise ValueError("找不到这个知识点编号")
        if args.flag == "on":
            db.execute("INSERT OR IGNORE INTO core_topics VALUES(?)", (args.id,))
        else:
            db.execute("DELETE FROM core_topics WHERE topic=?", (args.id,))
        return
    if args.command == "exam":
        cur = db.execute("UPDATE topics SET exam=? WHERE id=?",
                         (str(args.date) if args.date else None, args.id))
        if not cur.rowcount:
            raise ValueError("找不到这个知识点编号")
        return
    day = args.date or today
    if day > today:
        raise ValueError("学习或考核日期不能晚于当前学习日")
    if args.command == "add":
        cur = db.execute("INSERT INTO topics(subject,title,source,created,exam) VALUES(?,?,?,?,?)",
                         (args.subject, args.title, args.source, str(day), str(args.exam) if args.exam else None))
        if args.stars or args.formula or args.condition:
            mark_topic(db, cur.lastrowid, args.stars, args.formula, args.condition)
        return cur.lastrowid
    t = db.execute("SELECT created FROM topics WHERE id=?", (args.id,)).fetchone()
    if not t:
        raise ValueError("找不到这个知识点编号")
    last = db.execute("SELECT MAX(day) FROM attempts WHERE topic=?", (args.id,)).fetchone()[0]
    if str(day) < (last or t["created"]):
        raise ValueError("考核日期必须在登记日及上次考核日当天或之后")
    details = (args.mistake, args.cause, args.judgment, args.prevent)
    if args.result != "通过" and not all(details):
        raise ValueError("失误必须记录 --mistake、--judgment、--cause 和 --prevent")
    if args.result == "通过" and any(details):
        raise ValueError("依赖提示或答错请选相应结果，并另记独立复测")
    cur = db.execute("""INSERT INTO attempts(topic,day,kind,result,evidence,mistake,cause)
                  VALUES(?,?,?,?,?,?,?)""",
               (args.id, str(day), args.kind, args.result, args.evidence, args.mistake or "", args.cause or ""))
    if args.result != "通过":
        db.execute("INSERT INTO error_details VALUES(?,?,?)", (cur.lastrowid, args.judgment, args.prevent))
    return cur.lastrowid


def dashboard_is_current(root, today):
    dashboard = root / "DASHBOARD.md"
    if not dashboard.is_file():
        return False
    with dashboard.open(encoding="utf-8") as stream:
        return any(stream.readline().startswith(f"截至 {today} ·") for _ in range(3))


def run(root, argv=None, now=None, notify=None):
    args = parser(root).parse_args(argv)
    study_zone, zone, alarm = settings(root)
    now = now.astimezone(zone) if now else datetime.now(zone)
    today = now.astimezone(study_zone).date()
    alarm_day = str(now.date())
    notify_now = args.command == "tick" and now.time() >= alarm
    if args.command == "tick" and not notify_now and dashboard_is_current(root, today):
        return
    db = connect(root)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if args.command in ("add", "assess", "exam", "core", "mark"):
                topic_id = record(db, args, today)
            if notify_now:
                sent = db.execute("SELECT 1 FROM reminders WHERE day=?", (alarm_day,)).fetchone()
                if sent and dashboard_is_current(root,today):
                    return
        # 原始记录先提交。刷新失败时只需执行 refresh。生成视图时锁住同库写操作。
        with db:
            db.execute("BEGIN IMMEDIATE")
            count = render(root, db, today, getattr(args, "export", False))
            if notify_now:
                if db.execute("SELECT 1 FROM reminders WHERE day=?", (alarm_day,)).fetchone():
                    return
                if count:
                    if notify is None and os.name != "nt":
                        raise ValueError("桌面提醒支持 Windows，查看复习清单请运行 learn refresh")
                    (notify or os.startfile)(str(root / "REVIEW_QUEUE.md"))
                db.execute("INSERT INTO reminders VALUES(?)", (alarm_day,))
            if args.command == "add":
                print(f"知识点编号 {topic_id}")
            print(f"{today} · 每日复习 {count} 项")
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit("请使用 study.py --vault 学习库路径 learn 子命令")
