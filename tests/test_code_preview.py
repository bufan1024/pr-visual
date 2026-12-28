"""Keep patch evidence separate from manually compared source excerpts."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_validation import fixture
from review import shell
from validate_review import validate


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class CodePreviewTest(unittest.TestCase):
    def test_patch_range_reference_comparison_and_diff_return(self):
        data = fixture()
        change = data["changes"][0]
        # Seven added lines separate old lines 19 and 20 in the unified patch.
        old = dict(file="billing/refund.go", side="old", line=19, end_line=20)
        data["findings"][0]["anchor"] = old
        change["anchors"] = [old, change["anchors"][0]]
        # This node is selectable in the full graph but outside the first scenario.
        retry = next(n for n in data["graph"]["nodes"] if n["id"] == "retry")
        retry["change"] = change["id"]
        change["source_refs"] = [
            dict(file="billing/store.go", side="old", line=80, revision=data["revision"]["merge_base"],
                 lines=["loadRefund()"]),
            dict(file="billing/store.go", side="new", line=12, revision=data["revision"]["head"],
                 lines=["checkStatus()"]),
        ]
        session = "preview-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            page.write_text(shell(validate(data)), encoding="utf-8")
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                browser("find", "role", "button", "click", "--name", "问题", "--exact")
                panel = "article .code-review"
                patch = browser("get", "text", panel)
                self.assertIn("return s.credits.Revoke", patch)
                self.assertIn("LoadOrStore", patch)
                self.assertEqual(browser("get", "text", panel + " .highlight.context .ln"), "20")
                browser("scrollintoview", panel + " [data-view=refs]")
                browser("click", panel + " [data-view=refs]")
                self.assertEqual(browser("get", "count", panel + " .reference"), "1")
                self.assertIn("loadRefund()", browser("get", "text", panel))
                self.assertNotIn("checkStatus()", browser("get", "text", panel))
                browser("select", 'select[aria-label="选择对照片段"]', "1")
                self.assertEqual(browser("get", "count", panel + " .reference"), "2")
                self.assertIn("checkStatus()", browser("get", "text", panel))
                self.assertEqual(browser("get", "count", ".reference :is(.add,.del,.sign)"), "0")
                browser("scrollintoview", panel + " [data-view=patch]")
                browser("click", panel + " [data-view=patch]")
                picker = 'article select[aria-label="选择代码位置"]'
                browser("select", picker, "1")
                browser("scrollintoview", panel + " .link.path")
                browser("click", panel + " .link.path")
                highlighted = browser("eval", "document.querySelector('.line.add.highlight').textContent")
                self.assertIn("LoadOrStore", highlighted)
                browser("scrollintoview", ".wide .pad button.link")
                browser("click", ".wide .pad button.link")
                self.assertEqual(browser("get", "value", picker), "1")

                browser("scrollintoview", "nav")
                browser("find", "role", "button", "click", "--name", "行为", "--exact")
                browser("find", "role", "button", "click", "--name", "业务流程", "--exact")
                browser("select", 'select[aria-label="高亮场景"]', "first")
                nodes = 'select[aria-label="选择流程节点"]'
                browser("select", nodes, "retry")
                for selector in (".node-detail [data-view=patch]", ".node-detail .preview-tools button",
                                 ".wide .pad button.link"):
                    browser("scrollintoview", selector)
                    browser("click", selector)
                self.assertEqual(browser("get", "value", nodes), "retry")
                self.assertEqual(browser("get", "count", ".node-detail .inline-patch"), "1")
            finally:
                browser("close")
