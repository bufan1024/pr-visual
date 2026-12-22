"""The plugin manifest, MCP app, server and cache key must move together."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackageTest(unittest.TestCase):
    def test_same_version_and_fresh_resource_uri(self):
        version = json.loads((ROOT / "plugin.json").read_text())["version"]
        mcp = ROOT / "mcp"
        self.assertEqual(version, json.loads((mcp / "package.json").read_text())["version"])
        lock = json.loads((mcp / "package-lock.json").read_text())
        self.assertEqual([lock["version"], lock["packages"][""]["version"]], [version, version])
        for file in ["server.mjs", "app.mjs"]:
            self.assertIn(f"version: '{version}'", (mcp / file).read_text())
        self.assertIn("review-v" + version.replace(".", "-") + "-", (mcp / "server.mjs").read_text())
