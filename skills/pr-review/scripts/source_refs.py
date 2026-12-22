"""Bounded supporting evidence outside the patch. Never read from a checkout."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess

from impact import TS_JS_SUFFIXES, _LIMIT_SOURCE, _SKIP_DIRS, _environment, _git

_SOURCE = TS_JS_SUFFIXES + (".go", ".py", ".java", ".kt", ".rs", ".vue", ".svelte", ".rb",
                            ".c", ".cc", ".cpp", ".h", ".cs", ".swift", ".php", ".scala")
_PRIVATE = re.compile(r"secret|credential|password|passwd|private|api[_-]?key|(^|[./_-])(?:env|keys?|tokens?)([./_-]|$)", re.I)
_MAX_REFS = 16
_MAX_LINES = 12
_MAX_BYTES = 4096


def _version(data, side):
    rev = data["revision"]
    if side == "old":
        return rev["merge_base"]
    return data["snapshot_id"] if rev.get("worktree") else rev["head"]


def validate_sources(data, building):
    from validate_review import array, check, fields, text

    count = 0
    for change in data["changes"]:
        for ref in array(change.get("source_refs", [])):
            count += 1
            fields(ref, "file", "side")
            path = ref["file"]
            check(count <= _MAX_REFS and ref["side"] in ("old", "new"), "invalid or excessive source refs")
            check(len(path) <= 512 and not re.search(r"[\\:\x00-\x1f\x7f]", path)
                  and all(p and not p.startswith(".") for p in path.split("/")), "invalid source path")
            start, end = ref["line"], ref.get("end_line", ref["line"])
            check(type(start) is int and type(end) is int and 0 < start <= end <= 2**31 - 1
                  and end - start < _MAX_LINES, "invalid source range")
            keys = {"file", "side", "line", "end_line"}
            if not building:
                check(ref["revision"] == _version(data, ref["side"]), "wrong source revision")
                keys.add("revision")
                if "lines" in ref:
                    lines = array(ref["lines"])
                    check(not (data["revision"].get("worktree") and ref["side"] == "new")
                          and _allowed(path) and len(lines) == end - start + 1
                          and all(isinstance(s, str) and "\n" not in s and "\0" not in s for s in lines)
                          and len("\n".join(lines).encode()) <= _MAX_BYTES, "invalid source excerpt")
                    keys.add("lines")
                else:
                    text(ref["unavailable"])
                    keys.add("unavailable")
            check(ref.keys() <= keys, "unexpected source field")


def _allowed(path):
    return (path.endswith(_SOURCE) and not _PRIVATE.search(path)
            and not _SKIP_DIRS.intersection(path.split("/")))


def _read(repo, version, ref):
    path = ref["file"]
    if not _allowed(path):
        return {"unavailable": "非支持的源码路径或可能含敏感信息，未读取。"}
    env = _environment(repo)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        if _git(repo, env, "cat-file", "-t", version) != b"commit\n":
            return {"unavailable": "指定版本不是本地提交。"}
        entry = _git(repo, env, "--literal-pathspecs", "ls-tree", "-lz", "--full-tree", version, "--", path)
        header, _, name = entry.partition(b"\t")
        if name != path.encode() + b"\0" or not header.startswith((b"100644 blob ", b"100755 blob ")):
            return {"unavailable": "该提交没有对应的普通源码文件。"}
        _, _, oid, size = header.split()
        if int(size) > _LIMIT_SOURCE:
            return {"unavailable": "源码文件超过 1 MiB。"}
        raw = _git(repo, env, "cat-file", "blob", oid.decode("ascii"))
        if len(raw) != int(size) or b"\0" in raw:
            return {"unavailable": "无法取得完整的文本源码。"}
        lines = raw.decode().split("\n")
        if not lines[-1]:
            lines.pop()
        start, end = ref["line"], ref.get("end_line", ref["line"])
        if end > len(lines):
            return {"unavailable": "行号超出对应版本的源码范围。"}
        excerpt = [line.removesuffix("\r") for line in lines[start-1:end]]
        if len("\n".join(excerpt).encode()) > _MAX_BYTES:
            return {"unavailable": "引用超过 4 KiB，请缩小行号范围。"}
        return {"lines": excerpt}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"unavailable": "本地提交缺失或源码读取失败。"}


def bind_sources(data, repo):
    rev = data["revision"]
    repo = Path(repo).resolve() if repo else None
    mismatch = repo and "repo_id" in rev and hashlib.sha256(os.fsencode(repo)).hexdigest() != rev["repo_id"]

    def resolve(ref):
        version = _version(data, ref["side"])
        if rev.get("worktree") and ref["side"] == "new":
            result = {"unavailable": "工作区新侧没有固定提交，未读取补丁外文件。"}
        elif not repo or mismatch:
            result = {"unavailable": "未提供匹配的本地仓库，未嵌入源码。"}
        else:
            result = _read(repo, version, ref)
        return {**ref, "revision": version, **result}

    data["changes"] = [{**c, "source_refs": [resolve(r) for r in c["source_refs"]]}
                       if "source_refs" in c else c for c in data["changes"]]
