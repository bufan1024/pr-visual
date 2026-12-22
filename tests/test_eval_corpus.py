import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval import prepare
from validate_review import inventory

CASES = json.loads((ROOT / "eval/cases.json").read_text(encoding="utf8"))
EXPECTED = json.loads((ROOT / "eval/expected.json").read_text(encoding="utf8"))


class EvalCorpusTest(unittest.TestCase):
    def test_inputs_and_annotations(self):
        self.assertEqual(len(CASES), len(EXPECTED))
        self.assertEqual({c["id"] for c in CASES}, set(EXPECTED))
        previous = {}
        for case in CASES:
            self.assertEqual(set(case), {"id", "repo", "number", "base", "merge_base", "head"})
            self.assertRegex(case["id"], r"^[a-z0-9-]+$")
            self.assertRegex(case["repo"], r"^[\w-]+/[\w.-]+$")
            self.assertGreater(case["number"], 0)
            for key in ("base", "merge_base", "head"):
                self.assertRegex(case[key], r"^[a-f0-9]{40}$")
            labels = EXPECTED[case["id"]]
            self.assertTrue(labels["notes"] and labels["behaviors"])
            entries = labels["behaviors"] + labels["findings"]
            self.assertEqual(len({e["id"] for e in entries}), len(entries))
            for entry in entries:
                self.assertTrue(entry["anchors"] and entry["terms"])
                for group in entry["terms"]:
                    self.assertIsInstance(group, list)
                    self.assertTrue(group and all(t.strip() for t in group))
                for a in entry["anchors"]:
                    self.assertIn(a["side"], ("old", "new"))
                    self.assertFalse(Path(a["file"]).is_absolute())
                    self.assertNotIn("..", Path(a["file"]).parts)
                    self.assertTrue(0 < a["line"] <= a["end_line"])
            pr = (case["repo"], case["number"])
            self.assertTrue(set(labels["resolved"]) <= previous.get(pr, set()))
            previous[pr] = {f["id"] for f in labels["findings"]}
            self.assertTrue(previous[pr].isdisjoint(labels["resolved"]))

    def test_prepare_only_includes_source_data(self):
        case = CASES[0]
        raw = (b":100644 100644 1111 2222 M\0lib.ts\0\0diff --git a/lib.ts b/lib.ts\n"
               b"@@ -1 +1 @@\n-before\n+after\n")
        with patch.object(prepare, "_git", side_effect=[b"commit\ncommit\n", case["merge_base"].encode(), raw]) as git:
            snap = prepare.prepare(case, ROOT)
        self.assertEqual(git.call_args.args[-3:], (case["merge_base"], case["head"], "--"))
        self.assertEqual(set(snap), {"revision", "files", "title", "source_url", "snapshot_id"})
        self.assertEqual(snap["title"], "")
        self.assertNotIn("repo_id", snap["revision"])
        inventory({**snap, "original_title": ""})
        for replies in ([b"missing\n"], [b"commit\ncommit\n", b"wrong"]):
            with patch.object(prepare, "_git", side_effect=replies), self.assertRaises(ValueError):
                prepare.prepare(case, ROOT)

    @unittest.skipUnless(os.environ.get("PR_VISUAL_EVAL_INPUTS"), "requires prepared snapshots")
    def test_all_expected_locations_intersect_edits(self):
        folder = Path(os.environ["PR_VISUAL_EVAL_INPUTS"])
        for case in CASES:
            key = case["id"]
            snap = json.loads((folder / (key + ".json")).read_text(encoding="utf8"))
            self.assertEqual(snap["revision"], {k: v for k, v in case.items() if k != "id"} | {"worktree": False})
            _, positions = inventory({**snap, "original_title": snap["title"]})
            for entry in EXPECTED[key]["behaviors"] + EXPECTED[key]["findings"]:
                for a in entry["anchors"]:
                    self.assertTrue(any(positions.get((a["file"], a["side"], n)) in ("add", "del")
                                        for n in range(a["line"], a["end_line"] + 1)), (key, entry["id"], a))
