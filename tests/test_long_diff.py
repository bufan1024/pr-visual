"""Browser regression for large patches, using the offline renderer only."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_validation import fixture
from collect_diff import file_record, snapshot
from review import shell
from validate_review import validate


def long_diff():
    data = fixture()
    path = data["files"][0]["path"]
    lines = ["@@ -1,7300 +1,7300 @@"]
    for offset in (0, 4300):
        if offset:
            lines.extend(f" unchanged {i}" for i in range(1300))
        for sign in "-+":
            lines.extend(f"{sign}value{offset + i} = {sign}1" for i in range(1, 3001))
    data["files"] = [file_record(path, path, "modified", "\n".join(lines))]
    data["snapshot_id"] = snapshot(data["revision"], data["files"], data["original_title"])["snapshot_id"]
    data["findings"][0]["anchor"]["line"] = 7299
    data["changes"][0]["anchors"] = [dict(file=path, side=s, line=7299) for s in ("old", "new")]
    data.update(scenarios=[], graph={}, title="长补丁浏览器测试")
    return validate(data)


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class LongDiffTest(unittest.TestCase):
    def test_window_tracks_focus_folds_keyboard_and_sides(self):
        session = "longdiff-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def click(selector):
            browser("scrollintoview", selector)
            browser("click", selector)

        def window_has(text):
            browser("wait", "--text", text)
            self.assertLess(int(browser("get", "count", ".code .line")), 400)

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            page.write_text(shell(long_diff()), encoding="utf8")
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                browser("find", "role", "button", "click", "--name", "查看证据", "--exact")
                click("article button.path:first-of-type")
                window_has("value7299 = +1")
                self.assertIn("value7299 = +1", browser("get", "text", ".line.highlight"))
                self.assertEqual(browser("get", "count", ".code button.tile"), "1")
                browser("focus", ".code.virtual")
                browser("press", "Home")
                window_has("value1 = -1")
                click(".code .expand")
                window_has("unchanged 8")
                self.assertEqual(browser("get", "count", ".code .expand"), "0")
                browser("select", 'select[aria-label="代码视图"]', "old")
                browser("focus", ".code.virtual")
                browser("press", "End")
                window_has("value7300 = -1")
                self.assertEqual(browser("get", "count", ".line.add"), "0")
                browser("select", 'select[aria-label="代码视图"]', "new")
                window_has("value7299 = +1")
                self.assertEqual(browser("get", "count", ".line.del"), "0")
            finally:
                browser("close")
