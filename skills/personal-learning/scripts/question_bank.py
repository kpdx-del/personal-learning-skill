"""核验后的单题、资料拆分草稿、选题与已发卷档案。"""
import hashlib
import json
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pymupdf
import learning

MODES = ("基础训练", "章节专项", "错题专项", "综合训练", "模拟考试")
ORIGINS = ("高校原题", "用户提供原题", "改编题", "AI原创题")
ANSWER_MARKER = re.compile(r"【\s*(?:参考答案|答案|解析|评分标准)\s*】|^\s*(?:参考答案|答案|解析|评分标准|解答|solutions?|answers?)\s*[:：]", re.I | re.M)


def schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS bank_questions(
            id INTEGER PRIMARY KEY, subject TEXT NOT NULL, fingerprint TEXT NOT NULL,
            content TEXT NOT NULL, UNIQUE(subject,fingerprint));
        CREATE TABLE IF NOT EXISTS bank_origins(
            question INTEGER NOT NULL REFERENCES bank_questions(id), source TEXT NOT NULL,
            UNIQUE(question, source));
        CREATE TABLE IF NOT EXISTS papers(
            id TEXT PRIMARY KEY, subject TEXT NOT NULL, mode TEXT NOT NULL, minutes INTEGER NOT NULL,
            created TEXT NOT NULL, listing TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS paper_grades(
            paper TEXT NOT NULL REFERENCES papers(id), question INTEGER NOT NULL REFERENCES bank_questions(id),
            entry TEXT NOT NULL, attempt INTEGER REFERENCES attempts(id), PRIMARY KEY(paper,question));
        CREATE TABLE IF NOT EXISTS chapter_scope(subject TEXT NOT NULL, chapter TEXT NOT NULL, PRIMARY KEY(subject,chapter));
        CREATE TABLE IF NOT EXISTS retry_papers(parent TEXT NOT NULL REFERENCES papers(id), signature TEXT NOT NULL,
            child TEXT NOT NULL REFERENCES papers(id), PRIMARY KEY(parent,signature));
    """)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def fields(record, names):
    for name in names.split():
        if not isinstance(record.get(name), str) or not record[name].strip():
            raise ValueError(f"缺少文本字段 {name}")


def positive(value, name):
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} 必须为正整数")
    return value


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def inspect_source(path):
    """按原顺序抽取文本。保留页/幻灯片及题组定位，扫描页显式标记。"""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        with pymupdf.open(path) as doc:
            pages = [(f"页 {n}", p.get_text(sort=True)) for n, p in enumerate(doc, 1)]
    elif ext in (".docx", ".pptx"):
        with ZipFile(path) as archive:
            if ext == ".docx":
                parts = ["word/document.xml"]
            else:
                parts = sorted((n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                               key=lambda n: int(re.search(r"(\d+)\.xml", n)[1]))
            pages = []
            for n, part in enumerate(parts, 1):
                tree = ET.fromstring(archive.read(part))
                paragraphs = ["".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                              for p in tree.iter() if p.tag.endswith("}p")]
                pages.append((f"幻灯片 {n}" if ext == ".pptx" else "正文", "\n".join(paragraphs)))
    elif ext in (".md", ".txt"):
        pages = [("正文", path.read_text(encoding="utf-8-sig"))]
    else:
        raise ValueError("资料拆分支持 PDF、DOCX、PPTX、Markdown、UTF-8 TXT；其他格式请保留原件并选录")
    drafts = []
    section, current = "", None
    in_code = False
    for label, body in pages:
        if not body.strip():
            drafts.append({"位置": label, "状态": "整页待看图", "文本": ""})
            current = None
            continue
        for line in body.splitlines():
            if line.lstrip().startswith(("```","~~~")):
                in_code = not in_code
            heading = not in_code and re.match(r"^(?:#{1,6}\s+|[一二三四五六七八九十]+、\s*)(.+)", line)
            number = not in_code and re.match(r"^\s*(?:\*\*)?(?:第\s*(\d+)\s*题|(\d+)[.)、．](?!\d))(?:\*\*)?\s*(.*)", line)
            if heading:
                section, current = line.strip(), None
            if number or current is None:
                current = {"位置": label, "题组": section, "题号": (number[1] or number[2]) if number else "",
                           "状态": "待核对原件", "文本": ""}
                drafts.append(current)
            if line.strip():
                current["文本"] += line + "\n"
                current["结束位置"] = label
    return {"原件": str(path.resolve()), "sha256": digest(path), "草稿": drafts}


def add_pack(db, subject, pack):
    if not isinstance(pack, list) or not pack:
        raise ValueError("题包必须为非空 JSON 数组")
    added = []
    for item in pack:
        q = dict(item)
        source = q.pop("source")
        fields(q, "chapter topic stem solution")
        fields(source, "origin title course number author rights link")
        if source["origin"] not in ORIGINS:
            raise ValueError("题目性质未知")
        if source["origin"] == "高校原题":
            fields(source, "school year license_evidence")
            if not urlsplit(source["link"]).hostname or urlsplit(source["link"]).scheme != "https":
                raise ValueError("高校原题须有可核对的 HTTPS 原件链接")
        if source["origin"] == "改编题":
            fields(source, "changes")
        if q.get("verified") is not True or source.get("permitted") is not True:
            raise ValueError("请先核对原件、使用许可、完整题干与答案")
        if type(q.get("difficulty")) is not int or not 1 <= q["difficulty"] <= 4:
            raise ValueError("difficulty 须为 1 至 4")
        if q.get("kind", "解题") not in learning.KINDS:
            raise ValueError("未知考核类型")
        if not isinstance(q.get("targets",[]),list) or any(not isinstance(tag,str) or not tag.strip() for tag in q.get("targets",[])):
            raise ValueError("targets 须为具体错误原因关键词组成的数组")
        if ANSWER_MARKER.search(q["stem"]+"\n"+q.get("caption","")):
            raise ValueError("学生题干含答案段落")
        if re.search(r"如图所示|见下图|shown in the figure",q["stem"],re.I) and not q.get("figure"):
            raise ValueError("题干引用了尚未附上的图")
        if not isinstance(q.get("rubric"), list) or not q["rubric"]:
            raise ValueError("需要逐步评分标准")
        for step in q["rubric"]:
            fields(step, "criterion")
            positive(step["points"], "分项分值")
        if sum(s["points"] for s in q["rubric"]) != positive(q["points"], "题目分值"):
            raise ValueError("分项之和与总分不符")
        fig_hash = ""
        if q.get("figure"):
            fields(q, "caption")
            path = Path(q["figure"])
            if not path.is_absolute() or not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
                raise ValueError("figure 须指向已核对的本机 PNG 或 JPEG 原图")
            fig_hash = q["figure_sha256"] = digest(path)
        stem = unicodedata.normalize("NFC", q["stem"]).strip()
        # 保留代码缩进、运算符和大小写。普通题的换行和多余空白可归并。
        normalized = stem if q.get("verbatim") else " ".join(stem.split())
        fp = hashlib.sha256((normalized + "\n" + fig_hash).encode()).hexdigest()
        row = db.execute("SELECT id,content FROM bank_questions WHERE subject=? AND fingerprint=?", (subject,fp)).fetchone()
        if not row and source["origin"] in ("高校原题","用户提供原题"):
            for saved in db.execute("""SELECT o.source FROM bank_origins o JOIN bank_questions q
                                       ON q.id=o.question WHERE q.subject=?""",(subject,)):
                old=json.loads(saved[0])
                if all(old.get(k)==source.get(k) for k in ("origin","link","number")):
                    raise ValueError("同一原件题号已有另一题干，请核实原文；有意变式须标为改编题")
        if row:
            previous = json.loads(row["content"])
            if any(q.get(k) != previous.get(k) for k in ("solution","rubric","chapter","topic","points","difficulty","kind")):
                raise ValueError(f"重复题与已有分类或答案冲突：Q{row['id']}，请人工核对")
            key = row["id"]
        else:
            key = db.execute("INSERT INTO bank_questions(subject,fingerprint,content) VALUES(?,?,?)",
                             (subject,fp,encoded(q))).lastrowid
        db.execute("INSERT OR IGNORE INTO bank_origins VALUES(?,?)", (key,encoded(source)))
        added.append(key)
    return added


def questions(db, subject):
    out = []
    for row in db.execute("SELECT * FROM bank_questions WHERE subject=? ORDER BY id", (subject,)):
        sources = [json.loads(r[0]) for r in db.execute("SELECT source FROM bank_origins WHERE question=? ORDER BY rowid",(row["id"],))]
        out.append(dict(json.loads(row["content"]), id=row["id"], sources=sources))
    return out


def similar(db,subject):
    qs=questions(db,subject)
    for n,q in enumerate(qs):
        for other in qs[:n]:
            if q["chapter"]!=other["chapter"]:
                continue
            score=SequenceMatcher(None,q["stem"],other["stem"],autojunk=False).ratio()
            if score>=0.88:
                yield (q["id"],other["id"],f"{score:.0%}","对照条件、运算符和题图核实")


def select(db, subject, mode, count, chapters, today, *, topics=None, exclude=(), cause=""):
    positive(count, "题数")
    if mode == "章节专项" and not chapters:
        raise ValueError("章节专项须指定 --chapter")
    if not chapters:
        chapters=[r[0] for r in db.execute("SELECT chapter FROM chapter_scope WHERE subject=?",(subject,))]
    states = {i.topic["title"]:i for i in learning.collect(db,today) if i.topic["subject"]==subject}
    used = Counter()
    for row in db.execute("SELECT listing FROM papers WHERE subject=?", (subject,)):
        used.update(json.loads(row[0]))
    pool = []
    for q in questions(db, subject):
        if q["id"] in exclude or (topics is not None and q["topic"] not in topics):
            continue
        if chapters and q["chapter"] not in chapters:
            continue
        state = states.get(q["topic"])
        if mode == "错题专项" and (not state or not state.state.errors):
            continue
        if mode == "基础训练" and q["difficulty"] > 2:
            continue
        pool.append(q)
    if len(pool) < count:
        raise ValueError(f"符合条件的不同题目只有 {len(pool)} 道，需求 {count} 道。可补入核验过的变式或调小题数")
    seen, chapters_seen = Counter(), Counter()
    def rank(q):
        i = states.get(q["topic"])
        level, errors = (i.state.level,i.state.errors) if i else (0,0)
        target = max(1, min(4, level + 1 - int(errors > 0 and i.state.result != "通过")))
        exam = i.exam_left(today) if i else None
        coverage = chapters_seen[q["chapter"]] if mode in ("综合训练","模拟考试") else 0
        targeted=any(tag in cause for tag in q.get("targets",[]))
        return (coverage, not targeted, used[q["id"]] > 0, seen[q["topic"]] // (2 if errors else 1),
                not (exam is not None and 0 <= exam <= 14), not (i and i.topic["core"]),
                not errors, abs(target-q["difficulty"]), used[q["id"]], q["id"])
    chosen = []
    while len(chosen) < count:
        q=min(pool,key=rank)
        chosen.append(q)
        seen[q["topic"]]+=1
        chapters_seen[q["chapter"]]+=1
        pool.remove(q)
    return chosen
