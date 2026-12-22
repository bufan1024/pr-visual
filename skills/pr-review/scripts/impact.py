"""Read-only caller analysis. Only the installed analyzers run, never the target."""
from __future__ import annotations

from bisect import bisect_left
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from collect_diff import HUNK

_HELPERS = Path(__file__).resolve().with_name("impact")
_LIMIT_FILES = 3000
_LIMIT_BYTES = 24 * 1024 * 1024
_LIMIT_SOURCE = 1024 * 1024
_SKIP_DIRS = {".git", "node_modules", "vendor", ".next", ".yarn"}


def _environment(repo: Path) -> dict:
    # Do not let the checkout supply tools via PATH (including node_modules/.bin).
    env = os.environ.copy()
    dirs = []
    for entry in os.get_exec_path():
        path = Path(entry)
        if path.is_absolute() and not path.resolve().is_relative_to(repo):
            dirs.append(entry)
    env["PATH"] = os.pathsep.join(dirs)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "NODE_PATH", "NODE_OPTIONS"):
        env.pop(name, None)
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1")
    return env


def _tool(name: str, repo: Path, env: dict) -> str:
    tool = shutil.which(name, path=env["PATH"])
    if not tool or Path(tool).resolve().is_relative_to(repo):
        raise FileNotFoundError(name)
    return tool


def _git(repo: Path, env: dict, *args: str, data: bytes = b"") -> bytes:
    return subprocess.run(
        [_tool("git", repo, env), "-C", str(repo), "-c", "core.fsmonitor=false", *args],
        cwd=_HELPERS, env=env, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        check=True, timeout=45,
    ).stdout


