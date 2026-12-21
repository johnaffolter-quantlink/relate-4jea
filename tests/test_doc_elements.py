"""The doc-elements file is current and says what the files say (not a plausible guess)."""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = json.loads((ROOT / "ontology" / "doc-elements.json").read_text())
N = {n["id"]: n for n in D["nodes"]}


def test_file_is_current():
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools/gen_doc_elements.py"), "--check"], capture_output=True, text=True
    )
    assert r.returncode == 0, r.stdout


def test_every_element_points_at_a_real_file_with_the_right_hash():
    import hashlib

    for n in D["nodes"]:
        if n["kind"] == "openspec_change":
            assert (ROOT / n["path"]).is_dir()
            continue
        raw = (ROOT / n["path"]).read_bytes()
        assert n["sha"] == hashlib.sha256(raw).hexdigest()[:12], n["id"]


def test_requirements_and_scenarios_match_the_spec_text():
    n = 0
    for e in D["nodes"]:
        if e["kind"] != "openspec_spec":
            continue
        text = (ROOT / e["path"]).read_text()
        assert [r["name"] for r in e["requirements"]] == re.findall(r"^### Requirement:\s*(.*)$", text, re.M), e["id"]
        assert sum(len(r["scenarios"]) for r in e["requirements"]) == len(re.findall(r"^#### Scenario:", text, re.M)), (
            e["id"]
        )
        for r in e["requirements"]:
            for s in r["scenarios"]:
                assert s["when"] and s["then"], (e["id"], r["name"], s["name"])  # a scenario states both halves
        n += 1
    assert n >= 10


def test_edges_join_known_elements_and_every_spec_belongs_to_its_change():
    for ed in D["edges"]:
        assert ed["from"] in N and ed["to"] in N, ed
    parts = {(e["from"], e["to"]) for e in D["edges"] if e["type"] == "part_of"}
    for e in D["nodes"]:
        if e.get("change"):
            assert (e["id"], "change:" + e["change"]) in parts, e["id"]


def test_task_counts_match_the_checkboxes():
    for e in D["nodes"]:
        if e["kind"] == "openspec_tasks":
            text = (ROOT / e["path"]).read_text()
            assert e["tasks"] == {
                "done": len(re.findall(r"^\s*- \[x\]", text, re.M | re.I)),
                "total": len(re.findall(r"^\s*- \[[ x]\]", text, re.M | re.I)),
            }


def test_code_samples_and_missing_targets_are_not_links():
    assert not [d for d in D["dangling"] if d["link"] == "220"]  # `[[220]]` in docs/SERVE.md is a data sample
    for d in D["dangling"]:
        assert d["why"] in {"missing", "unknown", "ambiguous"}


def test_schema_files_are_elements_with_their_declared_parts():
    sc = [n for n in D["nodes"] if n["kind"] == "schema"]
    assert {"file:spec/ui/slots.yaml", "file:spec/shapes/ui-slots.ttl", "file:openapi/sovctx.openapi.json"} <= {
        n["id"] for n in sc
    }
    assert "sc:SlotFillShape" in N["file:spec/shapes/ui-slots.ttl"]["shapes"]
