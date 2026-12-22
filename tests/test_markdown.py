"""Offline rendering of untrusted GitHub descriptions."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_validation import fixture
from collect_diff import snapshot
from review import shell
from validate_review import validate


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class MarkdownTest(unittest.TestCase):
    def test_pr_and_issue_markdown(self):
        data = fixture()
        data["revision"].update(repo="demo/fixture", number=2)
        data["source_url"] = "https://github.com/demo/fixture/pull/2"
        symbol = "Refund" * 20
        body = (f"## 背景\n\n- **重复退款**\n  - `{symbol}`\n\n"
                "```go\na < b && c > d\n```\n\n[说明](https://example.test/guide)\n\n"
                "- [x] 已核对\n\n| 环境 | 状态 |\n| --- | --- |\n| 测试 | 通过 |\n\n"
                "[跳转](javascript:noop) ![图片](https://example.test/pixel)\n\n"
                "<script>window.rawHtmlRan = true</script>")
        issue = dict(number=4, title="退款", body="*请验证重试*\n\n<img src='https://example.test/raw'>")
        data["pr_context"] = dict(body=body, issues=[issue], commits=[], notes=[])
        data["snapshot_id"] = snapshot(data["revision"], data["files"], data["original_title"],
                                       data["source_url"], data["pr_context"])["snapshot_id"]
        session = "markdown-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            page.write_text(shell(validate(data)), encoding="utf-8")
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("set", "viewport", "360", "800")
                browser("open", page.as_uri())
                browser("click", "details.panel.change > summary")
                self.assertEqual(browser("get", "count", ".markdown"), "2")
                for selector, expected in [(":is(h1,h2,h3,h4,h5,h6)", "背景"), ("li strong", "重复退款"),
                                           ("li li code", symbol), ("pre code", "a < b && c > d"),
                                           ("em", "请验证重试")]:
                    self.assertEqual(browser("get", "text", ".markdown " + selector), expected)
                self.assertEqual(browser("get", "count", ".markdown a[href]"), "1")
                self.assertEqual(browser("get", "attr", ".markdown a[href]", "href"), "https://example.test/guide")
                self.assertEqual(browser("get", "text", ".markdown tbody td:last-child"), "通过")
                self.assertEqual(browser("get", "count", ".markdown input[type=checkbox]:disabled:checked"), "1")
                self.assertEqual(browser("get", "count", ".markdown :is(script,img,iframe)"), "0")
                self.assertEqual(browser("eval", "!window.rawHtmlRan"), "true")
                self.assertEqual(browser("eval", "document.documentElement.scrollWidth <= innerWidth"), "true")
                # A long description must not push the hidden table header outside the inline frame.
                self.assertEqual(browser("eval", "document.documentElement.classList.add('mcp-inline'); "
                                         "document.documentElement.scrollHeight <= innerHeight"), "true")
                self.assertEqual(browser("eval", "document.querySelector('.markdown li li code')"
                                         ".getBoundingClientRect().right <= innerWidth"), "true")
            finally:
                browser("close")
