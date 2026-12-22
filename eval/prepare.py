"""Reconstruct one review input from local commit objects without loading labels."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skills/pr-review/scripts"))
from collect_diff import snapshot, tracked
from impact import _environment, _git


def prepare(case, repo):
    base, head, start = (case[k] for k in ("base", "head", "merge_base"))
    if any(not re.fullmatch("[a-f0-9]{40}", sha) for sha in (base, head, start)):
        raise ValueError("expected immutable commit IDs")
    repo = repo.resolve()
    env = _environment(repo)
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    types = _git(repo, env, "cat-file", "--batch-check=%(objecttype)", data=f"{base}\n{head}\n".encode())
    if types != b"commit\ncommit\n":
        raise ValueError("missing local commit objects")
    if _git(repo, env, "merge-base", base, head).strip() != start.encode():
        raise ValueError("unexpected merge base or incomplete history")
    raw = _git(repo, env, "-c", "core.quotePath=false", "-c", "diff.suppressBlankEmpty=false",
               "diff", "--raw", "-z", "--patch", "--no-color", "--no-ext-diff", "--no-textconv",
               "--find-renames", "--unified=8", "--full-index", "--submodule=short",
               "--ignore-submodules=none", "--src-prefix=a/", "--dst-prefix=b/",
               "--output-indicator-new=+", "--output-indicator-old=-", "--output-indicator-context= ",
               start, head, "--")
    files = tracked(raw)
    if any(f.get("unavailable") for f in files):
        raise ValueError("incomplete patch for a text-only benchmark")
    revision = dict(repo=case["repo"], number=case["number"], base=base, head=head,
                    merge_base=start, worktree=False)
    return snapshot(revision, files, source_url=f'https://github.com/{case["repo"]}/pull/{case["number"]}')


def main():
    cases = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text(encoding="utf8"))}
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", choices=cases, required=True)
    cli.add_argument("--repo", type=Path, required=True, help="Local repository or bare Git directory")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    os.umask(0o077)
    try:
        data = prepare(cases[args.case], args.repo)
        with args.output.open("x", encoding="utf8") as out:
            json.dump(data, out, ensure_ascii=False)
        print(data["snapshot_id"], len(data["files"]), "files")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
