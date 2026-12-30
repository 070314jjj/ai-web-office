"""검수원(pipeline/qa.py) 단위 테스트.

- 정상 샘플 HTML: Playwright 실검수 + 정적 검수 모두 통과
- 의도적 오류 HTML(콘솔/JS 에러, 메타 설명 없음): 불합격
- 모바일 가로 넘침 HTML: 불합격 (responsive_layout)
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import config as config_mod  # noqa: E402
from pipeline import qa  # noqa: E402
from tests.samples import ERROR_HTML, GOOD_HTML, OVERFLOW_HTML  # noqa: E402


def cfg_for_tests() -> dict:
    return config_mod.deep_merge(config_mod.DEFAULTS, {})


class QATest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cfg = cfg_for_tests()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name: str, content: str) -> Path:
        p = self.dir / name
        p.write_text(content, encoding="utf-8")
        return p

    # ---------------- 정적 검수 (Playwright 없이) ----------------
    def test_static_good_passes(self):
        p = self.write("good.html", GOOD_HTML)
        rep = qa.run_qa(p, self.cfg, use_playwright=False)
        self.assertEqual(rep["mode"], "static")
        self.assertTrue(rep["passed"], rep["failed"])
        self.assertEqual(rep["score"], 100)

    def test_static_error_fails(self):
        p = self.write("bad.html", ERROR_HTML)
        rep = qa.run_qa(p, self.cfg, use_playwright=False)
        self.assertFalse(rep["passed"])
        failed_ids = {f["id"] for f in rep["failed"]}
        self.assertIn("meta_description", failed_ids)
        self.assertIn("title", failed_ids)

    # ---------------- 실제 브라우저 검수 (Playwright) ----------------
    def test_playwright_good_passes(self):
        p = self.write("good.html", GOOD_HTML)
        rep = qa.run_qa(p, self.cfg, use_playwright=True)
        if rep["mode"] != "playwright":
            self.skipTest(f"Playwright 실행 불가: {rep.get('note')}")
        self.assertTrue(rep["passed"], rep["failed"])
        ids = {c["id"] for c in rep["checks"]}
        for needed in ("console_errors", "page_errors", "interaction", "responsive_layout", "meta_description", "title"):
            self.assertIn(needed, ids)
        self.assertEqual(rep["console_errors"], [])
        self.assertEqual(rep["page_errors"], [])
        self.assertGreaterEqual(rep["metrics"]["buttons_changed"], 1)

    def test_playwright_error_html_fails(self):
        p = self.write("error.html", ERROR_HTML)
        rep = qa.run_qa(p, self.cfg, use_playwright=True)
        self.assertFalse(rep["passed"])
        failed_ids = {f["id"] for f in rep["failed"]}
        if rep["mode"] == "playwright":
            self.assertIn("page_errors", failed_ids)
            self.assertIn("interaction", failed_ids)
            self.assertGreaterEqual(len(rep["page_errors"]), 1)
        self.assertIn("meta_description", failed_ids)

    def test_playwright_mobile_overflow_fails(self):
        p = self.write("overflow.html", OVERFLOW_HTML)
        rep = qa.run_qa(p, self.cfg, use_playwright=True)
        self.assertFalse(rep["passed"])
        failed_ids = {f["id"] for f in rep["failed"]}
        if rep["mode"] == "playwright":
            self.assertIn("responsive_layout", failed_ids)
            detail = next(f["detail"] for f in rep["failed"] if f["id"] == "responsive_layout")
            self.assertIn("390", detail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
