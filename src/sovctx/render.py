"""json-render output: reasoner results as a json-render spec {root, elements, state} using a json-render element catalog.

Element types and nesting follow the author's block layer (private, not in this repo; element names are assumptions), so the
a json-render adapter can import the output as-is. Every element carries:
  props     typed values; a prop may be a binding {"$state": "/path"} resolved against spec.state (json-render subset)
  $flavour  the element flavour (ql:note, ui:group, ui:kpis, ...), needed because containers share the type Stack
  ref       the graph node id the element was derived from (refs back to the store)
  slot      named place inside the parent (heading | body | evidence | actions); the adapter keeps it as a plain prop
  rels      relationships of the ref node as [{type, to}] where `to` is another element id when that node is on the page, else the node id
ASSUMPTIONS (unconfirmed, for this catalog): UI block prop names (metrics, fields, metric/by, columns, actions) and the query-result envelope.
"""

from __future__ import annotations

import hashlib

from . import coord
from . import queries as q
from . import reason as R

MAP = {
    "ql:doc": "Stack",
    "ql:note": "Stack",
    "ql:paragraph": "Text",
    "ql:code": "Code",
    "ql:divider": "Divider",
    "ql:query-result": "QastResult",
    "ui:group": "UiGroup",
    "ui:filters": "UiFilters",
    "ui:kpis": "UiKpis",
    "ui:table": "UiTable",
    "ui:breakdown": "UiBreakdown",
    "ui:detail": "UiDetail",
    "ui:trend": "UiTrend",
}
# allowed children per flavour, copied from the element spec
CHILDREN = {
    "ql:doc": {"ql:note", "ql:surface"},
    "ql:note": {"ql:paragraph", "ql:list", "ql:code", "ql:divider", "ql:query-result", "ui:group"},
    "ql:surface": {"ui:group", "ql:note"},
    "ui:group": {"ui:filters", "ui:kpis", "ui:trend", "ui:breakdown", "ui:table", "ui:detail"},
}
LEAVES = {
    "ql:paragraph",
    "ql:list",
    "ql:code",
    "ql:divider",
    "ql:query-result",
    "ui:filters",
    "ui:kpis",
    "ui:trend",
    "ui:breakdown",
    "ui:table",
    "ui:detail",
}


class Builder:
    def __init__(self, prefix):
        self.prefix, self.els, self.state, self.n = prefix, {}, {}, 0

    def add(self, flavour, props=None, parent=None, ref=None, slot=None, rels=None):
        self.n += 1
        eid = f"{self.prefix}-{self.n}"
        p = {"$flavour": flavour, **(props or {})}
        if ref:
            p["ref"] = ref
        if slot:
            p["slot"] = slot
        if rels:
            p["rels"] = rels
        self.els[eid] = {"type": MAP[flavour], "props": p, "children": []}
        if parent:
            self.els[parent]["children"].append(eid)
        return eid

    def spec(self, root):
        return {"root": root, "elements": self.els, "state": self.state}


def _para(b, parent, text, kind="text", slot="body"):
    return b.add("ql:paragraph", {"type": kind, "text": text}, parent, slot=slot)


def _rels(conn, ids):
    """Relationships among the given node ids: {id: [{type, to}]} for edges whose other end is also in ids (elements point to elements)."""
    if not ids:
        return {}
    rows = q.run(
        conn,
        "MATCH (a)-[r]->(b) WHERE a.id IN $i AND b.id IN $i RETURN a.id AS a, type(r) AS t, b.id AS b",
        {"i": list(ids)},
        10**6,
    )["rows"]
    out = {}
    for r in rows:
        out.setdefault(r["a"], []).append({"type": r["t"], "to": r["b"]})
    return out


