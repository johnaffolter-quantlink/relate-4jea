"""The plugin registry: one core (the guided check and its graph), every other view, lens or tool an example."""

import json
import subprocess
import sys
from pathlib import Path

from plugins.validate import validate
from sovctx import plugins

ROOT = Path(__file__).resolve().parent.parent


def test_core_is_the_guided_check_and_its_graph():
    core = {m["id"] for m in plugins.load() if m["tier"] == "core"}
    assert core == {"view.ask", "view.door", "trace", "view.review", "lens.law", "tool.reliance"}


def test_core_lists_first_and_every_plugin_names_existing_code():
    ms = plugins.load()
    tiers = [m["tier"] for m in ms]
    assert tiers == sorted(tiers, key=lambda t: t != "core")
    for m in ms:
        assert m["code"], m["id"]
        for c in m["code"]:
            assert (ROOT / c).exists(), (m["id"], c)


def test_validator_rejects_missing_tier_and_missing_code(tmp_path):
    (tmp_path / "p" / "manifests").mkdir(parents=True)
    (tmp_path / "p" / "packs").mkdir()
    m = json.loads((ROOT / "plugins" / "manifests" / "lens.law.json").read_text())
    m.pop("tier")
    m["code"] = ["no/such/path.py"]
    (tmp_path / "p" / "manifests" / "lens.law.json").write_text(json.dumps(m))
    errs = validate(tmp_path / "p")
    assert any("tier" in e for e in errs) and any("code path missing" in e for e in errs)


def test_cli_prints_a_table_by_default_and_json_on_request():
    def run(*a):
        cmd = [sys.executable, "-m", "sovctx.cli", "plugins", *a]
        return subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, check=True).stdout

    assert run().splitlines()[0].startswith("tier")
    rows = json.loads(run("--mode", "json"))["rows"]
    assert rows[0]["tier"] == "core" and len(rows) == len(list((ROOT / "plugins" / "manifests").glob("*.json")))
