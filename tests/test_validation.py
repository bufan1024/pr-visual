import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/pr-review/scripts"))
from validate_review import validate, assemble


def fixture():
    return json.loads((ROOT / "examples/refund.json").read_text(encoding="utf-8"))


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.issue = self.data["findings"][0]

    def test_valid_and_empty(self):
        validate(self.data)
        self.data.update(findings=[], changes=[], scenarios=[], graph={"nodes": [], "edges": []})
        validate(self.data)

    def test_new_bug_requires_edited_line(self):
        for line in [18, 0, 99]:
            self.issue["anchor"]["line"] = line
            with self.assertRaises(ValueError):
                validate(self.data)
        self.issue["anchor"].update(side="old", line=19)
        validate(self.data)

    def test_missing_coverage(self):
        self.data["coverage"]["reviewed"] = []
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_duplicate_module_assignment(self):
        self.data["modules"].append(dict(self.data["modules"][0], id="other"))
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_stale_analysis(self):
        with self.assertRaises(ValueError):
            assemble(self.data, dict(snapshot_id="old"))
        self.data["revision"]["head"] = "c"*40
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_altered_source(self):
        self.data["files"][0]["rows"][1]["text"] = "invented"
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_scenarios_without_findings(self):
        self.data["findings"] = []
        with self.assertRaises(ValueError):
            validate(self.data)
        self.data["scenarios"] = self.data["scenarios"][:2]
        validate(self.data)

    def test_serious_regression_requires_comparison(self):
        self.issue["evidence"] = ["same"] * 3
        with self.assertRaises(ValueError):
            validate(self.data)
        self.issue["origin"] = "uncertain"
        self.issue["evidence"] = ["baseline is unavailable"]
        validate(self.data)

    def test_graph_tracks_revisions(self):
        case = self.data["scenarios"][0]
        case["after_path"] = ["callback", "ok"]
        with self.assertRaisesRegex(ValueError, "broken scenario"):
            validate(self.data)
        case["after_path"] = []
        case["before_path"] = ["guard"]
        with self.assertRaisesRegex(ValueError, "unavailable"):
            validate(self.data)

    def test_caller_validation(self):
        row = dict(file="orders.go", line=3, caller="submit", callee="refund", changed=False,
                   change=self.data["changes"][0]["id"], confidence="resolved", language="Go")
        self.data["impact"] = [row]
        validate(self.data)
        for invalid in [dict(file="../other"), dict(line=0), dict(confidence="trace"), dict(change="other")]:
            self.data["impact"] = [{**row, **invalid}]
            with self.assertRaises(ValueError):
                validate(self.data)

    def test_independent_check_requires_scope(self):
        peer = dict(status="partial", summary="Only handler.go, caller unavailable")
        self.data["coverage"]["peer"] = peer
        validate(self.data)
        peer.update(status="self")
        with self.assertRaises(ValueError):
            validate(self.data)
        peer.update(status="completed", summary="")
        with self.assertRaises(ValueError):
            validate(self.data)
