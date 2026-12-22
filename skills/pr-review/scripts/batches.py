"""Split a validated snapshot into bounded reading assignments, never partial verdicts."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_review import inventory


def module(path):
    parts = path.split("/")
    if len(parts) == 1:
        return "."
    return "/".join(parts[:2]) if len(parts) > 2 and parts[0] in {"packages", "apps", "services"} else parts[0]


def batches(snapshot, limit):
    """Keep each directory together where possible. Preserve source-side coordinates."""
    inventory({**snapshot, "original_title": snapshot["title"]})
    if limit < 1:
        raise ValueError("rows must be positive")
    current = None
    for f in sorted(snapshot["files"], key=lambda f: (module(f["path"]), f["path"])):
        group = module(f["path"])
        rows = f["rows"]
        for offset in range(0, max(1, len(rows)), limit):
            section = rows[offset:offset + limit]
            size = max(1, len(section))
            if current is None or current["module"] != group or current["size"] + size > limit:
                if current:
                    yield current
                current = dict(module=group, size=0, files=[])
            current["size"] += size
            current["files"].append(dict(path=f["path"], old_path=f["old_path"], status=f["status"],
                                         unavailable=f.get("unavailable"), offset=offset, total_rows=len(rows),
                                         rows=section))
    if current:
        yield current


def write_batches(snapshot, folder, limit):
    plan = dict(snapshot_id=snapshot["snapshot_id"], revision=snapshot["revision"], batches=[])
    for i, group in enumerate(batches(snapshot, limit), 1):
        if i == 1:
            folder.mkdir(parents=True, mode=0o700, exist_ok=False)
        name = f"batch-{i:04d}.json"
        plan["batches"].append(dict(file=name, module=group["module"],
                                    paths=[f["path"] for f in group["files"]]))
        with (folder / name).open("x", encoding="utf-8") as dst:
            json.dump(dict(snapshot_id=plan["snapshot_id"], **group), dst, ensure_ascii=False)
    with (folder / "manifest.json").open("x", encoding="utf-8") as dst:
        json.dump(plan, dst, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--snapshot", type=Path, required=True)
    cli.add_argument("--output-dir", type=Path, required=True)
    cli.add_argument("--rows", type=int, default=1200)
    opts = cli.parse_args()
    os.umask(0o077)
    try:
        snap = json.loads(opts.snapshot.read_text(encoding="utf-8"))
        write_batches(snap, opts.output_dir, opts.rows)
        print(opts.output_dir.absolute() / "manifest.json")
    except (OSError, ValueError, KeyError, TypeError) as error:
        cli.error(str(error))
