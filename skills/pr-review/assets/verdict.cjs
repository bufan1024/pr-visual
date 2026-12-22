// A read-only recommendation for the entire report. No action is taken on this result.
function reviewVerdict(report) {
  const { findings, coverage, files, changes, scenarios = [], acceptance = [], incremental } = report;
  const checks = new Map((coverage.checks || []).map(c => [c.id, c]));
  const resolved = new Set([...checks.values()].flatMap(c => c.passed === true ? c.resolves || [] : []));
  const introduced = findings.filter(f => f.origin === "introduced");
  const blockers = introduced.filter(f => ["P0", "P1"].includes(f.severity) &&
    (f.verification === "static" ? f.comparison : checks.has(f.check_id)));
  const open = findings.filter(f => f.origin === "existing").length +
    (incremental?.absent || []).filter(f => !resolved.has(f.id)).length;
  const uncertain = findings.filter(f => f.origin === "uncertain").length;
  const linked = new Set(scenarios.flatMap(s => s.changes));
  const anchored = new Set(changes.flatMap(c => c.anchors.map(a => a.file)));
  const incomplete = acceptance.filter(c => c.status !== "met" || !c.scenarios.length);
  const unchecked = scenarios.filter(s => checks.get(s.check_id)?.passed !== true);
  const failed = [...checks.values()].some(c => c.passed === false);
  const reasons = [];
  if (blockers.length) reasons.push(blockers.length + " 项本次引入的 P0/P1 有核对依据");
  if (introduced.length > blockers.length) reasons.push((introduced.length - blockers.length) + " 项新增问题需判断");
  if (uncertain) reasons.push(uncertain + " 项问题待核实");
  if (open) reasons.push(open + " 项历史问题未结");
  if (coverage.skipped.length) reasons.push(coverage.skipped.length + " 个文件未检查");
  if (coverage.peer && coverage.peer.status !== "completed") reasons.push("独立复核未完成");
  if (incomplete.length) reasons.push(incomplete.length + " 项验收未满足或待核实");
  if (!acceptance.length) reasons.push("缺少验收判断");
  if (!changes.length || files.some(f => (f.additions || f.deletions) && !anchored.has(f.path))) {
    reasons.push("行为说明不完整");
  }
  if (!scenarios.length || changes.some(c => !linked.has(c.id))) reasons.push("场景覆盖不完整");
  if (failed) reasons.push("有验证记录未通过");
  else if (unchecked.length) reasons.push(unchecked.length + " 个场景缺少通过记录");
  if (blockers.length) {
    const first = blockers.find(f => f.severity === "P0") || blockers[0];
    return { state: "changes", label: "建议先修改", reasons, blockerId:first.id };
  }
  if (reasons.length) return { state: "manual", label: "请人工确认", reasons };
  return { state: "consider", label: "可考虑合并", reasons: ["已列验收均满足，场景均有通过记录。仍由审查者决定。"] };
}

if (typeof module !== "undefined") module.exports = reviewVerdict;
