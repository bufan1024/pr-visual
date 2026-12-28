"""Install the committed PR Visual plugin and its local Codex MCP server together."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MARKET = "pr-visual-local"
PLUGIN = "pr-visual@" + MARKET


def output(*args):
    return subprocess.check_output(args, text=True, cwd=ROOT).strip()


def install_plugin(directory):
    subprocess.run(["codex", "plugin", "marketplace", "add", directory], check=True)
    installed = json.loads(output("codex", "plugin", "add", PLUGIN, "--json"))
    expected = json.loads((directory / "plugin.json").read_text())["version"]
    if installed["version"] != expected:
        raise ValueError("Codex loaded a different plugin version")
    cached = Path(installed["installedPath"])
    for path in (directory / "skills").rglob("*"):
        if path.is_file() and path.suffix != ".pyc":
            if path.read_bytes() != (cached / path.relative_to(directory)).read_bytes():
                raise ValueError(f"Plugin cache mismatch: {path.name}")


def configure(directory, reports):
    markets = json.loads(output("codex", "plugin", "marketplace", "list", "--json"))["marketplaces"]
    previous = next((Path(m["root"]) for m in markets if m["name"] == MARKET), None)
    if previous and previous != directory:
        manifest = previous / "plugin.json"
        if not manifest.is_file() or json.loads(manifest.read_text()).get("name") != "pr-visual":
            raise ValueError("Existing marketplace is not a PR Visual installation")
        subprocess.run(["codex", "plugin", "marketplace", "remove", MARKET], check=True)
    try:
        install_plugin(directory)
        subprocess.run(["codex", "mcp", "add", "pr-visual", "--", shutil.which("node"),
                        directory / "mcp/server.mjs", "--reports-dir", reports], check=True)
    except Exception:
        if previous and previous != directory:
            subprocess.run(["codex", "plugin", "marketplace", "remove", MARKET], check=False)
            install_plugin(previous)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home() / ".pr-visual")
    parser.add_argument("--reports-dir", type=Path)
    parser.add_argument("--prepare-only", action="store_true", help="Build and test without changing Codex settings")
    opt = parser.parse_args()
    os.umask(0o077)
    home = opt.home.resolve()
    reports = (opt.reports_dir or home / "reports").resolve()
    if reports in (Path(reports.anchor), Path.home(), ROOT, home) or reports in ROOT.parents:
        parser.error("choose a dedicated directory for reports")
    head = output("git", "rev-parse", "HEAD")
    version = json.loads(output("git", "show", head + ":plugin.json"))["version"]
    if len(version.split(".")) != 3 or not all(part.isdigit() for part in version.split(".")):
        parser.error("invalid plugin version")
    runtime = home / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    dest = runtime / (version + "-" + head[:7])
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=runtime) as tmp:
            stage = Path(tmp) / "plugin"
            stage.mkdir()
            archive = Path(tmp) / "plugin.tar"
            docs = output("git", "ls-tree", "--name-only", head, "--", "README.md", "INSTALL.md",
                          "docs", ".github/workflows/checks.yml").splitlines()
            subprocess.run(["git", "archive", "-o", archive, head, ".agents", "skills", "mcp",
                            "examples", "eval", "plugin.json", "LICENSE", "NOTICE.md", *docs], cwd=ROOT, check=True)
            subprocess.run(["tar", "-xf", archive, "-C", stage], check=True)
            subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=stage / "mcp", check=True)
            subprocess.run(["npm", "test"], cwd=stage / "mcp", check=True)
            stage.rename(dest)
    print(dest)
    if not opt.prepare_only:
        reports.mkdir(mode=0o700, parents=True, exist_ok=True)
        configure(dest, reports)


if __name__ == "__main__":
    main()
