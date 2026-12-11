"""纸笔作业的本地影像、分步给分与可重试入账。"""
import argparse
import hashlib
import json
import math
import tempfile
from datetime import date
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps
import learning
from question_bank import digest, encoded, fields, questions, read_json


def manifest(db, key):
    p=db.execute("SELECT * FROM papers WHERE id=?", (key,)).fetchone()
    if not p:
        raise ValueError("未知卷号")
    bank={q["id"]:q for q in questions(db,p["subject"])}
    return p,[bank[i] for i in json.loads(p["listing"])]


def prepare(root,db,key,scans,today):
    paper,qs=manifest(db,key)
    hashes=[digest(s) for s in scans]
    tag=hashlib.sha256(" ".join(hashes).encode()).hexdigest()[:16]
    parent=root/"subjects"/paper["subject"]/"submissions"
    parent.mkdir(parents=True,exist_ok=True)
    folder=parent/(key+"-"+tag)
    form=folder/"批改.json"
    if form.is_file():
        return form
    with tempfile.TemporaryDirectory(dir=parent) as td:
        stage=Path(td)/"pages"
        stage.mkdir()
        n=0
        for path in scans:
            if path.suffix.lower()==".pdf":
                with pymupdf.open(path) as doc:
                    for page in doc:
                        n+=1
                        page.get_pixmap(dpi=180,alpha=False).save(stage/f"{n:03}.png")
            else:
                with Image.open(path) as img:
                    for frame in range(getattr(img,"n_frames",1)):
                        img.seek(frame)
                        n+=1
                        ImageOps.exif_transpose(img).convert("RGB").save(stage/f"{n:03}.png")
        if not n:
            raise ValueError("交卷至少需要一页可读影像")
        formdata={"paper":key,"date":str(today),"closed_book":None,"timed":None,"no_ai":None,
                  "elapsed_minutes":None,"source_hashes":hashes,
                  "questions":[{"id":q["id"],"status":"待辨认","pages":[],"transcript":"","analysis":"",
                                "awards":[None]*len(q["rubric"]),"assistance":None,
                                "mistake":"","judgment":"","cause":"","prevent":""}
                               for q in qs]}
        (stage/form.name).write_text(json.dumps(formdata,ensure_ascii=False,indent=2),encoding="utf-8")
        if not folder.exists():
            stage.rename(folder)
    return form


