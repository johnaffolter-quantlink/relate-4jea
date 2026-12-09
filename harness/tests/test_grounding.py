"""Grounding: claims must match a result this session saw AND a deterministic re-run on an ontology-valid path."""

from sovharness import grounding as G

T = "statute:C.R.S. § 39-1-107"


def ledger(**row):
    L = G.Ledger()
    L.add("sovctx_run", [{"id": T, **row}], "program", {})
    return L


def test_grounded_claim_has_full_trust_path(conn):
    g = G.ground(conn, "C.R.S. § 39-1-107 was amended in 2016.", T, ledger(amended=["2002-08-07", "2016-06-06"]))
    assert g["verdict"] == "accept" and g["score"] == 1.0 and g["counts"]["grounded"] == 1
    c = g["claims"][0]
    assert c["cited"] and c["reproduced"] and c["schema_ok"] and c["fresh"]
    assert "(:Event)-[:AMENDS]->(:Statute)" in g["why_trust"][0] and g["as_of"]["date"] == "2016-06-06"


def test_number_the_graph_disagrees_with_is_contradicted(conn):
    g = G.ground(
        conn, "It was amended on 2019-05-01.", T, ledger(amended=["2019-05-01"])
    )  # even if a (bad) row said so
    assert g["verdict"] == "abstain" and g["counts"]["contradicted"] == 1 and "contradicts the graph" in g["reasons"][0]


def test_right_by_luck_is_not_grounded(conn):
    g = G.ground(
        conn, "C.R.S. § 39-1-107 was amended in 2016.", T, G.Ledger()
    )  # true, but nothing showed it to the model
    assert g["verdict"] == "abstain" and g["claims"][0]["status"] == "unsupported"


def test_number_with_no_ontology_predicate_is_untyped(conn):
    g = G.ground(conn, "It has 7 widgets.", T, ledger(amended=["2016-06-06"]))
    assert g["verdict"] == "abstain" and g["counts"]["untyped"] == 1


def test_no_claims_abstains(conn):
    assert G.ground(conn, "Looks fine to me.", T, ledger())["verdict"] == "abstain"


def test_stale_ledger_row_lowers_freshness_and_blocks(conn):
    L = G.Ledger()
    L.add("sovctx_run", [{"id": T, "amended": ["2016-06-06"]}], "program", {}, facts_version="old-version")
    g = G.ground(conn, "Amended in 2016.", T, L)
    assert g["parts"]["freshness"] == 0.0 and g["score"] < 1.0


def test_threshold_is_monotone(conn, monkeypatch):
    texts = ["C.R.S. § 39-1-107 was amended in 2016.", "Amended in 2016 and 2002.", "Amended in 1999."]
    L = ledger(amended=["2002-08-07", "2016-06-06"])
    accepted = []
    for t in (0.5, 0.8, 0.95, 1.0):
        monkeypatch.setattr(G, "ACCEPT", t)
        accepted.append({x for x in texts if G.ground(conn, x, T, L)["verdict"] == "accept"})
    assert all(b <= a for a, b in zip(accepted, accepted[1:], strict=False))


def test_entity_band():
    assert G.entity_band("iLearningEngines, Inc.", "iLearningEngines, Inc.")[1] == "match"
    assert G.entity_band("LUNA INNOVATIONS", "LUNA INNOVATIONS INC")[1] == "match"
    assert G.entity_band("XYZ Corp", "iLearningEngines, Inc.")[1] == "none"


def test_extract_types_numbers_by_nearest_cue():
    c = G.extract(
        "Acme Holdings, Inc. (10-Q, 2024-11-18) lost 15 XBRL facts and lists 3 subsidiaries; Item 4.02.", G.FINANCE
    )
    got = {(x["kind"], x["said"], x.get("predicate")) for x in c}
    assert ("count", "15", "facts_lost_footing") in got and ("count", "3", "exhibit21_subsidiaries") in got
    assert ("date", "2024-11-18", "notice_dates") in got and not any(x["said"] in ("10", "4", "02") for x in c)
