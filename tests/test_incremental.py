import unittest

from test_validation import fixture
from collect_diff import file_record
from incremental import compare, validate_delta


class IncrementalTest(unittest.TestCase):
    def setUp(self):
        self.before = fixture()
        self.after = fixture()
        for data in (self.before, self.after):
            data["revision"]["repo_id"] = "d" * 64
        self.after["revision"]["head"] = "e" * 40

    def test_identify_by_id_and_preserve_absent_title(self):
        self.before["findings"].append({"id": "gone", "title": "待复核"})
        keep = self.after["findings"][0]
        keep.update(title="New explanation", anchor={"line": 42})
        self.after["findings"].append({"id": "new", "title": "新增"})
        delta = compare(self.before, self.after)
        self.assertEqual(delta, dict(previous_head=self.before["revision"]["head"],
            added=["new"], retained=[keep["id"]], absent=[{"id": "gone", "title": "待复核"}],
            changed_files=[]))
        validate_delta(dict(self.after, incremental=delta))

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
        self.assertEqual(compare(self.before, self.after)["added"], [])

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
        import tempfile
        import subprocess
        from pathlib import Path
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
