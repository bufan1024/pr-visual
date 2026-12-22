import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/pr-review/scripts"))
from collect_diff import snapshot
from validate_review import ANALYSIS, validate, assemble


def fixture():
    return json.loads((ROOT / "examples/refund.json").read_text(encoding="utf-8"))


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.issue = self.data["findings"][0]

    def build(self):
        snap = snapshot(self.data["revision"], self.data["files"], self.data["original_title"])
        analysis = {k: self.data[k] for k in ANALYSIS if k in self.data}
        return assemble(snap, analysis)

    def test_valid_and_empty(self):
        self.build()
        self.data.update(findings=[], changes=[], scenarios=[], graph={"nodes": [], "edges": []})
        self.build()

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

    def test_data_flow_requires_field_metadata_and_anchors(self):
        flow = self.data["scenarios"][1]["data_flow"][0]
        self.build()
        step = flow["after"]
        for invalid in [dict(value="raw"), dict(field="user@example.org"), dict(field="e.ID=abc"),
                        dict(field="unrelatedValue"), dict(source="other"), dict(via=["custom"]), dict(sink="unknown"), dict(inferred=1)]:
            flow["after"] = {**step, **invalid}
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.build()
        flow["after"] = step
        flow["change"] = "outside"
        with self.assertRaisesRegex(ValueError, "data flow change"):
            self.build()
        flow["change"] = "dedup"
        self.data["scenarios"][-1].pop("timeline")
        self.data["changes"][0]["anchors"] = [self.issue["anchor"]]
        with self.assertRaisesRegex(ValueError, "data flow needs a change anchor on the same side"):
            self.build()
        del flow["before"]
        self.build()

    def test_optional_usage_is_numeric_and_never_guessed(self):
        self.assertNotIn("usage", self.build()["coverage"])
        self.data["coverage"]["usage"] = dict(input_tokens=100, output_tokens=20, review_seconds=3.1, cost_usd=0)
        self.assertEqual(self.build()["coverage"]["usage"]["cost_usd"], 0)
        for usage in [dict(input_tokens=True), dict(input_tokens=-1), dict(output_tokens=1.2),
                      dict(cost_usd=float("inf")), dict(review_seconds="1"), dict(token="x")]:
            self.data["coverage"]["usage"] = usage
            with self.assertRaises(ValueError):
                self.build()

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
        roles = self.issue.pop("comparison")
        validate(self.data)  # Existing v2 reports remain readable.
        with self.assertRaisesRegex(ValueError, "comparison"):
            self.build()
        self.issue["evidence"] = ["same"] * 3
        with self.assertRaises(ValueError):
            validate(self.data)
        self.issue["origin"] = "uncertain"
        self.issue["evidence"] = ["baseline is unavailable"]
        self.build()

        self.issue.update(origin="introduced", severity="P0", comparison=roles)
        del self.issue["evidence"]
        built = self.build()
        self.assertEqual(built["findings"][0]["evidence"],
                         [roles[k] for k in ("baseline", "head", "countercheck")])
        self.assertNotIn("evidence", self.issue)
        self.issue["evidence"] = [roles["head"], "another observation"]
        self.assertEqual(self.build()["findings"][0]["evidence"],
                         built["findings"][0]["evidence"] + ["another observation"])
        for value in ("", roles["head"] + " ", None):
            roles["countercheck"] = value
            with self.assertRaises(ValueError):
                self.build()

    def test_checks_pin_claims_to_the_reviewed_version(self):
        case = self.data["scenarios"][-1]
        case["verification"] = "ci"
        validate(self.data)  # Legacy reports without checks can be displayed.
        with self.assertRaisesRegex(ValueError, "check_id"):
            self.build()
        self.issue["verification"] = "ci"
        case["check_id"] = "retry"
        record = dict(id="retry", revision=self.data["revision"]["head"],
                      run_id="19542", result="Failed on the second delivery")
        self.data["coverage"].update(tests="CI run 19542", checks=[record])
        with self.assertRaisesRegex(ValueError, "check_id"):
            self.build()
        self.issue["check_id"] = "retry"
        self.build()
        for invalid in [dict(run_id=""), dict(result=" "), dict(id="other"), dict(passed=1),
                        dict(revision=self.data["revision"]["merge_base"]), dict(test="both")]:
            self.data["coverage"]["checks"] = [{**record, **invalid}]
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.build()
        self.data["coverage"]["checks"] = [record]
        self.issue["verification"] = "reproduced"
        with self.assertRaises(ValueError):
            self.build()
        case["verification"] = "reproduced"
        del record["run_id"]
        record["test"] = "test_retry"
        self.build()
        rev = self.data["revision"]
        rev["worktree"] = True
        self.data["snapshot_id"] = snapshot(rev, self.data["files"], self.data["original_title"])["snapshot_id"]
        with self.assertRaisesRegex(ValueError, "revision"):
            self.build()
        record["revision"] = self.data["snapshot_id"]
        self.build()

    def test_graph_tracks_revisions(self):
        case = self.data["scenarios"][0]
        case["after_path"] = ["callback", "ok"]
        with self.assertRaisesRegex(ValueError, "broken scenario"):
            validate(self.data)
        case["after_path"] = []
        case["before_path"] = ["guard"]
        with self.assertRaisesRegex(ValueError, "unavailable"):
            validate(self.data)

    def test_scenario_timeline_requires_matching_observations_and_code(self):
        scene = self.data["scenarios"][-1]
        event = scene["timeline"]["after"][0]
        self.build()
        for invalid in [{"from": ""}, {"label": None}, {"change": "missing"}, {"observed": "true"}]:
            scene["timeline"]["after"][0] = {**event, **invalid}
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.build()
        scene["timeline"]["after"][0] = {**event, "observed": True}
        with self.assertRaisesRegex(ValueError, "scenario check"):
            validate(self.data)
        scene.update(verification="reproduced", check_id="log")
        self.data["coverage"]["checks"] = [dict(id="log", test="TestRetry", result="Recorded first mark",
                                               revision=self.data["revision"]["head"])]
        self.build()
        self.data["scenarios"][1].pop("data_flow")
        self.data["changes"][0]["anchors"] = [self.issue["anchor"]]
        with self.assertRaisesRegex(ValueError, "timeline change needs a scenario anchor on the same side"):
            self.build()
        scene["timeline"] = dict(before=[], after=[])
        with self.assertRaisesRegex(ValueError, "empty timeline"):
            self.build()

    def test_caller_validation(self):
        row = dict(file="orders.go", line=3, caller="submit", callee="refund", changed=False,
                   change=self.data["changes"][0]["id"], confidence="resolved", language="Go")
        self.data["impact"] = [row]
        validate(self.data)
        for status in ("line", "function", "unchanged", "unknown"):
            self.data["impact"] = [dict(row, caller_status=status, changed=status in ("line", "function"))]
            validate(self.data)
        for invalid in [dict(file="../other"), dict(line=0), dict(side="any"), dict(confidence="trace"), dict(change="other"),
                        dict(caller_status="no"), dict(caller_status="line"),
                        dict(caller_status="unknown", changed=True)]:
            self.data["impact"] = [{**row, **invalid}]
            with self.assertRaises(ValueError):
                validate(self.data)

    def test_indirect_call_must_match_direct_evidence_on_same_side(self):
        direct = dict(file="store.go", line=4, caller="save", callee="revoke", changed=False,
                      change="dedup", confidence="resolved", language="Go", side="old")
        indirect = dict(direct, caller="refund", line=9, via=dict(file="store.go", line=4, caller="save"))
        self.data["impact"] = [indirect, direct]
        validate(self.data)
        for invalid in (dict(side="new"), dict(confidence="inferred"), dict(via=dict(indirect["via"], line=8))):
            self.data["impact"] = [direct, dict(indirect, **invalid)]
            with self.assertRaisesRegex(ValueError, "indirect caller"):
                validate(self.data)

    def test_new_graph_requires_evidence_and_disambiguates_parallel_edges(self):
        graph = self.data["graph"]
        guard = next(n for n in graph["nodes"] if n["id"] == "guard")
        change = guard.pop("change")
        validate(self.data)  # existing v2 reports remain readable
        with self.assertRaisesRegex(ValueError, "changed node"):
            validate(self.data, building=True)
        guard["change"] = change
        edge = next(e for e in graph["edges"] if e["from"] == "guard" and e["to"] == "ok")
        edge["id"] = "duplicate"
        graph["edges"].append({**edge, "id": "alternate"})
        validate(self.data)
        with self.assertRaisesRegex(ValueError, "ambiguous after"):
            validate(self.data, building=True)
        for s in self.data["scenarios"]:
            path = s["after_path"]
            if path[-2:] == ["guard", "ok"]:
                s["after_edges"] = [None] * (len(path) - 2) + ["duplicate"]
        validate(self.data, building=True)
        self.data["scenarios"][1]["after_edges"][0] = "alternate"
        with self.assertRaisesRegex(ValueError, "edge does not match"):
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
