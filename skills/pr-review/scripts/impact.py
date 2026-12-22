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
import sys

from collect_diff import HUNK

_HELPERS = Path(__file__).resolve().with_name("impact")
_LIMIT_FILES = 3000
_LIMIT_BYTES = 24 * 1024 * 1024
_LIMIT_SOURCE = 1024 * 1024
TS_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".vue", ".svelte")
SUPPORTED_SUFFIXES = (".go", ".py", ".java", *TS_JS_SUFFIXES)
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
    manifest = "go.mod" if ".go" in suffixes else "package.json" if ".ts" in suffixes else None

    def relevant(path):
        return (path.endswith(suffixes) or Path(path).name == manifest) and not (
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
    for path in sorted(entries, key=lambda p: (p not in paths, Path(p).name != manifest, p)):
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


def _python(repo, env):
    return [sys.executable, "-I", str(_HELPERS / "callers.py")]


def _java(repo, env):
    for name in ("CLASSPATH", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS"):
        env.pop(name, None)
    return [sys.executable, "-I", str(_HELPERS / "java_calls.py"), _tool("java", repo, env)]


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


def _package_paths(files, notes=None):
    """Map unique package names to a source entry already in the bounded snapshot."""
    packages = {}
    for path in [p for p in files if Path(p).name == "package.json"]:
        try:
            config = json.loads(files.pop(path))
        except (ValueError, RecursionError):
            continue
        name = config.get("name") if isinstance(config, dict) else None
        if not isinstance(name, str) or not re.fullmatch(r"(?:@[\w.-]+/)?[\w-][\w.-]*", name):
            continue
        if name in packages:
            packages[name] = None  # Ambiguous names must not depend on traversal order.
            continue
        packages[name] = None
        root = path.removesuffix("package.json")
        exports = config.get("exports")
        if isinstance(exports, dict) and any(k.startswith(".") for k in exports):
            exports = exports.get(".")  # Never substitute a subpath for the package root.
        if "exports" in config:
            candidates = [exports]
        else:
            candidates = [config.get("source"), config.get("main"), "src/index.ts", "src/index.tsx",
                          "src/index.js", "index.ts", "index.js"]
        # A single TS paths entry applies to all importers. Never let the order
        # of conditional exports silently decide between two implementations.
        targets = set()
        while candidates and len(targets) < 2:
            value = candidates.pop()
            if isinstance(value, dict):
                candidates.extend(v for k, v in value.items() if k != "types")
            elif isinstance(value, list):
                candidates.extend(value)
            elif isinstance(value, str) and "*" not in value:
                target = root + value.removeprefix("./")
                if target in files and not target.endswith((".json", ".d.ts", ".d.mts", ".d.cts")):
                    targets.add(target)
        if len(targets) == 1:
            packages[name] = "/" + targets.pop()
        elif targets and notes is not None:
            notes.append(f"TypeScript/JS 本地包 {name} 有多个可用入口，未解析通过包名发起的调用。")
    return {name: [entry] for name, entry in packages.items() if entry}


def _edits(file, side="new"):
    """Changes on the opposite side occupy a gap between two surviving lines."""
    if file.get("unavailable"):
        return None
    edited, gaps = set(), set()
    offset, kind = (3, "add") if side == "new" else (1, "del")
    for row in file["rows"]:
        if row["kind"] == "hunk":
            hunk = HUNK.match(row["text"])
            first = int(hunk[offset])
            previous = first if hunk[offset + 1] == "0" else first - 1
        elif row[side] is None:
            gaps.add(previous)
        else:
            previous = row[side]
            if row["kind"] == kind:
                edited.add(previous)
    return sorted(edited), sorted(gaps)


def _caller_status(record, edits):
    start, end = record.pop("start"), record.pop("end")
    if edits is None or (ranges := edits.get(record["file"], ([], []))) is None:
        return "unknown"
    edited, gaps = ranges
    i = bisect_left(edited, record["line"])
    if i < len(edited) and edited[i] == record["line"]:
        return "line"
    i, j = bisect_left(edited, start), bisect_left(gaps, start)
    if (i < len(edited) and edited[i] <= end) or (j < len(gaps) and gaps[j] < end):
        return "function"
    return "unchanged"


def analyze(repo: Path, revision: str, changes: list[dict], *, side: str = "new",
            include_untracked: bool = False, diff_files: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    """Resolve callers and classify edits in a single revision's coordinates."""
    if side not in ("old", "new") or (side == "old" and revision == "WORKTREE"):
        raise ValueError("invalid impact revision side")
    repo = Path(repo).resolve()
    if revision != "WORKTREE" and not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", revision):
        raise ValueError("impact requires a full commit ID or WORKTREE")
    results, notes = [], []
    names = {f["path"]: f["old_path"] for f in diff_files or []} if side == "old" else {}
    edits = None if diff_files is None else {
        names.get(f["path"], f["path"]): _edits(f, side) for f in diff_files
        if f.get("status") != ("added" if side == "old" else "deleted")
    }
    analyzers = [
        ("Python", (".py",), _python, "需 Python 3.10+",
         "支持模块函数、显式导入和类内调用。动态派发、嵌套函数及自定义导入路径可能遗漏。"),
        ("Java", (".java",), _java, "需本机安装 JDK 17+",
         "仅关联快照内的方法声明，未加载项目依赖。动态派发、反射和构造调用可能遗漏。"),
        ("Go", (".go",), _go, "需本机安装 Go 1.20+",
         "使用本仓 AST 与类型信息，未加载外部依赖或筛选构建标签。接口派发可能遗漏。"),
        ("TypeScript/JS", TS_JS_SUFFIXES,
         _typescript, "需 Node.js 与仓库外的 TypeScript 编译器",
         "仅用快照中的本地包入口，未加载 tsconfig 或第三方依赖。 .svelte 文件仅分析内联脚本，动态调用可能遗漏。"),
    ]
    for language, suffixes, command, dependency, limits in analyzers:
        ranges = [
            {"change": c["id"], "file": names.get(a["file"], a["file"]), "start": a["line"],
             "end": a.get("end_line", a["line"])}
            for c in changes for a in c["anchors"]
            if a["side"] == side and names.get(a["file"], a["file"]).endswith(suffixes)
        ]
        if not ranges:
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
            packages = _package_paths(files, notes) if ".ts" in suffixes else {}
            components = {}
            if ".ts" in suffixes:
                from component_sources import replace_scripts
                components, ranges = replace_scripts(files, ranges, notes)
            payload = json.dumps({"files": files, "ranges": ranges, "packages": packages}, ensure_ascii=False)
            output = subprocess.run(cmd, input=payload.encode("utf-8"), cwd=_HELPERS,
                                    env=env, capture_output=True, timeout=90, check=True)
            analysis = json.loads(output.stdout)
            if language in ("Go", "TypeScript/JS"):
                notes.append(f"{language} 追踪直接调用和静态解析的两跳调用，推断候选不继续展开。{limits}")
            else:
                notes.append(f"{language} 仅推断直接调用。{limits}")
            if analysis.get("limited"):
                notes.append(f"{language} 间接调用仅保留前 1,000 条关联。")
            if analysis["invalid"]:
                notes.append(f"{language} 有 {analysis['invalid']} 个文件存在语法错误。")
            for record in analysis["calls"]:
                if (record["file"] in components or record["change"].startswith("\0")
                        or record.get("via", {}).get("file") in components):
                    if "via" in record:
                        continue
                    record["file"] = components.get(record["file"], record["file"])
                    record["change"] = record["change"].removeprefix("\0")
                    record["confidence"] = "inferred"
                status = _caller_status(record, edits)
                results.append({**record, "language": language, "side": side, "caller_status": status,
                                "changed": status in ("line", "function")})
        except (OSError, subprocess.SubprocessError, ValueError):
            notes.append(f"{language} 读取版本或调用分析失败，{dependency}。结果不完整。")
    results.sort(key=lambda r: (r["file"], r["line"], r["change"], r["callee"]))
    return results, notes
