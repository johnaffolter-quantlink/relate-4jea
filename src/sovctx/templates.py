"""Query templates: parameterized Cypher with typed slots, stored in the graph, runnable by a form, an agent or an ad hoc caller.

A template is data: id, title, description, Cypher with `$slot` parameters (values are always bound, never spliced) and `{{slot}}`
placeholders (only for `int` bounds and `enum` values, validated first), the slots with types and limits, the labels and
relationship types it touches, the Relate cookbook recipe it follows, and one example that must return rows (`selftest`).

Three ways in, one path out. Every statement, whatever its source, goes through `cypher_guard` (names exist, no APOC/GDS, parses)
before it runs:
  run_template(conn, id, values)     form or API: values validated against the slot types
  ask(conn, question)                agent-led: rank templates, fill slots from the question and the graph, run, remember
  adhoc(conn, cypher, params)        free Cypher: the guard report, then the rows if it is grounded

`load_templates(conn)` writes (:QueryTemplate)-[:TOUCHES]->(:Concept {id: "sc:<Label>"}) so the library is part of the graph and
agents can find a template by what it touches. `to_json()` is the form description for the UI. Saved runs reuse the harness Query
and Finding nodes (sovharness.qmem) when it is importable.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import relate

from . import cypher_guard as G
from . import queries as q

DOMAINS = ["law", "finance", "health", "assurance"]
LEVELS = ["state", "county"]
FACT_LABELS = ["Statute", "Opinion", "Event", "Rule", "Study", "Recommendation", "Jurisdiction"]


@dataclass
class Slot:
    name: str
    type: str  # string | int | float | date | id | enum | derived
    help: str = ""
    required: bool = True
    default: object = None
    min: float | None = None
    max: float | None = None
    values: list[str] = field(default_factory=list)  # enum
    label: str = ""  # id: label the node must have
    source: str = ""  # derived: "idf_seed:<slot>"
    splice: bool = False  # {{name}} in the Cypher instead of $name; int and enum only


@dataclass
class Template:
    id: str
    title: str
    description: str
    category: str
    cypher: str
    slots: list[Slot]
    touches_labels: list[str]
    touches_rels: list[str]
    cookbook: str
    example: dict
    keywords: list[str] = field(default_factory=list)


S = Slot
TEMPLATES: list[Template] = [
    Template(
        "latest-events",
        "Latest amendments",
        "The most recent amendment events, newest first, optionally one domain.",
        "recency",
        "MATCH (e:Event)-[:AMENDS]->(s:Statute) WHERE $domain IS NULL OR e.domain = $domain "
        "RETURN e.at AS effective, e.precision AS precision, s.text AS statute, e.domain AS domain "
        "ORDER BY e.start_d DESC, s.id LIMIT $n",
        [
            S("n", "int", "How many", default=10, min=1, max=100),
            S("domain", "enum", "Domain (optional)", False, None, values=DOMAINS),
        ],
        ["Event", "Statute"],
        ["AMENDS"],
        "agent-trajectory-timeline: latest N, integer/typed time, ties by key",
        {"n": 5},
        ["latest", "recent", "newest", "amendments", "events"],
    ),
    Template(
        "events-since",
        "Amendments since a date",
        "Amendments that took effect on or after a cutoff date.",
        "recency",
        "MATCH (e:Event)-[:AMENDS]->(s:Statute) WHERE e.start_d >= date($since) AND ($domain IS NULL OR e.domain = $domain) "
        "RETURN e.at AS effective, s.text AS statute, e.domain AS domain ORDER BY e.start_d DESC LIMIT $n",
        [
            S("since", "date", "Cutoff, YYYY-MM-DD"),
            S("domain", "enum", "Domain (optional)", False, None, values=DOMAINS),
            S("n", "int", "Max rows", default=25, min=1, max=200),
        ],
        ["Event", "Statute"],
        ["AMENDS"],
        "bitemporal-decisions: typed dates, valid time cutoff",
        {"since": "2020-01-01", "n": 5},
        ["since", "after", "cutoff", "date", "amendments"],
    ),
    Template(
        "latest-decisions",
        "Latest decisions",
        "The most recent court decisions in the graph, optionally one jurisdiction code.",
        "recency",
        "MATCH (o:Opinion) WHERE $jurisdiction IS NULL OR o.jurisdiction = $jurisdiction "
        "RETURN o.text AS decision, o.decided AS decided, o.court AS court ORDER BY o.decided_d DESC, o.id LIMIT $n",
        [
            S("n", "int", "How many", default=10, min=1, max=100),
            S("jurisdiction", "string", "Jurisdiction (optional)", False),
        ],
        ["Opinion"],
        [],
        "agent-trajectory-timeline: latest N",
        {"n": 5},
        ["latest", "recent", "decisions", "opinions", "cases"],
    ),
    Template(
        "amendment-chain",
        "Amendment chain of a provision",
        "Amendments of one provision in order, then the amendments reachable 2..N steps ahead (supersession chain).",
        "history",
        "MATCH (a:Event {statute: $statute}) ((x)-[:NEXT]->(y)){2,{{steps}}} (z:Event) "
        "RETURN a.at AS from_event, z.at AS reached, size(x) AS steps ORDER BY from_event, steps LIMIT $n",
        [
            S("statute", "id", "Statute id, e.g. statute:C.R.S. § 39-26-105", label="Statute"),
            S("steps", "int", "Max steps ahead", default=4, min=2, max=8, splice=True),
            S("n", "int", "Max rows", default=20, min=1, max=100),
        ],
        ["Event"],
        ["NEXT"],
        "codebase-context-graph: SUPERSEDES{0,3} as a quantified path pattern",
        {"statute": "statute:C.R.S. § 39-26-105", "steps": 3, "n": 5},
        ["chain", "history", "supersession", "sequence", "amendments"],
    ),
    Template(
        "rests-on",
        "What rests on a node",
        "Everything, in any domain, that rests on a node within N hops.",
        "support",
        "MATCH (d) (()-[r:RESTS_ON]->()){1,{{hops}}} (t {id: $id}) "
        "RETURN d.domain AS domain, labels(d)[0] AS kind, count(DISTINCT d) AS nodes, min(size(r)) AS min_hops "
        "ORDER BY min_hops, domain, kind LIMIT $n",
        [
            S("id", "id", "Node id, e.g. statute:Tex. Tax Code § 151.051", label="Statute"),
            S("hops", "int", "Max hops", default=4, min=1, max=6, splice=True),
            S("n", "int", "Max rows", default=20, min=1, max=100),
        ],
        ["Statute", "Opinion", "Rule"],
        ["RESTS_ON"],
        "dependency-blast-radius: quantified path pattern with bounds",
        {"id": "statute:Tex. Tax Code § 151.051", "hops": 4, "n": 5},
        ["rests", "depends", "dependents", "relies", "support", "blast"],
    ),
    Template(
        "stale-support",
        "Stale support with reasons",
        "Items whose support went stale, with the reason, one domain.",
        "support",
        "MATCH (a)-[r:RESTS_ON {stale: true}]->(b) WHERE a.domain = $domain "
        "RETURN labels(a)[0] AS kind, coalesce(a.text, a.id) AS item, b.id AS support, r.stale_reason AS why LIMIT $n",
        [S("domain", "enum", "Domain", values=DOMAINS), S("n", "int", "Max rows", default=20, min=1, max=100)],
        ["Opinion", "Rule", "Recommendation", "Statute"],
        ["RESTS_ON"],
        "dependency-blast-radius: what is at risk",
        {"domain": "law", "n": 5},
        ["stale", "outdated", "amended", "retracted", "risk", "flagged"],
    ),
    Template(
        "idf-seed-hops",
        "Find by words, then follow the graph",
        "The rarest word of the phrase seeds the search (IDF: fewest matches wins); then what rests on the seeds within N hops.",
        "discovery",
        "MATCH (s:Statute) WHERE toLower(s.text) CONTAINS $seed WITH s ORDER BY s.id LIMIT $seeds "
        "MATCH (d) (()-[r:RESTS_ON]->()){1,{{hops}}} (s) "
        "RETURN s.text AS seed_node, labels(d)[0] AS kind, count(DISTINCT d) AS nodes ORDER BY nodes DESC LIMIT $n",
        [
            S("phrase", "string", "Words to look for, e.g. Tax Code 151"),
            S("seed", "derived", "Rarest word of the phrase", source="idf_seed:phrase"),
            S("seeds", "int", "Seed nodes", default=5, min=1, max=20),
            S("hops", "int", "Max hops", default=3, min=1, max=5, splice=True),
            S("n", "int", "Max rows", default=10, min=1, max=50),
        ],
        ["Statute", "Opinion"],
        ["RESTS_ON"],
        "codebase-context-graph: text search finds the start, short bounded links answer",
        {"phrase": "Tax Code 151", "seeds": 5, "hops": 3, "n": 5},
        ["find", "about", "words", "topic", "search", "related"],
    ),
    Template(
        "shortest-path",
        "Shortest connection between two nodes",
        "One shortest path between two nodes over the support, amendment and jurisdiction links, either direction.",
        "paths",
        "MATCH (a:{{from_label}} {id: $from_id}) MATCH (b:{{to_label}} {id: $to_id}) "
        "MATCH p = ANY SHORTEST (a)-[:RESTS_ON|AMENDS|OUTDATES|IN_JURISDICTION|PART_OF]-{1,{{max_hops}}}(b) "
        "RETURN length(p) AS hops, [n IN nodes(p) | n.id] AS path",
        [
            S("from_label", "enum", "From label", values=FACT_LABELS, splice=True),
            S("from_id", "id", "From node id", label="from_label"),
            S("to_label", "enum", "To label", values=FACT_LABELS, splice=True),
            S("to_id", "id", "To node id", label="to_label"),
            S("max_hops", "int", "Max hops", default=6, min=1, max=8, splice=True),
        ],
        ["Statute", "Opinion", "Event", "Jurisdiction"],
        ["RESTS_ON", "AMENDS", "OUTDATES", "IN_JURISDICTION", "PART_OF"],
        "dependency-blast-radius: SHORTEST path selector",
        {
            "from_label": "Opinion",
            "from_id": "opinion:cap:9488519",
            "to_label": "Statute",
            "to_id": "statute:Tex. Tax Code § 151.052",
            "max_hops": 4,
        },
        ["path", "connection", "between", "connected", "link", "shortest"],
    ),
    Template(
        "as-of",
        "Decisions in scope on a date",
        "Which decisions on a statute existed on a date, and how many amendments had already taken effect after each.",
        "history",
        "MATCH (s:Statute {id: $statute}) MATCH (o:Opinion)-[:RESTS_ON]->(s) WHERE o.decided_d <= date($on) "
        "OPTIONAL MATCH (e:Event)-[:AMENDS]->(s) WHERE e.end_d <= date($on) AND e.start_d > o.decided_d "
        "RETURN o.text AS decision, o.decided AS decided, count(e) AS amendments_since ORDER BY amendments_since DESC, decided LIMIT $n",
        [
            S("statute", "id", "Statute id", label="Statute"),
            S("on", "date", "As-of date, YYYY-MM-DD"),
            S("n", "int", "Max rows", default=20, min=1, max=100),
        ],
        ["Statute", "Opinion", "Event"],
        ["RESTS_ON", "AMENDS"],
        "bitemporal-decisions: what was believed on a date",
        {"statute": "statute:Tex. Tax Code § 151.051", "on": "2015-01-01", "n": 5},
        ["as of", "on date", "believed", "in force", "back then"],
    ),
    Template(
        "nearby-counties",
        "Counties near a point",
        "Counties within a radius of a latitude and longitude, nearest first.",
        "geo",
        "MATCH (j:Jurisdiction {level: 'county'}) WITH j, point.distance(j.loc, point({latitude: $lat, longitude: $lon})) / 1000 AS km "
        "WHERE km <= $km RETURN j.text AS county, j.geoid AS geoid, round(km) AS km ORDER BY km LIMIT $n",
        [
            S("lat", "float", "Latitude", min=-90, max=90),
            S("lon", "float", "Longitude", min=-180, max=180),
            S("km", "float", "Radius in km", default=100, min=1, max=1000),
            S("n", "int", "Max rows", default=20, min=1, max=100),
        ],
        ["Jurisdiction"],
        [],
        "nearby-places: point.distance",
        {"lat": 30.27, "lon": -97.74, "km": 60, "n": 5},
        ["near", "nearby", "within", "km", "counties", "distance"],
    ),
]
BY_ID = {t.id: t for t in TEMPLATES}


class SlotError(q.QueryError):
    pass


# ---------- slots ----------


def idf_seed(conn, phrase: str, label: str = "Statute") -> str | None:
    """Rarest informative word of `phrase`: the one that matches the fewest nodes (but at least one)."""
    words = sorted({w for w in re.findall(r"[a-z0-9][a-z0-9.\-]{2,}", phrase.lower())})
    best = None
    for w in words:
        n = q.run(conn, f"MATCH (n:{label}) WHERE toLower(n.text) CONTAINS $w RETURN count(n) AS n", {"w": w}, 1)[
            "rows"
        ][0]["n"]
        if n and (best is None or n < best[0]):
            best = (n, w)
    return best[1] if best else None


def _coerce(conn, t: Template, s: Slot, v, values: dict):
    def bad(msg, hint=""):
        return SlotError(
            f"{t.id}: slot {s.name}: {msg}", hint or f"see the template's slot list: {s.help or s.type}", 2
        )

    if s.type == "int":
        try:
            v = int(v)
        except (TypeError, ValueError):
            raise bad(f"{v!r} is not an integer") from None
        if (s.min is not None and v < s.min) or (s.max is not None and v > s.max):
            raise bad(f"{v} is outside {s.min}..{s.max}")
    elif s.type == "float":
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise bad(f"{v!r} is not a number") from None
        if (s.min is not None and v < s.min) or (s.max is not None and v > s.max):
            raise bad(f"{v} is outside {s.min}..{s.max}")
    elif s.type == "date":
        if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise bad(f"{v!r} is not YYYY-MM-DD")
    elif s.type == "enum":
        if v not in s.values:
            raise bad(f"{v!r} is not one of {s.values}")
    elif s.type == "string":
        if not isinstance(v, str) or not v.strip() or len(v) > 300:
            raise bad("empty or longer than 300 characters")
        v = v.strip()
    elif s.type == "id":
        label = values.get(s.label, s.label)  # a label name, or the name of another slot that holds one
        if (
            not isinstance(v, str)
            or not q.run(conn, f"MATCH (n:{label} {{id: $i}}) RETURN 1 AS x", {"i": v}, 1)["rows"]
        ):
            raise bad(f"no {label} with id {v!r}", f"close ids: {q._close(conn, str(v))}")
    return v


def fill(conn, t: Template, values: dict) -> dict:
    """Validated slot values, defaults applied, derived slots computed. Unknown slot names are refused."""
    known = {s.name for s in t.slots}
    extra = set(values) - known
    if extra:
        raise SlotError(f"{t.id}: unknown slot(s) {sorted(extra)}", f"slots: {sorted(known)}", 2)
    out: dict = {}
    for s in t.slots:  # declaration order: enum slots a later id slot depends on come first
        if s.type == "derived":
            kind, src = s.source.split(":")
            out[s.name] = idf_seed(conn, str(out.get(src, "")))
            if out[s.name] is None:
                raise SlotError(f"{t.id}: no word of {out.get(src)!r} matches any text", "try other words", 2)
            continue
        v = values.get(s.name, s.default)
        if v is None:
            if s.required:
                raise SlotError(f"{t.id}: slot {s.name} is required", s.help, 2)
            out[s.name] = None
            continue
        out[s.name] = _coerce(conn, t, s, v, out)
    return out


def render(t: Template, vals: dict) -> tuple[str, dict]:
    text = t.cypher
    for s in t.slots:
        if s.splice:
            text = text.replace("{{" + s.name + "}}", str(vals[s.name]))
    params = {s.name: vals[s.name] for s in t.slots if not s.splice and s.name in re.findall(r"\$(\w+)", t.cypher)}
    return text, params


# ---------- run ----------


def run_template(conn, template_id: str, values: dict | None = None, limit: int = 100) -> dict:
    t = BY_ID.get(template_id)
    if t is None:
        raise q.QueryError(f"unknown template {template_id!r}", f"templates: {sorted(BY_ID)}", 2)
    vals = fill(conn, t, values or {})
    text, params = render(t, vals)
    G.enforce(conn, text, params)  # same gate as ad hoc Cypher
    out = q.run(conn, text, params, limit)
    return {"template": t.id, "cypher": text, "params": params, "cookbook": t.cookbook, **out}


def adhoc(conn, cypher: str, params: dict | None = None, run: bool = True, limit: int = 100) -> dict:
    """Free Cypher. Returns the guard report; runs it only when it is grounded (and `run`)."""
    rep = G.check(conn, cypher, params)
    out = {"report": rep.as_dict(), "ran": False}
    if rep.ok and run:
        out |= q.run(conn, cypher, params, limit) | {"ran": True}
    return out


def selftest(conn) -> list[dict]:
    """Each template's example must pass the guard and return rows on this store."""
    res = []
    for t in TEMPLATES:
        try:
            r = run_template(conn, t.id, t.example, 5)
            res.append({"id": t.id, "ok": bool(r["rows"]), "rows": len(r["rows"])})
        except Exception as e:  # report, do not stop
            res.append({"id": t.id, "ok": False, "why": str(e)[:160]})
    return res


