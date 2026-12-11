"""模拟只安装 Skill 子目录，并通过公开命令行使用独立数据目录。"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from PIL import Image, ImageDraw


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        source = Path(__file__).resolve().parents[1] / "skills/personal-learning"
        self.skill = self.base / "安装目录/skills/personal-learning"
        shutil.copytree(source, self.skill)
        self.vault = self.base / "练习 数据"

    def cli(self, *args, success=True, standard_library=False):
        python = [sys.executable, "-B"]
        if standard_library:
            python.append("-S")
        result = subprocess.run(
            [*python, str(self.skill / "scripts/study.py"), "--vault", str(self.vault), *args],
            cwd=self.base, capture_output=True, encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result.stdout.strip() if success else result.stderr

    def test_first_run_add_subject_and_reopen_using_only_stdlib(self):
        output = self.cli("init", "物理", standard_library=True)
        self.assertTrue((self.vault / "DASHBOARD.md").is_file())
        uri = urlsplit(output.splitlines()[-1])
        self.assertEqual((uri.scheme, uri.netloc), ("obsidian", "open"))
        self.assertEqual(Path(parse_qs(uri.query)["path"][0]), self.vault / "DASHBOARD.md")
        bookmarks = self.vault / ".obsidian/bookmarks.json"
        initial = json.loads(bookmarks.read_text(encoding="utf-8"))["items"]
        self.assertEqual([b["path"] for b in initial], ["DASHBOARD.md", "REVIEW_QUEUE.md"])
        bookmarks.write_text('{"items":[]}', encoding="utf-8")
        route = self.vault / "subjects/物理/物理课程路线.md"
        route.write_text("学习者自己的路线", encoding="utf-8")
        self.cli("learn", "add", "物理", "速度", "--source", "自编讲义", standard_library=True)
        self.cli("init", "物理", "英语", standard_library=True)
        self.assertEqual(route.read_text(encoding="utf-8"), "学习者自己的路线")
        self.assertIn("速度", (self.vault / "REVIEW_QUEUE.md").read_text(encoding="utf-8"))
        self.assertTrue((self.vault / "subjects/英语/英语课程路线.md").is_file())
        self.assertEqual(bookmarks.read_text(encoding="utf-8"), '{"items":[]}')
        self.assertFalse(any(self.skill.rglob("*.sqlite3")))
        with closing(sqlite3.connect(self.vault / "learning.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM topics").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone()[0], 0)

    def test_init_preserves_unrelated_directory_and_checks_subject_before_writing(self):
        self.cli("init", "../其他", success=False)
        self.assertFalse(self.vault.exists())
        self.vault.mkdir()
        keep = self.vault / "已有资料.md"
        keep.write_text("保留原文", encoding="utf-8")
        self.cli("init", "物理", success=False)
        self.assertEqual(list(self.vault.iterdir()), [keep])
        self.assertEqual(keep.read_text(encoding="utf-8"), "保留原文")

    def targets(self, note):
        links = re.findall(r"\[([^\]\n]+)\]\(([^)\n]+)\)", note.read_text(encoding="utf-8"))
        return {label: ((note.parent / unquote(urlsplit(url).path)).resolve(),
                        unquote(urlsplit(url).fragment)) for label, url in links}

    def test_existing_obsidian_vault_preserves_notes_settings_and_resolves_nested_links(self):
        parent = self.vault
        config = parent / ".obsidian"
        config.mkdir(parents=True)
        settings = config / "bookmarks.json"
        settings.write_text('{"items":[{"title":"旧书签"}]}', encoding="utf-8")
        (parent / "DASHBOARD.md").write_text("同名私人首页", encoding="utf-8")
        source = parent / "实验 (二).md"
        source.write_text("# 实验\n\n## 附录\n\n原始数据", encoding="utf-8")
        self.vault = parent / "课程 #1"
        self.cli("init", "控制 原理", standard_library=True)
        self.cli("learn", "add", "控制 原理", "闭环/开环", "--source", "../实验 (二).md#附录")
        course = self.vault / "subjects/控制 原理"
        note = course / "笔记/K0001.md"
        self.assertEqual(self.targets(note)["实验 (二).md · 附录"], (source, "附录"))
        self.assertEqual(self.targets(note)["复习清单"], (self.vault / "REVIEW_QUEUE.md", ""))
        self.assertEqual(self.targets(self.vault / "DASHBOARD.md")["打开笔记"], (note, ""))
        self.assertEqual(self.targets(self.vault / "REVIEW_QUEUE.md")["打开笔记"], (note, ""))
        with note.open("a", encoding="utf-8") as stream:
            stream.write("\n我的第一版计算。\n")
        before = note.read_bytes()
        self.cli("learn", "refresh", "--export")
        snapshot, = (self.vault / "archives").glob("*.md")
        self.assertEqual(self.targets(snapshot)["打开笔记"], (note, ""))
        self.assertEqual(note.read_bytes(), before)
        self.assertFalse((self.vault / ".obsidian").exists())
        self.assertEqual(settings.read_text(encoding="utf-8"), '{"items":[{"title":"旧书签"}]}')
        self.assertEqual((parent / "DASHBOARD.md").read_text(encoding="utf-8"), "同名私人首页")

    def test_moved_vault_opens_answer_and_original_pdf_page(self):
        self.cli("init", "数学", standard_library=True)
        source = Path("subjects/数学/教材/例题 (A).pdf")
        page = Image.new("RGB", (150, 100), "white")
        page.save(self.vault / source, save_all=True, append_images=[page.copy()])
        self.cli("learn", "add", "数学", "左右导数", "--source", source.as_posix() + "#page=2")
        note = Path("subjects/数学/笔记/K0001.md")
        with (self.vault / note).open("a", encoding="utf-8") as stream:
            stream.write("\n先分别求两侧导数。\n")
        self.cli("learn", "assess", "1", "回忆", "通过", "--evidence", note.as_posix() + "#独立作答")
        destination = self.base / "改名后的仓库"
        self.vault.rename(destination)
        self.vault = destination
        self.cli("learn", "refresh", standard_library=True)
        self.assertTrue((destination / source).is_file())
        self.assertEqual(self.targets(destination / note)["例题 (A).pdf · page=2"], (destination / source, "page=2"))
        self.assertIn("先分别求两侧导数。", (destination / note).read_text(encoding="utf-8"))
        record = destination / "subjects/数学/独立考核记录.md"
        self.assertEqual(self.targets(record)["K0001.md · 独立作答"], (destination / note, "独立作答"))

    def test_old_core_and_handwritten_note_gain_one_live_rating(self):
        self.cli("init", "数学", standard_library=True)
        self.cli("learn", "add", "数学", "导数", "--source", "讲义第 2 页")
        subject = self.vault / "subjects/数学"
        note = subject / "笔记/K0001.md"
        handwritten = "# 自己的标题\r\n\r\n## 独立作答\r\n我的第一版推导。".encode("utf-8")
        note.write_bytes(handwritten)
        with closing(sqlite3.connect(self.vault / "learning.sqlite3")) as db:
            db.execute("INSERT INTO core_topics VALUES(1)")
            db.commit()
        self.cli("learn", "refresh", standard_library=True)
        self.assertIn("★★★ 导数", (subject / "知识档案.md").read_text(encoding="utf-8"))
        self.assertTrue(note.read_bytes().startswith(handwritten))
        self.assertEqual(note.read_text(encoding="utf-8").count("![[../知识档案#^star-k0001]]"), 1)
        original = note.read_bytes()
        self.cli("learn", "mark", "1", "2", "--formula", r"f^{\prime}(a)=2a")
        self.cli("learn", "refresh")
        self.assertEqual(note.read_bytes(), original)
        self.assertEqual(self.targets(note)["查看知识点与公式"], (subject / "知识档案.md", "^star-k0001"))
        self.assertIn("★★ 导数", (subject / "知识档案.md").read_text(encoding="utf-8"))

    def test_malformed_star_or_formula_leaves_learning_record_intact(self):
        self.cli("init", "数学", standard_library=True)
        for invalid in (("--stars", "4"), ("--formula", "$$x$"), ("--condition", "只在原点")):
            self.cli("learn", "add", "数学", "测试", "--source", "讲义", *invalid, success=False)
        self.cli("learn", "mark", "48", "3", success=False)
        self.cli("learn", "add", "数学", "测试", "--source", "讲义", "--stars", "2",
                 "--formula", "$x^2$", "--condition", "实数")
        self.cli("learn", "mark", "1", "0", "--clear-formula", "--condition", "实数", success=False)
        index = (self.vault / "subjects/数学/知识档案.md").read_text(encoding="utf-8")
        self.assertIn("★★ 测试", index)
        self.assertIn("$$\nx^2\n$$", index)
        with closing(sqlite3.connect(self.vault / "learning.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM topics").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone(), (0,))

    def test_documented_paper_workflow_from_clean_install(self):
        self.cli("init", "数学")
        pack = self.vault / "examples/示例题包.json"
        self.cli("paper", "import", "数学", str(pack))
        catalog = self.vault / "subjects/数学/question_bank/目录.md"
        self.assertEqual(self.targets(self.vault / "DASHBOARD.md")["题库与已发卷"], (catalog, ""))
        key = self.cli("paper", "make", "数学", "章节专项", "--chapter", "导数与可微性",
                       "--count", "1", "--minutes", "15")
        subject = self.vault / "subjects/数学"
        self.assertTrue((subject / "worksheets" / (key + ".pdf")).is_file())
        self.assertTrue((subject / "answer_keys" / (key + ".pdf")).is_file())
        scan = self.base / "合成测试答卷.png"
        page = Image.new("RGB", (800, 600), "white")
        ImageDraw.Draw(page).text((40, 40), "3a+b=8; a=4; b=4", fill="black")
        page.save(scan)
        form = Path(self.cli("paper", "submit", key, str(scan)))
        mark = json.loads(form.read_text(encoding="utf-8"))
        mark.update(closed_book=True, timed=True, no_ai=True, elapsed_minutes=10)
        mark["questions"][0].update(
            status="已核实", pages=[1], transcript="3a+b=8; a=4; b=4", assistance="独立",
            analysis="接点的值正确。写对斜率，未展示求导，常数项符号有误。", awards=[4, 2, 0, 0],
            mistake="常数项符号写反", judgment="将差写成正数", cause="代入后未复验",
            prevent="将系数代回接点方程",
        )
        form.write_text(json.dumps(mark, ensure_ascii=False), encoding="utf-8")
        report = Path(self.cli("paper", "grade", str(form)))
        self.assertIn("总分 6/15", report.read_text(encoding="utf-8"))
        self.assertEqual(self.cli("paper", "grade", str(form)), str(report))
        self.assertEqual(len(list((subject / "worksheets").glob("*.pdf"))), 2)
        errors = subject / "错误档案.md"
        self.assertIn("常数项符号写反", errors.read_text(encoding="utf-8"))
        self.assertEqual(self.targets(errors)["学生卷"], (subject / "worksheets" / (key + ".pdf"), ""))
        self.assertEqual(self.targets(errors)["原答第1页"], (form.parent / "001.png", ""))
        self.assertEqual(self.targets(errors)["逐项评分"], (report, "Q0002"))
        self.assertIn("### Q0002", report.read_text(encoding="utf-8"))
        with closing(sqlite3.connect(self.vault / "learning.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone()[0], 1)
