import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pr-review/scripts"))
from collect_diff import github

URL = "https://github.com/demo/fixture/pull/2"
PR = dict(base={"sha": "a"*40}, head={"sha": "b"*40}, title="test", changed_files=2)
BASE = {"merge_base_commit": {"sha": "c"*40}}
PAGES = [[dict(filename=f, additions=1, deletions=0, status="added", patch=p)]
         for f, p in [("a", "@@ -0,0 +1 @@\n+hello"), ("b", None)]]


class GithubTest(unittest.TestCase):
    def test_complete(self):
        with patch("collect_diff.api", side_effect=[PR, BASE, PAGES, PR]) as requests:
            data = github(URL)
        self.assertEqual(requests.call_args_list[2].kwargs, {"pages": True})
        self.assertEqual(data["revision"]["merge_base"], "c"*40)
        self.assertTrue(data["files"][1]["unavailable"])
        self.assertEqual(data["files"][0]["rows"][1]["text"], "hello")

    def test_drift_and_missing(self):
        for pages, last in [(PAGES[:1], PR), (PAGES, dict(PR, head={"sha": "d"*40}))]:
            with patch("collect_diff.api", side_effect=[PR, BASE, pages, last]):
                with self.assertRaises(ValueError):
                    github(URL)

    def test_url(self):
        with self.assertRaises(ValueError):
            github("https://github.com.example/demo/fixture/pull/1")

    def test_context_fetches_only_explicit_local_issues_and_pins_commits(self):
        import json
        import subprocess
        pr = dict(PR, body=(
            "Fixes #4\nCloses demo/fixture#4\nRelated to https://github.com/demo/fixture/issues/7\n"
            "Fixes #8\nFixes #11\nFixes foreign/secure#9\n"
            "Authorization: Bearer do-not-print\napi_key=do-not-print\n"
            "https://user:do-not-print@host/path\nhttps://service/path?token=do-not-print\n"
            "-----BEGIN PRIVATE KEY-----\ndo-not-print\n-----END PRIVATE KEY-----"))
        comparison = dict(BASE, total_commits=18, commits=[
            dict(sha="d"*40, commit={"message": "Fix edge case\n\ndo-not-print"}),
            dict(sha="b"*40, commit={"message": "access_token=do-not-print"})])
        linked = dict(number=4, html_url="https://github.com/demo/fixture/issues/4",
                      title="Retry checkout", body="Fixes #44\npassword: do-not-print")
        redirected = dict(number=8, html_url="https://github.com/other/hidden/issues/8", title="do-not-print")
        denied = subprocess.CalledProcessError(1, ["gh"], stderr="do-not-print")
        with patch("collect_diff.api", side_effect=[pr, comparison, PAGES, linked, denied, redirected, pr]) as api:
            snap = github(URL)
        self.assertEqual(api.call_args_list[1].args[0], "repos/demo/fixture/compare/" + "a"*40 + "..." + "b"*40 + "?per_page=10")
        self.assertEqual([r.args[0] for r in api.call_args_list[3:-1]],
                         [f"repos/demo/fixture/issues/{i}" for i in (4, 7, 8)])
        ctx = snap["pr_context"]
        self.assertNotIn("do-not-print", json.dumps(snap))
        self.assertEqual(ctx["commits"][0]["subject"], "Fix edge case")
        self.assertEqual(ctx["issues"][0]["title"], "Retry checkout")
        self.assertTrue(all("unavailable" in x for x in ctx["issues"][1:]))
        self.assertTrue(ctx["notes"])

    def test_no_external_embeds_or_code_references_and_no_intent_drift(self):
        pr = dict(PR, body=("Fixes other/project#90\nhttps://evil.example/fixes#12\nFixes https://evil.example/a/b/issues/1\n"
                            "<!-- Fixes #7 -->\n`Fixes #8`\n```\nFixes #10\n```\n"
                            + "a" * 5000 + "\nFixes #12"))
        with patch("collect_diff.api", side_effect=[pr, BASE, PAGES, pr]) as api:
            ctx = github(URL)["pr_context"]
        self.assertEqual(api.call_count, 4)
        self.assertEqual(ctx["issues"], [])
        self.assertEqual(len(ctx["body"]), 4096)
        self.assertIn("跨仓", " ".join(ctx["notes"]))
        for changed in [dict(pr, title="edited"), dict(pr, body="changed")]:
            with patch("collect_diff.api", side_effect=[pr, BASE, PAGES, changed]):
                with self.assertRaisesRegex(ValueError, "已更新"):
                    github(URL)

    def test_intent_is_bound_to_the_snapshot_and_acceptance_to_scenarios(self):
        from collect_diff import snapshot
        from validate_review import assemble, validate
        pr = dict(PR, body="Repeat checkout safely.")
        with patch("collect_diff.api", side_effect=[pr, BASE, PAGES, pr]):
            snap = github(URL)
        criterion = dict(criterion="Retry safely", status="met", reason="No second charge.", scenarios=["retry"])
        scenario = dict(id="retry", title="Retry", input="same key", before="duplicate", after="one",
                        verification="static", changes=[], findings=[])
        a = dict(snapshot_id=snap["snapshot_id"], title="Audit", summary="One checkout",
                 coverage=dict(tests="Static", reviewed=["a"], skipped=[dict(file="b", reason="binary")]),
                 modules=[dict(id="app", title="App", summary="Checkout", files=["a", "b"])],
                 findings=[], changes=[], scenarios=[scenario], acceptance=[criterion])
        report = assemble(snap, a)
        self.assertEqual(report["pr_context"]["body"], "Repeat checkout safely.")
        with self.assertRaisesRegex(ValueError, "unexpected analysis"):
            assemble(snap, dict(a, pr_context={}))
        with self.assertRaisesRegex(ValueError, "snapshot_id mismatch"):
            validate(dict(report, pr_context={**snap["pr_context"], "body": "different requirement"}))
        for invalid in (dict(status="approved"), dict(scenarios=[]), dict(scenarios=["missing"])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                assemble(snap, dict(a, acceptance=[dict(criterion, **invalid)]))
        scenario["verification"] = "unverified"
        with self.assertRaisesRegex(ValueError, "scenario evidence"):
            assemble(snap, a)
        criterion.update(status="unknown", scenarios=[])
        assemble(snap, a)
        old = snapshot(snap["revision"], snap["files"], snap["title"], snap["source_url"])
        self.assertNotEqual(old["snapshot_id"], snap["snapshot_id"])
        legacy = assemble(old, dict(a, snapshot_id=old["snapshot_id"], acceptance=[]))
        self.assertNotIn("pr_context", legacy)
