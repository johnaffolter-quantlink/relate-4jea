"""Grounding: every claim a model makes must land on the graph, or it is refused.

A claim is a number, a date, a named entity or a node id inside model text (an answer, a finding, a draft). Each one is
checked against three things the model cannot invent:

  the ledger      what tools actually returned in this session (rows, the query and params that produced them,
                  the facts version of the store at the time). Numbers are allowed ONLY if a ledger cell holds them.
  the graph       a deterministic re-run of the canonical query for that predicate, written here, not by the model.
  the ontology    the relationship path behind the predicate must exist in the store's schema signature
                  ((:Label)-[:TYPE]->(:Label) triples actually present), and the subject node must carry the expected
                  label and alignment class (e.g. Filing aligns fibo-fbc:RegulatoryReport).

Per-claim booleans (names shared with the cookbook grounding map, so the page badge can show counts):
  cited        a ledger cell from this session supports it (same subject, same predicate column)
  exists       every node it names exists; the entity it names is the one the graph links to the subject
  reproduced   the deterministic re-run returns the same value
  fresh        the ledger row was read at the store's current facts version (nothing changed since)
  schema_ok    the predicate's relationship path is in the schema signature and the subject has the expected type
  entity_band  for names: exact 1.0, token match >= 0.85 "match", >= 0.6 "review", else "none" (never auto-merged)

Status per claim: grounded (cited and reproduced and exists and schema_ok), contradicted (the graph says otherwise),
unsupported (the graph may agree but nothing in the ledger showed it to the model: right by luck is not grounded),
untyped (a number with no predicate the ontology knows).

Score (0..1, shown with its parts, never alone):
  0.40 * support      grounded claims / claims
  0.20 * ontology     claims with schema_ok / claims
  0.20 * reproduced   ledger-backed claims whose re-run agrees / ledger-backed claims
  0.20 * freshness    ledger rows read at the current facts version / ledger rows used
Verdict: accept only if no claim is contradicted, unsupported or untyped, at least one claim is grounded, and
score >= ACCEPT (0.8). Otherwise abstain, with the reasons and what to run. Citation or abstain: there is no third way.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

ACCEPT = 0.8
WEIGHTS = {"support": 0.40, "ontology": 0.20, "reproduced": 0.20, "freshness": 0.20}


# ------------------------------------------------------------------------------------------------------------- ontology
@dataclass(frozen=True)
class Predicate:
    """A typed fact a model may state about a subject node. The ontology path and canonical query are fixed here."""

    name: str
    kind: str  # count | date | entity
    cue: str  # regex over the words around the value
    columns: tuple  # ledger column names that carry this predicate
    subject_label: str
    subject_align: str  # expected alignment class on the subject node ('' = not checked)
    path: tuple  # ((src, TYPE, dst), ...) that must exist in the schema signature
    cypher: str  # canonical, parameterized by $id; returns v (and for entities: id, align, source)
    params: tuple = ()  # extra query parameters the claim depends on (e.g. date for "as of"); passed to ground(params=...)


FINANCE = (
    Predicate(
        "facts_lost_footing",
        "count",
        r"lost footing|non-?relian|no longer (be )?relied|stale|unreliable|restat|xbrl|facts?",
        ("facts_lost_footing", "lost", "stale_facts", "facts_lost"),
        "Filing",
        "fibo-fbc:RegulatoryReport",
        (("Fact", "RESTS_ON", "Filing"),),
        "MATCH (x:Fact)-[:RESTS_ON {stale: true}]->(fl:Filing {id: $id}) RETURN count(DISTINCT x) AS v",
    ),
    Predicate(
        "exhibit21_subsidiaries",
        "count",
        r"subsidiar|exhibit 21|ex-?21",
        ("exhibit21_subsidiaries", "subs", "subsidiaries"),
        "Filing",
        "fibo-fbc:RegulatoryReport",
        (("Filing", "FILED_BY", "Company"), ("Company", "HAS_SUBSIDIARY", "LegalEntity")),
        "MATCH (fl:Filing {id: $id})-[:FILED_BY]->(co:Company) OPTIONAL MATCH (co)-[:HAS_SUBSIDIARY]->(s:LegalEntity) RETURN count(DISTINCT s) AS v",
    ),
    Predicate(
        "notice_dates",
        "date",
        r"notice|8-k|4\.02|issued|filed|non-?relian|on",
        ("notice_dates", "ev", "issue_date", "dates"),
        "Filing",
        "fibo-fbc:RegulatoryReport",
        (("Event", "AMENDS", "Filing"),),
        "MATCH (e:Event)-[:AMENDS]->(fl:Filing {id: $id}) RETURN collect(DISTINCT e.issue_date) AS v",
    ),
    Predicate(
        "company",
        "entity",
        r"",
        ("company", "filer", "name"),
        "Filing",
        "fibo-fbc:RegulatoryReport",
        (("Filing", "FILED_BY", "Company"),),
        "MATCH (fl:Filing {id: $id})-[:FILED_BY]->(co:Company) RETURN co.name AS v, co.id AS id, co.align AS align, co.source AS source",
    ),
)
LAW = (
    Predicate(
        "outdated_by_date",
        "count",
        r"as of|by then|by that date|had been passed",
        ("outdated_by_then",),
        "Statute",
        "",
        (("Opinion", "RESTS_ON", "Statute"), ("Event", "AMENDS", "Statute")),
        "MATCH (s:Statute {id: $id}) MATCH (o:Opinion)-[:RESTS_ON]->(s) WHERE o.decided_d <= date($date) "
        "OPTIONAL MATCH (e:Event)-[:AMENDS]->(s) WHERE e.end_d <= date($date) AND e.start_d > o.decided_d "
        "WITH o, count(e) AS k RETURN sum(CASE WHEN k > 0 THEN 1 ELSE 0 END) AS v",  # same rule as queries.as_of
        ("date",),
    ),
    Predicate(
        "amended_dates",
        "date",
        r"amend|chang|revis|effective|enact",
        ("amended_dates", "amended", "at", "dates", "last_amended", "events", "amended_latest"),
        "Statute",
        "",
        (("Event", "AMENDS", "Statute"),),
        "MATCH (e:Event)-[:AMENDS]->(s:Statute {id: $id}) RETURN collect(DISTINCT e.at) AS v",
    ),
    Predicate(
        "stale_opinions",
        "count",
        r"stale|outdated|flag|predat|before the (last )?amend|may no longer",
        ("stale", "flagged", "stale_opinions", "stale_support", "flagged_dependents"),
        "Statute",
        "",
        (("Opinion", "RESTS_ON", "Statute"),),
        "MATCH (o:Opinion)-[:RESTS_ON {stale: true}]->(s:Statute {id: $id}) RETURN count(DISTINCT o) AS v",
    ),
    Predicate(
        "opinions_resting",
        "count",
        r"opinion|case|decision|rest|depend|cit",
        ("dependents", "opinions", "opinions_resting", "n"),
        "Statute",
        "",
        (("Opinion", "RESTS_ON", "Statute"),),
        "MATCH (o:Opinion)-[:RESTS_ON]->(s:Statute {id: $id}) RETURN count(DISTINCT o) AS v",
    ),
    Predicate(
        "amendment_count",
        "count",
        r"chang|amend|revis|times",
        ("changes", "amendment_count", "amendments"),
        "Statute",
        "",
        (("Event", "AMENDS", "Statute"),),
        "MATCH (e:Event)-[:AMENDS]->(s:Statute {id: $id}) RETURN count(DISTINCT e.at) AS v",
    ),
    Predicate(
        "dependents_total",
        "count",
        r"rest|depend|affect|items|reach",
        ("dependents_total",),
        "Statute",
        "",
        (("Opinion", "RESTS_ON", "Statute"),),
        "MATCH (x)-[:RESTS_ON*1..8]->(s:Statute {id: $id}) RETURN count(DISTINCT x) AS v",  # same reach as queries.dependents
    ),
    Predicate(
        "supports_total",
        "count",
        r"rests? on|laws?|supports?",
        ("supports_total",),
        "Opinion",
        "",
        (("Opinion", "RESTS_ON", "Statute"),),
        "MATCH (o:Opinion {id: $id})-[:RESTS_ON]->(s) RETURN count(DISTINCT s) AS v",
    ),
    Predicate(
        "stale_supports",
        "count",
        r"amended after|since the decision|lost footing|stale",
        ("stale_supports",),
        "Opinion",
        "",
        (("Opinion", "RESTS_ON", "Statute"),),
        "MATCH (o:Opinion {id: $id})-[:RESTS_ON {stale: true}]->(s) RETURN count(DISTINCT s) AS v",
    ),
    Predicate(
        "state_flagged",
        "count",
        r"flag",
        ("flagged",),
        "Jurisdiction",
        "",
        (("Opinion", "IN_JURISDICTION", "Jurisdiction"), ("Opinion", "RESTS_ON", "Statute")),
        "MATCH (j:Jurisdiction {id: $id}) MATCH (o:Opinion)-[:IN_JURISDICTION]->(j) "
        "WHERE EXISTS { (o)-[:RESTS_ON {stale: true}]->(:Statute) } RETURN count(DISTINCT o) AS v",  # same rule as queries.jurisdictions
    ),
    Predicate(
        "state_decisions",
        "count",
        r"decisions?|cases?|opinions?",
        ("decisions",),
        "Jurisdiction",
        "",
        (("Opinion", "IN_JURISDICTION", "Jurisdiction"),),
        "MATCH (j:Jurisdiction {id: $id}) MATCH (o:Opinion)-[:IN_JURISDICTION]->(j) RETURN count(DISTINCT o) AS v",
    ),
)
PREDICATES = FINANCE + LAW


def pack_for(label):
    """Predicates the ontology defines for a subject of this label (the subject's type decides what may be claimed)."""
    return tuple(p for p in PREDICATES if p.subject_label == label) or FINANCE


# tokens that look numeric but are names of things, not quantities
NOT_QUANTITY = re.compile(
    r"(?:\$\s?\d[\d,]*(?:\.\d+)?(?:\s*(?:million|billion|thousand|bn|m|k)\b)?|\b\d[\d,]*(?:\.\d+)?\s*(?:million|billion|thousand)\b|\b\d+(?:\.\d+)?\s?%)"  # money: verifiers.money_claims
    r"|\b(?:geoid\s*:?\s*\d{2,12}|rs\d+|vcv\d+(?:\.\d+)?|pmid:?\s*\d+|8-K|10-K|10-Q|20-F|S-1|item\s*\d+\.\d+|\d+\.\d+\b|exhibit\s*\d+|ex-?\d+|fy\s*\d{4}|q[1-4]|[a-z]+:[\w/.\-]+|\d{4}-\d{2}-\d{2}|top\s*\d+)",
    re.I,
)
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
NUM = re.compile(
    r"(?<![\w.\-/$])(\d{1,3}(?:,\d{3})+|\d+)(?![\w\-/%]|\.\d)"
)  # $ and % amounts are out of scope: untyped
NODE_ID = re.compile(r"\b([a-z][a-z0-9]*:[A-Za-z0-9][\w/.\-]*[A-Za-z0-9])")
ORG = re.compile(
    r"\b((?:[A-Za-z][\w&.\-]*,?\s+){1,4}(?i:Inc|Corp|Corporation|Co|Ltd|LLC|Holdings|Group|plc|N\.V\.|S\.A\.)\b\.?)"  # Acme Holdings, Inc.
    r"|\b(?:[Cc]ompany|[Ff]iler)\s*:?\s+'?([A-Z][\w&\-]*(?:\s+[A-Z][\w&\-]*)?)'?"  # "Company XYZ", "Company: ABC Corp"
)
US_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
STOP = {
    "inc",
    "corp",
    "corporation",
    "company",
    "co",
    "ltd",
    "llc",
    "holdings",
    "group",
    "plc",
    "the",
    "and",
    "of",
    "nv",
    "sa",
}


def _tokens(s):
    return {t for t in re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split() if t not in STOP and len(t) > 1}


def entity_band(said: str, canon: str) -> tuple[float, str]:
    a, b = _tokens(said), _tokens(canon)
    if not a or not b:
        return 0.0, "none"
    if a == b:
        return 1.0, "match"
    sim = len(a & b) / len(a | b)
    if (a <= b or b <= a) and a & b:  # "iLearningEngines" vs "iLearningEngines, Inc." after stop words
        sim = max(sim, 0.85)
    return round(sim, 2), "match" if sim >= 0.85 else "review" if sim >= 0.6 else "none"


# --------------------------------------------------------------------------------------------------------------- ledger
@dataclass
class Ledger:
    """What tools returned in this session. Only this can make a number citable."""

    entries: list = field(default_factory=list)

    def add(self, tool, rows, query=None, params=None, facts_version=None):
        if rows:
            self.entries.append(
                {
                    "i": len(self.entries),
                    "tool": tool,
                    "query": query,
                    "params": params or {},
                    "rows": rows,
                    "facts_version": facts_version,
                    "at": time.time(),
                }
            )

    def cells(self, subject):
        """(entry, column, value) for every row that mentions the subject id anywhere."""
        for e in self.entries:
            for row in e["rows"]:
                if not isinstance(row, dict):
                    continue
                if subject and subject not in json.dumps(row, default=str, ensure_ascii=False):
                    continue
                for k, v in row.items():
                    yield e, k, v

    def to_json(self):
        return [
            {k: e[k] for k in ("i", "tool", "query", "params", "facts_version")} | {"rows": len(e["rows"])}
            for e in self.entries
        ]


# ---------------------------------------------------------------------------------------------------------- extraction
def extract(text: str, pack=FINANCE) -> list[dict]:
    """Claims in text. Each number gets the predicate whose cue is nearest (same clause), else untyped."""
    claims = []
    for m in NODE_ID.finditer(text):
        claims.append({"kind": "id", "said": m.group(1), "span": m.span()})
    for m in DATE.finditer(text):
        claims.append(
            {
                "kind": "date",
                "said": m.group(1),
                "span": m.span(),
                "predicate": next((p.name for p in pack if p.kind == "date"), None),
            }
        )
    masked = NOT_QUANTITY.sub(lambda m: " " * len(m.group(0)), text)
    counts = [p for p in pack if p.kind == "count"]
    for m in NUM.finditer(masked):
        s, e = m.span()
        clause_start = max(text.rfind(c, 0, s) for c in ".;,(") + 1
        clause_end = min([x for x in (text.find(c, e) for c in ".;,)") if x != -1] or [len(text)])
        after, before = text[e:clause_end].lower(), text[clause_start:s].lower()
        best = None
        for p in counts:  # words right after the number win ("15 facts lost footing"), then words before it
            ma = re.search(p.cue, after)
            mb = re.search(p.cue, before)
            d = ma.start() if ma else (1000 + len(before) - mb.end() if mb else None)
            if d is not None and (best is None or d < best[0]):
                best = (d, p.name)
        val = m.group(1).replace(",", "")
        datep = next((p for p in pack if p.kind == "date"), None)
        if (
            datep
            and len(val) == 4
            and 1900 <= int(val) <= 2099
            and (best is None or re.search(datep.cue, before + after))
        ):
            claims.append(
                {"kind": "date", "said": val, "span": (s, e), "predicate": datep.name}
            )  # a year: matches any date in it
            continue
        claims.append({"kind": "count", "said": val, "span": (s, e), "predicate": best[1] if best else None})
    for m in US_DATE.finditer(text):
        iso = f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
        claims.append(
            {
                "kind": "date",
                "said": iso,
                "span": m.span(),
                "predicate": next((p.name for p in pack if p.kind == "date"), None),
            }
        )
    seen = []
    for m in ORG.finditer(text):
        name = (m.group(1) or m.group(2) or "").strip().strip("'").rstrip(",")
        name = re.sub(r"^(?:the|and|with|by|of|from|at)\s+", "", name, flags=re.I)
        if name and not any(a <= m.start() < b for a, b in seen):
            seen.append(m.span())
            claims.append({"kind": "entity", "said": name, "span": m.span(), "predicate": "company"})
    return claims


# ------------------------------------------------------------------------------------------------------------- scoring
_SIG_CACHE: dict = {}


def schema_signature(conn, key=None):
    """(:A)-[:T]->(:B) triples present in the store. Cached per store key (the facts version changes when data does)."""
    from sovctx import queries as q

    if key and key in _SIG_CACHE:
        return _SIG_CACHE[key]
    rows = q.run(
        conn, "MATCH (a)-[r]->(b) RETURN DISTINCT labels(a)[0] AS s, type(r) AS t, labels(b)[0] AS d", {}, 5000
    )["rows"]
    sig = {(r["s"], r["t"], r["d"]) for r in rows}
    if key:
        _SIG_CACHE[key] = sig
    return sig


def _canon(conn, p: Predicate, subject, params=None):
    from sovctx import queries as q

    extra = {k: (params or {}).get(k) for k in p.params}
    if any(v is None for v in extra.values()):
        return None, {"missing": [k for k, v in extra.items() if v is None]}
    rows = q.run(conn, p.cypher, {"id": subject, **extra}, 5)["rows"]
    if not rows:
        return None, {}
    r = rows[0]
    return r.get("v"), r


def _subject(conn, subject):
    from sovctx import queries as q

    rows = q.run(
        conn,
        "MATCH (n {id: $id}) RETURN labels(n)[0] AS label, n.align AS align, n.source AS source",
        {"id": subject},
        1,
    )["rows"]
    return rows[0] if rows else None


def _as_of(conn, subject):
    from sovctx import queries as q

    rows = q.run(
        conn,
        "MATCH (e:Event)-[:AMENDS]->(n {id: $id}) RETURN e.id AS id, coalesce(e.issue_date, e.at) AS d, e.source AS source ORDER BY d DESC",
        {"id": subject},
        1,
    )["rows"]
    return rows[0] if rows else None


def _cell_matches(kind, said, v):
    if kind == "date":
        vals = [str(x) for x in (v if isinstance(v, list) else [v])]
        return any(x == said or (len(said) == 4 and x.startswith(said)) for x in vals)
    try:
        return int(said) == int(v)
    except (TypeError, ValueError):
        return False


def ground(
    conn, text: str, subject: str | None, ledger: Ledger, pack=None, facts_version=None, checks=None, params=None
) -> dict:
    """Score `text` about `subject` (a node id) against the ledger, the graph and the schema signature.
    `checks`: domain verifiers (default: geo, health from verifiers.py when present; pass () to skip)."""
    from . import qmem, verifiers

    bad = verifiers.untrusted_entries(conn, ledger)  # rows from Cypher that invents schema are not evidence
    if bad:
        ledger = Ledger([e for e in ledger.entries if e["i"] not in bad])

    fv_now = facts_version or qmem.facts_version(conn)
    sig = schema_signature(conn, fv_now)
    subj = _subject(conn, subject) if subject else None
    pack = pack or pack_for(subj and subj["label"])
    by = {p.name: p for p in pack}
    claims = extract(text, pack)
    out = []
    for c in claims:
        r = {
            "kind": c["kind"],
            "said": c["said"],
            "predicate": c.get("predicate"),
            "cited": False,
            "exists": True,
            "reproduced": None,
            "fresh": None,
            "schema_ok": False,
            "status": "untyped",
            "evidence": None,
            "graph": None,
            "source": None,
        }
        if c["kind"] == "id":
            n = _subject(conn, c["said"])
            r.update(
                exists=bool(n),
                schema_ok=bool(n),
                cited=any(c["said"] in json.dumps(e["rows"], default=str, ensure_ascii=False) for e in ledger.entries),
            )
            r["reproduced"] = bool(n)
            if r[
                "cited"
            ]:  # the id came back in a result this session: that row is its evidence, as for any other claim
                e = next(
                    e for e in ledger.entries if c["said"] in json.dumps(e["rows"], default=str, ensure_ascii=False)
                )
                r["evidence"] = {
                    "ledger": e["i"],
                    "tool": e["tool"],
                    "query": e["query"],
                    "params": e["params"],
                    "column": "id",
                    "value": c["said"],
                }
                r["fresh"] = e["facts_version"] in (None, fv_now)
            r["status"] = "grounded" if n and r["cited"] else "contradicted" if not n else "unsupported"
            r["graph"] = {"node": c["said"], "label": n and n["label"]}
            out.append(r)
            continue
        p = by.get(c.get("predicate") or "")
        if not p or not subject or not subj:
            r["status"] = "untyped" if not p else "unsupported"
            out.append(r)
            continue
        path_ok = all(t in sig for t in p.path)
        type_ok = subj["label"] == p.subject_label and (not p.subject_align or subj.get("align") == p.subject_align)
        r["schema_ok"] = path_ok and type_ok
        canon, row = _canon(conn, p, subject, params)
        r["graph"] = {
            "path": " ".join(f"(:{s})-[:{t}]->(:{d})" for s, t, d in p.path),
            "subject": subject,
            "value": canon,
            "query": p.cypher,
        }
        # ledger support: a cell under one of this predicate's columns, in a row about this subject
        hit = next(
            (
                (e, k, v)
                for e, k, v in ledger.cells(subject)
                if k in p.columns and (p.kind == "entity" or _cell_matches(p.kind, c["said"], v))
            ),
            None,
        )
        if p.kind == "entity":
            canon_name = canon or ""
            score, band = entity_band(c["said"], canon_name)
            r["entity_band"] = band
            r["entity_sim"] = score
            r["exists"] = band != "none"
            r["cited"] = bool(hit) and entity_band(c["said"], str(hit[2]))[1] != "none"
            r["reproduced"] = r["exists"]
            r["source"] = {"id": row.get("id"), "align": row.get("align"), "url": row.get("source")}
            truth_ok = band in ("match", "review")
        else:
            r["cited"] = bool(hit)
            truth_ok = _cell_matches(p.kind, c["said"], canon)
            r["reproduced"] = truth_ok if hit else None
        if hit:
            e = hit[0]
            r["evidence"] = {
                "ledger": e["i"],
                "tool": e["tool"],
                "query": e["query"],
                "params": e["params"],
                "column": hit[1],
                "value": hit[2],
            }
            r["fresh"] = e["facts_version"] in (None, fv_now) if e["facts_version"] is not None else True
        if not truth_ok:
            r["status"] = "contradicted"
        elif not r["cited"]:
            r["status"] = "unsupported"
        elif r["schema_ok"] and r["exists"]:
            r["status"] = "grounded"
        else:
            r["status"] = "unsupported"
        out.append(r)
    for chk in verifiers.DEFAULT if checks is None else checks:
        try:
            out.extend(chk(conn, text, ledger))
        except Exception as e:  # a broken verifier must not make text look grounded: record it as a blocking claim
            out.append(
                {
                    "kind": "verifier-error",
                    "said": f"{getattr(chk, '__name__', chk)}: {e}",
                    "predicate": None,
                    "status": "unsupported",
                    "cited": False,
                    "exists": False,
                    "reproduced": None,
                    "fresh": None,
                    "schema_ok": False,
                }
            )
    g = _summarize(conn, text, subject, out, ledger, fv_now)
    g["verifiers"] = verifiers.available()
    g["untrusted_evidence"] = sorted(bad)
    return g


def _summarize(conn, text, subject, claims, ledger, fv_now):
    n = len(claims)
    backed = [c for c in claims if c.get("evidence")]
    parts = {
        "support": sum(c["status"] == "grounded" for c in claims) / n if n else 0.0,
        "ontology": sum(bool(c["schema_ok"]) for c in claims) / n if n else 0.0,
        "reproduced": sum(bool(c["reproduced"]) for c in backed) / len(backed) if backed else 0.0,
        "freshness": sum(bool(c["fresh"]) for c in backed) / len(backed) if backed else 0.0,
    }
    raw = sum(WEIGHTS[k] * v for k, v in parts.items())
    score = round(raw, 3)  # shown rounded; the verdict compares the exact value (a machine-checked definition)
    bad = [c for c in claims if c["status"] in ("contradicted", "unsupported", "untyped")]
    grounded = [c for c in claims if c["status"] == "grounded"]
    accept = not bad and bool(grounded) and raw >= ACCEPT
    reasons = []
    for c in bad:
        if c["status"] == "contradicted":
            g = c.get("graph") or {}
            reasons.append(
                f"{c['said']!r} contradicts the graph"
                + (f" ({c['predicate']} = {g.get('value')!r})" if g.get("value") is not None else "")
                + (f": {g['note']}" if g.get("note") else "")
            )
        elif c["status"] == "unsupported" and str(c["kind"]).startswith(("health:", "geo:", "verifier")):
            reasons.append(
                f"{c['said']!r}: "
                + ((c.get("graph") or {}).get("note") or "not verified")
                + "; cite the result that shows it"
            )
        elif c["status"] == "unsupported":
            reasons.append(
                f"{c['said']!r} was not in any result this session; run the query and use the value it returns"
            )
        else:
            reasons.append(f"{c['said']!r} has no predicate the ontology knows; drop it or say what it counts")
    if not claims:
        reasons.append("no checkable claim: state the facts with the values the query returned")
    asof = _as_of(conn, subject) if subject else None
    return {
        "subject": subject,
        "score": score,
        "parts": {k: round(v, 3) for k, v in parts.items()},
        "weights": WEIGHTS,
        "grade": "grounded"
        if accept
        else "partial"
        if raw >= 0.5 and not any(c["status"] == "contradicted" for c in claims)
        else "ungrounded",
        "verdict": "accept" if accept else "abstain",
        "counts": {
            s: sum(c["status"] == s for c in claims) for s in ("grounded", "contradicted", "unsupported", "untyped")
        },
        "flags": {
            k: sum(bool(c.get(k)) for c in claims) for k in ("cited", "exists", "reproduced", "fresh", "schema_ok")
        }
        | {"claims": len(claims)},
        "claims": claims,
        "reasons": reasons,
        "as_of": asof and {"date": str(asof["d"]), "event": asof["id"], "source": asof["source"]},
        "facts_version": fv_now,
        "why_trust": why_trust(claims, asof),
    }


def why_trust(claims, asof=None) -> list[str]:
    """Plain-language path for each grounded claim: claim -> result row -> graph path -> source."""
    out = []
    for c in claims:
        if c["status"] != "grounded":
            continue
        ev, g = c.get("evidence") or {}, c.get("graph") or {}
        bits = [f"'{c['said']}' ({c.get('predicate') or c['kind']})"]
        if ev:
            bits.append(f"returned by {ev.get('query') or ev.get('tool')} as {ev['column']}={ev['value']!r}")
        if g.get("path"):
            bits.append(f"re-run on {g['path']} for {g['subject']} gives {g['value']!r}")
        if c.get("source") and c["source"].get("id"):
            bits.append(f"entity {c['source']['id']} ({c['source'].get('align')})")
        out.append("; ".join(bits))
    if asof:
        out.append(f"as of {asof['d']}: {asof['id']} ({asof['source']})")
    return out


def badge(g: dict) -> str:
    """One line for chat/CLI: grade, score, counts."""
    c = g["counts"]
    return (
        f"Trust badge: {g['grade'].upper()} {g['score']:.2f}. {c['grounded']} checked against the graph, {c['contradicted']} contradicted, "
        f"{c['unsupported']} not shown by any result, {c['untyped']} unclear"
        + (f". Last change on the subject {g['as_of']['date']}; corpus snapshot 2026-11-20" if g.get("as_of") else "")
    )


# ------------------------------------------------------------------------------------------------------------------ CLI
def main(argv=None):
    import argparse

    from sovctx.db import open_store

    ap = argparse.ArgumentParser(
        description="Ground a claim text against the graph; prints the score, parts and why-trust path."
    )
    ap.add_argument("--db", required=True)
    ap.add_argument("--subject", help="node id the text is about (e.g. sec:accn/...)")
    ap.add_argument("--text", required=True)
    ap.add_argument(
        "--evidence",
        help="JSON file: list of {tool, query, params, rows} the model saw; default: run the canonical queries (self-check)",
    )
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    led = Ledger()
    with open_store(a.db) as c:
        if a.evidence:
            for e in json.load(open(a.evidence)):
                led.add(e.get("tool", "evidence"), e["rows"], e.get("query"), e.get("params"), e.get("facts_version"))
        g = ground(c, a.text, a.subject, led)
    verdict = (
        "OK to rely on: every claim matches the graph."
        if g["verdict"] == "accept"
        else "Check this before relying on it. Fix or drop:"
    )
    lines = (
        [badge(g), verdict]
        + (["  " + r for r in g["reasons"]] if g["reasons"] else [])
        + (["Why trust this:", *("  " + w for w in g["why_trust"])] if g["why_trust"] else [])
    )
    print(json.dumps(g, default=str, indent=1) if a.json else "\n".join(lines))
    return 0 if g["verdict"] == "accept" else 3


if __name__ == "__main__":
    raise SystemExit(main())
