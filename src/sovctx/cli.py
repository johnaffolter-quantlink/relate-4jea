"""sovctx CLI. JSON envelope by default; `--mode table` for humans. Exit codes follow the Relate CLI: 1 failure, 2 usage, 6 rejected.

`agenda` and `why` are read by people first, so they print a short table or proof unless `--mode json` is given
(`--mode envelope` is the same JSON). Every other command prints JSON unless `--mode table` is given.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import relate

from . import context, coord, geo, ingest
from . import decide as dc_
from . import fork as fk_
from . import lookup as lk_
from . import queries as q
from . import reason as rs_
from . import reliance as rl_
from . import render as rb_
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


def why_text(w):
    """A flag as a short proof a person can read: verdict, then each rule with its path and reason."""
    n = w.get("node") or {}
    lines = [f"{n.get('text', n.get('id', ''))}  [{n.get('label', '')}, {n.get('domain', '')}]"]
    st = w.get("statute")
    if w.get("derivations"):
        said = w.get("verdict_text") or rs_.verdict_text(True, w.get("reads"))
        reads = f"; it {w['reads']} the amended statute" if w.get("reads") and said != rs_.CITES_ONLY else ""
        lines.append(f"Verdict: {said} (evidence strength {w.get('strength', '')}){reads}")
    elif not st:
        lines.append(f"Verdict: {w.get('verdict_text') or 'still stands'}")
    if st:  # a statute is not flagged itself: say what happened to it, then what rests on it
        lines += _statute_lines(w, st)
    for r in w.get("repealed") or []:  # a repeal after the decision outranks every other change: say it first
        what = "entire section" if r.get("repeal") == "section" else "in part"
        st = str(r.get("statute") or "").removeprefix("statute:")
        lag = f", {r['lag_days']} days after the decision" if r.get("lag_days") is not None else ""
        lines.append(
            f"REPEALED: {st}, {what}, {r.get('on') or ''}{lag}. This graph does not show whether it was re-enacted elsewhere."
        )
    for d in w.get("derivations") or []:
        how = f", {d['reads']} it" if d.get("reads") else ""
        h = d.get("hops") or 0
        path = "direct" if not h else f"{h + 1} edges, inherited over {h} hop{'s' if h > 1 else ''}"
        lines.append(f"Proof {d.get('rule', '')}, {path}, basis {d.get('basis', '')}{how}:")
        for p in d.get("premises") or []:
            if "edge" in p:
                lines.append(f"  path    {p['edge']}")
                if p.get("reason"):
                    lines.append(f"  reason  {p['reason']}")
            elif "event" in p:
                lag = f", {p['lag_days']} days later" if p.get("lag_days") is not None else ""
                rp = {"section": ", repealed the section", "part": ", repealed in part"}.get(p.get("repeal"), "")
                fired = "  <- fired the rule" if p.get("fired") else ""
                lines.append(f"  event   {p['event']} ({p.get('source', '')}{lag}{rp}){fired}")
        # every change after the decision is listed above; only the ones on or before it are collapsed
        before = d.get("events_before") or 0
        if before > 0:
            sup = str(d.get("support") or "")
            lines.append(
                f"  ...     {before} earlier amendment(s), before the decision: sovctx timeline '{sup}' --mode table"
            )
    if not w.get("derivations") and not st:
        lines.append(
            "No rule fires: nothing it rests on changed after it in this graph. That is not proof it is good law."
        )
    for x in w.get("dispositions") or []:
        lines.append(f"Reviewed: {x}")
    lines.append("JSON for agents: add --mode json.")
    return "\n".join(lines)


def _statute_lines(w, st, shown=10):
    """A statute's why: its amendments and repeal, then the flagged decisions that rest on it, interpreting ones first."""
    sid = str((w.get("node") or {}).get("id") or "")
    n = st.get("amendments") or 0
    if not n:
        out = ["Status: no change on file."]
    else:
        span = f"{st['first_change']} to {st['latest_change']}" if n > 1 else st["latest_change"]
        out = [f"Status: {st['verdict']}. {n} amendment(s) on file, {span}."]
    if st.get("repealed_on"):
        out.append(
            f"REPEALED: entire section, {st['repealed_on']}. This graph does not show whether it was re-enacted elsewhere."
        )
    flagged, total, dec = st.get("flagged") or 0, st.get("rests_on_it") or 0, st.get("decisions") or 0
    other = f" and {total - dec} other item(s)" if total > dec else ""
    out.append(
        f"Rests on it: {dec} decision(s){other}; {flagged} flagged ({st.get('interprets', 0)} interpreting it, "
        f"{flagged - st.get('interprets', 0)} citing it only)."
    )
    for d in (st.get("dependents") or [])[:shown]:
        lag = f", {d['lag_days']} days later" if d.get("lag_days") is not None else ""
        rp = f"; repealed {d['repealed_on']}" if d.get("repealed_on") else ""
        out.append(f"  {d['verdict_text']}: {d['text']} ({d['id']}); changed {d.get('changed_on') or '?'}{lag}{rp}")
    if flagged > shown:
        out.append(f"  ... {flagged - shown} more: sovctx why '{sid}' --mode json")
    out.append(f"Every amendment: sovctx timeline '{sid}' --mode table")
    return out