def brief_spec(conn, domain=None, limit=8):
    """A reliance brief as a page: KPIs, filters bound to state, a table of root causes, and one group per root cause with its action."""
    t = R.triage(conn, domain, limit)
    b = Builder("brief")
    b.state = {"filters": {"domain": domain or "all", "minStrength": 0}, "selected": None, "rows": t["groups"]}
    doc = b.add("ql:doc")
    note = b.add("ql:note", {}, doc)
    _para(b, note, f"Reliance brief{' (' + domain + ')' if domain else ''}", "h1", "heading")
    _para(
        b,
        note,
        f"{t['flags']} flags from {t['root_causes']} root causes; {t['cross_domain']} touch more than one domain. A flag means check, not wrong.",
    )
    g = b.add(
        "ui:group",
        {"title": "Overview", "description": "Counts from the derived flags", "entity": "flag"},
        note,
        slot="body",
    )
    b.add("ui:filters", {"fields": ["domain", "minStrength"]}, g, slot="heading")
    b.add(
        "ui:kpis",
        {"metrics": [f"flags={t['flags']}", f"root_causes={t['root_causes']}", f"cross_domain={t['cross_domain']}"]},
        g,
        slot="body",
    )
    b.add(
        "ui:table",
        {"columns": ["what", "domains", "flags", "mean_strength", "priority", "action"], "rows": {"$state": "/rows"}},
        g,
        slot="body",
    )
    ids = {x["root_cause"] for x in t["groups"]}
    rel = _rels(conn, ids)
    elem_of = {}
    for x in t["groups"]:
        gg = b.add(
            "ui:group",
            {
                "title": x["what"],
                "description": f"{x['kind']} in {', '.join(x['domains'])}",
                "entity": x["kind"].lower(),
            },
            note,
            ref=x["root_cause"],
            slot="body",
        )
        elem_of[x["root_cause"]] = gg
        b.add(
            "ui:breakdown",
            {"metric": "flags", "by": "basis", "value": x["flags"]},
            gg,
            ref=x["root_cause"],
            slot="evidence",
        )
        b.add(
            "ui:detail",
            {"actions": ["claim", "review", "dismiss"], "text": x["action"], "target": {"$state": "/selected"}},
            gg,
            ref=x["root_cause"],
            slot="actions",
        )
    for rc, gg in elem_of.items():
        rr = [{"type": r["type"], "to": elem_of.get(r["to"], r["to"])} for r in rel.get(rc, [])]
        if rr:
            b.els[gg]["props"]["rels"] = rr
    return b.spec(doc)


def why_spec(conn, id_):
    """Proof of one flag: heading, premises as a list-like code block, evidence group, ontology mapping and verdict history."""
    w = R.explain(conn, id_)
    b = Builder("why")
    doc = b.add("ql:doc")
    note = b.add("ql:note", {}, doc, ref=id_)
    _para(b, note, str(w["node"]["text"])[:140], "h1", "heading")
    _para(b, note, f"{w.get('verdict_text') or w['verdict']}, strength {w['strength']}")
    for d in w["derivations"][:5]:
        g = b.add(
            "ui:group",
            {
                "title": d["rule"],
                "description": f"basis {d['basis']}, strength {d['strength']}",
                "entity": "derivation",
            },
            note,
            ref=id_,
            slot="evidence",
        )
        b.add(
            "ui:table",
            {
                "columns": ["premise"],
                "rows": [{"premise": ", ".join(f"{k}={v}" for k, v in p.items())} for p in d["premises"]],
            },
            g,
            slot="body",
        )
    if w["ontology"]:
        b.add(
            "ql:query-result",
            {
                "title": "Ontology classes",
                "envelope": {"columns": ["rel", "target"], "rows": w["ontology"], "truncated": False},
            },
            note,
            slot="body",
        )
    if w["dispositions"]:
        b.add(
            "ql:query-result",
            {
                "title": "Verdicts",
                "envelope": {
                    "columns": ["author", "verdict", "reason", "at"],
                    "rows": w["dispositions"],
                    "truncated": False,
                },
            },
            note,
            slot="body",
        )
    return b.spec(doc)


def plan_spec(conn, agents, domain=None):
    """Multi-agent plan as a surface with one group per agent; each unit lists its ordered root causes."""
    p = coord.plan(conn, agents, domain, 40)
    b = Builder("plan")
    doc = b.add("ql:doc")
    note = b.add("ql:note", {}, doc)
    _para(b, note, "Work plan", "h1", "heading")
    _para(
        b,
        note,
        f"{p['units']} disjoint units ({p['merged_units']} merged because they share flagged decisions), {p['skipped_held']} held by active leases.",
    )
    for a, v in p["agents"].items():
        g = b.add(
            "ui:group", {"title": a, "description": f"{v['flags']} flags", "entity": "agent"}, note, ref=a, slot="body"
        )
        b.add(
            "ui:table",
            {
                "columns": ["target", "action"],
                "rows": [{"target": s["target"], "action": s["action"]} for u in v["units"] for s in u["order"]],
            },
            g,
            slot="body",
        )
    return b.spec(doc)


