import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pr-review/scripts"))
from collect_diff import local, parse_rows


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "tests@example.invalid")
        self.git("config", "user.name", "Test")
        (self.root / "file 你好").write_text("first\n-- remove\n")
        (self.root / "bin").write_bytes(b"\0old")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args])

    def test_isolated_collection_does_not_import_reviewed_directory(self):
        import json
        (self.root / "pr_context.py").write_text("raise SystemExit('wrong helper')")
        (self.root / "file 你好").write_text("edited")
        output = self.root.parent / (self.root.name + "-review.json")
        self.addCleanup(output.unlink, missing_ok=True)
        script = Path(__file__).resolve().parents[1] / "skills/pr-review/scripts/collect_diff.py"
        subprocess.check_output([sys.executable, "-I", script, "--worktree", "--output", output], cwd=self.root)
        self.assertEqual(json.loads(output.read_text())["snapshot_id"], local(self.root)["snapshot_id"])

    def test_worktree(self):
        (self.root / "file 你好").write_text("first\n++ test\n")
        self.git("add", "file 你好")
        (self.root / "extra").write_text("new\n")
        (self.root / "bin").write_bytes(b"\0other")
        (self.root / "link").symlink_to(self.root / "bin")
        before = self.git("status", "--porcelain")
        files = {f["path"]: f for f in local(self.root, include_untracked=True)["files"]}
        self.assertEqual(before, self.git("status", "--porcelain"))
        self.assertEqual(files["file 你好"]["rows"][-1], dict(kind="add", old=None, new=2, text="++ test"))
        self.assertEqual(files["bin"]["status"], "binary")
        self.assertIn("unavailable", files["link"])
        self.assertEqual(files["extra"]["additions"], 1)
        self.assertEqual(len(local(self.root)["files"]), 2)

    def test_branch(self):
        self.git("mv", "file 你好", "elsewhere")
        self.git("commit", "-qm", "rename")
        (self.root / "elsewhere").write_text("not committed")
        data = local(self.root, "HEAD~1")
        self.assertEqual(data["files"][0]["old_path"], "file 你好")
        self.assertEqual(data["files"][0]["status"], "renamed")
        self.assertEqual(data["files"][0]["rows"], [])
        self.assertEqual(data["revision"]["base"], data["revision"]["merge_base"])

    def test_hunks(self):
        rows = parse_rows("@@ -1 +1 @@\n-a\n+b\n@@ -42,0 +43 @@\n+last")
        self.assertEqual(rows[-1]["new"], 43)
        with self.assertRaises(ValueError):
            parse_rows("@@ -4,3 +4,3 @@\n one\n")

    def test_untracked_content_identity(self):
        target = self.root / "extra"
        snapshots = set()
        for contents in (b"x", b"x\n", b"\0a", b"\0b"):
            target.write_bytes(contents)
            result = local(self.root, include_untracked=True)
            snapshots.add(result["snapshot_id"])
            item = result["files"][0]
            if contents.startswith(b"\0"):
                self.assertEqual(item["status"], "binary")
                self.assertEqual(item["patch"], "")
            else:
                self.assertEqual(item["rows"][-1]["text"], "x")
                self.assertEqual("No newline" in item["patch"], contents == b"x")
        self.assertEqual(len(snapshots), 4)

    def test_type_change_does_not_shift_neighbor_patch(self):
        f = self.root / "file 你好"
        f.unlink()
        f.symlink_to("bin")
        (self.root / "z").write_text("after\n")
        self.git("add", ".")
        entries = local(self.root)["files"]
        self.assertEqual([item["path"] for item in entries], [f.name, "z"])
        self.assertIn("类型", entries[0]["unavailable"])
        self.assertEqual(entries[1]["rows"][-1]["text"], "after")

    def test_cached_removal_and_untracked_path(self):
        self.git("rm", "-q", "--cached", "file 你好")
        self.assertEqual(local(self.root)["files"][0]["status"], "deleted")
        data = local(self.root, include_untracked=True)
        self.assertEqual(len(data["files"]), 1)
        self.assertIn("索引删除", data["files"][0]["unavailable"])
        (self.root / "file 你好").write_text("new\n")
        self.assertNotEqual(data["snapshot_id"], local(self.root, include_untracked=True)["snapshot_id"])

    def test_unmerged_index_rejects_only_worktree_review(self):
        self.git("switch", "-qc", "other")
        (self.root / "file 你好").write_text("other\n")
        self.git("commit", "-qam", "other")
        self.git("switch", "-q", "main")
        (self.root / "file 你好").write_text("main\n")
        self.git("commit", "-qam", "main")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("merge", "--no-edit", "other")
        self.assertTrue(self.git("ls-files", "--unmerged"))
        with self.assertRaisesRegex(ValueError, "冲突"):
            local(self.root)
        self.assertEqual(local(self.root, "other")["files"][0]["rows"][-1]["text"], "main")

    def test_patch_is_stable_across_user_diff_settings(self):
        f = self.root / "file 你好"
        f.write_text("line\n\nend\n")
        self.git("commit", "-qam", "blank")
        f.write_text("changed\n\nend\n")
        expected = local(self.root)
        self.assertEqual(expected["files"][0]["rows"][-2]["text"], "")
        for key, value in [("diff.suppressBlankEmpty", "true"), ("diff.noprefix", "true"),
                           ("core.abbrev", "12"), ("diff.external", "nonexistent"),
                           ("color.diff", "always"), ("diff.submodule", "log")]:
            self.git("config", key, value)
        self.assertEqual(local(self.root), expected)

    def test_impact_requires_current_worktree(self):
        from review import add_callers
        (self.root / "file 你好").write_text("just edited")
        data = local(self.root)
        (self.root / "file 你好").write_text("another edit")
        with self.assertRaisesRegex(ValueError, "working tree changed"):
            add_callers(data, self.root)
