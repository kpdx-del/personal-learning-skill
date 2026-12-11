"""题源、纸卷与批改命令行。"""
import argparse
import json
import tempfile
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

import learning
import question_bank as bank
from paper_grading import apply_grades, manifest, prepare
from paper_pdf import generate


def outputs(root,p):
    subject=root/"subjects"/p["subject"]
    where="mock_exams" if p["mode"]=="模拟考试" else "worksheets"
    return subject/where/(p["id"]+".pdf"),subject/"answer_keys"/(p["id"]+".pdf")


def issue(root,db,subject,mode,minutes,qs,today,key=None):
    bank.positive(minutes,"考试时间")
    key=key or ("P-"+today.strftime("%Y%m%d")+"-"+uuid.uuid4().hex[:10])
    p={"id":key,"subject":subject,"mode":mode}
    student,teacher=outputs(root,p)
    for f in (student,teacher):
        f.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=student.parent) as tmp:
        a,b=Path(tmp)/"student.pdf",Path(tmp)/"key.pdf"
        generate(root,subject,mode,minutes,key,qs,a,b)
        db.execute("INSERT INTO papers VALUES(?,?,?,?,?,?)",(key,subject,mode,minutes,str(today),bank.encoded([q["id"] for q in qs])))
        a.rename(student)
        try:
            b.rename(teacher)
        except OSError:
            student.unlink()
            raise
    return key


def catalog(root,db,subject):
    qs=bank.questions(db,subject)
    body=learning.table(("编号","章节","知识点","难度","性质","出处与题号"),(
        (q["id"],q["chapter"],q["topic"],q["difficulty"],q["sources"][0]["origin"],
         " / ".join(s["title"]+" "+s["number"] for s in q["sources"])) for q in qs))
    issued=[]
    for p in db.execute("SELECT * FROM papers WHERE subject=? ORDER BY created DESC,rowid DESC",(subject,)):
        student,key=outputs(root,p)
        issued.append((p["created"],p["mode"],p["minutes"],f"[学生卷](../{student.parent.name}/{student.name})",
                       f"[评分卷](../answer_keys/{key.name})"))
    body+="\n## 已发试卷\n\n"+learning.table(("日期","模式","分钟","作答","评分"),issued,"暂无已发卷")
    learning.atomic_text(root/"subjects"/subject/"question_bank"/"目录.md","# "+subject+"题库\n\n"+body)


def polynomial_variant(db,subject,q,seed):
    """明确标注的切线接续模型。由多项式在接点的函数值与导数生成答案。"""
    c=seed%13-6
    k=seed//13%13-6
    x=seed//169%7+1
    a=2*x+c
    b=k-x*x
    src=dict(q["sources"][0],origin="改编题",changes="更换多项式、参数与接点；答案由接点的值和一阶导数生成。")
    src.pop("answer_link",None)
    src["rights"]=src["rights"].split("；")[0]+"；本库改编题，解析与配分适用于变式。"
    item={"chapter":q["chapter"],"topic":q["topic"],"verified":True,"difficulty":2,"kind":"解题","points":10,
          "model":"polynomial_join","source":src,
          "stem":f"左段（x < {x}）为 ax+b，右段（x ≥ {x}）如下。求使函数在接点可微的全部实数 a、b，并解释只检验连续是否足够。\n"
                 +f"$$g(x)=x^2{c:+d}x{k:+d}$$",
          "solution":f"接点处先检验连续，令左极限等于右段函数值。再令左斜率等于右导数。\n"
                     +f"$$a=2({x}){c:+d}={a},\\qquad b={k}-{x}^2={b}$$\n"
                     +"两段自身可微，拼接处同时满足函数值和斜率匹配。只有函数值相同不能排除折角。",
          "rubric":[{"criterion":"列出连续方程","points":3},{"criterion":"计算并匹配左右导数","points":3},
                    {"criterion":"解出两个参数","points":2},{"criterion":"说明连续与可微的关系","points":2}]}
    return bank.add_pack(db,subject,[item])[0]


def retry(root,db,parent,today):
    p,qs=manifest(db,parent)
    wrong=[]
    children=[]
    linked={}
    for source,child in db.execute("SELECT signature,child FROM retry_papers WHERE parent=?",(parent,)):
        linked[source]=child
    for q in qs:
        r=db.execute("SELECT entry FROM paper_grades WHERE paper=? AND question=?",(parent,q["id"])).fetchone()
        if r:
            mark=json.loads(r[0])["mark"]
            if sum(mark["awards"])<q["points"] or mark["assistance"]=="获提示":
                wrong.append((q,mark["cause"]))
    if not wrong:
        return "暂无已核实的错题"
    chosen=[]
    parents=[]
    excluded={q["id"] for q in qs}
    for child in set(linked.values()):
        excluded.update(q["id"] for q in manifest(db,child)[1])
    missing=[]
    for q,cause in wrong:
        signature=str(q["id"])
        if signature in linked:
            children.append(linked[signature])
            continue
        if q.get("model")=="polynomial_join":
            seed=int.from_bytes((parent+str(q["id"])).encode(),"big")
            for offset in range(1183):
                new=polynomial_variant(db,p["subject"],q,seed+offset)
                if new not in excluded:
                    break
        try:
            options=bank.select(db,p["subject"],"综合训练",1,[q["chapter"]],today,topics={q["topic"]},exclude=excluded,cause=cause)
        except ValueError as err:
            missing.append(f"Q{q['id']} {q['topic']}（{err}）")
            continue
        chosen+=options
        parents.append(signature)
        excluded.add(options[0]["id"])
    if chosen:
        child=issue(root,db,p["subject"],"错题专项",p["minutes"],chosen,today)
        db.executemany("INSERT INTO retry_papers VALUES(?,?,?)",[(parent,s,child) for s in parents])
        children.append(child)
    if missing:
        children.append("待补同点变式，补入后运行 retry："+"；".join(missing))
    return " / ".join(dict.fromkeys(children))


