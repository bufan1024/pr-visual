"""PR Visual v2. Validate every user-visible claim against the captured inventory."""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from incremental import validate_delta
from source_refs import bind_sources, validate_sources
from collect_diff import parse_rows, snapshot

VERIFICATION = {"static", "reproduced", "ci", "unverified"}
CHECK_KEY = {"reproduced": "test", "ci": "run_id"}
COMPARISON = ("baseline", "head", "countercheck")
ORIGIN = {"introduced", "existing", "uncertain", "dismissed"}
SHA = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")
ANALYSIS = {"title", "summary", "coverage", "modules", "changes", "findings", "snapshot_id", "scenarios", "graph"}


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def text(s):
    check(isinstance(s, str) and s.strip(), "expected non-empty text")
    return s


def array(items):
    check(isinstance(items, list), "expected list")
    return items


def fields(d, *keys):
    check(isinstance(d, dict), "expected object")
    for k in keys:
        text(d.get(k))


def index(items, required=("title",)):
    result = {}
    for d in array(items):
        fields(d, "id", *required)
        key = d["id"]
        check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,79}", key) and
              key not in {"prototype", "constructor"} and key not in result, "invalid/duplicate id: " + key)
        result[key] = d
    return result


def inventory(data):
    rev = data["revision"]
    fields(rev, "base", "head", "merge_base", "repo")
    for key in ("base", "head", "merge_base"):
        check(SHA.fullmatch(rev[key]), "invalid commit")
    url = data["source_url"]
    if url or "number" in rev:
        check(re.fullmatch(r"[\w.-]+/[\w.-]+", rev["repo"]) and
              type(rev["number"]) is int and rev["number"] > 0 and
              url == f'https://github.com/{rev["repo"]}/pull/{rev["number"]}', "PR URL mismatch")
    check(isinstance(rev.get("worktree", False), bool) and
          isinstance(rev.get("include_untracked", False), bool), "invalid scope")
    if rev.get("worktree"):
        check(not url, "worktree cannot target a PR")
    files = {}
    positions = {}
    for f in array(data["files"]):
        fields(f, "path", "status", "old_path")
        for name in (f["path"], f["old_path"]):
            check(not name.startswith("/") and ".." not in PurePosixPath(name).parts, "invalid file path")
        key = f["path"]
        files[key] = f
        check(f["rows"] == parse_rows(f["patch"]), "diff was modified")
        if f.get("unavailable"):
            text(f["unavailable"])
            check(not f["rows"], "inconsistent skipped file")
        else:
            for prefix, kind in [("additions", "add"), ("deletions", "del")]:
                check(f[prefix] == sum(row["kind"] == kind for row in f["rows"]), "line count mismatch")
        for r in f["rows"]:
            for side in ("old", "new"):
                if r[side] is not None:
                    positions[key, side, r[side]] = r["kind"]
    expected = snapshot(rev, data["files"], data["original_title"], url)["snapshot_id"]
    check(expected == data["snapshot_id"], "snapshot_id mismatch")
    return files, positions


