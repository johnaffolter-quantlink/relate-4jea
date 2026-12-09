import json
import shutil
import subprocess
from pathlib import Path

import pytest

from plugins.validate import validate

ROOT = Path(__file__).resolve().parent.parent
P = ROOT / "plugins"


def test_manifests_valid():
    assert validate(P, ROOT / "ontology" / "ui-catalog.json") == []


def test_covers_every_view_and_lens():
    ids = {f.stem for f in (P / "manifests").glob("*.json")}
    want = {
        "guide",
        "view.canvas",
        "view.overview",
        "view.review",
        "view.ask",
        "view.explore",
        "view.lab",
        "lens.law",
        "lens.finance",
        "lens.health",
        "lens.clinical",
        "lens.agents",
    }
    assert want <= ids


def test_missing_disclaimer_fails(tmp_path):
    shutil.copytree(P, tmp_path / "p", ignore=shutil.ignore_patterns("extension"))
    f = tmp_path / "p" / "manifests" / "lens.law.json"
    m = json.loads(f.read_text())
    m["disclaimer"] = []
    f.write_text(json.dumps(m))
    assert any("disclaimer" in e for e in validate(tmp_path / "p"))


def test_extension_manifest_is_minimal():
    m = json.loads((P / "extension" / "manifest.json").read_text())
    assert m["manifest_version"] == 3 and m["permissions"] == ["sidePanel"]
    assert "host_permissions" not in m and "content_scripts" not in m
    assert "http" not in m["content_security_policy"]["extension_pages"]


def test_build_extension(tmp_path):
    if not (ROOT / "explorer" / "standalone.html").exists():
        pytest.skip("no standalone")
    subprocess.run(["sh", str(P / "build_extension.sh"), str(tmp_path / "x"), "law"], check=True, cwd=ROOT)
    assert (tmp_path / "x" / "manifest.json").exists() and (tmp_path / "x" / "app.html").exists()
    assert json.loads((tmp_path / "x" / "packs" / "all.json").read_text())["id"] == "law"


def test_every_template_id_has_a_described_part():
    import re

    t = ROOT / "explorer" / "wasm_template.html"
    if not t.exists():
        pytest.skip("no template")
    parts = json.loads((P / "parts.json").read_text())
    have = {x["id"] for x in parts["global"]} | {x["id"] for v in parts["pages"].values() for x in v}
    sources = [t, ROOT / "explorer" / "door.js", ROOT / "explorer" / "question.js"]
    ids = {value for source in sources for value in re.findall(r'\bid="([a-z][\w-]*)"', source.read_text())}
    ids = {i for i in ids if not i.startswith("ch-")}  # Chat is server-only
    assert sorted(ids - have) == []


def test_parts_have_plain_text_and_known_type():
    parts = json.loads((P / "parts.json").read_text())
    ok = {"button", "input", "select", "slider", "toggle", "setting", "slot", "component", "layer"}
    for k, v in parts["pages"].items():
        for x in v:
            assert x["type"] in ok and x["what"].strip() and x["label"].strip(), (k, x)


def test_manifest_parts_match_parts_json():
    parts = json.loads((P / "parts.json").read_text())["pages"]
    for f in (P / "manifests").glob("*.json"):
        m = json.loads(f.read_text())
        if m["id"] in parts:
            assert m["parts"] == parts[m["id"]], m["id"]
