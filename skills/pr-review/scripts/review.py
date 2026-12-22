"""Build a review locally, export a validated report or emit the offline shell."""
from __future__ import annotations

import argparse
import json
import os
import sys
import subprocess
from pathlib import Path

# The installed skill is the source of helpers, never the reviewed checkout.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from validate_review import assemble, validate

ASSETS = HERE.parent / "assets"


def shell(data=None):
    css = (ASSETS / "viewer.css").read_text(encoding="utf-8")
    js = (ASSETS / "viewer.js").read_text(encoding="utf-8")
    # Inline upstream libraries and their license texts. There is no CDN dependency.
    scripts = []
    for name, file in (("cytoscape", "cytoscape-3.33.4.min.js"),
                       ("dagre", "dagre-0.8.5.min.js"),
                       ("cytoscape-dagre", "cytoscape-dagre-2.5.0.js")):
        vendor = ASSETS / "vendor"
        license_text = (vendor / f"LICENSE-{name}.txt").read_text(encoding="utf-8")
        source = (vendor / file).read_text(encoding="utf-8").replace("</", "<\\/")
        scripts.append(f"<script>/*\n{license_text}\n*/\n{source}</script>")
    init = "<!--MCP_BRIDGE-->"
    if data is not None:
        payload = json.dumps(data, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
        init = f'<script>window.renderReview({payload})</script>'
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>PR Visual</title>
<style>{css}</style></head>
<body><div id="app"></div>{''.join(scripts)}<script>{js}</script>{init}</body></html>"""


def read(path):
    if path == "-":
        return json.load(sys.stdin)
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def save(path, value):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        f.write(value)
    print(path.absolute())


def add_callers(data, repo):
    from collect_diff import local
    from impact import analyze

    rev = data["revision"]
    untracked = rev.get("include_untracked", False)

    def verify():
        if rev.get("worktree") and local(repo, include_untracked=untracked)["snapshot_id"] != data["snapshot_id"]:
            raise ValueError("working tree changed or wrong source directory, collect again")

    verify()
    version = "WORKTREE" if rev.get("worktree") else rev["head"]
    calls, notes = analyze(repo, version, data["changes"], include_untracked=untracked)
    verify()
    data.update(impact=calls, impact_notes=notes)
    validate(data)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("shell")
    export = commands.add_parser("export")
    export.add_argument("--input", required=True)
    render = commands.add_parser("render")
    render.add_argument("--input", required=True)
    render.add_argument("--output", type=Path, required=True)
    build = commands.add_parser("build")
    build.add_argument("--snapshot", required=True)
    build.add_argument("--analysis", required=True)
    build.add_argument("--output", type=Path, required=True, help="New .json report path. HTML goes alongside it.")
    build.add_argument("--impact-repo", type=Path, help="Analyze direct callers in this local repository root")
    build.add_argument("--previous", type=Path, help="Compare to a previous validated report from the same source")
    opts = cli.parse_args()
    os.umask(0o077)
    try:
        if opts.action == "shell":
            print(shell())
        elif opts.action == "build":
            if opts.output.suffix != ".json" or opts.output.with_suffix(".html").exists():
                cli.error("choose a new .json path and leave the matching .html free")
            data = assemble(read(opts.snapshot), read(opts.analysis))
            if opts.impact_repo:
                add_callers(data, opts.impact_repo)
            if opts.previous:
                from incremental import compare
                data["incremental"] = compare(validate(read(opts.previous)), data)
                validate(data)
            html = shell(data)
            save(opts.output, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
            save(opts.output.with_suffix(".html"), html)
        else:
            data = validate(read(opts.input))
            if opts.action == "export":
                print(json.dumps(data, ensure_ascii=False, allow_nan=False))
            else:
                save(opts.output, shell(data))
    except (subprocess.CalledProcessError, ValueError, TypeError, KeyError, OSError, AttributeError) as exc:
        cli.error(f"report rejected: {exc}")


if __name__ == "__main__":
    main()
