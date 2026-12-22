import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/pr-review/scripts"))

from collect_diff import snapshot
from validate_review import ANALYSIS, assemble, validate


class SourceRefTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "examples/refund.json").read_text(encoding="utf8"))
        self.rev = self.data["revision"]
        self.rev["merge_base"] = "c" * 40
        self.ref = dict(file="store/[id].ts", side="new", line=2, end_line=3)
        self.data["changes"][0]["source_refs"] = [self.ref]

    def build(self, repo=None):
        snap = snapshot(self.rev, self.data["files"], self.data["original_title"])
        analysis = {k: self.data[k] for k in ANALYSIS if k in self.data}
        return validate(assemble(snap, {**analysis, "snapshot_id": snap["snapshot_id"]}, source_repo=repo))

    def test_only_pinned_blob_lines_and_no_model_supplied_code(self):
        raw = b"omit\r\nchosen\r\nlast\n"
        entry = b"100644 blob " + b"1" * 40 + b"  " + str(len(raw)).encode() + b"\tstore/[id].ts\0"
        for side, sha in (("old", self.rev["merge_base"]), ("new", self.rev["head"])):
            self.ref.update(side=side)
            with patch("source_refs._git", side_effect=[b"commit\n", entry, raw]) as git:
                report = self.build(ROOT)
            ref = report["changes"][0]["source_refs"][0]
            self.assertEqual(ref["lines"], ["chosen", "last"])
            self.assertEqual(ref["revision"], sha)
            self.assertIn("--literal-pathspecs", git.call_args_list[1].args)
            self.assertEqual(git.call_args_list[1].args[-3:], (sha, "--", self.ref["file"]))
            self.assertNotIn("lines", self.ref)
            ref["revision"] = "f" * 40
            with self.assertRaisesRegex(ValueError, "source revision"):
                validate(report)
        with patch("source_refs._git") as git:
            for change in [dict(lines=["forged"]), dict(revision="a"*40), dict(url="https://example.org"),
                           dict(line=False), dict(end_line=14), dict(file="../outside.ts"), dict(file=".git/a.ts")]:
                self.data["changes"][0]["source_refs"] = [{**self.ref, **change}]
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.build(ROOT)
            self.data["changes"][0]["source_refs"] = [self.ref] * 17
            with self.assertRaises(ValueError):
                self.build(ROOT)
            git.assert_not_called()

    def test_unavailable_evidence_does_not_replace_patch_anchors(self):
        with patch("source_refs._git") as git:
            for path in ("keys.ts", "app/secrets.py", "token.json", "vendor/store.ts"):
                self.ref["file"] = path
                self.assertIn("unavailable", self.build(ROOT)["changes"][0]["source_refs"][0])
            self.ref["file"] = "lib.ts"
            self.assertIn("unavailable", self.build()["changes"][0]["source_refs"][0])
            self.rev["worktree"] = True
            result = self.build(ROOT)
            ref = result["changes"][0]["source_refs"][0]
            self.assertEqual(ref["revision"], result["snapshot_id"])
            self.assertIn("工作区", ref["unavailable"])
            self.rev.update(worktree=False, repo_id="f" * 64)
            self.assertIn("unavailable", self.build(ROOT)["changes"][0]["source_refs"][0])
            self.data["findings"][0]["anchor"] = self.ref
            with self.assertRaisesRegex(ValueError, "outside reviewed files"):
                self.build(ROOT)
            git.assert_not_called()

    def test_missing_link_oversize_binary_and_invalid_ranges(self):
        for record, raw in [(b"", None), (b"120000 blob abc 1", None), (b"100644 blob abc 1048577", None),
                            (b"100644 blob abc 4", b"a\nb\n"), (b"100644 blob abc 5", b"a\nb\n\0"),
                            (b"100644 blob abc 4101", b"a\nb\n" + b"c" * 4097)]:
            entry = record + b"\tstore/[id].ts\0" if record else b""
            with patch("source_refs._git", side_effect=[b"commit\n", entry, raw]) as git:
                self.assertIn("unavailable", self.build(ROOT)["changes"][0]["source_refs"][0])
                self.assertEqual(git.call_count, 2 if raw is None else 3)