def apply_grades(root,db,path,today,form=None):
    f=read_json(path) if form is None else form
    paper,qs=manifest(db,f["paper"])
    src=root/"subjects"/paper["subject"]/"submissions"
    if path.resolve().parent.parent!=src.resolve() or not path.parent.name.startswith(paper["id"]+"-"):
        raise ValueError("请使用本卷收件目录中的批改表")
    if [q["id"] for q in qs]!=[a["id"] for a in f["questions"]]:
        raise ValueError("批改表题号或顺序与原卷不符")
    day=date.fromisoformat(f["date"])
    if not date.fromisoformat(paper["created"])<=day<=today:
        raise ValueError("作答日期须介于发卷日与今天之间")
    conditions=[f[s] for s in ("closed_book","timed","no_ai")]
    elapsed=f["elapsed_minutes"]
    summary=[]
    details=[]
    variants=[]
    total=0
    final=0
    for q,a in zip(qs,f["questions"]):
        label="Q%04d"%q["id"]
        prior=db.execute("SELECT entry FROM paper_grades WHERE paper=? AND question=?",(paper["id"],q["id"])).fetchone()
        from_saved=a["status"] in ("待辨认","待核实")
        if from_saved:
            if not prior:
                summary.append((label,"待核实","—",a["transcript"],a["analysis"]))
                continue
            saved=json.loads(prior[0])
            a=saved["mark"]
            source_folder=src/saved["work"]
            flags=saved["conditions"]
            minutes=saved["minutes"]
        else:
            source_folder=path.parent
            flags=conditions
            minutes=elapsed
        if a["status"]!="已核实" or any(type(x) is not bool for x in flags):
            raise ValueError("核实题需确认闭卷、限时、无 AI 三项条件")
        if flags[1] and (type(minutes) not in (int,float) or not math.isfinite(minutes) or minutes<=0):
            raise ValueError("限时考核须填写实际分钟数")
        if a.get("assistance") not in ("独立","获提示","见过解析"):
            raise ValueError("逐题核对作答是否独立、获提示或见过解析")
        independent=all(flags) and minutes<=paper["minutes"] and a["assistance"]=="独立"
        fields(a,"transcript analysis")
        if re_unclear(a["transcript"]):
            raise ValueError("不清笔迹请标为待核实")
        if not a["pages"] or any(type(n) is not int or n<1 or not (source_folder/f"{n:03}.png").is_file() for n in a["pages"]):
            raise ValueError("逐题页码须指向本次提交的原始影像")
        awards=a["awards"]
        if not isinstance(awards,list) or len(awards)!=len(q["rubric"]) or any(
                type(v) is not int or not 0<=v<=step["points"] for v,step in zip(awards,q["rubric"])):
            raise ValueError("各项得分须与原卷评分标准逐项对应")
        score=sum(awards)
        wrong=score<q["points"] or a["assistance"]=="获提示"
        if wrong:
            fields(a,"mistake judgment cause prevent")
            variants.append((label,q["topic"],a["cause"],a["prevent"]))
        entry=prior[0] if from_saved else encoded(
            {"work":path.parent.name,"day":str(day),"conditions":flags,"minutes":minutes,"mark":a})
        if prior and prior[0]!=entry:
            raise ValueError(f"{label} 已有不同核实记录，需复核更正，禁止重复入账")
        if not prior:
            attempt=None
            if (wrong and a["assistance"]!="见过解析") or independent:
                topic=db.execute("SELECT id FROM topics WHERE subject=? AND title=?",(paper["subject"],q["topic"])).fetchone()
                topic_id=topic[0] if topic else db.execute("INSERT INTO topics(subject,title,source,created) VALUES(?,?,?,?)",
                          (paper["subject"],q["topic"],q["sources"][0]["link"],str(day))).lastrowid
                result="提示" if a["assistance"]=="获提示" else ("错误" if wrong else "通过")
                args=argparse.Namespace(command="assess",id=topic_id,kind=q.get("kind","解题"),result=result,
                    date=day,evidence=f"{paper['id']} {label} · {path.parent.name} 页 {a['pages']} · {a['transcript']}",
                    mistake=a["mistake"] if wrong else None,cause=a["cause"] if wrong else None,
                    judgment=a["judgment"] if wrong else None,prevent=a["prevent"] if wrong else None)
                attempt=learning.record(db,args,today)
            db.execute("INSERT INTO paper_grades VALUES(?,?,?,?)",(paper["id"],q["id"],entry,attempt))
        total+=score
        final+=1
        summary.append((label,"已核实",f"{score}/{q['points']}",a["transcript"],a["analysis"]))
        details.append("\n### "+label+"\n\n"+learning.table(("评分项","所得 / 满分"),
            ((s["criterion"],f"{v} / {s['points']}") for s,v in zip(q["rubric"],awards))))
    report=f"# {paper['id']} 批改记录\n\n已核实 {final}/{len(qs)} 题。"
    report+=f" 总分 {total}/{sum(q['points'] for q in qs)}。\n" if final==len(qs) else f" 暂计 {total} 分，整卷待核实。\n"
    report+="\n"+learning.table(("题号","状态","得分","原答转录","过程分析"),summary)
    report+="".join(details)
    if variants:
        report+="\n## 变式训练\n\n"+learning.table(("原题","目标知识点","要针对的原因","下题验证动作"),variants)
    return root/"subjects"/paper["subject"]/"grading"/(paper["id"]+".md"),report


def re_unclear(text):
    return any(s in text for s in ("[?]","[无法识别]","[待辨认]","【无法识别】"))
