import sys

import pytest
import relate
from sovharness import codemode as cm
from sovharness import graphapi


@pytest.mark.parametrize(
    "code,rule",
    [
        ("import os", "Import"),
        ("().__class__.__bases__", "__class__"),
        ("'{0.__class__}'.format(1)", ".format"),
        ("open('/etc/passwd').read()", "open"),
        ("getattr(g, '_c')", "getattr"),
        ("g._c", "_c"),
        ("__builtins__", "__builtins__"),
        ("class A: pass", "ClassDef"),
        ("try:\n    1\nexcept Exception:\n    2", "Try"),
    ],
)
def test_escapes_rejected_before_run(db, code, rule):
    out = cm.run(code, db)
    assert out["error"]["code"] == "validation_error" and out["error"]["exit_code"] == 6
    assert rule in out["error"]["message"]


def test_fanout_returns_envelope(db):
    out = cm.run("[{'s': t['root_cause'], 'n': len(g.dependents(t['root_cause']))} for t in g.triage('law', 3)]", db)
    assert out["columns"] == ["s", "n"] and out["columnTypes"] == ["STRING", "INTEGER"]
    assert len(out["rows"]) == 3 and out["truncated"] is False and out["notifications"] == []


def test_row_cap_reported(db):
    out = cm.run("[{'i': i} for i in range(250)]", db, max_rows=100)
    assert out["truncated"] and out["rowCap"] == {"kept": 100, "total": 250} and len(out["rows"]) == 100


def test_engine_open_is_read_only(db):
    c = relate.connect(str(db), read_only=True)
    try:
        with pytest.raises(relate.Error):
            c.execute("CREATE (:Probe {id: 'x'})")
    finally:
        c.close()


def test_cypher_write_rejected(db):
    out = cm.run("g.cypher(\"CREATE (:X {id: 'x'})\")", db)
    assert out["error"]["exit_code"] == 6


def test_timeout_object(db):
    out = cm.run("x = 0\nwhile True:\n    x += 1", db, timeout_s=1.5)
    assert out["error"]["code"] == "timeout" and out["error"]["exit_code"] == 7


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS resident-memory monitor")
def test_mac_memory_limit_stops_child(db, monkeypatch):
    monkeypatch.setattr(cm, "MEM_BYTES", 1024)
    out = cm.run("x = 0\nwhile True:\n    x += 1", db)
    assert out["error"]["kind"] == "resource" and "memory" in out["error"]["message"]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS resident-memory monitor")
def test_mac_memory_monitor_failure_stops_child(db, monkeypatch):
    def broken(*a, **kw):
        raise OSError("no memory reading")

    monkeypatch.setattr(cm.subprocess, "run", broken)
    out = cm.run("x = 0\nwhile True:\n    x += 1", db)
    assert out["error"]["kind"] == "resource" and "monitor failed" in out["error"]["message"]


def test_runtime_error_names_line(db):
    out = cm.run("a = g.agenda('law', 1)\na[0]['nope']", db)
    assert out["error"]["kind"] == "runtime" and out["error"]["line"] == 2


def test_bad_id_hint(db):
    out = cm.run("g.timeline('nonsense')", db)
    assert out["error"]["kind"] == "argument" and "citation" in out["error"]["hint"]


def test_api_progressive_disclosure():
    names = graphapi.search_api("")
    assert "timeline" in names["methods"] and "matches" not in names
    hit = graphapi.search_api("amend")
    assert any("g.timeline" in m for m in hit["matches"]) and len(hit["matches"]) < len(graphapi.METHODS)
