"""Intents in the graph: the graph router picks what intent.classify picks, opens a page view, and asks back when a slot is missing."""

import json
import shutil
from pathlib import Path

import pytest
from sovharness import intent as I
from sovharness import intent_graph as G

B = Path(__file__).resolve().parents[1] / "bench"


@pytest.fixture(scope="module")
def igconn(db, tmp_path_factory):
    from sovctx.db import open_store

    p = tmp_path_factory.mktemp("ig") / "s.rl"
    shutil.copy(db, p)
    with open_store(p) as c:
        G._CACHE.clear()
        yield c, G.install(c)


def questions():
    qs = []
    for f in ("intent_questions.json", "intent_questions_heldout.json", "intent_questions_blind2.json"):
        qs += [x.get("q") or x.get("question") for x in json.loads((B / f).read_text())]
    return qs


def test_install_links_everything(igconn):
    c, n = igconn
    assert (
        n["intents"] == len(I.CATALOGUE)
        and n["rules"] == len(G.RULES)
        and n["helpers"] == len(G.WIRING)
        and n["concepts"] > 0
    )


def test_graph_router_matches_classify_on_every_question(igconn):
    c, _ = igconn
    r = G.Router(c)
    assert r.c.source == "graph"
    diffs = [(q, I.classify(c, q).intent, r.route(q)["intent"]) for q in questions()]
    assert [d for d in diffs if d[1] != d[2]] == []


def test_route_opens_view_and_helper(igconn):
    c, _ = igconn
    o = G.Router(c).route("Is C.R.S. 39-1-107 still good law?")
    assert (
        o["intent"] == "good_law"
        and o["hash"] == "#why"
        and o["helper"]["title"]
        and o["plan_query"] == "query:intent:good_law"
    )


def test_missing_slot_asks_back(igconn):
    c, _ = igconn
    o = G.Router(c).route("is this still good law?")
    assert o["intent"] == "unclear" and o["leaning"] == "good_law" and o["ask"]


def test_rule_evaluation_is_fast(igconn):
    c, _ = igconn
    r = G.Router(c)
    ms = sorted(r.route(q)["ms"]["route"] for q in questions())
    assert ms[int(len(ms) * 0.95)] < 1.0  # p95 under 1 ms for the decision list (extraction is timed separately)


def test_catalogue_fallback_before_install(db):
    from sovctx.db import open_store

    G._CACHE.clear()
    with open_store(db) as c:
        r = G.Router(c)
        assert r.c.source == "catalogue" and r.route("Is C.R.S. 39-1-107 still good law?")["intent"] == "good_law"
    G._CACHE.clear()


def test_page_router_matches_python(igconn, tmp_path):
    """explorer/intent_router.js, fed the same slots, picks the same intent on every question."""
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("node not installed")
    c, _ = igconn
    rows = []
    for q in questions():
        n = I.normalize(q)
        s, _c = I.extract(c, n)
        rows.append(
            {
                "q": n,
                "slots": {k: bool(s.get(k)) for k in ("statute", "opinion", "date", "state")},
                "py": G.Router(c).route(q)["intent"],
            }
        )
    root = Path(__file__).resolve().parents[2]
    data = tmp_path / "rows.json"
    data.write_text(json.dumps(rows))
    js = (
        f"const {{makeIntentRouter}}=require({str(root / 'explorer' / 'intent_router.js')!r});"
        f"const R=makeIntentRouter(require({str(root / 'ontology' / 'intents.json')!r}));"
        f"const rows=require({str(data)!r});let bad=0;"
        "for(const r of rows){const sl={};for(const k in r.slots)if(r.slots[k])sl[k]='x';if(R.route(r.q,sl).intent!==r.py)bad++}"
        "console.log(bad)"
    )
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "0"


def test_intents_json_is_current():
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    r = subprocess.run(
        [sys.executable, str(root / "tools" / "gen_intents.py"), "--check"], capture_output=True, text=True
    )
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("q", ["What rests on C.R.S. 5-12-102?", "what rests on C.R.S. 5-12-102"])
def test_what_rests_on_a_statute_routes_to_dependents(igconn, q):
    c, _ = igconn
    assert G.Router(c).route(q)["intent"] == "blast_radius"