# ---------- agent-led ----------


CUES = [  # (regex over the lower-cased question, template, weight): intent phrases beat single shared words
    (r"\b(since|after|from)\b.*\d{4}-\d{2}-\d{2}|\bsince\b", "events-since", 5),
    (r"\b(as of|in force on|believed on|back in|on)\b.*\d{4}-\d{2}-\d{2}", "as-of", 5),
    (r"\b(rests? on|depends? on|dependents?|relies on|blast radius|what breaks)\b", "rests-on", 5),
    (r"\b(latest|recent|newest|last)\b.*\b(amendments?|events?|changes?)\b", "latest-events", 5),
    (r"\b(latest|recent|newest|last)\b.*\b(decisions?|cases?|opinions?)\b", "latest-decisions", 5),
    (r"\b(shortest|path|connection|connected|between)\b", "shortest-path", 5),
    (r"\b(chain|sequence|successive|then amended)\b", "amendment-chain", 5),
    (r"\b(stale|outdated|retracted|flagged|at risk)\b", "stale-support", 5),
    (r"\b(near|nearby|within \d+ ?km|miles?|counties)\b", "nearby-counties", 5),
    (r"\b(find|about|related to|topic)\b", "idf-seed-hops", 3),
]


def suggest(question: str, k: int = 3) -> list[dict]:
    low = question.lower()
    words = set(re.findall(r"[a-z0-9]{3,}", low))
    scored = []
    for t in TEMPLATES:
        pool = set(t.keywords) | set(re.findall(r"[a-z0-9]{3,}", f"{t.title} {t.description}".lower()))
        s = len(words & pool) + sum(w for rx, tid, w in CUES if tid == t.id and re.search(rx, low))
        scored.append((s, t))
    scored.sort(key=lambda x: (-x[0], x[1].id))
    return [{"id": t.id, "title": t.title, "score": s} for s, t in scored[:k] if s > 0]


