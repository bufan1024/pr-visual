from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_validation import fixture
from collect_diff import file_record, local
from incremental import compare, validate_delta


class IncrementalTest(unittest.TestCase):
    def setUp(self):
        self.before = fixture()
        self.after = fixture()
        for data in (self.before, self.after):
            data["revision"]["repo_id"] = "d" * 64
        self.after["revision"]["head"] = "e" * 40

    def test_identify_by_id_and_preserve_absent_title(self):
        anchor = self.before["findings"][0]["anchor"]
        self.before["findings"].append({"id": "gone", "title": "待复核", "anchor": anchor})
        keep = self.after["findings"][0]
        keep.update(title="New explanation", anchor={"line": 42})
        self.after["findings"].append({"id": "new", "title": "新增"})
        delta = compare(self.before, self.after)
        self.assertEqual(delta["absent"], [{"id": "gone", "title": "待复核", "anchor": anchor,
                                            "last_head": self.before["revision"]["head"],
                                            "last_merge_base": self.before["revision"]["merge_base"]}])
        self.assertEqual(delta["updated"], [])
        self.assertEqual(delta["retained"], [keep["id"]])
        self.assertEqual(delta["added"], ["new"])
        validate_delta(dict(self.after, incremental=delta))
        # A legacy v2 report has neither previous anchors nor state changes.
        old = dict(previous_head=self.before["revision"]["head"], added=["new"], retained=[keep["id"]],
                   absent=[{"id": "gone", "title": "待复核"}], changed_files=[])
        validate_delta(dict(self.after, incremental=old))

    def test_pending_survives_skipped_reviews_until_verified_fixed(self):
        from collect_diff import snapshot
        from validate_review import validate

        issue = self.before["findings"][0]
        original = self.before["revision"]
        self.before["snapshot_id"] = snapshot(original, self.before["files"], self.before["original_title"])["snapshot_id"]
        previous = validate(self.before)
        for sha in "cdef":
            current = fixture()
            current["revision"].update(repo_id=original["repo_id"], head=sha * 40)
            current["snapshot_id"] = snapshot(current["revision"], current["files"], current["original_title"])["snapshot_id"]
            current.update(findings=[], scenarios=[], changes=[], graph={})
            if sha in "cd":
                current["coverage"].update(reviewed=[], skipped=[
                    dict(file=issue["anchor"]["file"], reason="not checked")])
            if sha == "e":
                current["coverage"]["checks"] = [dict(id="retry", revision=sha * 40, test="TestRetry",
                                                       result="Passed", passed=True, resolves=[issue["id"]])]
            current["incremental"] = compare(previous, current)
            previous = validate(current)
            absent = current["incremental"]["absent"]
            if sha == "f":
                self.assertEqual(absent, [])
            else:
                self.assertEqual(len(absent), 1)
                self.assertEqual(absent[0]["last_head"], original["head"])
                self.assertEqual(absent[0]["anchor"], issue["anchor"])
                self.assertEqual(absent[0]["severity"], "P1")

    def test_reappearance_dismissal_and_legacy_absence(self):
        item = self.before["findings"][0]
        gap = dict(self.after, findings=[])
        gap["incremental"] = compare(self.before, gap)
        for origin in ("dismissed", "uncertain"):
            again = dict(self.after, findings=[dict(item, origin=origin)])
            delta = compare(gap, again)
            validate_delta(dict(again, incremental=delta))
            self.assertEqual(delta["retained"], [item["id"]])
            self.assertEqual(delta["added"] + delta["absent"], [])
            self.assertEqual(delta["updated"][0]["origin"], item["origin"])
            again["incremental"] = delta
            later = compare(again, gap)
            self.assertEqual(len(later["absent"]), 0 if origin == "dismissed" else 1)
        # Old reports may only identify a title and ID. Do not fabricate source links.
        gap["incremental"]["absent"] = [dict(id=item["id"], title=item["title"])]
        carried = compare(gap, gap)
        self.assertEqual(carried["absent"][0]["last_head"], self.before["revision"]["head"])
        self.assertNotIn("anchor", carried["absent"][0])

    def test_carried_origin_and_snapshot_stay_pinned(self):
        self.before["findings"][0]["anchor"]["side"] = "old"
        self.before["files"][0]["old_path"] = "legacy.go"
        for review in (self.before, self.after):
            review["revision"]["worktree"] = True
        self.after["findings"] = []
        self.after["revision"]["merge_base"] = "e" * 40
        self.after["incremental"] = compare(self.before, self.after)
        delta = compare(self.after, self.after)
        pending = delta["absent"][0]
        self.assertEqual(pending["anchor"]["file"], "legacy.go")
        self.assertEqual(pending["last_merge_base"], self.before["revision"]["merge_base"])
        self.assertEqual(pending["last_snapshot"], self.before["snapshot_id"])
        validate_delta(dict(self.after, incremental=delta))
        for field in ("last_head", "last_merge_base", "last_snapshot"):
            bad = dict(delta, absent=[{**pending, field: "../bad"}])
            with self.assertRaises(ValueError):
                validate_delta(dict(self.after, incremental=bad))

    def test_changed_verdict_and_previous_rename(self):
        issue = self.before["findings"][0]
        issue.update(severity="P3", origin="uncertain", verification="unverified")
        self.before["files"][0]["old_path"] = "old.go"
        self.before["findings"].append(dict(issue, id="missing", anchor=dict(issue["anchor"], side="old")))
        delta = compare(self.before, self.after)
        self.assertEqual(delta["updated"], [dict(id=issue["id"], severity="P3", origin="uncertain",
                                                 verification="unverified")])
        self.assertEqual(delta["absent"][0]["anchor"]["file"], "old.go")
        self.assertEqual(delta["previous_merge_base"], self.before["revision"]["merge_base"])
        self.assertIn("patch_note", delta)
        validate_delta(dict(self.after, incremental=delta))
        for override in (dict(updated=delta["updated"] * 2), dict(previous_merge_base="bad"),
                         dict(updated=[dict(delta["updated"][0], id="missing")])):
            with self.assertRaises(ValueError):
                validate_delta(dict(self.after, incremental={**delta, **override}))

    def test_scoped_head_to_head_diff_and_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                                                "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null",
                                                *args], cwd=repo, text=True).strip()

            def commit(value):
                (repo / "module").write_text(value + "\n")
                git("add", "module")
                git("commit", "-qm", value)
                return git("rev-parse", "HEAD")

            git("init", "-q")
            base = commit("baseline")
            before = dict(local(repo, base, commit("broken")), findings=[])
            after = dict(local(repo, base, commit("fixed")), findings=[])
            delta = compare(before, after, repo=repo)
            validate_delta(dict(after, incremental=delta))
            self.assertIn("-broken\n+fixed", delta["patches"][0]["patch"])
            self.assertNotIn("-baseline", delta["patches"][0]["patch"])
            delta["patches"][0]["rows"][-1]["text"] = "stale"
            with self.assertRaisesRegex(ValueError, "delta patch"):
                validate_delta(dict(after, incremental=delta))
            with patch("incremental.MAX_DIFF", 4):
                self.assertIn("patch_note", compare(before, after, repo=repo))
            for invalid in ("a" * 40, git("rev-parse", "HEAD^{tree}")):
                before["revision"]["head"] = invalid
                self.assertIn("patch_note", compare(before, after, repo=repo))

    def test_compare_patch_contents(self):
        original = self.after["files"][0]
        original["patch"] = original["patch"].replace("@@ -1,20 +1,26", "@@ -4,20 +4,26").replace(
            "index 62cacd5..a2d698f", "index aaaaaaa..bbbbbbb")
        self.assertEqual(compare(self.before, self.after)["changed_files"], [])
        original["patch"] = original["patch"].replace("return nil", "return err")
        self.before["files"].append(file_record("gone", "gone", "added", ""))
        self.after["files"].append(file_record("new", "new", "added", ""))
        self.assertEqual(compare(self.before, self.after)["changed_files"], [original["path"], "gone", "new"])

    def test_reject_cross_source(self):
        for override in ({"repo_id": "c"*64}, {"repo_id": ""}, {"worktree": True}, {"repo": "other"}):
            changed = dict(self.after, revision={**self.after["revision"], **override})
            with self.assertRaises(ValueError):
                compare(self.before, changed)
        self.after.update(source_url="https://github.com/example/repo/pull/2")
        self.after["revision"].update(repo="example/repo", number=2)
        with self.assertRaises(ValueError):
            compare(self.before, self.after)
        self.before.update(source_url="https://github.com/example/repo/pull/1")
        self.before["revision"].update(repo="example/repo", number=1)
        with self.assertRaises(ValueError):
            compare(self.before, self.after)

    def test_worktree_scope(self):
        for data in (self.before, self.after):
            data["revision"].update(worktree=True)
        self.after["revision"]["include_untracked"] = True
        with self.assertRaises(ValueError):
            compare(self.before, self.after)
        self.before["revision"]["include_untracked"] = True
        delta = compare(self.before, self.after)
        self.assertEqual(delta["added"], [])
        self.assertIn("工作区", delta["patch_note"])

    def test_inconclusive_check_cannot_close_pending_finding(self):
        from collect_diff import snapshot
        from validate_review import validate

        self.after.update(findings=[], scenarios=[])
        rev = self.after["revision"]
        self.after["snapshot_id"] = snapshot(rev, self.after["files"], self.after["original_title"])["snapshot_id"]
        check = dict(id="retry", revision=rev["head"], test="TestRetry",
                     result="Timed out", resolves=["early-claim"])
        self.after["coverage"]["checks"] = [check]
        self.after["incremental"] = compare(self.before, self.after)
        validate(self.after)  # Legacy report has no pass flag.
        with self.assertRaisesRegex(ValueError, "passed=true"):
            validate(self.after, building=True)
        third = compare(self.after, self.after)
        self.assertEqual([a["id"] for a in third["absent"]], ["early-claim"])
        check["passed"] = False
        with self.assertRaisesRegex(ValueError, "passed=true"):
            validate(self.after)
        check.update(passed=True, result="Passed")
        validate(self.after, building=True)
        self.assertEqual(compare(self.after, self.after)["absent"], [])

    def test_resolution_requires_a_check_and_a_previous_absent_finding(self):
        from validate_review import validate
        from collect_diff import snapshot

        self.after.update(findings=[], scenarios=[])
        self.after["snapshot_id"] = snapshot(self.after["revision"], self.after["files"],
                                              self.after["original_title"])["snapshot_id"]
        record = dict(id="retry", revision=self.after["revision"]["head"], test="TestRetry",
                      result="Second delivery recovered", passed=True, resolves=["early-claim"])
        self.after["coverage"]["checks"] = [record]
        with self.assertRaisesRegex(ValueError, "previous review"):
            validate(self.after)
        self.after["incremental"] = compare(self.before, self.after)
        validate(self.after)
        record["resolves"] = ["missing"]
        with self.assertRaisesRegex(ValueError, "absent finding"):
            validate(self.after)

    def test_validate_partition_and_paths(self):
        validate_delta(self.after)
        delta = compare(self.before, self.after)
        for override in ({"added": delta["retained"]}, {"retained": []}, {"added": ["missing"]},
                         {"absent": self.before["findings"]}, {"previous_head": "abc"},
                         {"changed_files": ["../escape"]}, {"changed_files": ["dup", "dup"]}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate_delta(dict(self.after, incremental={**delta, **override}))

    def test_build_using_previous_report(self):
        import json
        from test_render import CLI
        from collect_diff import snapshot
        from validate_review import ANALYSIS, validate

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for data in (self.before, self.after):
                snap = snapshot(data["revision"], data["files"], data["original_title"])
                data["snapshot_id"] = snap["snapshot_id"]
            self.before.update(findings=[], scenarios=[])
            (root/"previous.json").write_text(json.dumps(self.before))
            (root/"snapshot.json").write_text(json.dumps(snap))
            analysis = {k: self.after[k] for k in ANALYSIS if k in self.after}
            (root/"analysis.json").write_text(json.dumps(analysis))
            subprocess.check_output(CLI + ["build", "--snapshot", "snapshot.json", "--analysis",
                "analysis.json", "--previous", "previous.json", "--output", "out.json"], cwd=tmp)
            result = validate(json.loads((root/"out.json").read_text(encoding="utf8")))
            self.assertEqual(result["incremental"]["added"], [self.after["findings"][0]["id"]])
