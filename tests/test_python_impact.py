from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pr-review/scripts"))
import impact
from collect_diff import parse_rows


class PythonImpactTest(unittest.TestCase):
    def test_imports_aliases_methods_and_shadowing(self):
        files = {
            "pkg/store.py": """raise RuntimeError('must never run')
async def save(value):
    return value
class Store:
    def clear(self): pass
    def reset(self): self.clear()
""",
            "pkg/view.py": """from .store import save as put
import pkg.store as db
def update():
    # put('ignored')
    message = "db.save()"
    put(1)
    db.save(2)
def shadow(put):
    put(3)
""",
            "broken.py": "def bad(",
        }
        diff = [dict(path="pkg/view.py", rows=parse_rows("@@ -1,0 +6 @@\n+    put(1)"))]
        change = {"id": "write", "anchors": [
            dict(file="pkg/store.py", side="new", line=3), dict(file="pkg/store.py", side="new", line=5)]}
        with patch.object(impact, "_source_files", return_value=(files, 0)):
            calls, notes = impact.analyze(Path.cwd(), "WORKTREE", [change], diff_files=diff)
        self.assertEqual([(c["file"], c["line"], c["caller_status"]) for c in calls],
                         [("pkg/store.py", 6, "unchanged"), ("pkg/view.py", 6, "line"),
                          ("pkg/view.py", 7, "function")], notes)
        self.assertTrue(all(c["confidence"] == "inferred" and c["language"] == "Python" for c in calls))
        self.assertIn("语法错误", " ".join(notes))
