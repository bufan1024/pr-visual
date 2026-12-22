import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_validation import fixture, ROOT
from validate_review import ANALYSIS
from review import shell

CLI = [sys.executable, "-I", str(ROOT / "skills/pr-review/scripts/review.py")]


class RenderTest(unittest.TestCase):
    def test_isolated_cli(self):
        data = fixture()
        analysis = {k: data[k] for k in ANALYSIS if k in data}
        snap = {k:data[k] for k in ["revision", "snapshot_id", "source_url", "files"]}
        snap["title"] = data["original_title"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "review.json").write_text(json.dumps(analysis))
            (path / "snapshot.json").write_text(json.dumps(snap))
            build = CLI + ["build", "--snapshot", "snapshot.json", "--analysis", "review.json",
                           "--output", "report.json"]
            subprocess.check_output(build, cwd=tmp)
            html = (path / "report.html").read_text(encoding="utf8")
            self.assertIn("window.renderReview(", html)
            self.assertNotIn("<!--MCP_BRIDGE-->", html)
            self.assertNotIn("<script src=", html)
            if os.name != "nt":
                self.assertEqual((path/"report.json").stat().st_mode & 0o077, 0)
            result = subprocess.check_output(CLI + ["export", "--input", "-"],
                                             input=(path / "report.json").read_bytes())
            self.assertEqual(json.loads(result), data)
            self.assertNotEqual(subprocess.run(build, cwd=tmp, capture_output=True).returncode, 0)

    def test_script_boundary(self):
        data = fixture()
        data["summary"] = "</script><script>alert(1)</script>"
        self.assertNotIn(data["summary"], shell(data))
        self.assertIn("<!--MCP_BRIDGE-->", shell())
