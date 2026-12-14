import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/personal-learning/scripts"))
import learning as app


def attempt(state, day, kind="解题", result="通过"):
    app.apply_attempt(state, {"day": day.isoformat(), "kind": kind, "result": result})


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.start = date(2028, 2, 27)
        self.state = app.State(self.start)

    def test_d0_to_d30_and_maintenance_across_leap_day(self):
        for offset, target in zip((0, 1, 3, 7, 14, 30, 60), (1, 3, 7, 14, 30, 60, 90)):
            attempt(self.state, self.start + timedelta(days=offset))
            self.assertEqual(self.start + timedelta(days=target), self.state.due)

    def test_due_today_is_not_overdue(self):
        self.assertFalse(app.overdue(self.start, self.start))
        self.assertTrue(app.overdue(self.start, self.start + timedelta(days=1)))
        self.assertFalse(app.overdue(self.start, self.start - timedelta(days=1)))

    def test_late_and_early_tests(self):
        attempt(self.state, self.start)
        late = self.start + timedelta(days=8)
        attempt(self.state, late)
        self.assertEqual(late + timedelta(days=2), self.state.due)
        attempt(self.state, late + timedelta(days=1))
        self.assertEqual(late + timedelta(days=2), self.state.due)

    def test_levels_require_matching_evidence(self):
        attempt(self.state, self.start, "迁移")
        self.assertNotEqual(self.state.level, 4)
        for expected, name in enumerate(app.KINDS, 1):
            attempt(self.state, self.start + timedelta(days=expected), name)
            self.assertEqual(expected, self.state.level)

    def test_hint_resets_cycle_and_redo_cannot_promote(self):
        attempt(self.state, self.start)
        later = self.start + timedelta(days=7)
        attempt(self.state, later, "解题", "提示")
        self.assertEqual((2, later, 1), (self.state.level, self.state.redo, self.state.errors))
        for n in range(2):
            attempt(self.state, later)
            self.assertEqual((2, None, later + timedelta(days=1)),
                             (self.state.level, self.state.redo, self.state.due))
        attempt(self.state, later + timedelta(days=1))
        self.assertEqual((3, later + timedelta(days=3)), (self.state.level, self.state.due))

    def test_failure_cannot_create_mastery(self):
        attempt(self.state, self.start, "解题", "错误")
        self.assertEqual(self.state.level, 0)
        self.assertEqual(self.state.due, self.start + timedelta(days=1))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = date(2026, 12, 1)
        self.now = datetime(2026, 12, 1, 11, 59, tzinfo=timezone.utc)
        (self.root / "settings.json").write_text('{"timezone":"Asia/Shanghai","reminder_time":"20:00"}')
        for subject in ("数学", "单片机"):
            folder = self.root / "subjects" / subject
            folder.mkdir(parents=True)
            (folder / "课程路线.md").write_text("# 测试", encoding="utf-8")

    def cli(self, *args, now=None, notify=None):
        with redirect_stdout(io.StringIO()):
            app.run(self.root, list(args), now=now or self.now, notify=notify)

    def add(self, subject="数学", title="测试概念", *extra):
        self.cli("add", subject, title, "--source", "临时测试笔记", *extra)

    def assess(self, item, kind, result, ev, *extra):
        if "--mistake" in extra:
            extra = (*extra, "--judgment", ev, "--prevent", "先逐项验证前提，再代回原式")
        self.cli("assess", str(item), kind, result, "--evidence", ev, *extra)

    def read(self, name):
        return (self.root / name).read_text(encoding="utf-8")

    def test_formula_and_concept_ratings_are_independent_of_mastery(self):
        source = "同一份微积分讲义第 2 页"
        formula = r"\frac{f(b)-f(a)}{b-a}"
        self.cli("add", "数学", "平均变化率", "--source", source, "--stars", "1",
                 "--formula", "$$" + formula + "$$", "--condition", "$a<b$")
        self.cli("add", "数学", "连续性", "--source", source, "--stars", "2")
        self.cli("add", "数学", "可微的含义", "--source", source, "--stars", "3")
        self.add("数学", "自选阅读")
        self.cli("refresh", "--export")
        index = self.read("subjects/数学/知识档案.md")
        expected = ["★★★ 可微的含义", "★★ 连续性", "★ 平均变化率", "自选阅读"]
        positions = [index.index(label) for label in expected]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("$$\n" + formula + "\n$$", index)
        self.assertIn("$a<b$", index)
        for view in ("DASHBOARD.md", "REVIEW_QUEUE.md", "archives/2026-12-01-每日清单.md"):
            self.assertIn("★★★ 可微的含义", self.read(view))
            self.assertNotIn(formula, self.read(view))
        self.assertIn("![[../知识档案#^star-k0001]]", self.read("subjects/数学/笔记/K0001.md"))
        self.assertIn("^star-k0001", index)
        self.cli("mark", "1", "3")
        self.assertIn("★★★ 平均变化率", self.read("subjects/数学/知识档案.md"))
        self.assertIn(formula, self.read("subjects/数学/知识档案.md"))
        with closing(sqlite3.connect(self.root / "learning.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT topic FROM core_topics ORDER BY topic").fetchall(), [(1,), (3,)])
        self.assertIn("待评估 · 下次复测 2026-12-01", self.read("subjects/数学/知识档案.md"))
        self.cli("mark", "1", "0")
        self.assertNotIn("★ 平均变化率", self.read("subjects/数学/知识档案.md"))
        self.assertIn(formula, self.read("subjects/数学/知识档案.md"))
        self.assertIn("$a<b$", self.read("subjects/数学/知识档案.md"))
        self.cli("mark", "1", "2", "--formula", r"\frac{\Delta y}{\Delta x}")
        self.assertNotIn("$a<b$", self.read("subjects/数学/知识档案.md"))
        self.cli("mark", "1", "2", "--clear-formula")
        self.assertNotIn(r"\frac", self.read("subjects/数学/知识档案.md"))

    def test_empty_dashboard_and_idempotent_export(self):
        folder = self.root / "subjects" / "数学"
        (folder / "课程路线.md").rename(folder / "数学课程路线.md")
        self.cli("refresh", "--export")
        dashboard = unquote(self.read("DASHBOARD.md"))
        self.assertIn("暂无数据", dashboard)
        self.assertNotIn("0%", dashboard)
        self.assertEqual(dashboard.count("暂无数据"), 1)
        self.assertIn("[数学](./subjects/数学/数学课程路线.md)", dashboard)
        self.assertIn("[单片机](./subjects/单片机/课程路线.md)", dashboard)
        self.assertIn("[查看课程路线与原资料](./数学课程路线.md)",
                      unquote(self.read("subjects/数学/学习进度.md")))
        original = self.read("archives/2026-12-01-每日清单.md")
        self.cli("refresh", "--export")
        self.assertEqual(original, self.read("archives/2026-12-01-每日清单.md"))

    def test_reject_missing_root_cause_and_duplicate(self):
        self.add()
        with self.assertRaises(ValueError):
            self.assess(1, "解题", "错误", "原答")
        self.assess(1, "解题", "错误", "原答", "--cause", "混淆条件", "--mistake", "条件取反")
        with self.assertRaises(sqlite3.IntegrityError):
            self.assess(1, "解题", "错误", "原答", "--cause", "混淆条件", "--mistake", "条件取反")
        self.assertEqual(self.read("subjects/数学/错误档案.md").count("条件取反"), 1)

    def test_record_refresh_export_and_metrics(self):
        self.add("数学", "练习甲", "--date", "2026-11-22")
        self.assess(1, "解题", "通过", "原解法", "--date", "2026-11-22")
        self.assess(1, "解题", "错误", "首次复测", "--date", "2026-11-23",
                    "--mistake", "漏条件", "--cause", "未检验定义域")
        self.assess(1, "解题", "提示", "隔日重试", "--mistake", "忽略范围", "--cause", "没有代回")
        self.add("单片机", "练习乙", "--exam", "2026-12-03")
        self.cli("refresh", "--export")
        dash = self.read("DASHBOARD.md")
        self.assertIn("> [!info]- 查看学习统计", dash)
        self.assertIn("0%（0/2）", dash)
        self.assertIn("50%（1/2）", dash)
        self.assertIn("33%（1/3）", dash)
        self.assertIn("持平 1", dash)
        exported = self.read("archives/2026-12-01-每日清单.md")
        self.assertLess(exported.index("练习甲"), exported.index("练习乙"))
        self.assertIn("距考试 2 天", exported)
        self.assertNotIn("未检验定义域", exported)
        self.assertIn("没有代回", self.read("REVIEW_QUEUE.md"))
        self.assertIn("隔日重试", self.read("subjects/数学/独立考核记录.md"))
        self.cli("exam", "2", "--clear")
        self.assertNotIn("距考试", self.read("REVIEW_QUEUE.md"))

    def test_first_overdue_then_exam_then_ordinary_no_future(self):
        self.add("数学", "普通")
        self.add("数学", "临考", "--exam", "2026-12-05")
        self.add("单片机", "逾期", "--date", "2026-11-30")
        self.add("单片机", "明天")
        self.assess(4, "回忆", "通过", "证据")
        self.cli("refresh", "--export")
        queue = self.read("archives/2026-12-01-每日清单.md")
        self.assertLess(queue.index("单片机 | 逾期"), queue.index("数学 | 临考"))
        self.assertLess(queue.index("数学 | 临考"), queue.index("数学 | 普通"))
        self.assertNotIn("明天", queue)
        self.assertIn("明天", self.read("REVIEW_QUEUE.md"))

    def test_reject_future_and_out_of_order(self):
        self.add()
        for when in ("2026-11-30", "2026-12-02"):
            with self.assertRaises(ValueError):
                self.assess(1, "回忆", "通过", "证据", "--date", when)

    def test_review_wraps_long_records_without_wide_tables(self):
        self.add("数学", "长题目")
        for n in (1, 2):
            self.assess(1, "解释", "错误", f"口答{n}", "--mistake", f"错误{n}",
                        "--cause", f"很长的原因{n}\n第二行")
        queue = self.read("REVIEW_QUEUE.md")
        self.assertIn("### 数学", queue)
        self.assertIn("> [!note]- 2026-12-02", queue)
        self.assertIn("累计失误 2 次", queue)
        self.assertIn("重复失误", queue)
        for f in ("REVIEW_QUEUE.md", "subjects/数学/错误档案.md"):
            text = self.read(f)
            self.assertNotIn("| --- |", text)
            for n in (1, 2):
                self.assertIn(f"很长的原因{n} 第二行", text)
                self.assertIn(f"错误{n}", text)
        self.assertIn("先逐项验证前提", self.read("subjects/数学/错误档案.md"))

    def test_corrective_solve_cannot_inflate_success(self):
        self.add()
        self.assess(1, "解释", "提示", "证据", "--mistake", "需提示", "--cause", "混淆定义")
        self.assess(1, "解题", "通过", "订正过程")
        metrics = self.read("DASHBOARD.md").split("## 考核指标")[1].split("## 每周")[0]
        self.assertIn("| 数学 | 暂无数据 | 0%（0/1） | 暂无数据 |", metrics)

    def test_reminder_shanghai_time_and_one_delivery(self):
        self.add()
        calls = []
        self.cli("tick", notify=calls.append)
        self.assertEqual(calls, [])
        for minutes in (1, 20):
            self.cli("tick", now=self.now + timedelta(minutes=minutes), notify=calls.append)
        self.assertEqual(calls, [str(self.root / "REVIEW_QUEUE.md")])
        self.cli("refresh", "--export", now=self.now + timedelta(hours=5))
        self.assertTrue((self.root / "archives/2026-12-02-每日清单.md").exists())

    def test_new_learning_day_refreshes_before_alarm(self):
        self.add()
        calls = []
        self.cli("tick", now=self.now + timedelta(hours=5), notify=calls.append)
        self.assertEqual(calls, [])
        self.assertIn("截至 2026-12-02", self.read("DASHBOARD.md"))
        self.assertIn("逾期 1 天", self.read("REVIEW_QUEUE.md"))

    def test_setting_changes_reminder_zone_and_time(self):
        (self.root / "settings.json").write_text('{"timezone":"UTC","reminder_time":"12:30"}')
        self.add()
        calls = []
        self.cli("tick", now=self.now + timedelta(minutes=1), notify=calls.append)
        self.assertEqual(calls, [])
        self.cli("tick", now=self.now + timedelta(minutes=31), notify=calls.append)
        self.assertEqual(len(calls), 1)
        self.cli("tick", now=self.now + timedelta(hours=5), notify=calls.append)
        self.assertEqual(len(calls), 1)
        self.assertIn("截至 2026-12-02",self.read("DASHBOARD.md"))
