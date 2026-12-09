"""Model-written Cypher is refused unless every label, relationship type and property exists in the store."""

import pytest
import relate

from sovctx import cypher_guard as G
from sovctx import queries as q


@pytest.fixture()
def conn():
    c = relate.connect(":memory:")
    c.execute(
        "CREATE (s:Statute {id: 's1', text: 'Tex. Tax Code', canon: 'x'})<-[:RESTS_ON {stale: true, prov: 'p'}]-(o:Opinion {id: 'o1', year: 2001})"
    ).fetchall()
    yield c
    c.close()


def errs(c, stmt, **kw):
    return [(i.code, i.suggest) for i in G.check(c, stmt, **kw).errors]


def test_grounded_statement_passes_and_reports_what_it_touched(conn):
    rep = G.check(conn, "MATCH (o:Opinion)-[r:RESTS_ON {stale: true}]->(s:Statute) RETURN o.year, r.prov, s.text")
    assert rep.ok and rep.grounded["refused"] == 0 and rep.grounded["names"] >= 6
    assert {"Opinion", "Statute"} <= set(rep.used["labels"]) and "RESTS_ON" in rep.used["relationships"]


def test_invented_label_and_relationship_are_refused_with_suggestions(conn):
    out = errs(conn, "MATCH (p:Opnion)-[:REST_ON]->(s:Statute) RETURN p")
    assert any(c == "UNKNOWN_LABEL" and sg[0] == "Opinion" for c, sg in out) and ("UNKNOWN_REL", ["RESTS_ON"]) in out


def test_invented_property_is_refused_with_real_ones(conn):
    out = errs(conn, "MATCH (s:Statute) RETURN s.title")
    assert out[0][0] == "UNKNOWN_PROPERTY" and "text" in out[0][1]
    assert errs(conn, "MATCH (s:Statute {titel: 'x'}) RETURN s")[0][0] == "UNKNOWN_PROPERTY"
    assert errs(conn, "MATCH ()-[r:RESTS_ON]->() RETURN r.strength")[0][0] == "UNKNOWN_PROPERTY"


def test_libraries_namespaces_and_writes(conn):
    assert errs(conn, "MATCH (s:Statute) RETURN apoc.text.join([s.id], ',')")[0][0] == "NO_LIBRARY"
    assert errs(conn, "USE other MATCH (s:Statute) RETURN s")[0][0] == "USE_NAMESPACE"
    assert errs(conn, "MATCH (n) DETACH DELETE n")[0][0] == "WRITE"


def test_string_literals_do_not_count_as_schema(conn):
    assert G.check(conn, "MATCH (s:Statute) WHERE s.text = 'a:Person {x: 1} s.title' RETURN s").ok


def test_unbound_variables_and_map_keys_are_not_guessed(conn):
    assert G.check(conn, "UNWIND [{a: 1}] AS r MATCH (s:Statute {id: 's1'}) RETURN r.a, s.id").ok


def test_parse_errors_surface(conn):
    assert errs(conn, "MATCH (s:Statute RETURN s")[0][0] == "PARSE"


def test_cypher_entry_point_enforces_and_keeps_exit_code(conn):
    with pytest.raises(q.QueryError) as e:
        q.cypher(conn, "MATCH (p:Person) RETURN p")
    assert e.value.code == 6 and "Person" in str(e.value)
    with pytest.raises(q.QueryError) as e:
        q.cypher(conn, "MATCH (n) DETACH DELETE n")
    assert str(e.value) == "statement contains a write clause"
    assert q.cypher(conn, "MATCH (s:Statute) RETURN count(s) AS n")["rows"] == [{"n": 1}]


def test_write_path_sees_labels_it_just_created(conn):
    q.cypher(conn, "CREATE (:Brand {id: 'b'})", write=True)
    conn.commit()
    assert q.cypher(conn, "MATCH (b:Brand) RETURN b.id AS id")["rows"] == [{"id": "b"}]


def test_generated_write_statements_are_checked_against_a_declared_schema(conn):
    declared = G.Schema({"Operation"}, {"RETURNS"}, {"Operation": {"id", "path"}}, {})
    good = [
        "CREATE (:Operation {id: 'op:1', path: '/x'})",
        "MATCH (a:Operation) MATCH (b:Operation) MERGE (a)-[:RETURNS]->(b)",
    ]
    assert G.check_many(conn, good, write=True, schema=declared, names=True)["ok"]
    bad = G.check_many(conn, ["CREATE (:Operaton {id: 'o'})", "CREATE (:Operation {pth: 1})"], True, declared, True)
    assert not bad["ok"] and len(bad["failed"]) == 2
