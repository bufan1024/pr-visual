"""Optional browser regression for empty reports and missing graph components."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_render import CLI, ROOT
from test_validation import fixture
from review import shell
from validate_review import validate


def empty_review():
    data = fixture()
    data.update(findings=[], changes=[], scenarios=[], graph={}, title="空报告",
                summary="没有发现问题，也没有场景。")
    return validate(data)


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class EdgeStateTest(unittest.TestCase):
    def browser_for(self, session):
        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()
        return browser

    def test_empty_report_renders_every_view_without_errors(self):
        session = "empty-" + uuid4().hex[:10]
        browser = self.browser_for(session)
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            page.write_text(shell(empty_review()), encoding="utf-8")
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                self.assertIn("空报告", browser("get", "text", "h1"))
                browser("press", "3")
                self.assertIn("当前筛选未列出问题", browser("get", "text", "main"))
                browser("press", "2")
                self.assertIn("当前范围没有报告场景", browser("get", "text", "main"))
                browser("press", "4")
                self.assertIn("billing/refund.go", browser("get", "text", "main"))
            finally:
                browser("close")

    def test_missing_graph_library_falls_back_to_readable_detail(self):
        session = "nograph-" + uuid4().hex[:10]
        browser = self.browser_for(session)
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                browser("eval", "window.cytoscape = undefined")
                browser("eval", 'document.querySelector(\'nav .tab[aria-label="行为"]\').click()')
                browser("eval",
                        '[...document.querySelectorAll(".view-switch .mode")]'
                        '.find(x => x.textContent.trim() === "业务流程").click()')
                self.assertIn("无法加载图形组件", browser("get", "text", ".graph"))
                self.assertEqual(browser("eval",
                    "document.querySelector('.graph details.change')?.open"), "true")
            finally:
                browser("close")
