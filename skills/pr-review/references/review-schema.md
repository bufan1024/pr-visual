# PR Visual v2 · Agent input

Write one JSON object. The renderer supplies revision and source data from the snapshot. Copy `snapshot_id` verbatim. Never generate the diff or embed HTML. Example for one changed line:

```json
{
  "snapshot_id": "copy-from-snapshot",
  "title": "退款回调去重",
  "summary": "重复回调会跳过回收，首次执行失败仍会留下标记。",
  "coverage": {"reviewed":["refund.go"], "skipped":[], "tests":"静态分析，未运行测试"},
  "modules": [{"id":"refund", "title":"退款", "summary":"确认退款通知", "files":["refund.go"]}],
  "changes": [{"id":"dedup", "module":"refund", "title":"事件幂等",
    "before":"每次调用回收服务", "after":"先标记事件，重复投递直接返回",
    "anchors":[{"file":"refund.go","side":"new","line":19,"end_line":23}]}],
  "findings": [{"id":"retry", "change":"dedup", "title":"重试无法回收", "severity":"P1",
    "origin":"introduced", "verification":"static", "summary":"首个请求失败后会误报成功。",
    "anchor":{"file":"refund.go","side":"new","line":19},
    "evidence":["旧逻辑会重新调用回收服务。","先写事件 ID，再回收。","已核对错误出口，返回前没有清理标记。"],
    "suggested_fix":"将去重和回收放入同一事务，测试失败后重试。"}],
  "scenarios": [{"id":"fail", "title":"首次失败", "input":"相同 ID 二次投递", "before":"再次执行",
    "after":"跳过", "verification":"static", "changes":["dedup"], "findings":["retry"]}]
}
```

- Use unique stable IDs starting with an ASCII letter and containing up to 80 letters, numbers, hyphens, dots or underscores. Preserve IDs for the same cause and trigger across revisions.
- Group every snapshot path exactly once under modules. Independently partition paths into `reviewed` and `skipped` entries of the form `{"file":"logo.png","reason":"binary"}`. Items marked `unavailable` must be skipped. Renames with no hunks can still be accounted for.
- Use the path from the snapshot on both sides. Anchor to positive old or new line numbers present in the patch. Use additional anchors to show other evidence. Describe unmodified callers outside the patch in prose with file and line references.
- Every finding belongs to one change. P0 denotes critical widespread loss/outage, P1 a reachable broken flow, P2 a limited edge case and P3 maintenance debt. Use `introduced`, `existing`, `uncertain` or `dismissed`. Introduced issues require a changed line and a comparison.
- Verification means `static` for source reasoning, `reproduced` for an executed test, `ci` for a matching CI run, or `unverified` when evidence is incomplete. Include actual test names or run IDs for executed checks.
- Empty findings are valid. Use `[]` also for changes or scenarios with no meaningful code. Never imply that every file was reviewed if any were skipped.
- High severity introduced findings need three separate evidence entries for baseline, head and the counterexample check. Validation enforces distinct entries. Their truth still depends on review.

## Compare paths

Add a top-level `graph` for meaningful flows. Nodes use `{id,label,status,change?}` and edges use `{from,to,label,status,inferred?}`. A change points to a change ID, never a finding. Status is one of `added`, `removed`, `modified`, `unchanged`. Use separate removed and added edges when a branch moves. Mark inferred links with `"inferred":true`. Keep labels short and anchor changed nodes to the relevant change.

Include `before_path` and `after_path` on each scenario as ordered arrays of connected node IDs. A path may revisit a node for a retry. Added items only exist after, removed items only before. Omit the graph and paths for changes without a meaningful flow. Always allow diagrams without findings.
