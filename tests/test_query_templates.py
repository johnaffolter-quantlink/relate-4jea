"""Query templates: typed slots, the guard on every path, templates in the graph, agent-led fill, form JSON."""

import json
import shutil
from pathlib import Path

import pytest
import relate

from sovctx import queries as q
from sovctx import templates as T

STORE = Path(__file__).resolve().parents[1] / "store" / "sovctx.rl"


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("tpl") / "t.rl"
    shutil.copyfile(STORE, db)
    c = relate.connect(str(db))
    yield c
    c.close()


def test_every_template_example_runs_and_returns_rows(conn):
    bad = [r for r in T.selftest(conn) if not r["ok"]]
    assert bad == [] and len(T.TEMPLATES) >= 10


def test_templates_cover_the_cookbook_patterns():
    ids = set(T.BY_ID)
    assert {"latest-events", "events-since", "amendment-chain", "rests-on", "idf-seed-hops", "shortest-path"} <= ids
    cypher = " ".join(t.cypher for t in T.TEMPLATES)
    assert "ANY SHORTEST" in cypher and "((x)-[:NEXT]->(y)){2,{{steps}}}" in cypher and "date($since)" in cypher


def test_slot_validation(conn):
    with pytest.raises(T.SlotError, match="outside 1..100"):
        T.run_template(conn, "latest-events", {"n": 5000})
    with pytest.raises(T.SlotError, match="not YYYY-MM-DD"):
        T.run_template(conn, "events-since", {"since": "last week"})
    with pytest.raises(T.SlotError, match="not one of"):
        T.run_template(conn, "latest-events", {"domain": "weather"})
    with pytest.raises(T.SlotError, match="unknown slot"):
        T.run_template(conn, "latest-events", {"n": 3, "evil": "x"})
    with pytest.raises(T.SlotError, match="required"):
        T.run_template(conn, "events-since", {})
    with pytest.raises(T.SlotError, match="no Statute with id"):
        T.run_template(conn, "rests-on", {"id": "statute:Nope 1"})


def test_values_are_bound_never_spliced(conn):
    out = T.run_template(conn, "events-since", {"since": "2020-01-01", "domain": "law", "n": 3})
    assert "2020-01-01" not in out["cypher"] and out["params"]["since"] == "2020-01-01" and len(out["rows"]) == 3
    assert "{{" not in out["cypher"]


def test_idf_seed_picks_the_rarest_word(conn):
    assert T.idf_seed(conn, "Tax Code 151") == "151"
    assert T.idf_seed(conn, "zzzzqqq") is None


def test_adhoc_runs_only_grounded_cypher(conn):
    ok = T.adhoc(conn, "MATCH (s:Statute) RETURN count(s) AS n")
    assert ok["ran"] and ok["rows"][0]["n"] > 1000
    bad = T.adhoc(conn, "MATCH (p:Person) RETURN p.name")
    assert not bad["ran"] and bad["report"]["errors"][0]["code"] == "UNKNOWN_LABEL"
    dry = T.adhoc(conn, "MATCH (s:Statute) RETURN s.id LIMIT 1", run=False)
    assert dry["report"]["ok"] and not dry["ran"]


def test_templates_live_in_the_graph(conn):
    r = T.load_templates(conn)
    assert r["templates"] == len(T.TEMPLATES) and r["touches_edges"] > 20
    assert T.load_templates(conn) == r  # idempotent
    assert {x["id"] for x in T.templates_touching(conn, "NEXT")} == {"qt:amendment-chain"}
    assert "qt:rests-on" in {x["id"] for x in T.templates_touching(conn, "Statute")}
    assert q.cypher(conn, "MATCH (x:QueryTemplate) RETURN count(x) AS n")["rows"][0]["n"] == len(T.TEMPLATES)


def test_agent_led_fills_slots_from_the_question(conn):
    r = T.ask(conn, "which amendments happened since 2021-06-01 in law?")
    assert r["status"] == "ok" and r["template"] == "events-since" and r["params"]["since"] == "2021-06-01"
    r = T.ask(conn, "what rests on Tex. Tax Code 151.051?")
    assert (
        r["status"] == "ok" and r["template"] == "rests-on" and r["params"]["id"] == "statute:Tex. Tax Code § 151.051"
    )
    need = T.ask(conn, "show amendments since a while ago")
    assert need["status"] == "needs-slots" and need["missing"] == ["since"]
    assert T.ask(conn, "xyzzy plugh")["status"] == "no-template"


def test_agent_led_saves_back_as_a_query_node(conn):
    pytest.importorskip("sovharness")
    r = T.ask(conn, "latest 3 amendments", agent="tester", save=True)
    assert r["status"] == "ok" and r["memory"]["saved"]
    rows = q.cypher(conn, "MATCH (x:Query {kind: 'template'}) RETURN x.intent AS intent")["rows"]
    assert {"intent": "template:latest-events"} in rows


def test_ui_json_describes_every_slot():
    d = T.to_json()
    assert d["version"] == 1 and len(d["templates"]) == len(T.TEMPLATES)
    json.dumps(d)
    for t in d["templates"]:
        assert t["slots"] and all({"name", "type", "widget"} <= set(s) for s in t["slots"])
        assert t["example"] and t["cookbook"] and t["cypher"]
    sp = next(t for t in d["templates"] if t["id"] == "shortest-path")
    assert any(s["type"] == "enum" and "Statute" in s["values"] for s in sp["slots"])


def test_mcp_tools_list_run_and_ask(conn):
    assert {"sovctx_templates", "sovctx_template_run", "sovctx_template_ask"} <= set(T.MCP_TOOLS)
    assert len(T.lookup(conn, "sovctx_templates", {})()["templates"]) == len(T.TEMPLATES)
    assert T.lookup(conn, "sovctx_templates", {"id": "rests-on"})()["id"] == "rests-on"
    out = T.lookup(conn, "sovctx_template_run", {"id": "latest-events", "values": {"n": 2}})()
    assert len(out["rows"]) == 2
    assert T.lookup(conn, "sovctx_template_ask", {"question": "latest 2 amendments"})()["status"] == "ok"
    assert T.lookup(conn, "sovctx_cypher", {}) is None
    with pytest.raises(KeyError):
        T.lookup(conn, "sovctx_template_run", {})
