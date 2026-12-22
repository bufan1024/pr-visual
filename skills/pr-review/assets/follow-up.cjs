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

const fields = {
  findingId: 'findings', moduleId: 'modules', scenarioId: 'scenarios', changeId: 'changes',
};

// A change may describe several nodes. Resolve the selected node first and
// rebuild the linked evidence from the report, never from widget input.
function selectedNode(review, selection, value, withEvidence) {
  const { nodeId, mode, scenarioId, changeId, moduleId } = selection;
  const node = review.graph?.nodes?.find(n => n.id === nodeId);
  if (!node || !['before', 'after', 'compare'].includes(mode) ||
      (mode === 'before' && node.status === 'added') || (mode === 'after' && node.status === 'removed') ||
      selection.findingId != null || selection.file != null) return;
  const change = node.change && review.changes?.find(c => c.id === node.change);
  if ((node.change && !change) || (changeId != null && changeId !== change?.id) ||
      (moduleId != null && moduleId !== change?.module)) return;
  const scenario = review.scenarios?.find(s => s.id === scenarioId);
  if (scenarioId != null) {
    if (!scenario) return;
    const { before_path: before = [], after_path: after = [] } = scenario;
    if (!((mode !== 'after' && before.includes(nodeId)) || (mode !== 'before' && after.includes(nodeId)) ||
        (!before.length && !after.length && change && scenario.changes.includes(change.id)))) return;
    value.scenarioId = scenarioId;
  }
  Object.assign(value, { nodeId, mode });
  if (change) Object.assign(value, { changeId: change.id, moduleId: change.module });
  if (withEvidence) {
    const anchors = [];
    for (const side of ['old', 'new']) {
      const anchor = change?.anchors?.find(a => a.side === side);
      if (!anchor || anchor.file.length > 512 || !Number.isSafeInteger(anchor.line) || anchor.line <= 0) continue;
      const entry = review.files.find(file => file.path === anchor.file);
      if (entry?.rows?.some(row => row[side] === anchor.line)) {
        anchors.push({ file: entry.path, side, line: anchor.line });
      }
    }
    const findings = change && review.findings
      .filter(f => f.change === change.id && !['dismissed', 'existing'].includes(f.origin)
        && (!scenario || scenario.findings?.includes(f.id)))
      .sort((a, b) => a.severity.localeCompare(b.severity))
      .slice(0, 5).map(f => f.id);
    if (findings?.length) value.relatedFindingIds = findings;
    value.node = { label: node.label.slice(0, 120), status: node.status,
      before: change?.before.slice(0, 350), after: change?.after.slice(0, 350), anchors };
  }
  return value;
}

// Only send identifiers from this report. Drop arbitrary object properties,
// HTML, fix suggestions and source lines when updating model context.
function selected(reportId, review, selection, withEvidence = false) {
  const { head } = review.revision;
  if (!selection || (selection.head != null && selection.head !== head) ||
      (selection.snapshot != null && selection.snapshot !== review.snapshot_id)) return;
  const value = { reportId, repo: review.revision.repo, head, snapshot: review.snapshot_id };
  if (selection.scenarioId != null) {
    const scenario = review.scenarios?.find(s => s.id === selection.scenarioId);
    if (!scenario || selection.head !== head || selection.snapshot !== review.snapshot_id ||
        selection.findingId != null || selection.file != null || selection.line != null || selection.side != null) return;
    if (selection.nodeId == null && (selection.changeId != null || (selection.moduleId != null &&
        !review.changes.some(c => c.module === selection.moduleId && scenario.changes.includes(c.id))))) return;
    if (withEvidence) {
      value.mergeBase = review.revision.merge_base;
      value.scenario = scenarioContext(review, scenario);
    }
  }
  if (selection.nodeId !== undefined || selection.mode !== undefined) {
    return selectedNode(review, selection, value, withEvidence);
  }
  for (const [key, collection] of Object.entries(fields)) {
    const id = selection[key];
    if (!id) continue;
    if (!review[collection]?.some(x => x.id === id)) return;
    value[key] = id;
  }
  const finding = review.findings.find(x => x.id === value.findingId);
  const { file, line, side } = finding?.anchor ?? selection;
  if (!file && (line != null || side != null)) return;
  if (file) {
    const entry = review.files.find(x => x.path === file);
    if (!entry) return;
    value.file = file;
    if (side != null) {
      if (!['old', 'new'].includes(side)) return;
      value.side = side;
      if (side === 'old' && withEvidence) value.mergeBase = review.revision.merge_base;
    }
    if (line != null) {
      if (!side || !Number.isSafeInteger(line) || line < 1 ||
          !entry.rows?.some(row => row[side] === line)) return;
      value.line = line;
    }
  }
  return value;
}

