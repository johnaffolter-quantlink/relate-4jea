"""Coordination (leases, collisions, plans, conflicts), json-render output, model cascade, local server guards."""

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import relate

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("SOVCTX_EMBED", "hash")
from sovctx import coord, decide, ingest, render, serve  # noqa: E402
from sovctx import queries as q
from sovctx import reason as R

STAT = "statute:Tex. Tax Code § 151.052"
OPIN = "opinion:cap:9488519"  # rests on STAT


@pytest.fixture(autouse=True)
def isolate_model_log(tmp_path, monkeypatch):
    monkeypatch.setattr(decide, "LOG", tmp_path / "model-calls.jsonl")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    p = tmp_path_factory.mktemp("db") / "a.rl"
    c = relate.connect(str(p))
    ingest.load(ingest.parse_corpus(ROOT / "corpus"), c)
    c.close()
    return p


@pytest.fixture()
def conn(db):
    c = relate.connect(str(db))
    yield c
    c.close()


def test_same_node_blocks_and_release_frees(conn):
    a = coord.claim(conn, "a1", STAT, "edit", "fix")
    assert a["granted"]
    b = coord.claim(conn, "a2", STAT, "review")
    assert not b["granted"] and b["collisions"][0]["relation"] == "same-node" and b["collisions"][0]["agent"] == "a1"
    coord.release(conn, a["lease"], "done")
    g = coord.claim(conn, "a2", STAT, "review")
    assert g["granted"]
    coord.release(conn, g["lease"])


def test_collision_found_through_graph_not_name(conn):
    l = coord.claim(conn, "e1", STAT, "edit")
    assert l["granted"]
    r = coord.claim(conn, "e2", OPIN, "review")  # opinion rests on the statute under edit
    assert (
        not r["granted"]
        and r["collisions"][0]["relation"] in ("depends-on", "depended-on-by")
        and r["collisions"][0]["hops"] == 1
    )
    coord.release(conn, l["lease"])


def test_two_reviews_of_related_nodes_only_warn(conn):
    l1 = coord.claim(conn, "r1", STAT, "review")
    l2 = coord.claim(conn, "r2", OPIN, "review")
    assert l1["granted"] and l2["granted"] and l2["warnings"]
    coord.release(conn, l1["lease"])
    coord.release(conn, l2["lease"])


def test_bad_kind_and_agent_rejected(conn):
    with pytest.raises(q.QueryError):
        coord.claim(conn, "x", STAT, "rm")
    with pytest.raises(q.QueryError):
        coord.claim(conn, " ", STAT)


def test_plan_units_are_disjoint_in_flagged_nodes(conn):
    p = coord.plan(conn, ["a", "b", "c"], "law")
    ds = R.derive(conn, "law")
    subj = {}
    for d in ds:
        subj.setdefault(d["support"], set()).add(d["subject"])
    owner = {}
    for agent, v in p["agents"].items():
        for u in v["units"]:
            for step in u["order"]:
                for s in subj[step["target"]]:
                    assert owner.setdefault(s, agent) == agent, f"{s} planned for two agents"
    assert p["units"] > 3 and p["merged_units"] >= 1


def test_plan_skips_held_roots(conn):
    first = coord.plan(conn, ["a"], "law")["agents"]["a"]["units"][0]["order"][0]["target"]
    l = coord.claim(conn, "holder", first, "edit")
    again = coord.plan(conn, ["a"], "law")
    assert again["skipped_held"] >= 1
    coord.release(conn, l["lease"])


def test_opposite_human_verdicts_are_disputed_and_stay_open(conn):
    R.review(conn, OPIN, "confirmed", "amendment on point", "alice")
    assert all(i["subject"] != OPIN for i in R.agenda(conn, "law", 10**6)["items"])
    R.review(conn, OPIN, "dismissed", "different subsection", "bob")
    assert coord.conflicts(conn)["disputed"] >= 1
    item = next(i for i in R.agenda(conn, "law", 10**6)["items"] if i["subject"] == OPIN)
    assert item["disputed"]


def test_render_specs_validate(conn):
    for kind, kw in (("brief", {}), ("why", {"id_": OPIN}), ("plan", {"agents": ["a", "b"]})):
        s = render.render(conn, kind, **kw)
        assert s["problems"] == [], (kind, s["problems"])
        assert s["elements"][s["root"]]["props"]["$flavour"] == "ql:doc"


def test_render_carries_refs_slots_bindings_and_relationships(conn):
    s = render.render(conn, "brief")
    props = [e["props"] for e in s["elements"].values()]
    assert any("ref" in p for p in props) and any(p.get("slot") == "evidence" for p in props)
    assert any(isinstance(p.get("rows"), dict) and "$state" in p["rows"] for p in props) and "rows" in s["state"]