def _source_files(repo, revision, paths, suffixes, env, include_untracked=False):
    """Transfer bounded source text, never paths that an analyzer needs to open."""
    def relevant(path):
        return (path.endswith(suffixes) or (".go" in suffixes and Path(path).name == "go.mod")) and not (
            _SKIP_DIRS.intersection(Path(path).parts)
        )

    entries = {}
    if revision == "WORKTREE":
        extra = ["--others", "--exclude-standard"] if include_untracked else []
        raw = _git(repo, env, "ls-files", "-z", "--cached", *extra)
        for name in raw.split(b"\0"):
            path = os.fsdecode(name)
            if path and relevant(path):
                entries[path] = None
    else:
        raw = _git(repo, env, "ls-tree", "-rlz", "--full-tree", revision)
        for item in raw.split(b"\0"):
            if not item:
                continue
            header, name = item.split(b"\t", 1)
            mode, _, oid, size = header.split()
            path = os.fsdecode(name)
            if mode in (b"100644", b"100755") and relevant(path):
                entries[path] = (oid, int(size))

    texts = {}
    queued = []
    total = 0
    for path in sorted(entries, key=lambda p: (p not in paths, Path(p).name != "go.mod", p)):
        if len(texts) + len(queued) >= _LIMIT_FILES:
            break
        try:
            path.encode("utf-8")
            if revision == "WORKTREE":
                src = repo / path
                info = src.lstat()
                # Refuse symlink files, symlinked parent directories and special files.
                if not stat.S_ISREG(info.st_mode) or src.resolve() != src:
                    continue
                size = info.st_size
            else:
                oid, size = entries[path]
            if size > _LIMIT_SOURCE or total + size > _LIMIT_BYTES:
                continue
            total += size
            if revision == "WORKTREE":
                with src.open("rb") as stream:
                    content = stream.read(size + 1)
                if len(content) == size:
                    texts[path] = content.decode("utf-8")
            else:
                queued.append((path, oid, size))
        except (OSError, UnicodeError, RuntimeError):
            continue

    if queued:
        raw = _git(repo, env, "cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid, _ in queued))
        pos = 0
        for path, oid, size in queued:
            header = oid + b" blob " + str(size).encode("ascii") + b"\n"
            if not raw.startswith(header, pos):
                raise ValueError("missing blob")
            pos += len(header)
            try:
                texts[path] = raw[pos:pos + size].decode("utf-8")
            except UnicodeError:
                pass
            pos += size + 1
    return texts, len(entries) - len(texts)


def _go(repo, env):
    env.update(GOENV="off", GOFLAGS="", GO111MODULE="off", GOWORK="off",
               GOPROXY="off", GOTOOLCHAIN="local", CGO_ENABLED="0")
    return [_tool("go", repo, env), "run", str(_HELPERS / "callers.go")]


def _typescript(repo, env):
    # Requiring "typescript" by name could execute the checkout's dependency.
    supplied = env.get("PR_REVIEW_TYPESCRIPT")
    if supplied:
        compiler = Path(supplied)
    else:
        tsc = Path(_tool("tsc", repo, env)).resolve()
        compiler = tsc.parent.parent / "lib" / "typescript.js"
    if (not compiler.is_absolute() or not compiler.is_file()
            or compiler.resolve().is_relative_to(repo)):
        raise FileNotFoundError("typescript")
    return [_tool("node", repo, env), str(_HELPERS / "callers.cjs"), str(compiler.resolve())]


def _edits(file):
    """Deletions occupy a gap between two surviving lines, not the next line."""
    if file.get("unavailable"):
        return None
    added, gaps = set(), set()
    for row in file["rows"]:
        if row["kind"] == "hunk":
            hunk = HUNK.match(row["text"])
            previous = int(hunk[3]) if hunk[4] == "0" else int(hunk[3]) - 1
        elif row["kind"] == "del":
            gaps.add(previous)
        else:
            previous = row["new"]
            if row["kind"] == "add":
                added.add(previous)
    return sorted(added), sorted(gaps)


def _caller_status(record, edits):
    start, end = record.pop("start"), record.pop("end")
    if edits is None or (ranges := edits.get(record["file"], ([], []))) is None:
        return "unknown"
    added, gaps = ranges
    i = bisect_left(added, record["line"])
    if i < len(added) and added[i] == record["line"]:
        return "line"
    i, j = bisect_left(added, start), bisect_left(gaps, start)
    if (i < len(added) and added[i] <= end) or (j < len(gaps) and gaps[j] < end):
        return "function"
    return "unchanged"


def analyze(repo: Path, revision: str, changes: list[dict], *,
            include_untracked: bool = False, diff_files: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    """Return direct callers of functions intersecting new-side anchors and coverage notes."""
    repo = Path(repo).resolve()
    if revision != "WORKTREE" and not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", revision):
        raise ValueError("impact requires a full commit ID or WORKTREE")
    results, notes = [], []
    edits = {f["path"]: _edits(f) for f in diff_files} if diff_files is not None else None
    analyzers = [
        ("Go", (".go",), _go, "需本机安装 Go 1.20+",
         "使用本仓 AST 与类型信息，未加载外部依赖或筛选构建标签。接口派发可能遗漏。"),
        ("TypeScript/JS", (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs"),
         _typescript, "需 Node.js 与仓库外的 TypeScript 编译器",
         "仅解析快照内可见符号，未读取 tsconfig 路径别名或第三方依赖。动态调用可能遗漏。"),
    ]
    for language, suffixes, command, dependency, limits in analyzers:
        ranges = [
            {"change": c["id"], "file": a["file"], "start": a["line"],
             "end": a.get("end_line", a["line"])}
            for c in changes for a in c["anchors"]
            if a["side"] == "new" and a["file"].endswith(suffixes)
        ]
        if not ranges:
            if any(a["side"] == "old" and a["file"].endswith(suffixes)
                   for c in changes for a in c["anchors"]):
                notes.append(f"{language} 仅有旧版锚点，未分析删除前的调用关系。")
            continue
        env = _environment(repo)
        paths = {r["file"] for r in ranges}
        try:
            cmd = command(repo, env)
        except (FileNotFoundError, RuntimeError):
            notes.append(f"{language} 调用分析未运行，{dependency}。")
            continue
        try:
            files, skipped = _source_files(repo, revision, paths, suffixes, env, include_untracked)
            if skipped:
                notes.append(f"{language} 有 {skipped} 个文件无法读取或超出扫描上限。")
            if paths - files.keys():
                notes.append(f"{language} 有变更文件未纳入分析，可能是路径、大小或版本不匹配。")
            if not files:
                continue
            payload = json.dumps({"files": files, "ranges": ranges}, ensure_ascii=False)
            output = subprocess.run(cmd, input=payload.encode("utf-8"), cwd=_HELPERS,
                                    env=env, capture_output=True, timeout=90, check=True)
            analysis = json.loads(output.stdout)
            notes.append(f"{language} 仅追踪直接调用。{limits}")
            if analysis["invalid"]:
                notes.append(f"{language} 有 {analysis['invalid']} 个文件存在语法错误。")
            for record in analysis["calls"]:
                status = _caller_status(record, edits)
                results.append({**record, "language": language, "caller_status": status,
                                "changed": status in ("line", "function")})
        except (OSError, subprocess.SubprocessError, ValueError):
            notes.append(f"{language} 读取版本或调用分析失败，{dependency}。结果不完整。")
    results.sort(key=lambda r: (r["file"], r["line"], r["change"], r["callee"]))
    return results, notes