def validate(data, *, building=False):
    check(data["version"] == 2, "expected PR Visual v2")
    fields(data, "title", "summary", "snapshot_id")
    files, positions = inventory(data)
    coverage = data["coverage"]
    fields(coverage, "tests")
    checks = index(coverage.get("checks", []), required=("revision", "result"))
    rev = data["revision"]
    expected = data["snapshot_id"] if rev.get("worktree") else rev["head"]
    for record in checks.values():
        check(record["revision"] == expected, "check revision does not match reviewed version")
        check(("test" in record) != ("run_id" in record), "check requires exactly one test or run_id")
        text(record["test"] if "test" in record else record["run_id"])
        if "resolves" in record:
            check(building or "incremental" in data, "resolves requires a previous review")
            check(array(record["resolves"]), "resolves requires a previous finding ID")

    def verification(item):
        method = item["verification"]
        check(method in VERIFICATION, "invalid evidence status")
        # Allow older v2 reports to open. New claims must name a matching execution record.
        if "check_id" not in item:
            check(not building or method not in CHECK_KEY, f"{method} requires a check_id")
            return
        record = checks.get(text(item["check_id"]))
        check(record and CHECK_KEY.get(method) in record, f"unknown or incompatible check_id for {method}")

    if "peer" in coverage:
        peer = coverage["peer"]
        fields(peer, "status", "summary")
        check(peer["status"] in {"completed", "partial", "unavailable"}, "invalid independent review status")
    reviewed = array(coverage["reviewed"])
    skipped = []
    for item in array(coverage["skipped"]):
        fields(item, "file", "reason")
        skipped.append(item["file"])
    check(sorted(reviewed + skipped) == sorted(files), "reviewed + skipped must cover each file once")
    check(all(not files[f].get("unavailable") for f in reviewed), "unavailable files cannot be reviewed")

    modules = index(data["modules"])
    assigned = []
    for mod in modules.values():
        fields(mod, "summary")
        check(array(mod["files"]), "empty module")
        assigned.extend(mod["files"])
    check(sorted(assigned) == sorted(files), "assign each file to one module")

    def anchor(a):
        fields(a, "file", "side")
        start, end = a["line"], a.get("end_line", a["line"])
        check(type(start) is int and type(end) is int and 0 < start <= end and
              end-start <= len(positions), "invalid anchor range")
        check(a["file"] in reviewed, "anchor outside reviewed files")
        for n in range(start, end + 1):
            check((a["file"], a["side"], n) in positions, f"anchor outside patch: {a}")
        return positions[a["file"], a["side"], start]

    changes = index(data["changes"])
    for change in changes.values():
        fields(change, "module", "before", "after")
        check(change["module"] in modules, "unknown module")
        check(array(change["anchors"]), "a behavior change needs evidence")
        for item in change["anchors"]:
            anchor(item)
        check(any(a["file"] in modules[change["module"]]["files"] for a in change["anchors"]),
              "change has no evidence in its module")

    validate_sources(data, building)
    findings = index(data["findings"])
    for finding in findings.values():
        fields(finding, "summary", "suggested_fix", "change")
        check(finding["change"] in changes, "unknown change")
        check(finding["severity"] in {"P0", "P1", "P2", "P3"}, "invalid priority")
        check(finding["origin"] in ORIGIN, "invalid origin")
        verification(finding)
        check(array(finding["evidence"]) and all(text(x) for x in finding["evidence"]), "missing evidence")
        if "comparison" in finding:
            comparison = finding["comparison"]
            fields(comparison, *COMPARISON)
            check(len({comparison[k].strip() for k in COMPARISON}) == 3,
                  "comparison needs distinct baseline, head and countercheck")
        if "prompt" in finding:
            text(finding["prompt"])
        kind = anchor(finding["anchor"])
        if finding["origin"] == "introduced":
            if finding["severity"] in {"P0", "P1"}:
                check(not building or "comparison" in finding, "P0/P1 regression requires a comparison")
                check(len(set(finding["evidence"])) >= 3, "include baseline, head and countercheck evidence")
            check(kind in {"add", "del"} and finding["verification"] != "unverified",
                  "new regressions require a changed line and verification")
    scenarios = index(data.get("scenarios", []))
    for item in scenarios.values():
        fields(item, "input", "before", "after")
        verification(item)
        check(all(c in changes for c in array(item["changes"])), "unknown scenario change")
        for key in array(item["findings"]):
            check(key in findings and findings[key]["change"] in item["changes"],
                  "scenario links an unrelated finding")
        if "timeline" in item:
            timeline = item["timeline"]
            check(isinstance(timeline, dict) and set(timeline) == {"before", "after"}, "invalid timeline")
            check(timeline["before"] or timeline["after"], "empty timeline")
            for key, side in (("before", "old"), ("after", "new")):
                for event in array(timeline[key]):
                    fields(event, "from", "to", "label")
                    check(isinstance(event.get("observed", False), bool), "invalid timeline observation")
                    if event.get("observed"):
                        check(item.get("check_id") in checks, "observed event needs a scenario check")
                    if "change" in event:
                        change = text(event["change"])
                        check(change in item["changes"] and any(a["side"] == side for a in changes[change]["anchors"]),
                              "timeline change needs a scenario anchor on the same side")
    for call in array(data.get("impact", [])):
        fields(call, "file", "caller", "callee", "language", "change")
        check(call["change"] in changes and type(call["line"]) is int and call["line"] > 0,
              "unknown caller location or change")
        path = PurePosixPath(call["file"])
        check(not path.is_absolute() and ".." not in path.parts and bool(path.parts), "invalid caller path")
        check(type(call["changed"]) is bool and call["confidence"] in {"resolved", "inferred"},
              "invalid caller classification")
        if "caller_status" in call:
            status = call["caller_status"]
            check(status in ("line", "function", "unchanged", "unknown") and
                  call["changed"] == (status in ("line", "function")), "invalid caller status")
    for note in array(data.get("impact_notes", [])):
        text(note)
    validate_delta(data)
    validate_graph(data.get("graph", {}), changes, scenarios, building=building)
    return data


