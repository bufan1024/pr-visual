"""Build a review locally, export a validated report or emit the offline shell."""
from __future__ import annotations

import argparse
import base64
from itertools import groupby
import json
import os
import re
import sys
import time
import subprocess
from pathlib import Path

# The installed skill is the source of helpers, never the reviewed checkout.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from validate_review import assemble, inventory, validate

ASSETS = HERE.parent / "assets"
MCP_LIMIT = 16 * 1024 * 1024  # mcp/reports.mjs


def asset_uri(path, mime):
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def shell(data=None, *, report_id=None, inline=False):
    vendor = ASSETS / "vendor"
    css = (ASSETS / "viewer.css").read_text(encoding="utf-8")
    if inline:
        # The chat frame sizes itself to its contents. Adjust trusted styles
        # only, never viewport units in captured code or Markdown.
        height = 740
        css = re.sub(r"(\d+)vh\b", lambda m: f"{round(int(m[1]) * height / 100)}px", css)
        css += f"\n.mcp-inline #app {{ max-height:{height}px }}\n"

    # Embed only bundled assets, after the viewport rewrite so it cannot corrupt base64.
    icon = asset_uri(ASSETS / "pr-visual.svg", "image/svg+xml")
    icon_dark = asset_uri(ASSETS / "pr-visual-dark.svg", "image/svg+xml")
    css = css.replace('url("pr-visual.svg")', f'url("{icon}")')
    css = css.replace('url("pr-visual-dark.svg")', f'url("{icon_dark}")')
    for name in ("fonts", "lucide"):
        notice = (vendor / f"LICENSE-{name}.txt").read_text(encoding="utf-8")
        css += f"\n/*\n{notice}\n*/\n"
    for family, weight, file in (("News", "250 800", "newsreader-latin-standard-normal.woff2"),
                                 ("Sans", "100 900", "dm-sans-latin-wght-normal.woff2"),
                                 ("Type", "400", "ibm-plex-mono-latin-400-normal.woff2")):
        uri = asset_uri(vendor / file, "font/woff2")
        css += (f"@font-face {{ font-family:{family}; font-weight:{weight}; font-display:swap; "
                f'src:url("{uri}") format("woff2") }}\n')

    js = "\n".join((ASSETS / name).read_text(encoding="utf-8")
                   for name in ("follow-up.cjs", "viewer.js"))
    # Inline upstream libraries and their license texts. There is no CDN dependency.
    verdict = (ASSETS / "verdict.cjs").read_text(encoding="utf-8")
    scripts = [f"<script>{verdict}</script>"]
    for name, file in (("marked", "marked-18.4.4.umd.js"),
                       ("cytoscape", "cytoscape-3.33.4.min.js"),
                       ("dagre", "dagre-0.8.5.min.js")):
        license_text = (vendor / f"LICENSE-{name}.txt").read_text(encoding="utf-8")
        source = (vendor / file).read_text(encoding="utf-8")
        # Escaping every </ would also rewrite the closing delimiter in JS regexes like /^</.
        source = re.sub(r"</(?=script\b)", r"<\\/", source, flags=re.I)
        scripts.append(f"<script>/*\n{license_text}\n*/\n{source}\n</script>")
    init = "<!--MCP_BRIDGE-->"
    if data is not None:
        payload = json.dumps(data, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
        if report_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", report_id):
            raise ValueError("invalid report ID")
        registration = f", {json.dumps(report_id)}" if report_id else ""
        init = f'<script>window.renderReview({payload}{registration})</script>'
    layout = ' class="mcp-inline"' if inline else ""
    return f"""<!doctype html>
<html lang="zh-CN"{layout}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>PR Visual</title>
<link rel="icon" type="image/svg+xml" href="{icon}">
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
    calls, notes = analyze(repo, version, data["changes"], diff_files=data["files"],
                           include_untracked=untracked)
    # A paired before/after anchor already has a head target. Scan old-only
    # targets at the merge base without treating their callers as head facts.
    removed = []
    for change in data["changes"]:
        paired = {a["file"] for a in change["anchors"] if a["side"] == "new"}
        old = [a for a in change["anchors"] if a["side"] == "old" and a["file"] not in paired]
        if old:
            removed.append(dict(id=change["id"], anchors=old))
    if removed:
        earlier, limits = analyze(repo, rev["merge_base"], removed, side="old", diff_files=data["files"])
        calls.extend(earlier)
        notes.extend("改动前 · " + note for note in limits)
    verify()
    data.update(impact=calls, impact_notes=notes)


def preview_callers(snap, repo):
    """Find candidates before the agent has picked any evidence anchors."""
    from impact import SUPPORTED_SUFFIXES

    inventory({**snap, "original_title": snap["title"]})
    targets, skipped = [], []
    for file in snap["files"]:
        if file.get("unavailable") or not any(p.endswith(SUPPORTED_SUFFIXES)
                                               for p in (file["path"], file["old_path"])):
            skipped.append(file["path"])
            continue
        blocks = {"old": [], "new": []}
        for edited, rows in groupby(file["rows"], lambda r: r["kind"] in ("add", "del")):
            if not edited:
                continue
            block = list(rows)
            side = "new" if any(r["new"] is not None for r in block) else "old"
            lines = [r[side] for r in block if r[side] is not None]
            blocks[side].append(dict(file=file["path"], side=side, line=lines[0], end_line=lines[-1]))
        if not any(blocks.values()):
            skipped.append(file["path"])
        for anchors in blocks.values():
            if anchors:
                targets.append(dict(id=file["path"], anchors=anchors))
    data = {**snap, "changes": targets}
    add_callers(data, repo)
    old_paths = {f["path"]: f["old_path"] for f in snap["files"]}
    for call in data["impact"]:
        path = call.pop("change")
        call["target_file"] = old_paths[path] if call["side"] == "old" else path
    return dict(snapshot_id=snap["snapshot_id"], calls=data["impact"], notes=data["impact_notes"], skipped=skipped)


def save_report(output, data):
    if output.suffix != ".json" or output.with_suffix(".html").exists():
        raise ValueError("choose a new .json path and leave the matching .html free")
    html = shell(validate(data))
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if len(payload.encode()) > MCP_LIMIT:
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        size = len(payload.encode())
        if size > MCP_LIMIT:
            print(f"报告为 {size:,} 字节，超过 MCP 的 16 MiB 限制。请打开下方离线 HTML。", file=sys.stderr)
    save(output, payload)
    save(output.with_suffix(".html"), html)


def supplement(data, note):
    if note["snapshot_id"] != data["snapshot_id"]:
        raise ValueError("stale selection")
    if set(note) != {"snapshot_id", "finding_id", "evidence"}:
        raise ValueError("only additional evidence is accepted")
    for finding in data["findings"]:
        if finding["id"] == note["finding_id"]:
            entry = note["evidence"].strip()
            if not entry or entry in finding["evidence"]:
                raise ValueError("expected new evidence")
            finding["evidence"].append(entry)
            return data
    raise ValueError("unknown finding")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("shell")
    export = commands.add_parser("export")
    export.add_argument("--input", required=True)
    render = commands.add_parser("render")
    render.add_argument("--input", required=True)
    render.add_argument("--output", type=Path, required=True)
    render.add_argument("--inline", action="store_true", help="Make a compact copy for in-chat HTML rendering")
    render.add_argument("--report-id", help="Verified MCP report ID for follow-up references")
    impact = commands.add_parser("impact", help="Find direct callers before writing the analysis")
    impact.add_argument("--snapshot", required=True)
    impact.add_argument("--impact-repo", type=Path, required=True)
    impact.add_argument("--output", type=Path, required=True)
    build = commands.add_parser("build")
    build.add_argument("--snapshot", required=True)
    build.add_argument("--analysis", required=True)
    build.add_argument("--output", type=Path, required=True, help="New .json report path. HTML goes alongside it.")
    build.add_argument("--impact-repo", type=Path, help="Analyze direct callers in this local repository root")
    build.add_argument("--previous", type=Path, help="Compare to a previous validated report from the same source")
    extra = commands.add_parser("supplement", help="Attach follow-up evidence in a new copy")
    extra.add_argument("--input", required=True)
    extra.add_argument("--note", required=True, help="JSON file or - to read from stdin")
    extra.add_argument("--output", type=Path, required=True)
    opts = cli.parse_args()
    os.umask(0o077)
    try:
        if opts.action == "shell":
            print(shell())
        elif opts.action == "impact":
            result = preview_callers(read(opts.snapshot), opts.impact_repo)
            save(opts.output, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        elif opts.action == "build":
            started = time.monotonic()
            data = assemble(read(opts.snapshot), read(opts.analysis), source_repo=opts.impact_repo)
            if opts.impact_repo:
                add_callers(data, opts.impact_repo)
            if opts.previous:
                from incremental import compare
                data["incremental"] = compare(validate(read(opts.previous)), data, repo=opts.impact_repo)
            data["build_seconds"] = round(time.monotonic() - started, 4)
            save_report(opts.output, data)
        elif opts.action == "supplement":
            save_report(opts.output, supplement(validate(read(opts.input)), read(opts.note)))
        else:
            data = validate(read(opts.input))
            if opts.action == "export":
                print(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
            else:
                save(opts.output, shell(data, inline=opts.inline, report_id=opts.report_id))
    except (subprocess.CalledProcessError, ValueError, TypeError, KeyError, OSError, AttributeError) as exc:
        cli.error(f"report rejected: {exc}")


if __name__ == "__main__":
    main()
