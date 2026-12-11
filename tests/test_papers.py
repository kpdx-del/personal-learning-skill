import copy
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageDraw

PROJECT = Path(__file__).resolve().parents[1] / "skills/personal-learning"
sys.path.insert(0, str(PROJECT / "scripts"))
import learning
import papers
import question_bank as bank
from paper_pdf import check_pair


class PaperTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "subjects/数学"
        self.folder.mkdir(parents=True)
        (self.folder / "课程路线.md").touch()
        shutil.copytree(PROJECT / "assets/templates", self.root / "templates")
        shutil.copy(PROJECT / "assets/settings.json", self.root)
        self.db = learning.connect(self.root)
        self.addCleanup(self.db.close)
        bank.schema(self.db)
        self.pack = bank.read_json(PROJECT / "assets/examples/示例题包.json")
        self.today = date.today()
        self.scan = self.root / "样例.png"
        Image.new("L", (600, 800), 245).save(self.scan)

    def seed(self):
        with self.db:
            return bank.add_pack(self.db, "数学", self.pack)

    def run_cli(self, *args):
        return papers.run(self.root, list(args))

    def issue(self, n=2):
        self.seed()
        return self.run_cli("make", "数学", "综合训练", "--count", str(n), "--minutes", "30")

    def submit(self, key):
        path = Path(self.run_cli("submit", key, str(self.scan)))
        form = bank.read_json(path)
        form.update(closed_book=True, no_ai=True, timed=True, elapsed_minutes=20)
        return path, form

    def fill(self, row, scores, *, help_used=False):
        row.update(status="已核实", pages=[1], assistance="获提示" if help_used else "独立",
                   transcript="测试原答", analysis="逐项对照作答和评分标准", awards=scores,
                   judgment="在接点看一侧即可", cause="漏看定义的另一侧",
                   prevent="分别写出两侧条件", mistake="缺少一侧条件")

    def grade(self, path, form):
        path.write_text(json.dumps(form, ensure_ascii=False), encoding="utf-8")
        return Path(self.run_cli("grade", str(path)))

    def test_verified_source_classification_and_dedup(self):
        self.assertEqual(self.seed(), [1,2,3])
        alias = copy.deepcopy(self.pack[0])
        alias["stem"] += "  "
        alias["source"]["number"] += "（另一份影印本）"
        self.assertEqual(bank.add_pack(self.db, "数学", [alias]), [1])
        cards = bank.questions(self.db, "数学")
        self.assertEqual(len(cards), 3)
        self.assertEqual(len(cards[0]["sources"]), 2)
        self.assertEqual(cards[0]["chapter"], "函数的连续性")
        self.assertEqual(cards[2]["sources"][0]["origin"], "改编题")
        alias["solution"] = "不同答案"
        with self.assertRaisesRegex(ValueError, "冲突"):
            bank.add_pack(self.db, "数学", [alias])

    def test_reject_missing_license_or_incomplete_diagram_and_rubric(self):
        patches = [("source", {"permitted": False}), ("question", {"stem":"如图所示，求长度。"}),
                   ("question", {"points":20}), ("question", {"chapter":""})]
        for part, change in patches:
            with self.subTest(change=change):
                card=copy.deepcopy(self.pack[0])
                (card["source"] if part=="source" else card).update(change)
                with self.assertRaises(ValueError):
                    bank.add_pack(self.db, "数学", [card])

    def test_reject_answer_tags_in_stem_and_caption(self):
        for field in ("stem","caption"):
            card=copy.deepcopy(self.pack[0])
            card[field]="给定条件。\n【答案】B"
            with self.assertRaisesRegex(ValueError,"答案段落"):
                bank.add_pack(self.db,"数学",[card])

    def test_real_source_split_preserves_sections_and_scan_fallback(self):
        source=self.root/"卷.md"
        source.write_text("## 一、判断\n1. 首题\n## 二、计算\n**1.** 次题\n续行",encoding="utf-8")
        draft=bank.inspect_source(source)
        qs=[r for r in draft["草稿"] if r["题号"]]
        self.assertEqual(len(qs),2)
        self.assertNotEqual(qs[0]["题组"],qs[1]["题组"])
        self.assertIn("续行",qs[1]["文本"])
        path=self.root/"扫描.pdf"
        with pymupdf.open() as doc:
            page=doc.new_page()
            page.insert_image(page.rect,filename=str(self.scan))
            doc.save(path)
        self.assertEqual(bank.inspect_source(path)["草稿"][0]["状态"],"整页待看图")

    def test_all_modes_scope_and_no_silent_repeats(self):
        self.seed()
        for mode in ("基础训练","综合训练","模拟考试"):
            cards=bank.select(self.db,"数学",mode,2,[],self.today)
            self.assertEqual(len({q["id"] for q in cards}),2)
        with self.assertRaisesRegex(ValueError,"指定"):
            bank.select(self.db,"数学","章节专项",1,[],self.today)
        self.run_cli("scope","数学","--chapter","导数与可微性")
        self.assertEqual(bank.select(self.db,"数学","模拟考试",1,[],self.today)[0]["id"],2)
        with self.assertRaisesRegex(ValueError,"只有 1"):
            bank.select(self.db,"数学","综合训练",2,[],self.today)
        with self.assertRaisesRegex(ValueError,"只有 0"):
            bank.select(self.db,"数学","错题专项",1,[],self.today)

    def test_legacy_error_survives_and_core_priority(self):
        self.db.execute("INSERT INTO topics VALUES(1,'数学','甲','旧文件','2025-01-01',NULL)")
        self.db.execute("INSERT INTO topics VALUES(2,'数学','乙','旧文件','2025-01-01',NULL)")
        self.db.execute("INSERT INTO attempts VALUES(1,1,'2025-01-01','解题','错误','旧原答','漏项','旧根因')")
        self.db.execute("INSERT INTO core_topics VALUES(2)")
        self.db.commit()
        with closing(learning.connect(self.root)) as new:
            items=learning.collect(new,self.today)
            self.assertEqual(items[0].mistakes[0]["cause"],"旧根因")
            self.assertIsNone(items[0].mistakes[0]["prevention"])
            self.assertEqual(sorted(items,key=lambda i:i.priority(self.today))[0].topic["title"],"乙")

    def test_pair_role_swapped_and_removed_stem_fail(self):
        key=self.issue()
        p,qs=papers.manifest(self.db,key)
        student,answer=papers.outputs(self.root,p)
        check_pair(student,answer,qs)
        with self.assertRaisesRegex(ValueError,"角色"):
            check_pair(student,student,qs)
        damaged=self.root/"损坏.pdf"
        with pymupdf.open(student) as doc:
            page=doc[0]
            rect=page.search_for("证明下式")[0]
            page.add_redact_annot(rect)
            page.apply_redactions()
            doc.save(damaged)
        with self.assertRaisesRegex(ValueError,"缺少内容"):
            check_pair(damaged,answer,qs)

    def test_image_print_resolution_and_formula_syntax(self):
        card=copy.deepcopy(self.pack[0])
        fig=self.root/"线图.png"
        for width in (210,1400):
            img=Image.new("L",(width,width//4),"white")
            ImageDraw.Draw(img).line((10,10,width-10,width//4-10),width=4,fill="black")
            img.save(fig)
            card.update(figure=str(fig),caption="图一 线段",stem="如图所示，观察线段。")
            card["source"]["number"]=f"印刷测试 {width}"
            with self.db:
                idx=bank.add_pack(self.db,"数学",[card])[0]
            q=next(q for q in bank.questions(self.db,"数学") if q["id"]==idx)
            if width==210:
                with self.assertRaisesRegex(ValueError,"分辨率"):
                    papers.issue(self.root,self.db,"数学","章节专项",10,[q],self.today)
            else:
                with self.db:
                    papers.issue(self.root,self.db,"数学","章节专项",10,[q],self.today)
                q["stem"]="公式\n$$\\notarealcommand{1}$$"
                with self.assertRaises(ValueError):
                    papers.issue(self.root,self.db,"数学","章节专项",10,[q],self.today)

    def test_pending_never_updates_and_new_scan_merges(self):
        key=self.issue()
        path,f=self.submit(key)
        self.fill(f["questions"][0],[4,4,2])
        report=self.grade(path,f)
        self.assertIn("1/2",report.read_text(encoding="utf-8"))
        Image.new("L",(600,820),230).save(self.scan)
        new,g=self.submit(key)
        self.fill(g["questions"][1],[0,0,0,0])
        report=self.grade(new,g)
        self.assertIn("总分 10/25",report.read_text(encoding="utf-8"))
        self.grade(new,g)
        self.assertEqual(self.db.execute("SELECT count(*) FROM attempts").fetchone()[0],2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM retry_papers").fetchone()[0],1)
        d=self.db.execute("SELECT judgment,prevention FROM error_details").fetchone()
        self.assertEqual(tuple(d),("在接点看一侧即可","分别写出两侧条件"))
        state=next(i.state for i in learning.collect(self.db,date.max) if i.topic["title"]==self.pack[1]["topic"])
        self.assertEqual(state.due,date.fromisoformat(f["date"])+timedelta(days=1))

    def test_hint_full_score_does_not_promote(self):
        key=self.issue(1)
        path,f=self.submit(key)
        self.fill(f["questions"][0],[4,4,2],help_used=True)
        self.grade(path,f)
        s=learning.collect(self.db,date.max)[0].state
        self.assertEqual((s.level,s.result),(0,"提示"))

    def test_no_ai_and_elapsed_gate_and_unclear_marks(self):
        key=self.issue(1)
        path,f=self.submit(key)
        self.fill(f["questions"][0],[4,4,2])
        f["questions"][0]["transcript"]="[无法识别]"
        with self.assertRaisesRegex(ValueError,"不清"):
            self.grade(path,f)
        f["questions"][0]["transcript"]="可辨的测试原答"
        f["elapsed_minutes"]=45
        self.grade(path,f)
        self.assertEqual(self.db.execute("SELECT count(*) FROM attempts").fetchone()[0],0)

    def test_same_source_number_changed_stem_needs_review(self):
        original=copy.deepcopy(self.pack[0])
        original["source"]["origin"]="用户提供原题"
        bank.add_pack(self.db,"数学",[original])
        modified=copy.deepcopy(original)
        modified["stem"]+="另有一条重要限制。"
        with self.assertRaisesRegex(ValueError,"同一原件题号"):
            bank.add_pack(self.db,"数学",[modified])

    def test_actual_mock_uses_exam_directory(self):
        self.seed()
        key=self.run_cli("make","数学","模拟考试","--count","2","--minutes","25")
        p,qs=papers.manifest(self.db,key)
        st,ans=papers.outputs(self.root,p)
        self.assertEqual(st.parent.name,"mock_exams")
        check_pair(st,ans,qs)

    def test_grade_rolls_back_invalid_final_question(self):
        key=self.issue()
        path,f=self.submit(key)
        self.fill(f["questions"][0],[4,4,2])
        self.fill(f["questions"][1],[16])
        with self.assertRaisesRegex(ValueError,"得分"):
            self.grade(path,f)
        self.assertEqual(self.db.execute("SELECT count(*) FROM attempts").fetchone()[0],0)

    def test_retry_after_locked_report_no_duplicate_pdfs(self):
        key=self.issue(1)
        path,f=self.submit(key)
        self.fill(f["questions"][0],[1,0,0])
        with patch.object(learning,"atomic_text",side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                self.grade(path,f)
        self.grade(path,f)
        self.assertEqual(self.db.execute("SELECT count(*) FROM papers").fetchone()[0],2)
        self.assertEqual(len(list((self.folder/"worksheets").glob("*.pdf"))),2)
