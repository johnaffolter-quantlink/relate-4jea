"""sovctx CLI. JSON envelope by default; `--mode table` for humans. Exit codes follow the Relate CLI: 1 failure, 2 usage, 6 rejected."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import relate

from . import coord, ingest
from . import decide as dc_
from . import fork as fk_
from . import queries as q
from . import reason as rs_
from . import render as rd_
from . import sim as sim_

DEFAULT_DB = Path(__file__).resolve().parents[2] / "store" / "sovctx.rl"
DEFAULT_CORPUS = Path(__file__).resolve().parents[2] / "corpus"


def build(db: Path, corpus: Path):
    for p in (db, db.with_suffix(".rl.wal")):
        if p.exists():
            p.unlink() if p.is_file() else None
    g = ingest.parse_corpus(corpus)
    conn = relate.connect(str(db))
    ingest.load(g, conn)
    conn.close()
    return {"nodes": len(g.nodes), "edges": len(g.edges), "store": str(db)}


def _cell(v, width=60):
    if isinstance(v, (dict, list)):
        v = json.dumps(v, default=str, separators=(",", ":"))
    text = "" if v is None else str(v)
    return text if len(text) <= width else text[: width - 1] + "…"


def _print_table(rows, cols=None, note=None):
    if not rows:
        print("(no rows)")
        return
    cols = cols or list(rows[0])
    cells = [[_cell(r.get(c)) for c in cols] for r in rows]
    widths = [max(len(str(c)), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
    print(" | ".join(str(c).ljust(w) for c, w in zip(cols, widths)))
    print("-+-".join("-" * w for w in widths))
    for row in cells:
        print(" | ".join(v.ljust(w) for v, w in zip(row, widths)))
    if note:
        print(note)


def _is_record_list(v):
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) for x in v)


def _walk(obj, name=""):
    """Human rendering: scalars as key: value, record lists and {rows} as tables."""
    if isinstance(obj, dict) and "rows" in obj:
        if name:
            print(f"\n## {name}")
        note = None
        if obj.get("truncated"):
            note = f"... truncated at {obj.get('limit', len(obj['rows']))} rows (use --limit)"
        _print_table(obj["rows"], obj.get("columns"), note)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                _walk(v, k)
            else:
                print(f"{k}: {v}")
    elif _is_record_list(obj):
        if name:
            print(f"\n## {name} ({len(obj)})")
        cols = [c for c in obj[0] if not isinstance(obj[0][c], (dict, list))]
        _print_table(obj, cols or None)
    elif isinstance(obj, list):
        print(f"\n## {name}: " + ", ".join(_cell(x, 40) for x in obj))
    else:
        print(name, obj)


def emit(obj, mode):
    if mode == "envelope":
        print(json.dumps(obj, default=str, separators=(",", ":")))
    else:
        _walk(obj)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sovctx")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--mode", choices=["envelope", "table"], default="envelope")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    for name in ("summary", "stale", "rights", "projects", "blast", "domains"):
        sub.add_parser(name)
    for name in ("impact", "proof", "neighbors", "recall", "explain", "dependents", "rests-on"):
        sub.add_parser(name).add_argument("id")
    r = sub.add_parser("remember")
    r.add_argument("id")
    r.add_argument("text")
    r.add_argument("--author", default="agent")
    ar = sub.add_parser("at-risk")
    ar.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    ps = sub.add_parser("propagate-stale")
    ps.add_argument("id")
    ne = sub.add_parser("export-neo4j")
    ne.add_argument("--out", default="neo4j-export.cypher")
    sp = sub.add_parser("search")
    sp.add_argument("text", nargs="+")
    sp.add_argument("--kind", default="claim")
    sp.add_argument("-k", type=int, default=5)
    hp = sub.add_parser("hybrid")
    hp.add_argument("text", nargs="+")
    hp.add_argument("-k", type=int, default=3)
    qp = sub.add_parser("qpp")
    qp.add_argument("id")
    qp.add_argument("--hops", type=int, default=4)
    sc = sub.add_parser("stale-chains")
    sc.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    sc.add_argument("--pre", type=int, default=3)
    tl = sub.add_parser("timeline")
    tl.add_argument("id")
    ao = sub.add_parser("as-of")
    ao.add_argument("id")
    ao.add_argument("date")
    nb = sub.add_parser("nearby")
    nb.add_argument("lat", type=float)
    nb.add_argument("lon", type=float)
    nb.add_argument("--km", type=float, default=100)
    nb.add_argument("--level", default="county")
    gd = sub.add_parser("geoid")
    gd.add_argument("value")
    rs = sub.add_parser("resolve")
    rs.add_argument("text", nargs="+")
    ev = sub.add_parser("events")
    ev.add_argument("start")
    ev.add_argument("end")
    for name in ("align-report", "jurisdictions"):
        sub.add_parser(name)
    wy = sub.add_parser("why")
    wy.add_argument("id")
    ag = sub.add_parser("agenda")
    ag.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    de = sub.add_parser("derive")
    de.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    tg = sub.add_parser("triage")
    tg.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    bf = sub.add_parser("brief")
    bf.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    cl = sub.add_parser("claim")
    cl.add_argument("id")
    cl.add_argument("--agent", required=True)
    cl.add_argument("--kind", default="review", choices=list(coord.KINDS))
    cl.add_argument("--intent", default="")
    cl.add_argument("--ttl", type=int, default=coord.DEFAULT_TTL_MIN)
    rl = sub.add_parser("release")
    rl.add_argument("lease")
    rl.add_argument("--outcome", default="done")
    ls = sub.add_parser("leases")
    ls.add_argument("--all", action="store_true")
    pl = sub.add_parser("plan")
    pl.add_argument("--agents", default="agent-1,agent-2,agent-3")
    pl.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    sub.add_parser("conflicts")
    fo = sub.add_parser("fork")
    fo.add_argument("--out", required=True)
    fo.add_argument("--agent", required=True)
    dl = sub.add_parser("delta")
    dl.add_argument("--out", required=True)
    mg = sub.add_parser("merge")
    mg.add_argument("delta")
    dc = sub.add_parser("delta-cypher")
    dc.add_argument("delta")
    dc.add_argument("--out", required=True)
    sm = sub.add_parser("sim")
    sm.add_argument("problem", nargs="?")
    dm = sub.add_parser("decide")
    dm.add_argument("id", nargs="?")
    dm.add_argument("--stages", default="rules,openai")
    dm.add_argument("--allow-remote", action="store_true")
    dm.add_argument("--dry-run", action="store_true")
    dm.add_argument("--batch", type=int, default=0)
    dm.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    rd = sub.add_parser("render")
    rd.add_argument("kind", choices=["brief", "why", "plan"])
    rd.add_argument("id", nargs="?")
    rd.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    rd.add_argument("--agents", default="agent-1,agent-2")
    sub.add_parser("audit")
    on = sub.add_parser("ontology")
    on.add_argument("term", nargs="?")
    rv = sub.add_parser("review")
    rv.add_argument("id")
    rv.add_argument("verdict", choices=list(rs_.VERDICTS))
    rv.add_argument("reason")
    rv.add_argument("--author", default="agent")
    im = sub.add_parser("import")
    im.add_argument("mapping")
    im.add_argument("--apply", action="store_true", help="write; default is a dry run")
    pk = sub.add_parser("pack")
    pk.add_argument("dir")
    pk.add_argument("--apply", action="store_true")
    pk.add_argument("--domain")
    pk.add_argument("--stale-where")
    fc = sub.add_parser("forecast")
    fc.add_argument("id")
    fc.add_argument("--months", type=int, default=12)
    fc.add_argument("--agent")
    fc.add_argument("--backtest", action="store_true")
    c = sub.add_parser("cypher")
    c.add_argument("statement")
    c.add_argument("--param", action="append", default=[])
    c.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "build":
            emit(build(Path(a.db), Path(a.corpus)), a.mode)
            return 0
        if a.cmd == "fork":
            emit(fk_.fork(Path(a.db), Path(a.out), a.agent), a.mode)
            return 0
        if a.cmd == "delta-cypher":
            recs = [json.loads(l) for l in Path(a.delta).read_text().splitlines() if l.strip()]
            Path(a.out).write_text(fk_.delta_cypher(recs))
            emit({"written": a.out, "records": len(recs)}, a.mode)
            return 0
        if not Path(a.db).exists():
            raise q.QueryError(f"store not found: {a.db}", "run `sovctx build` first or pass --db", 1)
        conn = relate.connect(a.db)
        try:
            if a.cmd in ("summary", "stale", "rights", "projects", "blast", "domains"):
                out = getattr(q, a.cmd)(conn, limit=a.limit)
            elif a.cmd in ("impact", "proof", "neighbors", "recall", "explain", "dependents", "rests-on"):
                out = getattr(q, a.cmd.replace("-", "_"))(conn, a.id, limit=a.limit)
            elif a.cmd == "at-risk":
                out = q.at_risk(conn, a.domain, a.limit)
            elif a.cmd == "propagate-stale":
                out = q.propagate_stale(conn, a.id)
            elif a.cmd == "export-neo4j":
                out = q.neo4j_cypher(conn, Path(a.out))
            elif a.cmd == "search":
                out = q.search(conn, " ".join(a.text), a.kind, a.k)
            elif a.cmd == "hybrid":
                out = q.hybrid(conn, " ".join(a.text), a.k)
            elif a.cmd == "qpp":
                out = q.qpp(conn, a.id, a.hops, a.limit)
            elif a.cmd == "stale-chains":
                out = q.stale_chains(conn, a.domain, a.pre, a.limit)
            elif a.cmd == "timeline":
                out = q.timeline(conn, a.id, a.limit)
            elif a.cmd == "as-of":
                out = q.as_of(conn, a.id, a.date, a.limit)
            elif a.cmd == "nearby":
                out = q.nearby(conn, a.lat, a.lon, a.km, a.level, a.limit)
            elif a.cmd == "geoid":
                out = q.geoid(conn, a.value, a.limit)
            elif a.cmd == "resolve":
                out = q.resolve(conn, " ".join(a.text))
            elif a.cmd == "events":
                out = q.event_feed(conn, a.start, a.end, a.limit)
            elif a.cmd == "align-report":
                out = q.align_report(conn)
            elif a.cmd == "jurisdictions":
                out = q.jurisdictions(conn, a.limit)
            elif a.cmd == "why":
                out = rs_.explain(conn, a.id)
            elif a.cmd == "agenda":
                out = rs_.agenda(conn, a.domain, a.limit)
            elif a.cmd == "derive":
                out = rs_.summarize(conn, a.domain)
            elif a.cmd == "triage":
                out = rs_.triage(conn, a.domain, a.limit)
            elif a.cmd == "brief":
                out = rs_.brief(conn, a.domain, a.limit)
            elif a.cmd == "claim":
                out = coord.claim(conn, a.agent, a.id, a.kind, a.intent, a.ttl)
            elif a.cmd == "release":
                out = coord.release(conn, a.lease, a.outcome)
            elif a.cmd == "leases":
                out = coord.leases(conn, not a.all)
            elif a.cmd == "plan":
                out = coord.plan(conn, a.agents.split(","), a.domain, a.limit)
            elif a.cmd == "render":
                out = rd_.render(conn, a.kind, a.id, a.domain, a.agents.split(","))
            elif a.cmd == "decide":
                kw = dict(stages=tuple(a.stages.split(",")), allow_remote=a.allow_remote, store=not a.dry_run)
                out = dc_.batch(conn, a.domain, a.batch, **kw) if a.batch else dc_.decide(conn, a.id, **kw)
            elif a.cmd == "sim":
                out = sim_.memory(conn, a.problem, a.limit)
            elif a.cmd == "delta":
                recs = fk_.delta(conn)
                Path(a.out).write_text("\n".join(json.dumps(r, default=str) for r in recs) + ("\n" if recs else ""))
                out = {
                    "written": a.out,
                    "nodes": sum(1 for r in recs if r["kind"] == "node"),
                    "edges": sum(1 for r in recs if r["kind"] == "edge"),
                }
            elif a.cmd == "merge":
                out = fk_.merge(conn, [json.loads(l) for l in Path(a.delta).read_text().splitlines() if l.strip()])
            elif a.cmd == "conflicts":
                out = coord.conflicts(conn)
            elif a.cmd == "ontology":
                out = rs_.ontology(a.term)
            elif a.cmd == "pack":
                from . import importer

                out = importer.load_pack(conn, a.dir, a.apply, a.domain, a.stale_where)
            elif a.cmd == "pack":
                from . import importer

                out = importer.load_pack(conn, a.dir, a.apply, a.domain, a.stale_where)
            elif a.cmd == "forecast":
                from . import forecast as fc_

                out = fc_.backtest(conn) if a.backtest else fc_.forecast(conn, a.id, a.months, agent=a.agent)
            elif a.cmd == "audit":
                out = rs_.audit(conn)
            elif a.cmd == "import":
                from . import importer

                m = importer.load_mapping(a.mapping)
                out = (
                    importer.apply(conn, m)
                    if a.apply
                    else {k: v for k, v in importer.plan(conn, m).items() if not k.startswith("_")}
                    | {"applied": False, "hint": "add --apply to write (use a fork or a copy first)"}
                )
            elif a.cmd == "review":
                out = rs_.review(conn, a.id, a.verdict, a.reason, a.author)
            elif a.cmd == "remember":
                out = q.remember(conn, a.id, a.text, a.author)
            else:
                params = dict(p.split("=", 1) for p in a.param)
                out = q.cypher(conn, a.statement, params, a.write, a.limit)
        finally:
            conn.close()
        emit(out, a.mode)
        return 0
    except q.QueryError as e:
        print(json.dumps({"error": str(e), "hint": e.hint}), file=sys.stderr)
        return e.code
    except relate.Error as e:
        print(
            json.dumps({"error": str(e), "hint": "check Cypher syntax; labels: " + ", ".join(q.LABELS)}),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
