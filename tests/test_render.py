import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from test_validation import fixture, ROOT
from validate_review import ANALYSIS
from review import save_report, shell

CLI = [sys.executable, "-I", str(ROOT / "skills/pr-review/scripts/review.py")]


class RenderTest(unittest.TestCase):
    def test_registered_html_uses_only_a_valid_report_id(self):
        data = fixture()
        self.assertIn(', "refund-1")</script>', shell(data, report_id="refund-1"))
        with self.assertRaisesRegex(ValueError, "invalid report ID"):
            shell(data, report_id="</script>")

    def test_inline_render_only_resizes_the_viewer(self):
        data = fixture()
        data["summary"] = "Keep height:100vh in report data"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inline.html"
            subprocess.check_output(CLI + ["render", "--input", "-", "--output", path,
                                           "--inline", "--report-id", "refund-1"],
                                    input=json.dumps(data).encode())
            html = path.read_text(encoding="utf-8")
            self.assertIn('<html lang="zh-CN" class="mcp-inline">', html)
            self.assertNotRegex(html.split("</style>", 1)[0], r"\d+vh\b")
            self.assertIn('href="data:image/svg+xml;base64,', html)
            self.assertIn('url("data:font/woff2;base64,', html)
            self.assertNotIn('url("landscape.webp")', html)
            self.assertNotRegex(html, r"url\(\"(?!data:)[^\"]+\"\)")
            self.assertIn(data["summary"], html)
            self.assertIn(', "refund-1")</script>', html)

    def test_print_styles_ship_with_the_report(self):
        html = shell(fixture())
        self.assertIn("@media print", html)
        self.assertRegex(html, r"@media print\s*\{[\s\S]*?\.top[^}]*display:none")

    def test_large_reports_compact_before_falling_back_to_html(self):
        data = fixture()
        limit = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()) + 1
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()), redirect_stderr(StringIO()) as err:
            target = Path(tmp) / "report.json"
            with patch("review.MCP_LIMIT", limit):
                save_report(target, data)
            self.assertEqual(target.stat().st_size, limit)
            self.assertEqual(json.loads(target.read_bytes()), data)
            self.assertEqual(err.getvalue(), "")
            with patch("review.MCP_LIMIT", limit - 1):
                save_report(Path(tmp) / "large.json", data)
            self.assertIn("16 MiB", err.getvalue())
            self.assertTrue((Path(tmp) / "large.html").is_file())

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
            report = json.loads(result)
            self.assertGreaterEqual(report.pop("build_seconds"), 0)
            self.assertEqual(report, data)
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
