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

    def test_impact_requires_current_worktree(self):
        from review import add_callers
        (self.root / "file 你好").write_text("just edited")
        data = local(self.root)
        (self.root / "file 你好").write_text("another edit")
        with self.assertRaisesRegex(ValueError, "working tree changed"):
            add_callers(data, self.root)
