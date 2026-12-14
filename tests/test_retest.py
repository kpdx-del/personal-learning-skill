import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

SKILL = Path(__file__).resolve().parents[1] / "skills/exam-review"
sys.path.insert(0, str(SKILL / "scripts"))
from chapter_cache import targets
from chapter_pack import prepare_retest


def example(name="retest-example.json"):
    return json.loads((SKILL / "assets" / name).read_text(encoding="utf8"))


class RetestTests(unittest.TestCase):
    def test_bidirectional_index(self):
        data = example()
        prepare_retest(data)
        self.assertEqual(data["sheet_pages"][0][0]["numbers"], ["1"])
        self.assertEqual(data["sheet_pages"][0][1]["numbers"], ["1", "2"])
        label = data["questions"][0]["topic_label"]
        self.assertIn("K1 位置与位移", label)
        self.assertIn("K2 速度的方向与大小", label)

    def test_bad_topic_mapping_or_missing_justification(self):
        for field, value in [("topics", []), ("topics", "K1"), ("topics", ["K3"]),
                             ("topics", ["K1", "K1"]), ("topics", ["K2"]),
                             ("challenge", " "), ("source", "")]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                data = example()
                data["questions"][0][field] = value
                prepare_retest(data)

    def test_empty_or_duplicate_sections(self):
        for pages in ([], [[]], example()["sheet_pages"] * 2):
            with self.assertRaises(ValueError):
                prepare_retest(dict(example(), sheet_pages=pages))

    def test_cache_tracks_combined_student_pages_and_separate_key(self):
        args = SimpleNamespace(out=Path("out"), preview=Path("preview"))
        data = example()
        data["sheet_pages"] = [[block] for block in data["sheet_pages"][0]]
        files = targets(args, data)
        self.assertEqual(sum(f.suffix == ".pdf" for f in files), 2)
        self.assertIn(args.preview / (data["name"] + "习题册-4.png"), files)
        self.assertEqual(sum(f.suffix == ".png" for f in files), 5)
        legacy = targets(args, example("example.json"))
        self.assertEqual(sum(f.suffix == ".pdf" for f in legacy), 3)
        self.assertTrue(any(f.name.endswith("知识点公式提要.pdf") for f in legacy))