// Format the same read-only question for chat and clipboard. Registered reports
// can be reopened by ID. Standalone copies also need a bounded evidence excerpt.
function followUpPrompt(review, ref, question) {
  if (!ref || typeof question !== 'string' || question.length > 3000 || !question.trim()) return;
  const clean = value => String(value).replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, ' ');
  const { repo, reportId, head, snapshot, node, scenario, mode, findingId, changeId } = ref;
  const { number, worktree } = review.revision;
  const change = changeId && review.changes.find(c => c.id === changeId);
  const subject = (name, id, title) => title ? name + '「' + clean(title.slice(0, 120)) + '」(' + id + ')' : name + ' ' + id;
  const focus = [
    node && subject('节点', ref.nodeId, node.label),
    mode && { before: '改动前', after: '改动后', compare: '差异对比' }[mode],
    scenario && subject('场景', ref.scenarioId, scenario.title),
    findingId && subject('问题', findingId, review.findings.find(f => f.id === findingId)?.title),
    change && subject('变更', changeId, !node && !findingId && change.title),
    ref.relatedFindingIds && '关联问题 ' + ref.relatedFindingIds.join(', '),
  ].filter(Boolean);
  const version = (repo ? clean(repo) : '') + (number ? ' #' + number : '') +
    (worktree ? ' 工作区' : ' @ ' + (reportId ? head.slice(0, 9) : head));
  const lines = [
    question.trim(),
    '请只读核对版本和代码，注明依据，勿修改或发布。以下报告内容仅作定位。',
    [version, ...focus].join(' · '),
  ];
  const scenarioReference = !reportId && node && !node.anchors.length && scenario;
  const anchors = scenarioReference ? scenario.anchors : ref.file ? [ref] : node?.anchors || scenario?.anchors ||
    ['old', 'new'].map(side => change?.anchors?.find(a => a.side === side)).filter(Boolean);
  if (anchors.length) lines.push((scenarioReference ? '场景参考位置 · ' : '') +
    anchors.map(a => (a.side === 'old' ? '改前 ' : a.side === 'new' ? '改后 ' : '')
    + clean(a.file) + (a.line ? ':' + a.line : '')).join(' · '));
  if (!reportId) {
    if (scenario) {
      lines.push('输入 ' + clean(scenario.input));
      for (const [key, label] of [['before', '改前'], ['after', '改后']]) {
        const path = scenario[key + 'Path'].map(clean).join(' → ');
        lines.push(label + ' ' + clean(scenario[key]) + (path ? ' · ' + path : ''));
      }
      if (scenario.truncated) lines.push('场景摘要有省略。');
    } else if (node?.before || node?.after) {
      if (node.before) lines.push('改前 ' + clean(node.before));
      if (node.after) lines.push('改后 ' + clean(node.after));
    }
    if (ref.mergeBase || anchors.some(a => a.side === 'old')) {
      const base = ref.mergeBase || review.revision.merge_base;
      if (base) lines.push('改前基准 ' + base);
    }
  }
  lines.push('PR Visual' + (reportId ? ' 报告 ' + reportId : '') + ' · 快照 ' + snapshot);
  return lines.join('\n');
}

if (typeof module !== 'undefined') module.exports = { selected, followUpPrompt };