def validate_graph(graph, changes, scenarios, *, building=False):
    states = {"added", "removed", "modified", "unchanged"}
    nodes = {}
    for node in array(graph.get("nodes", [])):
        fields(node, "id", "label", "status")
        key = node["id"]
        check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,79}", key) and key not in nodes, "invalid node id")
        check(node["status"] in states, "invalid node status")
        if node.get("change") is not None:
            check(node["change"] in changes, "unknown node change")
        elif building:
            check(node["status"] == "unchanged", "changed node needs a change with code anchors")
        nodes[key] = node["status"]
    edges = {}
    edge_ids = set()
    for edge in array(graph.get("edges", [])):
        fields(edge, "from", "to", "status")
        a, b, state = edge["from"], edge["to"], edge["status"]
        check(a in nodes and b in nodes and state in states, "invalid edge")
        check(isinstance(edge.get("inferred", False), bool), "inferred must be boolean")
        key = edge.get("id")
        if key is not None:
            check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,79}", text(key)) and key not in edge_ids,
                  "invalid or duplicate edge id")
            edge_ids.add(key)
        for revision, excluded in (("before", "added"), ("after", "removed")):
            if state != excluded:
                check(excluded not in (nodes[a], nodes[b]), "edge links a missing node")
                edges.setdefault((revision, a, b), []).append(key)
    for item in scenarios.values():
        for revision, excluded in (("before", "added"), ("after", "removed")):
            route = array(item.get(revision + "_path", []))
            check(all(n in nodes and nodes[n] != excluded for n in route), "node unavailable in scenario")
            count = max(0, len(route) - 1)
            choices = array(item.get(revision + "_edges", [None] * count))
            check(len(choices) == count, "scenario edge count must match path")
            for a, b, choice in zip(route, route[1:], choices):
                options = edges.get((revision, a, b))
                check(options, "broken scenario path")
                if choice is not None:
                    check(choice in options, "edge does not match scenario path")
                elif building:
                    check(len(options) == 1, f"ambiguous {revision} path {a} -> {b}: specify {revision}_edges")


def assemble(snap, analysis, *, source_repo=None):
    unexpected = set(analysis) - ANALYSIS
    check(not unexpected, f"unexpected analysis fields: {unexpected}")
    check(analysis.get("snapshot_id") == snap["snapshot_id"], "analysis belongs to another snapshot")
    data = {**snap, "original_title": snap["title"], **analysis, "version": 2}
    # Keep the v2 evidence list available to existing readers and supplement.
    data["findings"] = array(data["findings"]).copy()
    for i, finding in enumerate(data["findings"]):
        if isinstance(finding, dict) and "comparison" in finding:
            fields(finding["comparison"], *COMPARISON)
            roles = [finding["comparison"][k] for k in COMPARISON]
            extra = [s for s in array(finding.get("evidence", [])) if s not in roles]
            data["findings"][i] = {**finding, "evidence": roles + extra}
    validate(data, building=True)
    bind_sources(data, source_repo)
    return data
