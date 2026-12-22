// Shared by the offline viewer and the MCP bridge. Only explicit asks include this summary.
function scenarioContext(review, scenario) {
  let truncated = scenario.changes.length > 3;
  function clip(text, limit) {
    if (text.length <= limit) return text;
    truncated = true;
    return text.slice(0, limit - 1) + '…';
  }
  const nodes = new Map(review.graph?.nodes?.map(n => [n.id, n.label]));
  function path(ids = []) {
    if (ids.length > 12) {
      truncated = true;
      ids = [...ids.slice(0, 8), null, ...ids.slice(-3)];
    }
    return ids.map(id => id === null ? '…' : clip(nodes.get(id) ?? id, 80));
  }

  const anchors = [];
  for (const id of scenario.changes.slice(0, 3)) {
    const change = review.changes.find(c => c.id === id);
    for (const side of ['old', 'new']) {
      const anchor = change?.anchors.find(a => a.side === side);
      if (!anchor) continue;
      const { file, line } = anchor;
      if (file.length > 512 || !Number.isSafeInteger(line) || line < 1 ||
          !review.files.find(f => f.path === file)?.rows.some(r => r[side] === line)) {
        truncated = true;
        continue;
      }
      anchors.push({ changeId: id, file, side, line });
    }
  }
  return {
    title: clip(scenario.title, 120), input: clip(scenario.input, 350),
    before: clip(scenario.before, 350), after: clip(scenario.after, 350),
    beforePath: path(scenario.before_path), afterPath: path(scenario.after_path),
    anchors, truncated,
  };
}

if (typeof module !== 'undefined') module.exports = scenarioContext;
