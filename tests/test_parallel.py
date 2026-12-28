"""Optional browser check for side-by-side paths and the node selection contract."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_render import CLI, ROOT


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class ParallelTest(unittest.TestCase):
    def test_parallel_paths_preserve_retries_and_version_specific_followups(self):
        session = "pr-visual-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def click(name):
            browser("find", "role", "button", "click", "--name", name, "--exact")

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            source = Path(tmp) / "source.json"
            data = json.loads((ROOT / "examples/refund.json").read_text(encoding="utf8"))
            case = data["scenarios"][0]
            data["scenarios"].extend([{**case, "id": "partial", "before_path": []},
                                      {**case, "id": "empty", "after_path": [], "before_path": []}])
            source.write_text(json.dumps(data), encoding="utf8")
            subprocess.check_output(CLI + ["render", "--input", source, "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("set", "viewport", "360", "800")
                browser("open", page.as_uri())
                click("行为")
                click("业务流程")
                click("并排对比")
                self.assertEqual(browser("get", "count", ".parallel .pivot .gap"), "1")
                self.assertIn("检查去重标记", browser("get", "text", ".parallel .pivot"))
                self.assertEqual(browser("eval", "document.documentElement.scrollWidth <= innerWidth"), "true")
                selector = 'select[aria-label="高亮场景"]'
                browser("select", selector, "retry")
                self.assertEqual(browser("get", "count", ".parallel .step"), "13")
                for index, mode in [(1, "改动前"), (2, "改动后")]:
                    step = f".parallel tbody tr:nth-child(6) td:nth-child({index}) button"
                    browser("scrollintoview", step)
                    browser("click", step)
                    self.assertIn(("N3" if index == 1 else "N2") + " S3 " + mode,
                                  browser("get", "text", ".chat-hint"))
                    browser("scrollintoview", ".node-detail .primary")
                    browser("click", ".node-detail .primary")
                    browser("fill", ".follow-up .question", "为什么？")
                    request = browser("get", "value", ".follow-up .request")
                    self.assertIn(mode, request)
                    self.assertIn("场景「失败后重试」(retry)", request)
                    self.assertIn("(credits)" if index == 1 else "(guard)", request)
                    if index == 1:
                        self.assertIn("场景参考位置", request)
                        self.assertIn("billing/refund.go:19", request)
                    self.assertEqual(browser("eval", "document.documentElement.scrollWidth <= innerWidth"), "true")
                    click("收起追问")
                browser("select", selector, "partial")
                self.assertIn("缺少一侧路径", browser("get", "text", ".graph"))
                browser("select", selector, "empty")
                self.assertIn("没有可对齐", browser("get", "text", ".graph"))
                click("差异对比")
                self.assertEqual(browser("get", "count", ".canvas"), "1")
            finally:
                browser("close")