EPILOG = """the job, in three steps:
  1. sovctx agenda                     what to review first (interpreting decisions first)
  2. sovctx why "18 P.3d 1277"         the proof for one: citation, case name or id
  3. sovctx receipt ID > r.json        freeze what you relied on; later: sovctx recheck r.json
  or:  sovctx check brief.txt          every citation in a brief (- for pasted text), one row each

Other commands are for agents and development (JSON by default; --mode table for people)."""

AGENDA_TOP = 10
HUMAN_FIRST = {"agenda", "why", "check", "plugins"}  # read by people first: a short table or proof unless --mode json
FIRST_CHANGE = (
    "MATCH (a {id: $a})<-[x:OUTDATES]-(e:Event)-[:AMENDS]->(b {id: $b}) "
    "RETURN coalesce(e.start_d, e.at) AS on ORDER BY x.lag_days LIMIT 1"
)


def _changed_on(conn, item):
    """The first change to the support after the dependent (the date lag_days counts to), else the reason's date."""
    if item.get("lag_days") is not None:
        rows = q.run(conn, FIRST_CHANGE, {"a": item.get("subject"), "b": item.get("support")}, 1)["rows"]
        if rows and rows[0].get("on"):
            return str(rows[0]["on"])
    for p in item.get("premises") or []:
        m = re.search(r"(?:amended(?: in)?|latest) (\d{4}(?:-\d{2}-\d{2})?)", p.get("reason") or "")
        if m:
            return m.group(1)
    return ""


