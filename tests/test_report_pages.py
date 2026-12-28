"""Optional browser regression for large reviews with many files and direct callers."""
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


def many_files():
    data = fixture()
    paths = [f"pkg/src{i}.ts" for i in range(1200)]
    data["files"] = [file_record(p, p, "added", "@@ -0,0 +1 @@\n+f()") for p in paths]
    data["snapshot_id"] = snapshot(data["revision"], data["files"], data["original_title"])["snapshot_id"]
    data["coverage"] = dict(reviewed=paths, skipped=[], tests="Synthetic pagination test")
    data["modules"] = [dict(id=f"m{i}", title=f"Module {i}", summary="Module", files=paths[i*10:i*10+10])
                       for i in range(120)]
    data["changes"] = [dict(id=f"c{i}", title=p, module=f"m{i//10}", before="No call", after="Call",
                            anchors=[dict(file=p, line=1, side="new")]) for i, p in enumerate(paths)]
    data["impact"] = [dict(change=f"c{i}", file=p, line=1, language="TypeScript/JS", changed=True,
                           caller_status="line", caller="run", callee="f", confidence="resolved")
                      for i, p in enumerate(paths)]
    data.update(scenarios=[], graph={}, findings=[], title="分页浏览器测试",
                summary="合成 120 个模块和 1,200 个文件，用于检查分页和定位。")
    data["incremental"] = dict(previous_head="e" * 40, added=[], retained=[], changed_files=paths,
                               absent=[dict(id="previous", title="Previous", anchor=dict(
                                   file=paths[-1], side="new", line=1))], patches=data["files"])
    return validate(data)


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class ReportPagesTest(unittest.TestCase):
    def test_jump_to_file_preserves_the_call_page_and_module_scope(self):
        session = "pages-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def click(selector):
            browser("scrollintoview", selector)
            browser("click", selector)

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            page.write_text(shell(many_files()), encoding="utf8")
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                self.assertEqual(browser("get", "count", ".file .read"), "60")
                self.assertEqual(browser("get", "count", ".batch .change"), "60")
                browser("find", "role", "button", "click", "--name", "代码对比", "--exact")
                browser("find", "role", "button", "click", "--name", "影响范围", "--exact")
                self.assertEqual(browser("get", "count", "main .tile"), "60")
                browser("select", 'select[aria-label="非测试调用范围"]', "19")
                click(".batch .tile:last-child .actions button.path")
                self.assertIn("src1199.ts", browser("get", "text", ".wide .pad"))
                self.assertEqual(browser("get", "value", 'select[aria-label="变更文件范围"]'), "19")
                click(".wide .pad button.link")
                self.assertEqual(browser("get", "value", 'select[aria-label="非测试调用范围"]'), "19")
                browser("select", 'select[aria-label="业务模块范围"]', "1")
                browser("select", 'select[aria-label="业务模块"]', "m119")
                self.assertEqual(browser("get", "count", "main .tile"), "10")
                self.assertEqual(browser("get", "count", 'select[aria-label="非测试调用范围"]'), "0")
                browser("find", "role", "button", "click", "--name", "本地笔记", "--exact")
                self.assertEqual(browser("get", "count", "textarea"), "10")
                browser("find", "role", "button", "click", "--name", "复核", "--exact")
                browser("find", "role", "button", "click", "--name", "核对本轮补丁", "--exact")
                self.assertIn("src1199.ts", browser("get", "text", ".delta[open] summary"))
                self.assertEqual(browser("get", "count", ".delta"), "60")
            finally:
                browser("close")