def _citation(question: str):
    from .align import canon_key

    toks = question.replace("?", " ").split()
    for size in range(7, 1, -1):
        for i in range(len(toks) - size + 1):
            cand = " ".join(toks[i : i + size]).strip(".,;")
            if canon_key(cand):
                return cand
    return None


def extract(conn, t: Template, question: str) -> tuple[dict, dict]:
    """Slot values the question and the graph give: dates, counts, domain words, citations resolved to ids, words for IDF seeds."""
    vals: dict = {}
    notes: dict = {}
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", question)
    low = question.lower()
    count = re.search(
        r"(?:latest|last|top|first|newest|most recent)\s+(\d{1,3})\b|\b(\d{1,3})\s+(?:latest|newest|most recent)", low
    )
    nums = [int(next(g for g in count.groups() if g))] if count else []
    cite = _citation(question)
    sid = q.resolve(conn, cite).get("id") if cite else None
    prefix_label = {"opinion": "Opinion", "statute": "Statute", "event": "Event", "rule": "Rule", "study": "Study"}
    ents = [
        (prefix_label[m.group(1)], m.group(0).rstrip(".,;?"))
        for m in re.finditer(r"\b(opinion|statute|event|rule|study):\S+", question)
    ]
    if sid and sid not in [e[1] for e in ents]:
        ents.append(("Statute", sid))
    if len(ents) >= 2 and any(s.name == "from_id" for s in t.slots):
        vals.update(from_label=ents[0][0], from_id=ents[0][1], to_label=ents[1][0], to_id=ents[1][1])
    km = re.search(r"(\d+(?:\.\d+)?)\s*km", low)
    pair = re.search(r"(-?\d{1,2}\.\d+)[,\s]+(-?\d{1,3}\.\d+)", question)
    if pair:
        vals.update(lat=float(pair.group(1)), lon=float(pair.group(2)))
    else:  # a county named in the question is a point in the graph
        for w in re.findall(r"\b[A-Z][a-z]{3,}\b", question):
            hit = q.run(
                conn,
                "MATCH (j:Jurisdiction {level: 'county'}) WHERE j.text STARTS WITH $w RETURN j.lat AS lat, j.lon AS lon LIMIT 1",
                {"w": w + " "},
                1,
            )["rows"]
            if hit:
                vals.update(lat=hit[0]["lat"], lon=hit[0]["lon"])
                break
    if km:
        vals["km"] = float(km.group(1))
    for s in t.slots:
        if s.type == "date" and dates:
            vals[s.name] = dates.pop(0)
        elif s.type == "enum" and s.values == DOMAINS:
            hit = [d for d in DOMAINS if d in low]
            if hit:
                vals[s.name] = hit[0]
        elif s.name == "n" and nums:
            vals["n"] = nums[0]
        elif s.type == "id" and s.label == "Statute" and sid:
            vals[s.name] = sid
        elif s.name == "phrase":
            vals["phrase"] = re.sub(r"(?i)\b(find|about|related|what|which|the|and|of|is|are)\b", " ", question).strip()
    return vals, notes


