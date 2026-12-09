"""Domain verifiers feed the same score: they can block a claim alone, but grounding still needs a cited result."""

import pytest
from sovharness import grounding as G
from sovharness import verifiers as V

pytestmark = pytest.mark.skipif(not V.available()["geo"], reason="geo bundle not present")


def led(**row):
    L = G.Ledger()
    L.add("sovctx_ask", [row], "q", {})
    return L


def test_geo_claim_cited_and_resolving_is_grounded(conn):
    g = G.ground(
        conn, "Travis County, TX (GEOID 48453) is in scope.", None, led(geoid="48453", name="Travis County, TX")
    )
    assert (
        g["verdict"] == "accept"
        and g["counts"]["grounded"] >= 1
        and all(c["kind"].startswith("geo:") for c in g["claims"])
    )


def test_unknown_geoid_is_contradicted(conn):
    g = G.ground(conn, "GEOID 48999 is Travis County.", None, led(geoid="48999"))
    assert g["verdict"] == "abstain" and g["counts"]["contradicted"] >= 1


def test_geo_true_but_uncited_is_not_grounded(conn):
    g = G.ground(conn, "Travis County, TX (GEOID 48453) is in scope.", None, G.Ledger())
    assert g["verdict"] == "abstain" and g["counts"]["grounded"] == 0


def test_invented_schema_rows_are_not_evidence(conn):
    if not V.available()["cypher_guard"]:
        pytest.skip("cypher guard not present")
    L = G.Ledger()
    L.add(
        "cypher",
        [{"id": "statute:C.R.S. § 39-1-107", "amended": ["2016-06-06"]}],
        "cypher:MATCH (s:Statut)-[:AMENDZ]->(x) RETURN s",
        {},
    )
    g = G.ground(conn, "Amended in 2016.", "statute:C.R.S. § 39-1-107", L)
    assert g["untrusted_evidence"] == [0] and g["verdict"] == "abstain"


def test_broken_verifier_blocks(conn):
    def boom(conn, text, ledger):
        raise RuntimeError("down")

    L = led(id="statute:C.R.S. § 39-1-107", amended=["2016-06-06"])
    g = G.ground(conn, "Amended in 2016.", "statute:C.R.S. § 39-1-107", L, checks=(boom,))
    assert g["verdict"] == "abstain" and any("down" in r for r in g["reasons"])


def test_money_is_never_silently_ignored(conn):
    L = led(id="statute:C.R.S. § 39-1-107", amended=["2016-06-06"])
    g = G.ground(conn, "Amended in 2016; damages were $4.5 million.", "statute:C.R.S. § 39-1-107", L)
    money = [c for c in g["claims"] if c["kind"].startswith("money")]
    assert money and g["verdict"] == "abstain"
