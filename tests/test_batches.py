import json
from pathlib import Path
import tempfile
import unittest

from test_validation import fixture
from collect_diff import file_record, snapshot
from batches import write_batches


class BatchesTest(unittest.TestCase):
    def test_all_rows_once_and_no_silent_omissions(self):
        data = fixture()
        ignored = file_record("packages/log/logo", "logo", "binary", "", reason="binary")
        snap = snapshot(data["revision"], data["files"] + [ignored])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "batches"
            write_batches(snap, out, 4)
            plan = json.loads((out / "manifest.json").read_text())
            rows = []
            for item in plan["batches"]:
                group = json.loads((out / item["file"]).read_text())
                self.assertEqual(group["snapshot_id"], snap["snapshot_id"])
                self.assertLessEqual(group["size"], 4)
                for f in group["files"]:
                    if f["path"] == ignored["path"]:
                        self.assertEqual(f["unavailable"], "binary")
                    else:
                        self.assertEqual(f["offset"], len(rows))
                        rows.extend(f["rows"])
            self.assertEqual(plan["batches"][-1]["module"], "packages/log")
            self.assertEqual(rows, data["files"][0]["rows"])
            self.assertRaises(FileExistsError, write_batches, snap, out, 4)
            snap["files"][0]["rows"].clear()
            self.assertRaises(ValueError, write_batches, snap, out.parent / "other", 4)