def ask(conn, question: str, agent: str = "agent", save: bool = False, limit: int = 50) -> dict:
    """Pick a template, fill its slots from the question and the graph, run it. Missing slots come back as a form to complete.
    With save=True (conn must be writable, a fork) the run is kept as a Query node (sovharness.qmem) for the next agent."""
    ranked = suggest(question)
    if not ranked:
        return {"status": "no-template", "hint": "rephrase, or use adhoc() with Cypher", "templates": sorted(BY_ID)}
    attempts = []
    for r in ranked:  # the best-ranked template whose required slots the question and the graph can fill
        if r["score"] * 2 < ranked[0]["score"]:
            break  # a much weaker match is a guess, not an answer
        t = BY_ID[r["id"]]
        vals, notes = extract(conn, t, question)
        missing = [
            s.name for s in t.slots if s.required and s.default is None and s.type != "derived" and s.name not in vals
        ]
        attempts.append((t, vals, missing, notes))
    complete = next((a for a in attempts if not a[2]), None)
    if complete is None:
        t, vals, missing, notes = attempts[0]
        return {"status": "needs-slots", "template": t.id, "have": vals, "missing": missing, "alternatives": ranked[1:]}
    t, vals, missing, notes = complete
    try:
        out = run_template(conn, t.id, vals, limit)
    except SlotError as e:
        return {"status": "invalid-slot", "template": t.id, "have": vals, "error": str(e), "hint": e.hint}
    res = {"status": "ok", "ranked": ranked, "filled_from": notes, **out}
    if save:
        res["memory"] = _remember(conn, agent, t, question, out)
    return res


