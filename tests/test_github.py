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
