"""Compare two validated reviews by stable finding IDs and captured patch contents."""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from collect_diff import HUNK

HEADER = re.compile(HUNK.pattern, re.MULTILINE)
INDEX = re.compile(r"^index [0-9a-f]+\.\.[0-9a-f]+(?= |$)", re.MULTILINE)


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


def compare(previous, current):
    if _source(previous) != _source(current):
        raise ValueError("reviews must cover the same PR or local repository and review mode")
    old = {f["id"]: f["title"] for f in previous["findings"]}
    new = {f["id"] for f in current["findings"]}
    before = {f["path"]: _patch(f) for f in previous["files"]}
    after = {f["path"]: _patch(f) for f in current["files"]}
    return {
        "previous_head": previous["revision"]["head"],
        "added": sorted(new - old.keys()),
        "retained": sorted(new & old.keys()),
        "absent": [{"id": i, "title": old[i]} for i in sorted(old.keys() - new)],
        "changed_files": sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p)),
    }


def validate_delta(data):
    if "incremental" not in data:
        return
    from validate_review import SHA, array, check, fields, index, text

    delta = data["incremental"]
    fields(delta, "previous_head")
    check(set(delta) == {"previous_head", "added", "retained", "absent", "changed_files"}
          and SHA.fullmatch(delta["previous_head"]), "invalid incremental review")
    current = [f["id"] for f in data["findings"]]
    ids = array(delta["added"]) + array(delta["retained"])
    check(sorted(text(i) for i in ids) == sorted(current), "delta must partition current findings")
    absent = index(delta["absent"])
    check(absent.keys().isdisjoint(current) and
          all(set(item) == {"id", "title"} for item in absent.values()), "invalid absent findings")
    paths = array(delta["changed_files"])
    for path in paths:
        parts = PurePosixPath(text(path))
        check(parts.parts and not parts.is_absolute() and ".." not in parts.parts and "\0" not in path,
              "invalid delta path")
    check(len(set(paths)) == len(paths), "duplicate delta path")
