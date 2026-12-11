"""生成可移动的 Obsidian 笔记和指向实际学习材料的链接。"""
import json
import os
import time
from pathlib import Path
from urllib.parse import quote


def containing_vault(root):
    for directory in (root, *root.parents):
        if (directory / ".obsidian").is_dir():
            return directory
    return root


def link(directory, target, label, fragment=""):
    relative = Path(os.path.relpath(target, directory)).as_posix()
    if not relative.startswith("../"):
        relative = "./" + relative
    href = quote(relative, safe="/")
    if fragment:
        href += "#" + quote(fragment, safe="=^")
    return f"[{label}]({href})"


def reference(root, directory, value):
    """自由文本照录。库内真实文件可带笔记标题或 PDF 页码。"""
    filename, _, fragment = value.partition("#")
    if not filename or value.startswith(("http://", "https://")):
        return value
    path = root / filename
    if path.suffix.lower() not in {".md", ".pdf", ".canvas", ".base", ".png", ".jpg", ".jpeg",
                                  ".webp", ".svg", ".mp3", ".wav", ".m4a", ".mp4"}:
        return value
    try:
        vault = containing_vault(root)
        if not Path(os.path.abspath(path)).is_relative_to(vault):
            return value
        target = path.resolve()
        if target.is_relative_to(vault) and target.is_file():
            label = target.name + (f" · {fragment}" if fragment else "")
            return link(directory, target, label.replace("[", "［").replace("]", "］"), fragment)
    except (OSError, ValueError):
        pass  # 作答转录和自由文本并不一定是合法文件名。
    return value


def answer_note(root, topic):
    return root / "subjects" / topic["subject"] / "笔记" / f"K{topic['id']:04}.md"


STAR_GOALS = ("未标星", "理解条件，给式会用", "能解释原理或从定义推导", "能闭卷复述或默写，并独立应用")


def starred_title(topic):
    title = " ".join(topic["title"].splitlines())
    return "★" * topic["stars"] + " " + title if topic["stars"] else title


def knowledge_entry(root, topic, mastery, due):
    note = answer_note(root, topic)
    folder = note.parent.parent
    key = note.stem
    lines = [f"**{starred_title(topic)}** · {STAR_GOALS[topic['stars']]} ^star-{key.lower()}"]
    if topic["formula"]:
        lines.append("$$\n" + topic["formula"] + "\n$$")
        if topic["condition"]:
            lines.append("适用条件：" + topic["condition"])
    lines.append("题源：" + reference(root, folder, topic["source"]))
    lines.append(f"{key} · {mastery} · 下次复测 {due} · {link(folder, note, '打开笔记')}")
    return "\n\n".join(lines)


def ensure_answer_note(root, topic, route):
    path = answer_note(root, topic)
    embed = f"![[../知识档案#^star-{path.stem.lower()}]]"
    details = link(path.parent, path.parent.parent / "知识档案.md", "查看知识点与公式", "^star-" + path.stem.lower())
    focus = f"{embed}\n\n{details}\n"
    if path.exists():
        if topic["stars"] or topic["formula"]:
            # 为旧版手写笔记补一次引用。改星与改公式只更新引用的知识档案。
            with path.open("r", encoding="utf-8") as stream:
                has_embed = any(embed in line for line in stream)
            if not has_embed:
                with path.open("a", encoding="utf-8") as stream:
                    stream.write("\n\n" + focus)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    title = " ".join(topic["title"].splitlines())
    alias = json.dumps(title, ensure_ascii=False)
    source = reference(root, path.parent, topic["source"])
    body = (f"---\naliases: [{alias}]\n---\n\n# {title}\n\n"
            f"{link(path.parent, route, topic['subject'])} · "
            f"{link(path.parent, root / 'REVIEW_QUEUE.md', '复习清单')}\n\n"
            f"题源：{source}\n\n{focus}\n## 独立作答\n\n"
            "<!-- 每次练习另起一段，记下日期、题号和看到提示前的原答。 -->\n\n"
            "## 订正与复测\n\n<!-- 记录首错步骤、核实依据和下次怎样检查。 -->\n")
    try:
        with path.open("x", encoding="utf-8") as output:
            output.write(body)
    except FileExistsError:
        return


def paper_files(root, paper):
    subject = root / "subjects" / paper["subject"]
    category = "mock_exams" if paper["mode"] == "模拟考试" else "worksheets"
    name = paper["id"] + ".pdf"
    return subject / category / name, subject / "answer_keys" / name


def graded_evidence(root, db):
    """按已记账的作答编号定位题目、已核实的照片页和批改报告，包括旧版记录。"""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_grades'").fetchone():
        return {}
    rows = db.execute("""SELECT g.attempt, g.question, g.entry, p.id, p.subject, p.mode
                         FROM paper_grades g JOIN papers p ON p.id=g.paper
                         WHERE g.attempt IS NOT NULL""")
    result = {}
    for row in rows:
        folder = root / "subjects" / row["subject"]
        entry = json.loads(row["entry"])
        student, _ = paper_files(root, row)
        paths = [("学生卷", student, "")]
        scans = folder / "submissions" / entry["work"]
        for n in entry["mark"]["pages"]:
            paths.append((f"原答第{n}页", scans / f"{n:03}.png", ""))
        paths.append(("逐项评分", folder / "grading" / (row["id"] + ".md"), f"Q{row['question']:04d}"))
        result[row["attempt"]] = " · ".join(link(folder, p, label, anchor)
                                           for label, p, anchor in paths if p.is_file())
    return result


def seed_bookmarks(root):
    # 嵌入现有仓库时，由该仓库的使用者管理书签和界面配置。
    if containing_vault(root) != root:
        return
    config = root / ".obsidian"
    config.mkdir(exist_ok=True)
    now = int(time.time() * 1000)
    items = [{"type": "file", "ctime": now, "path": path, "title": label}
             for path, label in (("DASHBOARD.md", "学习看板"), ("REVIEW_QUEUE.md", "今日复习"))]
    try:
        with (config / "bookmarks.json").open("x", encoding="utf-8") as stream:
            json.dump({"items": items}, stream, ensure_ascii=False, indent=2)
    except FileExistsError:
        return


def open_uri(path):
    return "obsidian://open?path=" + quote(str(path.resolve()), safe="")
