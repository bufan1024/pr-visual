"""Optional browser regression for focusing a mixed graph with a retry loop."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_render import CLI, ROOT


def large_report():
    data = json.loads((ROOT / "examples/refund.json").read_text(encoding="utf8"))
    graph = data["graph"]
    chain = [f"step{i}" for i in range(32)]
    graph["nodes"].extend(dict(id=key, label=f"准备步骤 {i}", status="unchanged") for i, key in enumerate(chain))
    graph["edges"].extend({"from": a, "to": b, "status": "unchanged"} for a, b in zip(chain, chain[1:]))
    return data


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class FoldTest(unittest.TestCase):
    def test_filters_and_restore_keep_only_original_connections(self):
        session = "pr-visual-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def click(name):
            browser("find", "role", "button", "click", "--name", name, "--exact")

        def counts(nodes, edges):
            self.assertEqual(int(browser("get", "count", 'select[aria-label="选择流程节点"] option')), nodes)
            self.assertEqual(int(browser("get", "count", ".graph details.change > .secondary")), edges)

        with tempfile.TemporaryDirectory() as tmp:
            page, source = Path(tmp) / "report.html", Path(tmp) / "source.json"
            source.write_text(json.dumps(large_report()), encoding="utf8")
            subprocess.check_output(CLI + ["render", "--input", source, "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                click("行为")
                click("业务流程")
                counts(37, 38)
                click("折叠未变步骤")
                counts(7, 7)
                self.assertIn("已隐藏 30 个节点、31 条连线", browser("get", "text", ".graph"))
                self.assertIn("等待重新投递", browser("get", "text", ".graph"))
                click("还原全图")
                counts(37, 38)
                browser("select", 'select[aria-label="业务模块"]', "refund")
                click("聚焦模块及相邻步骤")
                counts(4, 5)
                click("还原全图")
                browser("select", 'select[aria-label="高亮场景"]', "retry")
                click("只看场景路径")
                counts(5, 7)
                self.assertEqual(browser("get", "count", ".path-steps button"), "13")
                browser("select", 'select[aria-label="高亮场景"]', "first")
                counts(4, 4)
                self.assertEqual(browser("get", "count", ".risk-node"), "0")
                click("还原全图")
                counts(37, 38)
            finally:
                browser("close")
