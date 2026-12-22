"""Compare two validated reviews by stable finding IDs and captured patch contents."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

from collect_diff import HUNK, parse_rows, tracked

HEADER = re.compile(HUNK.pattern, re.MULTILINE)
INDEX = re.compile(r"^index [0-9a-f]+\.\.[0-9a-f]+(?= |$)", re.MULTILINE)
MAX_DIFF = 512 * 1024
STATE = ("severity", "origin", "verification")


def _source(data):
    rev = data["revision"]
    if data["source_url"]:
        return ("pr", rev["repo"].casefold(), rev["number"])
    if not re.fullmatch(r"[a-f0-9]{64}", rev.get("repo_id", "")):
        raise ValueError("regenerate local snapshots with a repository ID before comparing")
    return ("local", rev["repo"], rev["repo_id"], rev["worktree"], rev.get("include_untracked", False))


def _patch(file):
    # Rebasing can shift hunk offsets and blob IDs without changing the reviewed code.
    patch = HEADER.sub("@@", INDEX.sub("index", file["patch"]))
    return (patch, file["old_path"], file["status"], file["additions"], file["deletions"],
            file.get("unavailable"), file.get("digest"))


def _head_diff(repo, previous_head, rev, paths):
    from impact import _environment, _git, _tool

    if rev.get("worktree"):
        return {"patch_note": "工作区快照没有独立提交，无法提供两轮提交之间的补丁。"}
    if not paths or previous_head == rev["head"]:
        return {"patches": []}
    if repo is None:
        return {"patch_note": "未指定本地仓库。提供含两轮提交的 --impact-repo 可查看本轮补丁。"}
    repo = Path(repo).resolve()
    if "repo_id" in rev and hashlib.sha256(os.fsencode(repo)).hexdigest() != rev["repo_id"]:
        return {"patch_note": "本地目录与快照不符，无法提供本轮补丁。"}

    # Diff exact commits, not their merge base. Only include reviewed paths, even on rebase.
    env = _environment(repo)
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0")
    try:
        heads = f"{previous_head}\n{rev['head']}\n".encode()
        types = _git(repo, env, "cat-file", "--batch-check=%(objecttype)", data=heads)
        if types != b"commit\ncommit\n":
            return {"patch_note": "本地缺少上轮或本轮提交，无法提供本轮补丁。"}
        cmd = [_tool("git", repo, env), "-C", str(repo), "--literal-pathspecs",
               "-c", "core.fsmonitor=false", "-c", "diff.suppressBlankEmpty=false",
               "diff", "--raw", "-z", "--patch", "--no-color", "--no-ext-diff", "--no-textconv",
               "--no-renames", "--submodule=short", "--ignore-submodules=none", "--unified=3",
               previous_head, rev["head"], "--", *paths]
        with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            raw = proc.stdout.read(MAX_DIFF + 1)
            if len(raw) > MAX_DIFF or raw.count(b"\n") > 8000:
                proc.kill()
                return {"patch_note": "两轮补丁超过 512 KiB 或 8,000 行，未嵌入报告。"}
            if proc.wait():
                return {"patch_note": "本地缺少对应提交或 Git 读取失败，无法提供本轮补丁。"}
        selected = set(paths)
        return {"patches": [f for f in tracked(raw) if f["path"] in selected]}
    except (OSError, ValueError, StopIteration, subprocess.SubprocessError):
        return {"patch_note": "无法读取完整的两轮补丁，请对照上轮与本轮提交。"}


def resolved_ids(report):
    return {key for record in report.get("coverage", {}).get("checks", [])
            if record.get("passed") is True for key in record.get("resolves", [])}


def compare(previous, current, *, repo=None):
    if _source(previous) != _source(current):
        raise ValueError("reviews must cover the same PR or local repository and review mode")
    old = {f["id"]: f for f in previous["findings"]}
    new = {f["id"]: f for f in current["findings"]}
    before = {f["path"]: f for f in previous["files"]}
    after = {f["path"]: f for f in current["files"]}
    paths = sorted(p for p in before.keys() | after.keys()
                   if p not in before or p not in after or _patch(before[p]) != _patch(after[p]))
    # Pending issues can span skipped files or multiple reviews. Keep their
    # original coordinates, never reinterpret them at an intervening head.
    prior = previous.get("incremental", {})
    resolved = resolved_ids(previous)
    pending = {}
    for item in prior.get("absent", []):
        if item["id"] in resolved:
            continue
        item = item.copy()
        if "last_head" not in item:  # legacy v2 absence
            item["last_head"] = prior["previous_head"]
            if "previous_merge_base" in prior:
                item["last_merge_base"] = prior["previous_merge_base"]
        pending[item["id"]] = item
    previous_head = previous["revision"]["head"]
    for key in sorted(old.keys() - new.keys()):
        issue = old[key]
        if issue.get("origin") == "dismissed":
            continue
        anchor = dict(issue["anchor"])
        if anchor["side"] == "old":
            anchor["file"] = before[anchor["file"]]["old_path"]
        pending[key] = {k: issue[k] for k in ("id", "title", *STATE) if k in issue}
        pending[key].update(anchor=anchor, last_head=previous_head,
                            last_merge_base=previous["revision"]["merge_base"])
        if previous["revision"].get("worktree"):
            pending[key]["last_snapshot"] = previous["snapshot_id"]
    old.update(pending)
    retained = sorted(new.keys() & old.keys())
    return {
        "previous_head": previous_head,
        "previous_merge_base": previous["revision"]["merge_base"],
        "added": sorted(new.keys() - old.keys()),
        "retained": retained,
        "updated": [{"id": i, **{k: old[i][k] for k in STATE}} for i in retained
                    if all(k in old[i] for k in STATE) and any(old[i][k] != new[i][k] for k in STATE)],
        "absent": [pending[i] for i in sorted(pending.keys() - new.keys())],
        "changed_files": paths,
        **_head_diff(repo, previous_head, current["revision"], paths),
    }


def validate_delta(data):
    if "incremental" not in data:
        return
    from validate_review import ORIGIN, SHA, VERIFICATION, array, check, fields, index, text

    def valid_path(path):
        parts = PurePosixPath(text(path))
        check(parts.parts and not parts.is_absolute() and ".." not in parts.parts and "\0" not in path,
              "invalid delta path")

    delta = data["incremental"]
    fields(delta, "previous_head")
    required = {"previous_head", "added", "retained", "absent", "changed_files"}
    optional = {"previous_merge_base", "updated", "patches", "patch_note"}
    check(required <= delta.keys() <= required | optional and SHA.fullmatch(delta["previous_head"]),
          "invalid incremental review")
    if "previous_merge_base" in delta:
        check(SHA.fullmatch(text(delta["previous_merge_base"])), "invalid incremental base")
    current = {f["id"]: f for f in data["findings"]}
    ids = array(delta["added"]) + array(delta["retained"])
    check(sorted(text(i) for i in ids) == sorted(current), "delta must partition current findings")
    retained = set(delta["retained"])
    for item in array(delta.get("updated", [])):
        fields(item, "id", *STATE)
        key = item["id"]
        check(key in retained and set(item) == {"id", *STATE} and item["origin"] in ORIGIN
              and item["verification"] in VERIFICATION and item["severity"] in {"P0", "P1", "P2", "P3"}
              and any(item[k] != current[key][k] for k in STATE), "invalid updated finding")
        retained.remove(key)

    absent = index(delta["absent"])
    check(absent.keys().isdisjoint(current), "invalid absent findings")
    resolved = set()
    for record in data.get("coverage", {}).get("checks", []):
        for key in array(record.get("resolves", [])):
            check(text(key) in absent and key not in resolved, "expected one resolution per absent finding")
            resolved.add(key)
    for item in absent.values():
        check(item.keys() <= {"id", "title", "anchor", "last_head", "last_merge_base", "last_snapshot", *STATE},
              "invalid absent findings")
        for field in ("last_head", "last_merge_base"):
            if field in item:
                check(SHA.fullmatch(text(item[field])), "invalid last seen revision")
        if "last_snapshot" in item:
            check(data["revision"].get("worktree") and re.fullmatch(r"[a-f0-9]{64}", text(item["last_snapshot"])),
                  "invalid last seen worktree snapshot")
        if any(k in item for k in STATE):
            check(item.get("severity") in {"P0", "P1", "P2", "P3"} and item.get("origin") in ORIGIN - {"dismissed"}
                  and item.get("verification") in VERIFICATION, "invalid pending finding state")
        if "anchor" in item:
            a = item["anchor"]
            fields(a, "file", "side")
            valid_path(a["file"])
            line = a.get("line")
            end = a.get("end_line", line)
            check(a["side"] in {"old", "new"} and type(line) is int and type(end) is int and 0 < line <= end,
                  "invalid previous anchor")
    paths = array(delta["changed_files"])
    for path in paths:
        valid_path(path)
    remaining = set(paths)
    check(len(remaining) == len(paths), "duplicate delta path")
    if "patch_note" in delta:
        text(delta["patch_note"])
    if "patches" in delta:
        check("patch_note" not in delta and not data["revision"].get("worktree"), "invalid delta scope")
        for f in array(delta["patches"]):
            fields(f, "path", "old_path", "status")
            check(f["path"] in remaining and f["old_path"] == f["path"]
                  and isinstance(f.get("patch"), str) and f.get("rows") == parse_rows(f["patch"])
                  and (not f.get("unavailable") or not f["rows"]), "invalid delta patch")
            remaining.remove(f["path"])
