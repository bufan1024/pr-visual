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

    def test_supplement_is_a_new_report_for_one_finding(self):
        data = fixture()
        original = ROOT / "examples/refund.json"
        row = data["findings"][0]
        note = dict(snapshot_id=data["snapshot_id"], finding_id=row["id"], evidence="补查了调用方")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "recheck.json"
            command = CLI + ["supplement", "--input", str(original), "--note", "-", "--output", str(target)]
            for bad in [dict(snapshot_id="stale"), dict(finding_id="missing"),
                        dict(severity="P0"), dict(evidence=""), dict(evidence=row["evidence"][0])]:
                result = subprocess.run(command, input=json.dumps({**note, **bad}).encode(), capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(target.exists())
            subprocess.check_output(command, input=json.dumps(note).encode())
            self.assertEqual(fixture(), data)
            row["evidence"].append(note["evidence"])
            self.assertEqual(json.loads(target.read_text(encoding="utf8")), data)
            self.assertIn("window.renderReview", target.with_suffix(".html").read_text(encoding="utf8"))
