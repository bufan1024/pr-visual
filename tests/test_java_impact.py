from pathlib import Path
import os
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pr-review/scripts"))
import impact
from collect_diff import parse_rows


class JavaImpactTest(unittest.TestCase):
    def test_java_absent_is_a_coverage_note(self):
        change = {"id": "save", "anchors": [dict(file="Save.java", side="new", line=1)]}
        with patch.dict(os.environ, {"PATH": ""}):
            calls, notes = impact.analyze(Path.cwd(), "WORKTREE", [change])
        self.assertFalse(calls)
        self.assertIn("JDK", " ".join(notes))

    def test_bound_method_candidates(self):
        repo = Path.cwd().resolve()
        env = impact._environment(repo)
        try:
            java = impact._java(repo, env)[-1]
            impact._tool("javac", repo, env)
            version = subprocess.check_output([java, "-version"], stderr=subprocess.STDOUT, env=env, timeout=10)
        except (FileNotFoundError, subprocess.SubprocessError):
            self.skipTest("requires JDK 17+")
        match = re.search(rb'version "(\d+)', version)
        if not match or int(match[1]) < 17:
            self.skipTest("requires JDK 17+")
        files = {"ledger/Store.java": """package ledger;
public class Store {
  static { if (true) throw new Error("must not execute"); }
  public static void save(String value) {}
  public static void save(int value) {}
}""", "ui/Page.java": """package ui;
import ledger.Store;
class Page {
  void save(String input) {}
  void open() {
    String label = "Store.save(user)"; // Store.save(user)
    save(label);
    Store.save(1);
    Store.save(label);
  }
}""", "Broken.java": "class Broken {"}
        change = {"id": "write", "anchors": [dict(file="ledger/Store.java", side="new", line=4)]}
        diff = [dict(path="ui/Page.java", rows=parse_rows("@@ -8,0 +9 @@\n+    Store.save(label);"))]
        with patch.object(impact, "_source_files", return_value=(files, 0)):
            calls, notes = impact.analyze(repo, "WORKTREE", [change], diff_files=diff)
        self.assertEqual([(c["caller"], c["callee"], c["line"], c["caller_status"]) for c in calls],
                         [("open", "ledger.Store.save", 9, "line")], notes)
        self.assertEqual(calls[0]["confidence"], "inferred")
        self.assertIn("语法错误", " ".join(notes))
