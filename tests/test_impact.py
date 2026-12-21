from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pr-review/scripts"))
import impact


def change(key, path, line, end=None):
    return {"id": key, "anchors": [{"file": path, "line": line, "end_line": end or line, "side": "new"}]}


class ImpactTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.repo = self.root / "project"
        self.repo.mkdir()
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def write(self, name, body):
        f = self.repo / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf8")

    def commit(self):
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    @unittest.skipUnless(shutil.which("go"), "requires Go")
    def test_go_snapshot_and_worktree(self):
        self.write("go.mod", "module example.test/repo\n")
        self.write("ledger/save.go", """package ledger
type Store struct{}
func (s Store) Save(v int) {}
func Update[T any](v T) {}
func internal() {
    Update(1)
}
""")
        self.write("checkout.go", """package app
import db "example.test/repo/ledger"
type Other struct{}
func (Other) Save(v int) {}
func checkout() {
//line injected.go:999
    db.Store{}.Save(1)
    Other{}.Save(2)
    db.Update[int](1)
}
func init() { panic("analyzers never execute reviewed code") }
""")
        self.write("vendor/lib/invalid.go", "not Go")
        sha = self.commit()
        self.write("checkout.go", """package app
func foo(x missingType) {
    x.Save(1)
}
""")
        changes = [change("save", "ledger/save.go", 3), change("update", "ledger/save.go", 4),
                   change("changed", "ledger/save.go", 5, 7)]
        records, notes = impact.analyze(self.repo, sha, changes)
        self.assertEqual([(r["file"], r["line"], r["change"], r["changed"]) for r in records],
                         [("checkout.go", 7, "save", False), ("checkout.go", 9, "update", False),
                          ("ledger/save.go", 6, "update", True)], notes)
        self.assertTrue(all(r["confidence"] == "resolved" and r["language"] == "Go" for r in records))
        self.assertTrue(records[0]["callee"].endswith(".Save"))
        self.assertTrue(records[0]["caller"].endswith(".checkout"))
        work, notes = impact.analyze(self.repo, "WORKTREE", changes)
        self.assertEqual(work[0]["confidence"], "inferred", notes)
        self.assertEqual(work[0]["line"], 3)

    def test_worktree_scope(self):
        self.write("tracked.go", "package a")
        self.git("add", "tracked.go")
        self.write("other.go", "package b")
        args = self.repo, "WORKTREE", set(), (".go",), impact._environment(self.repo)
        self.assertEqual(set(impact._source_files(*args)[0]), {"tracked.go"})
        self.assertEqual(set(impact._source_files(*args, include_untracked=True)[0]),
                         {"tracked.go", "other.go"})

    def test_missing_tool_and_invalid_revision(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.repo)}):
            calls, notes = impact.analyze(self.repo, "WORKTREE", [change("x", "a.go", 1)])
            self.assertEqual(calls, [])
            self.assertIn("Go", notes[0])
        with self.assertRaises(ValueError):
            impact.analyze(self.repo, "--all", [])

    @unittest.skipIf(os.name == "nt", "symlink fixture")
    def test_symlinks_and_size_limits(self):
        self.write("x.go", "package a")
        outside = self.root / "outside.go"
        outside.write_text("package other")
        (self.repo / "escape.go").symlink_to(outside)
        self.write("huge.go", " " * (impact._LIMIT_SOURCE + 1))
        env = impact._environment(self.repo)
        for rev in ("WORKTREE", self.commit()):
            files, skipped = impact._source_files(self.repo, rev, set(), (".go",), env)
            self.assertEqual(files, {"x.go": "package a"})
            self.assertGreaterEqual(skipped, 1)
