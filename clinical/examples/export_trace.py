"""Turn a traced run into one navigable structure: spans, entities and links.

entities[id] = {type, label, time?, detail..., links: [{to, rel}] , ext: [{label, href|path}]}
edges        = [{from, to, rel, span?}]  (lineage: from feeds to)
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WHITEBOARD = os.environ.get("LOCALGUIDE_WHITEBOARD_URL")  # optional link to a private board; never committed


def build_trace(
    store,
    kb,
    tracer,
    tmp: Path,
    out: dict,
    doc_texts: dict | None = None,
    lean_name: str = "decision_pat.lean",
    subject: str = "pat",
) -> dict:
    E: dict[str, dict] = {}
    edges: list[dict] = []
    q = store.q

    def ent(eid, **kw):
        e = E.setdefault(eid, {"id": eid, "links": [], "ext": []})
        e.update({k: v for k, v in kw.items() if v is not None})
        return e

    def link(a, b, rel, span=None):
        edges.append({"from": a, "to": b, "rel": rel, **({"span": span} if span else {})})

    # ---- records and documents -------------------------------------------------------------------
    fixtures = {p.stem: p for p in (ROOT / "tests" / "fixtures").glob("*")}
    for d in q(
        "MATCH (d:Document) RETURN d.id AS id, d.title AS title, d.domain AS domain, d.ingested_at AS at LIMIT 100"
    ):
        f = fixtures.get(d["title"])
        dt = (doc_texts or {}).get(d["title"])
        ent(
            f"doc:{d['id']}",
            type="document",
            label=d["title"].replace("_", " "),
            domain=d["domain"],
            text=dt[0] if dt else (f.read_text() if f else None),
            path=dt[1] if dt else (f"tests/fixtures/{f.name}" if f else None),
        )
    for c in q("MATCH (c:Chunk)-[:PART_OF]->(d:Document) RETURN c.id AS id, c.text AS text, d.id AS doc LIMIT 500"):
        ent(f"chunk:{c['id']}", type="chunk", label=f"passage {c['id']}", text=c["text"])
        link(f"doc:{c['doc']}", f"chunk:{c['id']}", "split into")
    for o in q(
        "MATCH (s:Subject {name:$subj})-[:HAS_OBS]->(o:Observation)-[:OF]->(m:Measure) OPTIONAL MATCH (o)-[:FROM]->(d:Document) "
        "RETURN o.id AS id, o.value AS v, o.unit AS u, o.observed_at AS t, o.ref_low AS lo, o.ref_high AS hi, "
        "o.source_line AS line, m.id AS m, m.label AS ml, d.id AS doc LIMIT 5000",
        subj=subject,
    ):
        ent(
            f"obs:{o['id']}",
            type="observation",
            label=f"{o['ml']} {o['v']:g} {o['u']}",
            time=o["t"],
            measure=o["m"],
            value=o["v"],
            unit=o["u"],
            lo=o["lo"],
            hi=o["hi"],
            line=o["line"],
            flag=(
                "high"
                if o["hi"] is not None and o["v"] > o["hi"]
                else "low"
                if o["lo"] is not None and o["v"] < o["lo"]
                else None
            ),
        )
        if o["doc"]:
            link(f"doc:{o['doc']}", f"obs:{o['id']}", "reported")
            E[f"doc:{o['doc']}"]["time"] = o["t"]
        elif o["line"] and ".csv" in o["line"] and (ROOT / "tests/fixtures/bp.csv").exists() and not doc_texts:
            ent(
                "file:bp.csv",
                type="document",
                label="bp.csv (home readings)",
                path="tests/fixtures/bp.csv",
                text=(ROOT / "tests/fixtures/bp.csv").read_text(),
            )
            link("file:bp.csv", f"obs:{o['id']}", "reported")
    for m in q(
        "MATCH (m:Measure {domain:'health'}) OPTIONAL MATCH (c:ConcernType)-[:TRACKS]->(m) "
        "RETURN m.id AS id, m.label AS l, m.unit AS u, m.code_system AS cs, m.code AS code, collect(c.label) AS concerns LIMIT 100"
    ):
        ent(
            f"measure:{m['id']}",
            type="measure",
            label=m["l"],
            unit=m["u"],
            code=f"{m['cs']} {m['code']}" if m["code"] else None,
            concerns=m["concerns"],
        )

    # ---- knowledge: topics, FAQs, references, care models, experts ------------------------------------
    for t in q(
        "MATCH (t:Topic) OPTIONAL MATCH (b:Board)-[:OWNS]->(t) RETURN t.id AS id, t.title AS title, t.synopsis AS s, "
        "t.version AS v, t.status AS st, b.name AS board LIMIT 100"
    ):
        ent(
            f"topic:{t['id']}",
            type="topic",
            label=t["title"],
            text=t["s"],
            version=t["v"],
            status=t["st"],
            board=t["board"],
        )
    for f in q(
        "MATCH (f:FAQ)-[:ABOUT]->(t:Topic) RETURN f.id AS id, f.question AS qn, f.answer AS a, f.version AS v, "
        "f.status AS st, t.id AS t LIMIT 100"
    ):
        ent(f"faq:{f['id']}", type="faq", label=f["qn"], text=f["a"], version=f["v"], status=f["st"])
        link(f"topic:{f['t']}", f"faq:{f['id']}", "answers")
    for r in q("MATCH (r:Reference) RETURN r.id AS id, r.citation AS c, r.url AS u LIMIT 100"):
        e = ent(f"ref:{r['id']}", type="reference", label=r["c"])
        if r["u"]:
            e["ext"].append({"label": "Open the guideline", "href": r["u"]})
    for f, r in [
        (x["f"], x["r"]) for x in q("MATCH (f:FAQ)-[:CITES]->(r:Reference) RETURN f.id AS f, r.id AS r LIMIT 200")
    ]:
        link(f"ref:{r}", f"faq:{f}", "cited by")
    for c in q(
        "MATCH (c:CPM)-[:FOR]->(t:Topic) RETURN c.id AS id, c.title AS title, c.version AS v, c.status AS st, t.id AS t LIMIT 50"
    ):
        ent(f"cpm:{c['id']}", type="care model", label=c["title"], version=c["v"], status=c["st"])
        link(f"topic:{c['t']}", f"cpm:{c['id']}", "operationalised by")
        g = kb.cpm_graph(c["id"])
        E[f"cpm:{c['id']}"]["graph"] = g
        for n in g["nodes"]:
            ent(f"cpmnode:{c['id']}/{n['id']}", type="care-model step", label=n["text"], kind=n["kind"])
            link(f"cpm:{c['id']}", f"cpmnode:{c['id']}/{n['id']}", "has step")
    for x in q(
        "MATCH (x:Expert)-[:EXPERT_FOR]->(t:Topic) RETURN x.id AS id, x.name AS n, x.specialty AS sp, t.id AS t LIMIT 50"
    ):
        ent(f"expert:{x['id']}", type="expert", label=x["n"], specialty=x["sp"])
        link(f"expert:{x['id']}", f"topic:{x['t']}", "expert for")
    for x in q(
        "MATCH (x:Expert) WHERE NOT (x)-[:EXPERT_FOR]->() RETURN x.id AS id, x.name AS n, x.specialty AS sp LIMIT 50"
    ):
        ent(f"expert:{x['id']}", type="expert", label=x["n"], specialty=x["sp"])
    for kind, lab in (("faq", "FAQ"), ("topic", "Topic"), ("cpm", "CPM")):
        for r in q(
            f"MATCH (n:{lab})-[:HAS_REVISION]->(r:Revision) RETURN n.id AS id, r.version AS v, r.by AS by, r.at AS at, "
            "r.from_status AS f, r.to_status AS t ORDER BY r.at LIMIT 500"
        ):
            E.setdefault(f"{kind}:{r['id']}", {"id": f"{kind}:{r['id']}", "links": [], "ext": []}).setdefault(
                "history", []
            ).append(r)
    for c in q(
        "MATCH (c:CriticalRule)-[:ON]->(m:Measure) RETURN c.id AS id, c.rule AS r, c.message AS msg, m.id AS m LIMIT 50"
    ):
        ent(
            f"rule:{c['id']}",
            type="alert rule",
            label=c["msg"],
            text=f"{c['m']}: {c['r']}",
            source="content/demo_kb.yaml",
        )

    # ---- rules, facts, conclusions --------------------------------------------------------------------------
    rules = yaml.safe_load((ROOT / "localguide/ontology/rules.yaml").read_text())
    for layer, spec in rules["layers"].items():
        for r in spec["rules"]:
            body = ", ".join(f"{b[0]}({', '.join(map(str, b[1:]))})" for b in r["body"])
            guard = (", " + ", ".join(r["guard"])) if r.get("guard") else ""
            ent(
                f"rule:{r['id']}",
                type="rule",
                label=r["id"],
                layer=int(layer),
                layer_name=spec["name"],
                text=f"{r['head'][0]}({', '.join(map(str, r['head'][1:]))}) :- {body}{guard}",
                source="localguide/ontology/rules.yaml",
            )
    for c in q(
        "MATCH (c:Conclusion {subject:$subj}) RETURN c.fact AS f, c.layer AS l, c.rule AS r, c.proof AS p, c.proof_hash AS h LIMIT 500",
        subj=subject,
    ):
        ent(
            f"fact:{c['f']}",
            type="conclusion",
            label=c["f"],
            layer=c["l"],
            rule=c["r"],
            proof=json.loads(c["p"]),
            proof_hash=c["h"],
        )
    for f in q("MATCH (f:Factor) RETURN f.id AS id, coalesce(f.label, f.id) AS l, f.kind AS k LIMIT 200"):
        if not E.get(f"factor:{f['id']}"):
            ent(f"factor:{f['id']}", type="causal factor", label=f["l"], kind=f["k"])

    # ---- spans: lineage edges, code, and unknown entities --------------------------------------------------
    spans = tracer.to_list()
    kids: dict[str, list] = {}
    for s in spans:
        kids.setdefault(s["parent"], []).append(s)

    def desc(sid):
        for c in kids.get(sid, []):
            yield c
            yield from desc(c["id"])

    for s in spans:  # an agent answer rests on everything its tools read
        if s["kind"] == "agent.session":
            aid = f"answer:{s['id']}"
            ent(
                aid,
                type="answer",
                label=f"Answer ({s['attrs'].get('outcome')}): {s['name']}",
                text=next(
                    (c["attrs"].get("text") for c in reversed(list(desc(s["id"]))) if c["kind"] == "model.reply"), None
                ),
                status=s["attrs"].get("outcome"),
            )
            for c in desc(s["id"]):
                for u in c["uses"]:
                    if u.split(":")[0] in ("obs", "faq", "topic", "cpmnode", "ref", "fact"):
                        link(u, aid, "grounds", c["id"])
    for s in spans:
        for u in s["uses"]:
            for p in s["produces"]:
                link(u, p, s["kind"], s["id"])
        for x in s["uses"] + s["produces"]:
            e = E.get(x) or ent(x, type=x.split(":", 1)[0], label=x.split(":", 1)[1] if ":" in x else x)
            e.setdefault("spans", []).append(s["id"])
        if s["code"]:
            f = s["code"].split(":")[0]
            e = ent(f"code:{f}", type="source file", label=f, path=f)
            e.setdefault("spans", []).append(s["id"])
    for eid, e in E.items():
        if eid.startswith("fact:") and e.get("type") == "fact":
            e["type"] = "base fact"
        if eid.startswith("rule:") and "__" in eid:
            parts = eid[5:].split("__")
            cpm, src, dst = (parts + [None])[:3] if len(parts) == 3 else (parts[0], None, "start")
            e.update(
                type="rule",
                layer=4,
                layer_name="care model",
                source=f"compiled from cpm:{cpm}",
                text=(f"reach({cpm}, {dst}) :- reach({cpm}, {src})" + " + branch guard on latest value")
                if src
                else f"reach({cpm}, start) :- cpm_active({cpm})",
            )
            link(f"cpmnode:{cpm}/{dst}", eid, "compiled into")

    # ---- record time for conclusions: newest evidence they rest on -------------------------------------------
    up: dict[str, set] = {}
    for ed in edges:
        up.setdefault(ed["to"], set()).add(ed["from"])

    def evidence(eid, seen):
        if eid in seen:
            return set()
        seen.add(eid)
        if eid.startswith("obs:"):
            return {eid}  # evidence stops at the observation
        out_ = set()
        for u in up.get(eid, ()):
            out_ |= evidence(u, seen)
        return out_

    for eid, e in E.items():
        if eid.startswith(("fact:", "cpmnode:", "alert:", "answer:")):
            obs = sorted(evidence(eid, set()))
            if obs:
                e["evidence"] = obs
                e["time"] = max((E[o]["time"] for o in obs if E.get(o, {}).get("time")), default=None)

    # ---- documents and UI this connects to ------------------------------------------------------------------
    ent(
        "ui:whiteboard",
        type="ui",
        label="Whiteboard: localguide architecture",
        ext=[{"label": "Open the whiteboard", "href": WHITEBOARD}] if WHITEBOARD else [],
        text="Architecture, graph, causal DAG, decision example and the reasoning-layer section.",
    )
    for f, lab, txt in [
        ("ARCHITECTURE.md", "Architecture notes", "Design rules, data model, tools, reasoning layers, limits."),
        ("README.md", "README", "How to run every command."),
        ("localguide/ontology/rules.yaml", "Rule base (layers 1–3)", None),
        ("localguide/ontology/upper.yaml", "Upper ontology", None),
        ("content/demo_kb.yaml", "Knowledge content (DEMO)", None),
    ]:
        ent(f"file:{f}", type="project document", label=lab, path=f, text=txt or (ROOT / f).read_text()[:6000])
    lp = tmp / "proofs" / lean_name
    ent(
        f"lean:{lean_name}",
        type="proof file",
        label=f"{lean_name} (Lean 4)",
        text=lp.read_text() if lp.exists() else None,
        status=out.get("lean_status", "not compiled"),
    )
    for r in [e for e in E if e.startswith("rule:") and E[e].get("source") == "localguide/ontology/rules.yaml"]:
        link("file:localguide/ontology/rules.yaml", r, "defines")
    link("file:content/demo_kb.yaml", "cpm:ckd_stage", "defines")
    link("file:content/demo_kb.yaml", "topic:ckd_diabetes", "defines")
    link("file:localguide/ontology/upper.yaml", "ontology:lg:upper", "defines")
    for eid in ("cpm:ckd_stage", "topic:ckd_diabetes", f"lean:{lean_name}"):
        link(eid, "ui:whiteboard", "drawn on")

    for ed in edges:  # backlinks on both ends
        for a, b, d in ((ed["from"], ed["to"], "out"), (ed["to"], ed["from"], "in")):
            if a in E:
                E[a]["links"].append({"to": b, "rel": ed["rel"], "dir": d})
    for e in E.values():
        seen, uniq = set(), []
        for l in e["links"]:
            k = (l["to"], l["rel"], l["dir"])
            if k not in seen:
                seen.add(k)
                uniq.append(l)
        e["links"] = uniq
        e["spans"] = sorted(set(e.get("spans", [])), key=lambda x: int(x[1:]))
    dedup = {(e["from"], e["to"], e["rel"]): e for e in edges}
    return {"spans": spans, "entities": E, "edges": list(dedup.values()), "started": tracer.started}
