"""Optional offline browser regression for the refund report."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_render import CLI, ROOT


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class ViewerTest(unittest.TestCase):
    def test_follow_up_is_scoped_to_the_active_scenario(self):
        session = "pr-visual-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def click(selector):
            browser("scrollintoview", selector)
            browser("click", selector)

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json", "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                click(".cases tbody tr:first-child .link")
                click(".panel.prose .btn")
                request = json.loads(browser("get", "value", "dialog textarea[readonly]").splitlines()[-1])
                self.assertEqual(request["scenarioId"], "first")
                self.assertEqual(request["scenario"]["input"], "新事件，服务正常")
                self.assertEqual(request["scenario"]["afterPath"][1], "检查去重标记")
                self.assertEqual([a["side"] for a in request["scenario"]["anchors"]], ["old", "new"])
                click("dialog button:first-child")
                for case, expected in [("first", []), ("repeat", []), ("retry", ["early-claim"])]:
                    browser("select", 'select[aria-label="切换场景"]', case)
                    self.assertEqual(int(browser("get", "count", ".risk-node")), len(expected))
                    self.assertEqual(int(browser("get", "count", ".data-flow")), int(case == "repeat"))
                    if case == "repeat":
                        self.assertIn("事件 → 去重 → 进程内状态", browser("get", "text", ".data-flow"))
                        click(".data-path:last-child button")
                        self.assertIn("LoadOrStore", browser("get", "text", ".line.add.highlight"))
                        click(".wide .pad button.link")
                    self.assertNotIn("false", browser("get", "text", ".node-detail"))
                    click(".node-detail .primary")
                    preview = browser("get", "value", "dialog textarea[readonly]")
                    ref = json.loads(preview.splitlines()[-1])
                    self.assertEqual(ref["scenarioId"], case)
                    self.assertEqual(ref["snapshot"], request["snapshot"])
                    self.assertEqual(ref["scenario"]["title"],
                                     {"first": "首次退款", "repeat": "重复投递", "retry": "失败后重试"}[case])
                    self.assertEqual(ref.get("relatedFindingIds", []), expected)
                    click("dialog button:first-child")
                self.assertEqual(int(browser("get", "count", ".timeline li")), 7)
                self.assertIn("静态推断", browser("get", "text", ".timeline"))
                click(".timeline section:first-child li:first-child button")
                self.assertIn("Revoke", browser("get", "text", ".line.del.highlight"))
                click(".wide .pad button.link")
                click(".node-code summary")
                self.assertIn("LoadOrStore", browser("get", "text", ".inline-patch"))
                browser("select", 'select[aria-label="选择代码位置"]', "1")
                self.assertIn("return s.credits.Revoke", browser("get", "text", ".inline-patch .highlight"))
                self.assertEqual(browser("get", "value", 'select[aria-label="切换场景"]'), "retry")
                click(".risk-node")
                click("article .link.path")
                self.assertIn("LoadOrStore", browser("get", "text", ".line.highlight"))
                click(".wide .pad button.link")
                self.assertIn("反例检查", browser("get", "text", "article"))
            finally:
                browser("close")
