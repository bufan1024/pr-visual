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
from collect_diff import local, parse_rows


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
        # A line was removed inside internal(), but the call itself did not move
        # into an added line. An unrelated deletion just before checkout() must
        # not be attributed to that function.
        diff = [{"path": "ledger/save.go", "rows": parse_rows("@@ -6 +5,0 @@\n-    before()")},
                {"path": "checkout.go", "rows": parse_rows("@@ -5 +4,0 @@\n-// removed")}]
        records, notes = impact.analyze(self.repo, sha, changes, diff_files=diff)
        self.assertEqual([(r["file"], r["line"], r["change"], r["changed"]) for r in records],
                         [("checkout.go", 7, "save", False), ("checkout.go", 9, "update", False),
                          ("ledger/save.go", 6, "update", True)], notes)
        self.assertTrue(all(r["confidence"] == "resolved" and r["language"] == "Go" for r in records))
        self.assertTrue(records[0]["callee"].endswith(".Save"))
        self.assertTrue(records[0]["caller"].endswith(".checkout"))
        self.assertEqual([r["caller_status"] for r in records], ["unchanged", "unchanged", "function"])
        work, notes = impact.analyze(self.repo, "WORKTREE", changes)
        self.assertEqual(work[0]["confidence"], "inferred", notes)
        self.assertEqual(work[0]["line"], 3)
        self.assertEqual(work[0]["caller_status"], "unknown")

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

    def test_typescript_compiler_api(self):
        try:
            impact._typescript(self.repo, impact._environment(self.repo))
        except FileNotFoundError:
            self.skipTest("requires Node and a trusted TypeScript compiler")
        self.write("lib/ledger.ts", """export const update = <T>(value: T) => value;
export class Store {
    save() { return update(5); }
}
export function test(x: number): number;
export function test(x: any) { return x; }
""")
        self.write("Form.tsx", """export function Form() { return <div/>; }
""")
        self.write("page.tsx", """import {Store, update as alias, test} from './lib/ledger.js';
import {Form} from './Form';
class Other { save() {} }
export function run(x: any) {
   new Store().save();
   new Other().save();
   x.save();
   alias('test');
   test(5);
   return <Form />;
}
""")
        self.write("task.js", """import {update} from './lib/ledger.js';
export const task = () => update(42);
throw Error('never executed');
""")
        self.write("node_modules/typescript/index.js", "throw Error('untrusted module');")
        self.write("tsconfig.json", '{"compilerOptions":{"plugins":[{"name":"unsafe"}]}}')
        changes = [change("update", "lib/ledger.ts", 1), change("save", "lib/ledger.ts", 3),
                   change("test", "lib/ledger.ts", 6), change("form", "Form.tsx", 1)]
        diff = [{"path": "lib/ledger.ts", "rows": parse_rows(
            "@@ -2,0 +3 @@\n+    save() { return update(5); }")}]
        records, notes = impact.analyze(self.repo, self.commit(), changes, diff_files=diff)
        self.assertEqual([(r["caller"], r["line"], r["change"], r["changed"]) for r in records if "via" not in r],
                         [("Store.save", 3, "update", True), ("run", 5, "save", False),
                          ("run", 8, "update", False), ("run", 9, "test", False),
                          ("run", 10, "form", False), ("task", 2, "update", False)], notes)
        self.assertEqual([(r["line"], r["via"]["caller"], r["via"]["line"], r["callee"])
                          for r in records if "via" in r], [(5, "Store.save", 3, "update")])
        self.assertTrue(all(r["confidence"] == "resolved" for r in records))
        self.write("page.tsx", "function test(x:any) { x.save(); }")
        self.write("broken.ts", "let ; =")
        records, notes = impact.analyze(self.repo, "WORKTREE", changes, include_untracked=True)
        self.assertEqual([r["confidence"] for r in records if r["file"] == "page.tsx"], ["inferred"])
        self.assertIn("语法错误", " ".join(notes))

    def test_workspace_callers_are_classified_by_patch_not_review_anchors(self):
        try:
            impact._typescript(self.repo, impact._environment(self.repo))
        except FileNotFoundError:
            self.skipTest("requires Node and a trusted TypeScript compiler")
        self.write("lib/package.json", '{"name":"@local/lib","exports":{".":'
                                      '{"source":"./src/index.ts","default":"./dist/index.js"}}}')
        self.write("lib/src/index.ts", "export { update } from './store'")
        self.write("lib/src/store.ts", "export function update(v: number) { return v }")
        caller = """import { update } from '@local/lib'
function run() {
  update(1)
  update(2)
}
function keep() { update(0) }
"""
        self.write("ui/view.ts", caller)
        base = self.commit()
        self.write("lib/src/store.ts", "export function update(v: number) { return v + 1 }")
        self.write("ui/view.ts", caller.replace("update(2)", "update(3)"))
        head = self.commit()
        from review import preview_callers
        snap = local(self.repo, base)
        preview = preview_callers(snap, self.repo)
        self.assertEqual(preview["snapshot_id"], snap["snapshot_id"])
        self.assertEqual({c["target_file"] for c in preview["calls"]}, {"lib/src/store.ts"})
        self.assertEqual([c["caller_status"] for c in preview["calls"]], ["function", "line", "unchanged"])
        diff = snap["files"]
        changes = [change("save", "lib/src/store.ts", 1)]
        for extra in [[], change("caller", "ui/view.ts", 4)["anchors"]]:
            changes[0]["anchors"].extend(extra)
            calls, notes = impact.analyze(self.repo, head, changes, diff_files=diff)
            self.assertEqual([(c["line"], c["caller_status"], c["changed"]) for c in calls],
                             [(3, "function", True), (4, "line", True), (6, "unchanged", False)], notes)
        self.assertIn(".svelte", " ".join(notes))
        missing = [{"path": "ui/view.ts", "unavailable": "patch omitted"}]
        calls, _ = impact.analyze(self.repo, head, changes, diff_files=missing)
        self.assertEqual([c["caller_status"] for c in calls], ["unknown"] * 3)

    def test_ignore_ambiguous_or_unavailable_package_roots(self):
        files = {"a/package.json": '{"name":"conflict"}', "a/src/index.ts": "",
                 "b/package.json": '{"name":"conflict"}', "b/src/index.ts": "",
                 "c/package.json": '{"name":"subpath","exports":{"./only":"./only.ts"}}', "c/only.ts": "",
                 "d/package.json": '{"name":"outside","exports":"../a/src/index.ts"}',
                 "bad/package.json": "{invalid"}
        self.assertEqual(impact._package_paths(files), {})

    @unittest.skipUnless(shutil.which("go"), "requires Go")
    def test_go_indirect_calls_require_two_static_bindings(self):
        self.write("app.go", """package app
type Service interface { Save() }
type Store struct{}
func (Store) Save() {}
func write() { Store{}.Save() }
func process() { write() }
func indirect() { process() }
func dynamic(s Service) { s.Save() }
func invoke(s Service) { dynamic(s) }
func deferred() func() { return func(){ Store{}.Save() } }
func build() { deferred() }
""")
        records, notes = impact.analyze(self.repo, self.commit(), [change("save", "app.go", 4)])
        self.assertEqual([(c["line"], c["via"]["line"]) for c in records if "via" in c], [(6, 5)], notes)
        self.assertEqual([c["line"] for c in records if c["confidence"] == "inferred"], [8])

    def test_ts_indirect_calls_skip_dynamic_second_hop_and_self_recursion(self):
        try:
            impact._typescript(self.repo, impact._environment(self.repo))
        except FileNotFoundError:
            self.skipTest("requires Node and a trusted TypeScript compiler")
        self.write("lib.ts", """export class DB { save() {} }
export const run = () => new DB().save()
export function possible(x: any) { x["save"]() }
export function recursive() { recursive() }
class One { send() {} }
class Two { send() {} }
function dispatch(x: One | Two) { x.send() }
function handle(x: One | Two) { dispatch(x) }
""")
        self.write("client.ts", """import {run as exec, possible} from './lib'
function read() { exec() }
function caller(x:any) { possible(x) }
function top() { read() }
""")
        records, notes = impact.analyze(self.repo, self.commit(), [
            change("save", "lib.ts", 1), change("recursive", "lib.ts", 4), change("one", "lib.ts", 5)])
        self.assertEqual([(r["file"], r["line"], r["via"]) for r in records if "via" in r],
                         [("client.ts", 2, {"file": "lib.ts", "line": 2, "caller": "run"})], notes)
        self.assertEqual([r["line"] for r in records if r["confidence"] == "inferred"], [3, 7])

    @unittest.skipUnless(shutil.which("go"), "requires Go")
    def test_deleted_file_uses_previous_caller_coordinates(self):
        from review import preview_callers

        self.write("gone.go", "package svc\nfunc Revoke() {}\n")
        self.write("calls.go", "package svc\nfunc cleared() { Revoke() }\nfunc remains() { Revoke() }\n")
        base = self.commit()
        (self.repo / "gone.go").unlink()
        self.write("calls.go", "package svc\nfunc remains() { Revoke() }\n")
        for worktree in (True, False):
            snap = local(self.repo) if worktree else local(self.repo, base, self.commit())
            preview = preview_callers(snap, self.repo)
            self.assertEqual([(c["target_file"], c["side"], c["line"], c["caller_status"])
                              for c in preview["calls"]],
                             [("gone.go", "old", 2, "line"), ("gone.go", "old", 3, "unchanged")],
                             preview["notes"])

    def test_ts_preview_keeps_pure_deletion_beside_new_changes(self):
        try:
            impact._typescript(self.repo, impact._environment(self.repo))
        except FileNotFoundError:
            self.skipTest("requires Node and a trusted TypeScript compiler")
        from review import preview_callers

        self.write("lib.ts", "export function gone() {}\n// keep\nexport function keep() {}\n")
        self.write("use.ts", "import { gone, keep } from './lib'\nfunction run() { gone(); keep() }\n")
        base = self.commit()
        self.write("lib.ts", "// keep\nexport function keep() { return 1 }\n")
        preview = preview_callers(local(self.repo, base, self.commit()), self.repo)
        self.assertEqual({(r["side"], r["callee"], r["line"]) for r in preview["calls"]},
                         {("old", "gone", 2), ("new", "keep", 2)})

    def test_distinct_conditional_exports_are_not_bound_to_one_implementation(self):
        try:
            impact._typescript(self.repo, impact._environment(self.repo))
        except FileNotFoundError:
            self.skipTest("requires Node and a trusted TypeScript compiler")
        self.write("lib/package.json", '{"name":"dual","exports":{".":'
                                      '{"require":"./legacy.cjs","import":"./current.mjs"}}}')
        self.write("lib/legacy.cjs", "exports.update = function update() {}")
        self.write("lib/current.mjs", "export function update() {}")
        self.write("entry.mjs", "import {update} from 'dual'; update()")
        changes = [change("legacy", "lib/legacy.cjs", 1), change("current", "lib/current.mjs", 1)]
        calls, notes = impact.analyze(self.repo, self.commit(), changes, diff_files=[])
        self.assertEqual(calls, [])
        self.assertIn("dual", " ".join(notes))

    def test_nested_export_conditions_need_a_single_available_target(self):
        files = {"lib/package.json": '{"name":"tool","exports":{".":{"require":"./legacy.cjs",'
                                      '"import":{"node":["./missing.js", "./current.mjs"],'
                                      '"default":"./current.mjs"}}}}',
                 "lib/current.mjs": ""}
        self.assertEqual(impact._package_paths({**files, "lib/legacy.cjs": ""}), {})
        self.assertEqual(impact._package_paths(files), {"tool": ["/lib/current.mjs"]})

    def test_reject_compiler_from_checkout(self):
        self.write("typescript.js", "throw Error('untrusted code');")
        with mock.patch.dict(os.environ, {"PR_REVIEW_TYPESCRIPT": str(self.repo / "typescript.js")}):
            calls, notes = impact.analyze(self.repo, "WORKTREE", [change("a", "file.ts", 1)])
        self.assertFalse(calls)
        self.assertIn("未运行", notes[0])