def cli(root):
    c=argparse.ArgumentParser(description=__doc__)
    sub=c.add_subparsers(dest="cmd",required=True)
    for k in ("split","import","catalog","similar","scope","make"):
        cmd=sub.add_parser(k)
        cmd.add_argument("subject",choices=learning.subjects(root))
        if k in ("import","split"):
            cmd.add_argument("file",type=Path)
        if k in ("scope","make"):
            cmd.add_argument("--chapter",action="append",default=[])
        if k=="make":
            cmd.add_argument("mode",choices=bank.MODES)
            cmd.add_argument("--count",type=int,required=True)
            cmd.add_argument("--minutes",type=int,required=True)
    sub.add_parser("show").add_argument("id",type=int)
    cmd=sub.add_parser("submit")
    cmd.add_argument("paper")
    cmd.add_argument("files",type=Path,nargs="+")
    sub.add_parser("grade").add_argument("form",type=Path)
    sub.add_parser("retry").add_argument("paper")
    return c


def run(root,argv=None):
    a=cli(root).parse_args(argv)
    study_zone, _, _ = learning.settings(root)
    today = datetime.now(study_zone).date()
    if a.cmd=="split":
        draft=bank.inspect_source(a.file)
        name=draft["sha256"][:16]+".json"
        path=root/"subjects"/a.subject/"source_exams"/name
        if not path.exists():
            learning.atomic_text(path,json.dumps(draft,ensure_ascii=False,indent=2))
        return str(path)
    with closing(learning.connect(root)) as db:
        bank.schema(db)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if a.cmd=="import":
                keys=bank.add_pack(db,a.subject,bank.read_json(a.file))
                catalog(root,db,a.subject)
                return "题号 "+", ".join(map(str,keys))
            if a.cmd=="catalog":
                catalog(root,db,a.subject)
                return str(root/"subjects"/a.subject/"question_bank"/"目录.md")
            if a.cmd=="similar":
                return learning.table(("题号","相近题号","题干相似度","复核动作"),bank.similar(db,a.subject),"未发现相近题干")
            if a.cmd=="show":
                row=db.execute("SELECT subject FROM bank_questions WHERE id=?",(a.id,)).fetchone()
                if not row:
                    raise ValueError("未知题号")
                return json.dumps(next(q for q in bank.questions(db,row[0]) if q["id"]==a.id),ensure_ascii=False,indent=2)
            if a.cmd=="scope":
                available={q["chapter"] for q in bank.questions(db,a.subject)}
                if set(a.chapter)-available:
                    raise ValueError("章节尚无核验题，请查看题库目录")
                db.execute("DELETE FROM chapter_scope WHERE subject=?",(a.subject,))
                db.executemany("INSERT INTO chapter_scope VALUES(?,?)",[(a.subject,ch) for ch in sorted(set(a.chapter))])
                return "已更新可考章节："+("、".join(a.chapter) or "全部")
            if a.cmd=="make":
                qs=bank.select(db,a.subject,a.mode,a.count,a.chapter,today)
                key=issue(root,db,a.subject,a.mode,a.minutes,qs,today)
                db.commit()
                db.execute("BEGIN IMMEDIATE")
                catalog(root,db,a.subject)
                return key
            if a.cmd=="submit":
                return str(prepare(root,db,a.paper,a.files,today))
            if a.cmd=="retry":
                return retry(root,db,a.paper,today)
            form=bank.read_json(a.form)
            apply_grades(root,db,a.form,today,form)
        # 评分与能力记录先提交。复盘与打印失败时可用同一表重试，已有记录不会重复。
        with db:
            db.execute("BEGIN IMMEDIATE")
            key=form["paper"]
            child=retry(root,db,key,today)
        with db:
            db.execute("BEGIN IMMEDIATE")
            path,report=apply_grades(root,db,a.form,today,form)
            learning.atomic_text(path,report+"\n后续训练："+child+"\n")
            catalog(root,db,manifest(db,key)[0]["subject"])
            learning.render(root,db,today)
        return str(path)


if __name__=="__main__":
    raise SystemExit("请使用 study.py --vault 学习库路径 paper 子命令")
