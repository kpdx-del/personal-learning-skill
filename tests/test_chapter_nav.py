"""从实际 PDF 核对导航位置、原页目标和返回题头。"""
import sys
import unittest
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/exam-review/scripts"))
from chapter_nav import draw_tiles, top_bar


class NavigationTests(unittest.TestCase):
    def test_shared_slide_and_chapter_tabs(self):
        output = BytesIO()
        c = Canvas(output, pagesize=(400, 600))
        tabs = [("I", "ch1"), ("II", "ch2")]
        for name in ("contents", "ch1", "ch2", "lookup", "deck1-s8", "deck2-s8"):
            c.bookmarkPage(name)
            top_bar(c, tabs, name if name.startswith("ch") else None,
                    left=20, right=380, top=580, bottom=530, font="Helvetica")
            if name in ("ch1", "ch2"):
                c.bookmarkHorizontalAbsolute("q-" + name, 491)
                draw_tiles(c, [("I p8", "deck1-s8", "ppt"), ("II p8", "deck2-s8", "ppt")],
                           left=20, right=380, top=460, bottom=400, font="Helvetica")
            if name.startswith("deck"):
                draw_tiles(c, [("Q1", "q-ch1", "back"), ("Q2", "q-ch2", "back")],
                           left=20, right=380, top=110, bottom=40, font="Helvetica")
            c.showPage()
        c.save()

        pdf = PdfReader(output)
        self.assertEqual(len(pdf.pages), 6)
        for page_num, page in enumerate(pdf.pages, 1):
            links = [a.get_object() for a in page["/Annots"]]
            targets = [link["/Dest"] for link in links]
            expected = [1, 2, 3, 4]
            if page_num in (2, 3):
                expected += [5, 6]
            if page_num in (5, 6):
                expected += [2, 3]
                self.assertEqual([t[3] for t in targets[4:]], [491, 491])
            self.assertEqual([t[0].idnum for t in targets],
                             [pdf.pages[n - 1].indirect_reference.idnum for n in expected])
            rects = [link["/Rect"] for link in links]
            for i, (x, y, r, t) in enumerate(rects):
                self.assertGreaterEqual(r - x, 35.99)
                self.assertEqual(t - y, 20)
                for a, b, u, v in rects[:i]:
                    self.assertTrue(r <= a or x >= u or t <= b or y >= v)

    def test_wrap_and_invalid_layout(self):
        c = Canvas(BytesIO())
        area = dict(left=10, right=92, top=120, bottom=30, font="Helvetica")
        cells = [("A", "a", "nav"), ("B", "b", "nav"), ("C", "c", "nav")]
        self.assertEqual(draw_tiles(c, cells, **area), 72)
        with self.assertRaisesRegex(ValueError, "导航区不足"):
            draw_tiles(c, cells, **(area | {"bottom": 80}))
        with self.assertRaisesRegex(ValueError, "章书签"):
            top_bar(c, [("A", "ch"), ("B", "ch")], **area)
        with self.assertRaisesRegex(ValueError, "找不到当前章"):
            top_bar(c, [("A", "ch")], "other", **area)
