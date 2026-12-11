"""模拟只安装 Skill 子目录，并通过公开命令行使用独立数据目录。"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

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
        self.cli("init", "物理", standard_library=True)
        self.assertTrue((self.vault / "DASHBOARD.md").is_file())
        route = self.vault / "subjects/物理/物理课程路线.md"
        route.write_text("学习者自己的路线", encoding="utf-8")
        self.cli("learn", "add", "物理", "速度", "--source", "自编讲义", standard_library=True)
        self.cli("init", "物理", "英语", standard_library=True)
        self.assertEqual(route.read_text(encoding="utf-8"), "学习者自己的路线")
        self.assertIn("速度", (self.vault / "REVIEW_QUEUE.md").read_text(encoding="utf-8"))
        self.assertTrue((self.vault / "subjects/英语/英语课程路线.md").is_file())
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

    def test_documented_paper_workflow_from_clean_install(self):
        self.cli("init", "数学")
        pack = self.vault / "examples/示例题包.json"
        self.cli("paper", "import", "数学", str(pack))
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
        self.assertIn("常数项符号写反", (subject / "错误档案.md").read_text(encoding="utf-8"))
        with closing(sqlite3.connect(self.vault / "learning.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone()[0], 1)
