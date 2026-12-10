"""Merging forks behaves like a CRDT: the same final state in any order, merging twice changes nothing, and a delta carries
only what one agent wrote. A record kept after a merge is never lost (append-only), as in Yjs, where nothing is deleted."""

import itertools
import json

from sovctx import fork, reason
from sovctx.db import open_store

ID = "statute:Tex. Tax Code § 151.051"


def state(path):
    """Everything the writers put in the store, ignoring which fork brought it (ids are unique)."""
    with open_store(path) as c:
        nodes = {}
        for lab in fork.WRITE_LABELS:
            for r in c.execute(f"MATCH (n:{lab}) RETURN properties(n) AS p").fetchall():
                p = dict(r["p"])
                p.pop("fork", None)
                p.pop("agent_fork", None)
                nodes[p["id"]] = json.dumps(p, sort_keys=True, default=str)
        edges = sorted(
            (r["a"], r["t"], r["b"])
            for r in c.execute("MATCH (a)-[r:DISPOSES]->(b) RETURN a.id AS a, type(r) AS t, b.id AS b").fetchall()
        )
    return nodes, edges


def make_delta(base, tmp_path, agent, verdict, at):
    out = tmp_path / f"{agent}.rl"
    fork.fork(base, out, agent)
    with open_store(out) as c:
        reason.review(c, ID, verdict, f"{agent} says {verdict}", author=agent, at=at)
        return fork.delta(c)


def fresh(base, tmp_path, name):
    dest = tmp_path / name
    dest.write_bytes(base.read_bytes())
    return dest


def test_any_order_same_state_and_second_merge_is_a_no_op(tmp_path):
    base = tmp_path / "base.rl"
    from sovctx.cli import main

    main(["init", str(base)])
    deltas = [
        make_delta(base, tmp_path, "a", "needs-info", "2026-01-05"),
        make_delta(base, tmp_path, "b", "confirmed", "2026-02-01"),
        make_delta(base, tmp_path, "c", "dismissed", "2026-02-02"),
    ]
    assert all(len(d) >= 2 for d in deltas)  # each carries its own node and edge, only that
    finals = []
    for i, order in enumerate(itertools.permutations(range(3))):
        dest = fresh(base, tmp_path, f"m{i}.rl")
        with open_store(dest) as c:
            for k in order:
                fork.merge(c, deltas[k])
        before = state(dest)
        with open_store(dest) as c:
            again = [fork.merge(c, d) for d in deltas]
        assert all(a["added"] == 0 for a in again), "a second merge must add nothing"
        assert state(dest) == before
        finals.append(before)
    assert all(f == finals[0] for f in finals), "merge order changed the result"
    assert len(finals[0][0]) == 3 and len(finals[0][1]) == 3


def test_a_delta_holds_only_what_the_agent_wrote(tmp_path):
    base = tmp_path / "base.rl"
    from sovctx.cli import main

    main(["init", str(base)])
    d = make_delta(base, tmp_path, "a", "needs-info", "2026-01-05")
    assert {r["label"] for r in d if r["kind"] == "node"} == {"Disposition"}  # no statutes or events: facts stay put


def test_an_edge_that_arrives_before_its_node_is_applied_by_a_later_merge(tmp_path):
    """Yjs keeps updates it cannot place yet and applies them when the missing piece arrives. Here the same delta is merged
    again: the dangling edge is reported the first time and applied the second."""
    dest = tmp_path / "t.rl"
    from sovctx.cli import main

    main(["init", str(dest)])
    prov = {"fork": "fork:x", "agent": "x", "base": "b"}
    node = {"kind": "node", "label": "Note", "props": {"id": "note:late", "text": "t"}, "prov": prov}
    edge = {
        "kind": "edge",
        "type": "DISPOSES",
        "from": "note:late",
        "from_label": "Note",
        "to": ID,
        "to_label": "Statute",
        "prov": prov,
    }
    with open_store(dest) as c:
        first = fork.merge(c, [edge])
        assert first["dangling_edges"] and first["added"] == 0
        fork.merge(c, [node])
        second = fork.merge(c, [node, edge])
        assert not second["dangling_edges"]
        n = c.execute("MATCH (:Note {id: 'note:late'})-[r:DISPOSES]->() RETURN count(r) AS n").fetchall()[0]["n"]
    assert n == 1