def _remember(conn, agent, t: Template, question: str, out: dict) -> dict:
    try:
        from sovharness import qmem
    except ImportError:
        return {"saved": False, "why": "sovharness.qmem not importable"}
    r = qmem.save_query(
        conn,
        agent,
        f"template:{t.id}",
        f"{t.title}: {question[:120]}",
        out["cypher"],
        out["params"],
        out["rows"][:20],
        "template",
    )
    G.invalidate(conn)
    return {"saved": True, **r}


# ---------- graph + UI ----------


def load_templates(conn) -> dict:
    """MERGE the library into the graph: QueryTemplate nodes, TOUCHES edges to Concept nodes (sc:<Label>) and RelType nodes."""
    conn.execute("CREATE INDEX IF NOT EXISTS FOR (n:QueryTemplate) ON (n.id)")
    conn.execute("CREATE INDEX IF NOT EXISTS FOR (n:Concept) ON (n.id)")
    n_edges = 0
    for t in TEMPLATES:
        conn.execute(
            "MERGE (x:QueryTemplate {id: $id}) SET x.title = $title, x.description = $d, x.category = $c, x.cypher = $cy, "
            "x.slots = $sl, x.cookbook = $cb, x.example = $ex",
            {
                "id": "qt:" + t.id,
                "title": t.title,
                "d": t.description,
                "c": t.category,
                "cy": t.cypher,
                "sl": json.dumps([vars(s) for s in t.slots]),
                "cb": t.cookbook,
                "ex": json.dumps(t.example),
            },
        )
        for lab in t.touches_labels:
            conn.execute(
                "MATCH (x:QueryTemplate {id: $t}) MERGE (c:Concept {id: $c}) ON CREATE SET c.name = $n, c.kind = 'label' "
                "MERGE (x)-[:TOUCHES]->(c)",
                {"t": "qt:" + t.id, "c": "sc:" + lab, "n": lab},
            )
            n_edges += 1
        for rel in t.touches_rels:
            conn.execute(
                "MATCH (x:QueryTemplate {id: $t}) MERGE (c:Concept {id: $c}) ON CREATE SET c.name = $n, c.kind = 'relationship' "
                "MERGE (x)-[:TOUCHES]->(c)",
                {"t": "qt:" + t.id, "c": "rel:" + rel, "n": rel},
            )
            n_edges += 1
    G.invalidate(conn)  # new labels: the guard must re-read the schema
    return {"templates": len(TEMPLATES), "touches_edges": n_edges}