def test_validator_catches_bad_nesting_and_cycles():
    spec = {
        "root": "a",
        "elements": {
            "a": {"type": "Stack", "props": {"$flavour": "ql:doc"}, "children": ["b"]},
            "b": {"type": "Text", "props": {"$flavour": "ql:paragraph"}, "children": ["a"]},
        },
        "state": {},
    }
    errs = render.validate(spec)
    assert any("not allowed" in e for e in errs) or any("leaf" in e for e in errs)


class Stub(BaseHTTPRequestHandler):
    reply = {"verdict": "confirmed", "confidence": 0.9, "reason": "amendment postdates the decision"}

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"choices": [{"message": {"content": "Sure: " + json.dumps(Stub.reply)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def llm():
    srv = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["SOVCTX_LLM_URL"] = f"http://127.0.0.1:{srv.server_port}/v1"
    os.environ["SOVCTX_LLM_MODEL"] = "stub-1b"
    yield srv
    srv.shutdown()


def weak_subject(conn):
    return next(d["subject"] for d in R.derive(conn, "law") if d["basis"] == "decision-data" and d["strength"] < 0.9)


def test_cascade_escalates_to_local_model_and_never_settles(conn, llm):
    s = weak_subject(conn)
    out = decide.decide(conn, s, stages=("rules", "openai"))
    assert out["proposal"]["stage"] == "openai" and out["proposal"]["model"] == "stub-1b" and out["stored"]
    item = next(i for i in R.agenda(conn, "law", 10**6)["items"] if i["subject"] == s)
    assert item["model_proposal"]["author"].startswith("model:openai")  # still open for a person


def test_low_confidence_or_garbage_becomes_needs_info(conn, llm):
    Stub.reply = {"verdict": "confirmed", "confidence": 0.3, "reason": "unsure"}
    s = [d["subject"] for d in R.derive(conn, "law") if d["basis"] == "decision-data"][1]
    out = decide.decide(conn, s, stages=("openai",), store=False)
    assert out["proposal"]["verdict"] == "needs-info"
    Stub.reply = {"verdict": "banana", "confidence": 1, "reason": "x"}
    out = decide.decide(conn, s, stages=("openai",), store=False)
    assert out["proposal"] is None and "error" in out["attempts"][0]
    Stub.reply = {"verdict": "confirmed", "confidence": 0.9, "reason": "amendment postdates the decision"}


def test_remote_endpoint_needs_explicit_allow(conn, monkeypatch):
    monkeypatch.setenv("SOVCTX_LLM_URL", "https://api.example.com/v1")
    with pytest.raises(q.QueryError):
        decide.decide(conn, weak_subject(conn), stages=("openai",), store=False)


def test_server_guards_and_routes(db):
    port = 18765
    srv = serve.ThreadingHTTPServer(("127.0.0.1", port), serve.make_handler(db, port))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{port}"
        assert json.load(urllib.request.urlopen(base + "/api/ping"))["writable"]
        assert json.load(urllib.request.urlopen(base + "/api/triage?limit=1"))["groups"]

        def post(path, body, headers=None, ctype="application/json"):
            r = urllib.request.Request(base + path, body, {"Content-Type": ctype, **(headers or {})})
            try:
                return urllib.request.urlopen(r).status
            except urllib.error.HTTPError as e:
                return e.code

        ok = json.dumps({"id": OPIN, "verdict": "needs-info", "reason": "web"}).encode()
        assert post("/api/review", ok) == 200
        assert post("/api/review", ok, {"Origin": "http://evil.example"}) == 403
        assert post("/api/review", ok, ctype="text/plain") == 415
        assert post("/api/nope", ok) == 404
        r = urllib.request.Request(base + "/api/ping", headers={"Host": "evil.example"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(r)
        assert e.value.code == 403
    finally:
        srv.shutdown()


def test_fork_delta_merge_roundtrip_and_disputes(db, tmp_path):
    from sovctx import fork

    f1, f2, shared = tmp_path / "f1.rl", tmp_path / "f2.rl", tmp_path / "s.rl"
    fork.fork(db, f1, "alice")
    fork.fork(db, f2, "bob")
    fork.fork(db, shared, "shared")
    with pytest.raises(q.QueryError):
        fork.fork(db, f1, "alice")  # forks are disposable, never reused
    for path, who, verdict in ((f1, "alice", "confirmed"), (f2, "bob", "dismissed")):
        c = relate.connect(str(path))
        R.review(c, OPIN, verdict, f"{who}'s reason", who)
        c.close()
    deltas = []
    for path in (f1, f2):
        c = relate.connect(str(path))
        deltas.append(fork.delta(c))
        c.close()
    for d in deltas:
        assert d and all(r["prov"]["fork"].startswith("fork:") for r in d)
        assert {r["label"] for r in d if r["kind"] == "node"} <= set(fork.WRITE_LABELS)  # decisions only, never facts
        assert any(r["kind"] == "edge" and r["type"] == "DISPOSES" and r["to"] == OPIN for r in d)
    c = relate.connect(str(shared))
    first = fork.merge(c, deltas[0])
    again = fork.merge(c, deltas[0])
    second = fork.merge(c, deltas[1])
    c.close()
    assert first["added"] >= 1 and again["added"] == 0 and again["already_present"] == first["added"]
    assert second["disputes"] >= 1 and not second["dangling_edges"]
    cy = fork.delta_cypher(deltas[0] + deltas[1])
    assert cy.count("MERGE (n:Disposition") == 2 and "forked_agent: 'alice'" in cy and "forked_agent: 'bob'" in cy


def test_sim_memory_tool_and_cli_surface():
    from sovctx import mcp_server

    for t in (
        "sovctx_claim",
        "sovctx_plan",
        "sovctx_render",
        "sovctx_decide",
        "sovctx_sim",
        "sovctx_triage",
        "sovctx_why",
    ):
        assert t in mcp_server.TOOLS


def test_import_aligns_flags_and_is_idempotent(tmp_path):
    import shutil
    from pathlib import Path

    import relate

    from sovctx import importer
    from sovctx import reason as R

    src = Path(__file__).resolve().parents[1]
    db = tmp_path / "s.rl"
    shutil.copy(src / "store" / "sovctx.rl", db)
    c = relate.connect(str(db))
    try:
        m = importer.load_mapping(src / "examples/import/decisions.mapping.yaml")
        dry = importer.plan(c, m)
        assert dry["new"] == 3 and len(dry["unmatched_citations"]) == 1
        assert not c.execute("MATCH (o:Opinion {id:'opinion:synthetic:d2'}) RETURN o.id").fetchall()
        importer.apply(c, m)
        again = importer.apply(c, m)
        assert again["matched_existing"] == 3
        n = c.execute("MATCH (:Opinion {id:'opinion:synthetic:d1'})-[r:RESTS_ON]->() RETURN count(r) AS n").fetchall()[
            0
        ]
        assert (n.data() if hasattr(n, "data") else n)["n"] == 2
        assert R.explain(c, "opinion:synthetic:d2")["verdict"] == "lost-footing"
    finally:
        c.close()


def test_mcp_schema_tool_and_annotations():
    from sovctx import mcp_server as M

    t = M.handle({"method": "tools/list", "id": 1}, None)["tools"]
    by = {x["name"]: x for x in t}
    assert "sovctx_schema" in by and by["sovctx_schema"]["annotations"]["readOnlyHint"] is True
    assert by["sovctx_review"]["annotations"]["readOnlyHint"] is False


def test_lease_blocks_shared_dependent_and_expires(tmp_path):
    import shutil
    from pathlib import Path

    import relate

    from sovctx import coord
    from sovctx import reason as R

    src = Path(__file__).resolve().parents[1]
    db = tmp_path / "s.rl"
    shutil.copy(src / "store" / "sovctx.rl", db)
    c = relate.connect(str(db))
    try:
        subj = {}
        for d in R.derive(c, "law"):
            subj.setdefault(d["subject"], set()).add(d["support"])
        a, b = next(sorted(v)[:2] for v in subj.values() if len(v) >= 2)
        assert coord.claim(c, "x", a, "edit")["granted"]
        r = coord.claim(c, "y", b, "edit")
        assert r["granted"] is False and r["collisions"][0]["relation"] == "shares-dependent"
        c.execute("MATCH (l:Lease {agent:'x'}) SET l.expires = '2000-01-01T00:00:00Z'")
        assert coord.claim(c, "y", b, "edit")["granted"]
    finally:
        c.close()


def test_forecast_is_bounded_and_backtest_beats_nothing_silly():
    from pathlib import Path

    import relate

    from sovctx import forecast as F

    c = relate.connect(str(Path(__file__).resolve().parents[1] / "store" / "sovctx.rl"), read_only=True)
    try:
        f = F.forecast(c, "statute:C.R.S. § 39-26-105", today="2026-12-08")
        assert 0 <= f["p_amended_within"]["probability"] <= 1 and f["would_flip"] <= f["dependents"]
        bt = F.backtest(c)
        assert bt["candidates"] > 100 and 0 <= bt["precision_at_k"] <= 1
    finally:
        c.close()


def test_pack_loads_real_retractions_and_flags_citers(tmp_path):
    import shutil
    from pathlib import Path

    import relate

    from sovctx import importer

    src = Path(__file__).resolve().parents[1]
    db = tmp_path / "s.rl"
    shutil.copy(src / "store" / "sovctx.rl", db)
    c = relate.connect(str(db))
    try:
        pk = src / "packs" / "health-retractions"
        assert importer.load_pack(c, pk)["applied"] is False
        importer.load_pack(c, pk, True, "health", "b.retracted = true AND r.cited_before_retraction = true")
        n = c.execute(
            "MATCH ()-[r:RESTS_ON {stale: true}]->(s:Study {retracted: true}) RETURN count(r) AS n"
        ).fetchall()[0]
        assert (n.data() if hasattr(n, "data") else n)["n"] > 100
    finally:
        c.close()
