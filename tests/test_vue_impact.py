from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pr-review/scripts"))
import impact
from collect_diff import parse_rows


class VueImpactTest(unittest.TestCase):
    def test_setup_and_inline_scripts_keep_component_coordinates(self):
        repo = Path.cwd()
        try:
            impact._typescript(repo, impact._environment(repo))
        except FileNotFoundError:
            self.skipTest("requires Node and TypeScript")
        files = {
            "src/store.ts": "export function save(x: number) { return x }",
            "src/App.vue": """<!-- <script>save(0)</script> -->
<template><button @click="save(2)">Submit</button></template>
<script setup lang="ts">
import {save} from './store'
// save(3)
const s = "save(4)"
function submit(id: number) {
    return save(id)
}
submit(42)
</script>
<style>.save { color: red; }</style>
""",
            "src/B.vue": """<script>import {save} from './store'; save(3)</script>""",
            "External.vue": '<script src="/not-read.ts"></script>',
        }
        changes = [dict(id="update", anchors=[dict(file="src/store.ts", side="new", line=1)]),
                   dict(id="submit", anchors=[dict(file="src/App.vue", side="new", line=8)])]
        diff = [dict(path="src/App.vue", rows=parse_rows("@@ -7,0 +8 @@\n+    return save(id)"))]
        with patch.object(impact, "_source_files", return_value=(files, 0)):
            calls, notes = impact.analyze(repo, "WORKTREE", changes, diff_files=diff)
        self.assertEqual([(c["file"], c["line"], c["change"], c["caller_status"]) for c in calls], [
            ("src/App.vue", 8, "update", "line"), ("src/App.vue", 10, "submit", "unchanged"),
            ("src/B.vue", 1, "update", "unchanged")], notes)
        self.assertTrue(all(c["confidence"] == "inferred" for c in calls))
        self.assertIn("Vue", " ".join(notes))