def templates_touching(conn, name: str) -> list[dict]:
    return q.run(
        conn,
        "MATCH (x:QueryTemplate)-[:TOUCHES]->(c:Concept {name: $n}) RETURN x.id AS id, x.title AS title, x.category AS category ORDER BY id",
        {"n": name},
    )["rows"]


def to_json() -> dict:
    """What a UI needs to render a form per template: slot type, bounds, enum values, defaults, id pickers, an example."""
    widget = {
        "int": "number",
        "float": "number",
        "date": "date",
        "enum": "select",
        "string": "text",
        "id": "node-picker",
        "derived": "hidden",
    }
    return {
        "version": 1,
        "templates": [
            {
                "id": t.id,
                "title": t.title,
                "description": t.description,
                "category": t.category,
                "cookbook": t.cookbook,
                "touches": {"labels": t.touches_labels, "relationships": t.touches_rels},
                "cypher": t.cypher,
                "example": t.example,
                "slots": [
                    {
                        k: v
                        for k, v in {
                            "name": s.name,
                            "type": s.type,
                            "widget": widget[s.type],
                            "help": s.help,
                            "required": s.required and s.default is None and s.type != "derived",
                            "default": s.default,
                            "min": s.min,
                            "max": s.max,
                            "values": s.values or None,
                            "label": s.label or None,
                            "derivedFrom": s.source or None,
                        }.items()
                        if v not in (None, "", [])
                    }
                    for s in t.slots
                ],
            }
            for t in TEMPLATES
        ],
    }


