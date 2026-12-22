"""Read a single review snapshot. No checkout, hooks, index updates or external diff."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

# Isolated CLI mode excludes the script directory. Only load bundled helpers.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import pr_context

# Hunk parsing adapted from Visual Review (Stefan Schimanski, MIT).
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
MAX_PATCH = 2_000_000


def parse_rows(patch):
    """Preserve source positions even when code resembles +++ or --- file headers."""
    rows = []
    left = right = old = new = 0
    for line in patch.split("\n"):
        if line.startswith("@@"):
            match = HUNK.match(line)
            if left or right or not match:
                raise ValueError("incomplete or malformed hunk")
            old, left, new, right = (int(x) if x is not None else 1 for x in match.groups())
            rows.append(dict(kind="hunk", old=None, new=None, text=line))
        elif (left or right) and not line.startswith("\\"):
            kind = {"+": "add", "-": "del", " ": "context"}.get(line[:1])
            if not kind:
                raise ValueError("invalid diff row")
            rows.append(dict(kind=kind, old=old if kind != "add" else None,
                             new=new if kind != "del" else None, text=line[1:]))
            if kind != "add":
                old += 1
                left -= 1
            if kind != "del":
                new += 1
                right -= 1
            if min(left, right) < 0:
                raise ValueError("invalid hunk size")
        elif rows and line and not line.startswith("\\"):
            raise ValueError("unexpected diff content")
    if left or right:
        raise ValueError("truncated diff")
    return rows


def file_record(path, old_path, status, patch, *, counts=None, reason=None):
    rows = []
    if len(patch) > MAX_PATCH:
        reason = "补丁过长，逐文件查看原文"
    if not reason:
        try:
            rows = parse_rows(patch)
        except ValueError as err:
            reason = str(err)
    actual = (sum(r["kind"] == "add" for r in rows), sum(r["kind"] == "del" for r in rows))
    if not reason and counts is not None and actual != counts:
        reason = "补丁行数与文件清单不符"
    added, deleted = counts or actual
    result = dict(path=path, old_path=old_path, status=status, patch="" if reason else patch,
                  rows=[] if reason else rows, additions=added, deletions=deleted)
    if reason:
        result["unavailable"] = reason
        result["digest"] = hashlib.sha256(patch.encode()).hexdigest()
    return result


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-pager", "-c", "core.quotePath=false", "-c", "core.fsmonitor=false",
         "-c", "diff.suppressBlankEmpty=false", "-C", str(repo), *args],
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"},
    )


def resolve(repo, revision):
    return git(repo, "rev-parse", "--verify", "--end-of-options",
               revision + "^{commit}").decode().strip()


def tracked(raw):
    if not raw:
        return []
    # --raw -z supplies unambiguous filenames even with renames, spaces or newlines.
    paths, patches = raw.split(b"\0\0", 1)
    fields = iter(os.fsdecode(paths).split("\0"))
    records = []
    for header in fields:
        status = header.split()[-1][0]
        path = next(fields)
        if status == "U":
            raise ValueError("请先解决冲突后再生成审查快照")
        new_path = next(fields) if status in "RC" else path
        records.append((path, new_path, status))
    chunks = re.split(rb"(?m)(?=^diff --git )", patches)[1:]
    # A type change is one raw record but two patches (delete + create).
    if len(chunks) != sum(2 if code == "T" else 1 for _, _, code in records):
        raise ValueError("补丁与文件清单不一致，停止审查")
    files = []
    patches = iter(chunks)
    for old_path, path, code in records:
        raw_patch = next(patches)
        if code == "T":
            raw_patch += next(patches)
        patch = raw_patch.decode("utf-8", "replace")
        status = {"A": "added", "D": "deleted", "R": "renamed"}.get(code, "modified")
        reason = None
        if code == "T":
            reason = "文件类型变化，需分别核对旧文件与新文件"
        elif re.search(r"(?m)^Binary files ", patch):
            status, reason = "binary", "二进制变更"
        elif "\ufffd" in patch:
            reason = "文本编码不确定，请检查原文件"
        elif "\n@@" not in patch and status == "modified":
            status = "mode"
        files.append(file_record(path, old_path, status, patch, reason=reason))
    return files


def untracked(repo):
    for name in git(repo, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if not name:
            continue
        path = name.decode()
        target = repo / path
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PATCH:
            # No file read for skipped paths. Track metadata changes without following links.
            metadata = f"{info.st_mode}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"
            yield file_record(path, path, "untracked", metadata, reason="链接、目录或超大文件，仅读取元数据")
            continue
        with target.open("rb") as stream:
            contents = stream.read(info.st_size + 1)
        if len(contents) != info.st_size:
            raise ValueError("采集期间文件已变化，请重试")
        try:
            text = contents.decode()
        except UnicodeDecodeError:
            text = "\0"
        if "\0" in text:
            record = file_record(path, path, "binary", "", reason="非 UTF-8 文本或二进制文件")
            record["digest"] = hashlib.sha256(contents).hexdigest()
            yield record
            continue
        lines = text.removesuffix("\n").split("\n") if text else []
        patch = "@@ -0,0 +1,{} @@\n".format(len(lines)) + "".join("+"+s+"\n" for s in lines)
        if text and not text.endswith("\n"):
            patch += "\\ No newline at end of file\n"
        yield file_record(path, path, "untracked", patch)


def snapshot(revision, files, title="", source_url="", context=None):
    if not files:
        raise ValueError("没有可审查的变更")
    if len(set(f["path"] for f in files)) != len(files):
        raise ValueError("文件清单里有重复路径")
    data = dict(revision=revision, files=files, title=title, source_url=source_url)
    if context is not None:
        data["pr_context"] = context
    data["snapshot_id"] = hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return data


def local(repo, base=None, head="HEAD", include_untracked=False):
    repo = Path(git(repo, "rev-parse", "--show-toplevel").decode().rstrip("\n"))
    head_sha = resolve(repo, head)
    base_sha = resolve(repo, base) if base else head_sha
    start = git(repo, "merge-base", base_sha, head_sha).decode().strip()
    args = [start, head_sha] if base else [head_sha]
    # Diffing HEAD collapses a conflicted index entry into an ordinary modification.
    if not base and git(repo, "ls-files", "--unmerged", "-z"):
        raise ValueError("请先解决冲突后再生成审查快照")
    files = tracked(git(repo, "diff", "--raw", "-z", "--patch", "--no-color", "--no-ext-diff",
                        "--no-textconv", "--find-renames", "--unified=8", "--full-index",
                        "--submodule=short", "--ignore-submodules=none", "--src-prefix=a/", "--dst-prefix=b/",
                        "--output-indicator-new=+", "--output-indicator-old=-", "--output-indicator-context= ",
                        *args, "--"))
    if include_untracked:
        positions = {item["path"]: i for i, item in enumerate(files)}
        for entry in untracked(repo):
            path = entry["path"]
            if path in positions:
                # git rm --cached leaves the same path both deleted and untracked.
                fingerprint = entry.get("digest", entry["patch"])
                files[positions[path]] = file_record(path, path, "modified", fingerprint,
                                                     reason="索引删除与未跟踪文件同名，请分别核对")
            else:
                files.append(entry)
    return snapshot(dict(repo=repo.name, base=base_sha, head=head_sha, merge_base=start,
                         worktree=not bool(base), include_untracked=include_untracked,
                         repo_id=hashlib.sha256(os.fsencode(repo.resolve())).hexdigest()), files)



def api(endpoint, *, pages=False, optional=False):
    args = ["gh", "api", "--hostname", "github.com", endpoint]
    if pages:
        args.extend(["--paginate", "--slurp"])
    options = {"stderr": subprocess.DEVNULL, "timeout": 10} if optional else {}
    return json.loads(subprocess.check_output(args, **options))


def github(url):
    match = re.fullmatch(r"https://github\.com/([a-zA-Z0-9-]+/[\w.-]+)/pull/([1-9]\d*)(?:/(?:files|changes)?)?", url)
    if not match or match[1].split("/")[1] in {".", ".."}:
        raise ValueError("需要 github.com 上的完整 PR 链接")
    repo, number = match.groups()
    endpoint = f"repos/{repo}/pulls/{number}"
    pr = api(endpoint)
    base, head = (pr[side]["sha"] for side in ("base", "head"))
    info = api(f"repos/{repo}/compare/{base}...{head}?per_page={pr_context.COMMIT_LIMIT}")
    files = []
    for page in api(endpoint + "/files?per_page=100", pages=True):
        for entry in page:
            path = entry["filename"]
            status = {"removed": "deleted", "changed": "modified"}.get(entry["status"], entry["status"])
            reason = None
            if not entry.get("patch") and not (status == "renamed" and not entry["changes"]):
                reason = "GitHub 未提供文本补丁，可能为二进制、权限变更或超大文件"
            files.append(file_record(path, entry.get("previous_filename", path), status,
                                     entry.get("patch") or "", reason=reason,
                                     counts=(entry["additions"], entry["deletions"])))
    context = pr_context.capture(pr, repo, info, api)
    current = api(endpoint)
    if ((base, head) != (current["base"]["sha"], current["head"]["sha"])
            or any(pr.get(k) != current.get(k) for k in ("title", "body"))):
        raise ValueError("读取期间 PR 已更新，请重试")
    if len(files) != pr["changed_files"]:
        raise ValueError("GitHub 文件清单不完整，请在本地使用 --base 对照固定提交")
    revision = dict(repo=repo, number=int(number), base=base, head=head,
                    merge_base=info["merge_base_commit"]["sha"], worktree=False)
    return snapshot(revision, files, pr_context.clean(pr["title"], 256),
                    f"https://github.com/{repo}/pull/{number}", context)



def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pr", help="GitHub pull request URL")
    mode.add_argument("--base", help="Review merge-base(base, head)..head")
    mode.add_argument("--worktree", action="store_true", help="Review staged and unstaged edits together")
    cli.add_argument("--head", default="HEAD")
    cli.add_argument("--include-untracked", action="store_true")
    cli.add_argument("--repo", type=Path, default=Path.cwd())
    cli.add_argument("--output", type=Path, required=True)
    opt = cli.parse_args()
    os.umask(0o077)
    if opt.include_untracked and not opt.worktree:
        cli.error("--include-untracked requires --worktree")
    if opt.head != "HEAD" and not opt.base:
        cli.error("--head requires --base")
    try:
        data = github(opt.pr) if opt.pr else local(opt.repo, opt.base, opt.head, opt.include_untracked)
        with opt.output.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
        print(data["snapshot_id"], len(data["files"]), "files")
    except (ValueError, OSError, subprocess.CalledProcessError) as err:
        cli.error(str(err))


if __name__ == "__main__":
    main()