def agenda_text(out, shown=AGENDA_TOP):
    """The review queue as a short table a person can scan: what to read first, what it rests on, when that changed."""
    items = (out or {}).get("items") or []
    rows = [
        {
            "#": i,
            "subject": it.get("text") or it.get("subject"),
            "id": it.get("subject"),
            "rests on": str(it.get("support") or "").split(":", 1)[-1],
            "reads": it.get("reads") or "",
            "changed on": it.get("changed_on", ""),
            "lag days": "" if it.get("lag_days") is None else it["lag_days"],
            "rule": str(it.get("rule") or "").split(" ", 1)[0],
            "strength": it.get("strength_now", it.get("strength")),
        }
        for i, it in enumerate(items[:shown], 1)
    ]
    widths = {"subject": 38, "id": 36, "rests on": 30}
    cols = list(rows[0]) if rows else []
    cells = [[_cell(r[c], widths.get(c, 12)) for c in cols] for r in rows]
    lines = [
        f"Review first: {len(rows)} of {out.get('open', len(items))} open flags,"
        " decisions that interpret the amended statute first, then strongest."
    ]
    if rows:
        w = [max(len(c), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
        lines.append("  ".join(c.ljust(n) for c, n in zip(cols, w)).rstrip())
        lines += ["  ".join(v.ljust(n) for v, n in zip(row, w)).rstrip() for row in cells]
        lines.append(
            "Reads: interprets = the court construed the amended provision; cites = it only cited it (lower risk)."
            " Rule R1: what it rests on changed after it; R2: inherited from a support up to 4 hops away; R3: review window."
        )
        lines.append(
            "Strength 1.0: the amendment is in the statute's own history; 0.6: the date comes from the decision data only;"
            " 0.5: review window; x0.8 if over 10 years apart; x0.7 per inherited hop. A flag means check, not wrong."
        )
        more = "    More rows: --limit 50" if out.get("open", 0) > len(rows) else ""
        lines.append(f"Proof for one: sovctx why {rows[0]['id']}{more}    All fields: --mode json")
    return "\n".join(lines)


def emit(obj, mode):
    if mode == "envelope":
        print(json.dumps(obj, default=str, separators=(",", ":")))
    else:
        _walk(obj)


LENS_DOMAINS = {
    "law": {"law", "align", "review"},
    "finance": {"finance"},
    "health": {"health"},
    "geo": {"geo"},
    "agents": {"agents", "memory", "any"},
}


def demo(db, lens="all"):
    """Run the showcase for one lens (or all): the question, the exact command, the answer. Exit 1 if any check fails."""
    from . import cookbookapi, usecases

    ok = True
    if lens in ("all", "law", "finance", "health", "geo", "agents"):
        only = None if lens == "all" else [u[0] for u in usecases.USE_CASES if u[1] in LENS_DOMAINS[lens]]
        if lens == "all" or only:
            for r in usecases.run(db, only=only, quiet=True):
                print(
                    f"[{'ok' if r['ok'] else 'FAIL'}] {r['question']}\n      {r['command']}\n      {r['answer'] if r['ok'] else r['why']}"
                )
                ok = ok and r["ok"]
    if lens in ("all", "agents"):
        out = cookbookapi.demo()
        print(f"[{'ok' if out['ok'] else 'FAIL'}] agents: {out['story']}")
        for k, v in out["checks"].items():
            print(f"      {'ok  ' if v else 'FAIL'} {k}")
        ok = ok and out["ok"]
    if lens == "finance":
        print("      more finance cases (8-K non-reliance facts, FinQA) load with `make app-union`")
    return 0 if ok else 1


STARTER = (
    "statute:Tex. Tax Code § 151.051",
    "statute:Tex. Tax Code § 151.052",
    "statute:C.R.S. § 39-26-105",
)


def init_store(path, seed="starter"):
    """Create an empty store with the shared schema (id indexes, secondary and full-text indexes).
    seed=starter copies three real statutes with their amendment events from the committed store, so an import can flag stale support
    right away; seed=agents loads the synthetic two-agent demo graph; seed=none leaves it empty."""
    path = Path(path)
    if path.exists():
        raise q.QueryError(f"{path} exists", "pick a new path; init never overwrites a store", 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = relate.connect(str(path))
    try:
        for label in q.LABELS_SHARED:
            conn.execute(f"CREATE INDEX FOR (n:{label}) ON (n.id)")
        ingest.ensure_secondary_indexes(conn)
        for label in ("Opinion", "Statute"):
            conn.execute(f"CREATE FULLTEXT INDEX {label.lower()}_t IF NOT EXISTS FOR (n:{label}) ON EACH [n.text]")
        from . import schema

        schema.apply(conn, provenance=False)
        context.ensure(conn)
        counts = {"nodes": 0, "edges": 0}
        if seed == "agents":
            from . import cookbookapi

            counts = cookbookapi.init(conn)
        elif seed == "starter" and Path(DEFAULT_DB).exists():
            counts = _copy_starter(conn)
    finally:
        conn.close()
    return {
        "store": str(path),
        "seed": seed,
        **counts,
        "next": f"sovctx --db {path} import examples/import/decisions.mapping.yaml --apply",
    }


def _copy_starter(conn):
    n = e = 0
    src = relate.connect(str(DEFAULT_DB), read_only=True)
    try:
        for sid in STARTER:
            for r in src.execute("MATCH (s:Statute {id: $i}) RETURN properties(s) AS p", {"i": sid}):
                p = dict(r.data()["p"])
                p.pop("vec", None)
                conn.execute("CREATE (s:Statute) SET s = $p", {"p": p})
                n += 1
            for r in src.execute(
                "MATCH (ev:Event)-[:AMENDS]->(:Statute {id: $i}) RETURN properties(ev) AS p, ev.start_d AS d",
                {"i": sid},
            ):
                row = r.data()
                p = dict(row["p"])
                p.pop("start_d", None)
                conn.execute("CREATE (ev:Event) SET ev = $p", {"p": p})
                if row["d"] is not None:
                    conn.execute(
                        "MATCH (ev:Event {id: $i}) SET ev.start_d = date($d)", {"i": p["id"], "d": str(row["d"])}
                    )
                conn.execute(
                    "MATCH (ev:Event {id: $e}) MATCH (s:Statute {id: $s}) CREATE (ev)-[:AMENDS {prov: 'starter'}]->(s)",
                    {"e": p["id"], "s": sid},
                )
                n += 1
                e += 1
    finally:
        src.close()
    return {"nodes": n, "edges": e}


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["selfmap"]:  # own flags; skip the store options
        from . import selfmap as sm_

        return sm_.main(raw[1:])
    ap = argparse.ArgumentParser(
        prog="sovctx",
        description="Flags court decisions that rest on a statute amended after they were decided, with the proof.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--db", default=str(DEFAULT_DB), help="store path (default: the committed store/sovctx.rl)")
    ap.add_argument("--limit", type=int, default=None, help="rows to return (default 50; agenda as a table shows 10)")
    ap.add_argument(
        "--mode",
        choices=["envelope", "json", "table"],
        default=None,
        help="json (same as envelope) for agents, table for people; default json, except agenda, why and check",
    )
    # the same three options are accepted after the subcommand too (`sovctx agenda --limit 10`)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=argparse.SUPPRESS)
    common.add_argument("--limit", type=int, default=argparse.SUPPRESS)
    common.add_argument("--mode", choices=["envelope", "json", "table"], default=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")
    _add = sub.add_parser
    sub.add_parser = lambda name, **k: _add(name, parents=[common], **k)
    it = sub.add_parser("init")
    it.add_argument("path", nargs="?", default="sovctx.rl")
    it.add_argument("--seed", choices=["starter", "agents", "none"], default="starter")
    dm = sub.add_parser("demo")
    dm.add_argument("lens", nargs="?", default="all", choices=["all", "law", "finance", "health", "geo", "agents"])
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
    tl = sub.add_parser("timeline", help="every amendment on file for one statute, in date order (id or citation)")
    tl.add_argument("id", metavar="statute", help="statute id or citation in any common spelling")
    ao = sub.add_parser("as-of")
    ao.add_argument("id")
    ao.add_argument("date")
    nb = sub.add_parser("nearby")
    nb.add_argument("lat", type=float)
    nb.add_argument("lon", type=float)
    nb.add_argument("--km", type=float, default=100)
    nb.add_argument("--level", default="county")
    bb = sub.add_parser("bbox")
    for k in ("south", "west", "north", "east"):
        bb.add_argument(k, type=float)
    bb.add_argument("--level", default="county")
    sn = sub.add_parser("stale-near")
    sn.add_argument("lat", type=float)
    sn.add_argument("lon", type=float)
    sn.add_argument("--km", type=float, default=150)
    sub.add_parser(
        "setup", help="keys and providers: status, test, steps (delegates to sovharness.setup)"
    ).add_argument("rest", nargs=argparse.REMAINDER)
    gd = sub.add_parser("geoid")
    gd.add_argument("value")
    rs = sub.add_parser("resolve")
    rs.add_argument("text", nargs="+")
    ev = sub.add_parser("events")
    ev.add_argument("start")
    ev.add_argument("end")
    for name in ("align-report", "jurisdictions"):
        sub.add_parser(name)
    ag = sub.add_parser("agenda", help="what to review first: interpreting decisions first, then strongest flags")
    ag.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    wy = sub.add_parser("why", help="the proof for one decision or statute: citation (18 P.3d 1277), case name or id")
    wy.add_argument("id", metavar="what", help="node id, reporter citation, case name or statute citation")
    ck = sub.add_parser(
        "check",
        help="check every citation in a brief (FILE, or - for stdin): lost footing, re-check (cites only) or still stands",
    )
    ck.add_argument("file", help="a text file, or - to read stdin")
    rc = sub.add_parser("receipt", help="freeze what one item rests on, with a content hash, to recheck later")
    rc.add_argument("id", metavar="what", help="node id, reporter citation, case name or statute citation")
    rc.add_argument("--note", default="")
    rk = sub.add_parser("recheck", help="compare a saved receipt with today's graph: same, changed or tampered")
    rk.add_argument("file", help="a receipt saved from `sovctx receipt`")
    rel = sub.add_parser("relied")
    rel.add_argument("text", nargs="+", help="a citation, typos allowed")
    st = sub.add_parser("steady")
    st.add_argument("--domain", choices=["law", "finance", "health"])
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
    dm = sub.add_parser("decide", help="propose a verdict on a flag (rules first; a model only with --allow-remote)")
    dm.add_argument("id", nargs="?")
    dm.add_argument("--stages", default="rules,openai")
    dm.add_argument("--allow-remote", action="store_true")
    dm.add_argument("--dry-run", action="store_true")
    dm.add_argument("--batch", type=int, default=0)
    dm.add_argument("--domain", choices=["law", "finance", "health", "assurance"])
    rd = sub.add_parser("render", help="a brief, proof, plan or receipt as a json-render spec for a UI")
    rd.add_argument("kind", choices=["brief", "why", "plan", "receipt"])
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
    c = sub.add_parser("cypher", help="run one Cypher statement (read-only unless --write)")
    c.add_argument("statement")
    c.add_argument("--param", action="append", default=[])
    c.add_argument("--write", action="store_true")
    sub.add_parser("selfmap", help="map this repo as a graph and print the next fixes").add_argument(
        "rest", nargs=argparse.REMAINDER
    )
    ak = sub.add_parser("ask", help="plain-language question over the store: full-text seeds, bounded hops")
    ak.add_argument("question", nargs="+")
    ad = sub.add_parser("add-data", help="check a pack folder, then load it (dry run unless --apply)")
    ad.add_argument("dir")
    ad.add_argument("--apply", action="store_true")
    sub.add_parser("ws", help="read and add to a canvas workspace file (.sovws); needs sovctx[workspace]").add_argument(
        "rest", nargs=argparse.REMAINDER
    )
    sub.add_parser("plugins", help="the core and every plugin, with the code that implements each")
    dp = sub.add_parser("deploy")
    dp.add_argument("--target", choices=["vercel", "cloudflare", "aws"], required=True)
    dp.add_argument("--build", action="store_true", help="also run the static build as a check")
    a = ap.parse_args(argv)
    explicit_limit = a.limit is not None
    if a.limit is None:
        a.limit = 50
    if a.mode is None:
        a.mode = "table" if a.cmd in HUMAN_FIRST else "envelope"
    elif a.mode == "json":
        a.mode = "envelope"
    if a.cmd == "agenda" and a.mode == "table" and not explicit_limit:
        a.limit = AGENDA_TOP
    try:
        if a.cmd == "plugins":
            from . import plugins as pl_

            emit({"columns": ["tier", "id", "kind", "title", "what", "code"], "rows": pl_.rows()}, a.mode)
            return 0
        if a.cmd == "deploy":
            from . import deploy as dpl

            res = dpl.check(a.target, build=a.build)
            print(json.dumps(res, indent=2) if a.mode == "table" else dpl.render(res))
            return 0 if res["ready"] else 1
        if a.cmd == "ws":
            from . import workspace as wsp

            return wsp.cli(a.rest)
        if a.cmd == "setup":
            import runpy

            root = Path(__file__).resolve().parents[2] / "harness" / "src"
            sys.path.insert(0, str(root))
            sys.argv = ["sovharness.setup", *a.rest]
            runpy.run_module("sovharness.setup", run_name="__main__")
            return 0
        if a.cmd == "init":
            emit(init_store(a.path, a.seed), a.mode)
            return 0
        if a.cmd == "demo":
            return demo(a.db, a.lens)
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
        # `cypher` without --write opens the engine read-only: the engine refuses writes, not a keyword list
        conn = relate.connect(a.db, read_only=True) if a.cmd == "cypher" and not a.write else relate.connect(a.db)
        try:
            if a.cmd in ("summary", "stale", "rights", "projects", "blast", "domains"):
                out = getattr(q, a.cmd)(conn, limit=a.limit)
            elif a.cmd in ("impact", "proof", "neighbors", "recall", "explain", "dependents", "rests-on"):
                out = getattr(q, a.cmd.replace("-", "_"))(conn, a.id, limit=a.limit)
            elif a.cmd == "ask":
                from . import ctxask

                out = ctxask.ask(conn, " ".join(a.question))
            elif a.cmd == "add-data":
                from . import adddata

                out = adddata.add_pack(conn, a.dir, dry_run=not a.apply)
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
            elif a.cmd == "bbox":
                out = geo.bbox(conn, a.south, a.west, a.north, a.east, a.level, a.limit)
            elif a.cmd == "stale-near":
                out = geo.stale_near(conn, a.lat, a.lon, a.km, a.limit)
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
                out = rs_.explain(conn, lk_.resolve_id(conn, a.id))
            elif a.cmd == "check":
                try:
                    text = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
                except OSError as e:
                    raise q.QueryError(
                        f"cannot read {a.file}: {e.strerror}", "pass a text file, or - to read stdin", 2
                    ) from None
                out = lk_.check(conn, text)
            elif a.cmd == "receipt":
                out = rl_.receipt(conn, lk_.resolve_id(conn, a.id), note=a.note)
            elif a.cmd == "recheck":
                out = rl_.recheck(conn, json.loads(Path(a.file).read_text()))
            elif a.cmd == "relied":
                out = rl_.relied(conn, " ".join(a.text))
            elif a.cmd == "steady":
                out = rl_.steady(conn, a.domain, a.limit)
            elif a.cmd == "agenda":
                out = rs_.agenda(conn, a.domain, a.limit)
                if a.mode == "table":
                    for it in out.get("items", [])[: a.limit]:
                        it["changed_on"] = _changed_on(conn, it)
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
                out = rb_.render(conn, a.kind, a.id, a.domain, a.agents.split(","))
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
        if a.cmd == "why" and a.mode == "table" and isinstance(out, dict) and "derivations" in out:
            print(why_text(out))
        elif a.cmd == "agenda" and a.mode == "table" and isinstance(out, dict) and "items" in out:
            print(agenda_text(out, a.limit))
        elif a.cmd == "check" and a.mode == "table":
            print(lk_.check_text(out))
        else:
            emit(out, a.mode)
        return 0
    except q.QueryError as e:
        err = {"error": str(e), "hint": e.hint}
        if getattr(e, "candidates", None):
            err["candidates"] = e.candidates
        if a.mode == "table":  # a person reads it: plain lines, one candidate per line; agents get JSON
            lines = [f"sovctx {a.cmd}: {e}"]
            if err.get("candidates"):
                lines.append("Pick one and run it again:")
                lines += [f"  sovctx {a.cmd} {c['id']!r:<26}  {c['text']}" for c in err["candidates"]]
            elif e.hint:
                lines.append(f"Try: {e.hint}")
            print("\n".join(lines), file=sys.stderr)
        else:
            print(json.dumps(err), file=sys.stderr)
        return e.code
    except relate.Error as e:
        if "locked" in str(e).lower():  # a .rl file opens in one process at a time
            err = {
                "error": f"the store is open in another process: {a.db}",
                "hint": "a Relate store opens in one process at a time; wait for the other command, page or server "
                "(make app, sovctx-mcp) to finish or stop it, then run this again",
            }
        else:
            err = {"error": str(e), "hint": "check Cypher syntax; labels: " + ", ".join(q.LABELS)}
        if a.mode == "table":
            print(f"sovctx {a.cmd}: {err['error']}\nTry: {err['hint']}", file=sys.stderr)
        else:
            print(json.dumps(err), file=sys.stderr)
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:  # `sovctx ... | head` closes the pipe early; not an error
        sys.stderr.close()
        sys.exit(0)