def receipt_spec(conn, id_):
    """A reliance receipt as a card: the plain sentence, what it rests on, the hash, the disclaimer. Usable as a graph-routed view."""
    from . import reliance

    r = reliance.receipt(conn, id_)
    b = Builder("receipt")
    doc = b.add("ql:doc")
    note = b.add("ql:note", {}, doc, ref=id_)
    _para(b, note, str(r["item"]["text"])[:140], "h1", "heading")
    _para(b, note, f"{r['status']}. {r['say']}")
    g = b.add(
        "ui:group",
        {"title": "Rests on", "description": f"as of {r['as_of']}", "entity": "support"},
        note,
        ref=id_,
        slot="body",
    )
    b.add(
        "ui:table",
        {
            "columns": ["support", "changes", "last_change"],
            "rows": [
                {"support": s["text"], "changes": s["changes"], "last_change": s["last_change"]} for s in r["supports"]
            ],
        },
        g,
        slot="body",
    )
    _para(b, note, f"Receipt {r['hash'][:12]}. {r['disclaimer']}", "text", "footer")
    return b.spec(doc)


def validate(spec):
    """Structural checks: root exists, children exist and are unique, tree has no cycle, nesting follows the element spec,
    bindings point into state. Returns a list of problems (empty = valid)."""
    errs, els = [], spec.get("elements", {})
    if spec.get("root") not in els:
        return ["root missing"]
    seen, stack = set(), [spec["root"]]
    inv = {v: k for k, v in MAP.items()}
    while stack:
        i = stack.pop()
        if i in seen:
            errs.append(f"{i}: reached twice (cycle or shared child)")
            continue
        seen.add(i)
        e = els.get(i)
        if e is None:
            errs.append(f"{i}: missing")
            continue
        fl = e["props"].get("$flavour") or inv.get(e["type"])
        if MAP.get(fl) != e["type"]:
            errs.append(f"{i}: flavour {fl} does not map to {e['type']}")
        for c in e.get("children", []):
            cf = els.get(c, {}).get("props", {}).get("$flavour")
            if fl in LEAVES:
                errs.append(f"{i}: leaf {fl} has children")
            elif cf not in CHILDREN.get(fl, set()):
                errs.append(f"{i}: {cf} not allowed under {fl}")
            stack.append(c)
        for k, v in e["props"].items():
            if isinstance(v, dict) and set(v) <= {"$state", "$bindState"} and v:
                path = next(iter(v.values())).strip("/").split("/")
                cur = spec.get("state", {})
                for part in path:
                    cur = cur.get(part) if isinstance(cur, dict) else None
                    if cur is None and part != path[-1]:
                        errs.append(f"{i}.{k}: binding {v} not found in state")
                        break
        for r in e["props"].get("rels", []):
            if r["to"] in els and r["to"] == i:
                errs.append(f"{i}: relationship to itself")
    for i in els:
        if i not in seen:
            errs.append(f"{i}: unreachable")
    return errs


def render(conn, kind, id_=None, domain=None, agents=None):
    spec = {
        "brief": lambda: brief_spec(conn, domain),
        "why": lambda: why_spec(conn, id_),
        "plan": lambda: plan_spec(conn, agents or ["agent-1", "agent-2"], domain),
        "receipt": lambda: receipt_spec(conn, id_),
    }.get(kind)
    if spec is None:
        raise q.QueryError(f"unknown kind {kind}", "one of brief, why, plan, receipt")
    if kind in ("why", "receipt") and not id_:
        raise q.QueryError(f"{kind} needs a node id", "pass the id of a flagged node")
    s = spec()
    s["problems"] = validate(s)
    s["fingerprint"] = hashlib.sha256(repr(sorted(s["elements"])).encode()).hexdigest()[:12]
    return s
