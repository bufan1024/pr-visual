"""Carry forward behavior descriptions as review candidates, never verification claims."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from incremental import _source
from validate_review import validate, inventory


def candidates(previous, current):
    validate(previous)
    _, positions = inventory({**current, 'original_title': current['title']})
    if _source(previous) != _source(current):
        raise ValueError("different PR or local review scope")
    prior = {f["path"]: f for f in previous["files"]}
    # Use exact files, including coordinates. A rebased anchor must be rechecked.
    stable = {f["path"] for f in current["files"]
              if not f.get("unavailable") and f == prior.get(f["path"])}
    draft, revisit = [], []
    for change in previous["changes"]:
        if change.get("source_refs") or not all(
                a["file"] in stable and (a["file"], a["side"], a["line"]) in positions
                for a in change["anchors"]):
            revisit.append(change["id"])
            continue
        draft.append({k: change[k] for k in ("id", "module", "title", "before", "after", "anchors")})
    return dict(snapshot_id=current["snapshot_id"], previous_snapshot=previous["snapshot_id"],
                candidate_changes=draft, revisit=revisit,
                recheck_findings=[f["id"] for f in previous["findings"] if f["origin"] != "dismissed"],
                note="仅供复核。先检查调用方、跨模块契约和验收条件，再决定是否沿用。所有问题和验证记录必须重新核实。")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--snapshot", type=Path, required=True)
    cli.add_argument("--previous", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    opts = cli.parse_args()
    os.umask(0o077)
    try:
        result = candidates(json.loads(opts.previous.read_text(encoding="utf8")),
                            json.loads(opts.snapshot.read_text(encoding="utf8")))
        with opts.output.open("x", encoding="utf8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        cli.error(str(exc))