# ---- MCP and CLI surface (same registry shape as cookbookapi) ----------------------------------------------------------

S_ = {"type": "string"}
MCP_TOOLS = {
    "sovctx_templates": (
        "Query-template library: list every template with its slots, or one by id. Use before writing Cypher.",
        {"id": S_},
        [],
    ),
    "sovctx_template_run": (
        "Run a query template by id with slot values (a JSON object). Values are validated and bound; the statement passes the schema guard.",
        {"id": S_, "values": {"type": "object"}},
        ["id"],
    ),
    "sovctx_template_ask": (
        "Agent-led: give a question; the best template is picked, its slots are filled from the question and the graph, and it runs. Missing slots come back as a form.",
        {"question": S_},
        ["question"],
    ),
}


def lookup(conn, name, a):
    """Dispatch for mcp_server: a zero-argument callable, or None for other tools."""
    if name == "sovctx_templates":
        return lambda: (
            to_json()
            if "id" not in a
            else next((t for t in to_json()["templates"] if t["id"] == a["id"]), {"error": "unknown template"})
        )
    if name == "sovctx_template_run":
        a["id"]
        return lambda: run_template(conn, a["id"], a.get("values") or {})
    if name == "sovctx_template_ask":
        a["question"]
        return lambda: ask(conn, a["question"])
    return None


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(
        prog="python3 -m sovctx.templates", description="Query templates for the Query editor."
    )
    ap.add_argument("--json", action="store_true", help="print the form description the UI renders")
    ap.add_argument(
        "--load", metavar="DB", help="write the library into this store as QueryTemplate nodes (use a copy or fork)"
    )
    a = ap.parse_args(argv)
    if a.load:
        conn = relate.connect(a.load)
        print(json.dumps(load_templates(conn)))
        conn.close()
    else:
        print(
            json.dumps(to_json(), indent=1, ensure_ascii=False)
            if a.json
            else "\n".join(f"{t.id:18} {t.title}" for t in TEMPLATES)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
