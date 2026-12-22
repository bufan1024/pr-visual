import unittest
from test_validation import fixture
from collect_diff import snapshot, file_record
from reuse import candidates


class ReuseTest(unittest.TestCase):
    def test_strictly_scoped_drafts_exclude_prior_findings_and_checks(self):
        prev = fixture()
        prev["revision"]["repo_id"] = "a" * 64
        prev["snapshot_id"] = snapshot(prev["revision"], prev["files"], prev["original_title"])["snapshot_id"]
        revision = {**prev["revision"], "head": "d" * 40}
        same = snapshot(revision, prev["files"])
        draft = candidates(prev, same)
        self.assertEqual(draft["candidate_changes"], prev["changes"])
        self.assertNotIn("findings", draft)
        self.assertNotIn("coverage", draft)
        f = prev["files"][0]
        changed = file_record(f["path"], f["old_path"], f["status"], f["patch"].replace("return nil", "return err"))
        self.assertEqual(candidates(prev, snapshot(revision, [changed]))["candidate_changes"], [])
        with self.assertRaises(ValueError):
            candidates(prev, snapshot({**revision,"repo_id":"b"*64}, prev["files"]))
