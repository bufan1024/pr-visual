from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pr-review/scripts"))
import impact
from collect_diff import parse_rows


class SvelteImpactTest(unittest.TestCase):
    def test_module_and_instance_scopes_are_separate(self):
        repo = Path.cwd()
        try:
            impact._typescript(repo, impact._environment(repo))
        except FileNotFoundError:
            self.skipTest("requires Node and TypeScript")
        files = {
            "lib/package.json": '{"name":"@local/lib"}',
            "lib/src/index.ts": "export function save(value: string) {}",
            "ui/Page.svelte": """<script lang="ts" module>
import { save } from '@local/lib'
export const send = () => save('real')
</script>
<script lang="ts">
function save(s: string) {}
save('unrelated')
</script>
<button on:click={() => save('ignored')}>submit</button>""",
            "ui/Legacy.svelte": """<script context="module">
import { save as run } from '@local/lib'
// run(0)
const label = "run(1)"
run(2)
</script>""",
            "ui/Store.svelte": """<script lang="ts">
import { save } from '@local/lib'
$effect(() => save('real'))
</script>""",
        }
        change = dict(id="update", anchors=[dict(file="lib/src/index.ts", side="new", line=1)])
        diff = [dict(path="ui/Store.svelte", rows=parse_rows("@@ -2,0 +3 @@\n+$effect(() => save('real'))"))]
        with patch.object(impact, "_source_files", return_value=(files, 0)):
            calls, notes = impact.analyze(repo, "WORKTREE", [change], diff_files=diff)
        self.assertEqual([(c["file"], c["line"], c["caller_status"]) for c in calls], [
            ("ui/Legacy.svelte", 5, "unchanged"), ("ui/Page.svelte", 3, "unchanged"),
            ("ui/Store.svelte", 3, "line")], notes)
        self.assertTrue(all(c["confidence"] == "inferred" for c in calls))
        self.assertIn("Svelte", " ".join(notes))
