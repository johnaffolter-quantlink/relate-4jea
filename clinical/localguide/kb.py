"""Point-of-care clinical knowledge base on the Relate graph.

Capabilities (modelled on what published accounts describe for institutional point-of-care
resources, built from scratch here with no third-party content):

1. Topics with short synopses, owned by a content board, each with named topic experts.
2. FAQs: concise answers to common clinical questions, each with references.
3. Care process models (CPMs): clinical algorithms stored as graphs that a person can step
   through *or* the system can run against a patient's own records.
4. Governance: draft -> in_review -> approved -> retired; a second board member must approve;
   every change is a Revision node; approved content past its review date is flagged stale.
5. Critical-result alerts: board-owned thresholds checked against new observations.
6. Learning portfolio and usage analytics: who viewed or learned what, by role.
7. Grounded Q&A: answers built only from approved content, cited by id and version.
8. Export: CPMs as computer-interpretable JSON and as Mermaid flowcharts for downstream
   order sets, decision support rules and patient education.
"""

from __future__ import annotations

import ast
import json
import operator
import re
from datetime import date
from pathlib import Path

import yaml

from .db import GraphStore
from .trace import add, event, span

STATUSES = ("draft", "in_review", "approved", "retired")
TRANSITIONS = {
    ("draft", "in_review"),
    ("in_review", "approved"),
    ("in_review", "draft"),
    ("approved", "draft"),
    ("approved", "retired"),
}
CONTENT_LABELS = {"topic": "Topic", "faq": "FAQ", "cpm": "CPM"}

KB_SCHEMA = """
CREATE CONSTRAINT kb_topic IF NOT EXISTS FOR (n:Topic) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT kb_faq IF NOT EXISTS FOR (n:FAQ) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT kb_cpm IF NOT EXISTS FOR (n:CPM) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT kb_cpm_node IF NOT EXISTS FOR (n:CPMNode) REQUIRE n.key IS UNIQUE;
CREATE CONSTRAINT kb_board IF NOT EXISTS FOR (n:Board) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT kb_expert IF NOT EXISTS FOR (n:Expert) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT kb_ref IF NOT EXISTS FOR (n:Reference) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT kb_clinician IF NOT EXISTS FOR (n:Clinician) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT kb_critical IF NOT EXISTS FOR (n:CriticalRule) REQUIRE n.id IS UNIQUE;
CREATE FULLTEXT INDEX kb_text IF NOT EXISTS FOR (n:KBText) ON EACH [n.text]
"""


STOP = {
    "what",
    "does",
    "how",
    "why",
    "the",
    "for",
    "are",
    "and",
    "with",
    "after",
    "used",
    "from",
    "this",
    "that",
    "when",
    "which",
    "who",
    "can",
    "should",
    "about",
    "into",
    "than",
    "then",
    "there",
    "their",
    "your",
    "you",
    "was",
    "were",
    "will",
    "has",
    "have",
    "had",
    "not",
    "but",
    "all",
    "any",
    "its",
    "our",
    "out",
    "use",
    "get",
    "dose",
}


class GovernanceError(ValueError):
    pass


class RuleError(ValueError):
    pass


# ---- safe rule language for CPM branches and critical thresholds ------------------------------
_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


class MissingData(Exception):
    def __init__(self, what):
        super().__init__(what)
        self.what = what


def eval_rule(expr: str, env: dict):
    """Evaluate `latest('egfr') < 30 and score('kdigo_a') >= 2` style rules. No attribute access,
    no imports, no calls except the names in env. Raises MissingData when a value is absent."""
    tree = ast.parse(expr, mode="eval")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.BoolOp):
            vals = [ev(v) for v in n.values]
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not ev(n.operand)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.Compare):
            left = ev(n.left)
            for op, right in zip(n.ops, n.comparators):
                r = ev(right)
                if type(op) not in _OPS:
                    raise RuleError(f"operator not allowed: {type(op).__name__}")
                if not _OPS[type(op)](left, r):
                    return False
                left = r
            return True
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str, bool)):
            return n.value
        if isinstance(n, ast.Name) and n.id in ("True", "False"):
            return n.id == "True"
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in env and not n.keywords:
            return env[n.func.id](*[ev(a) for a in n.args])
        raise RuleError(f"not allowed in a rule: {ast.dump(n)[:60]}")

    return ev(tree)


# ---- the knowledge base -------------------------------------------------------------------------
class KnowledgeBase:
    def __init__(self, store: GraphStore, embedder=None):
        self.s, self.embedder = store, embedder
        for stmt in KB_SCHEMA.split(";"):
            if stmt.strip():
                self.s.q(stmt.strip())
        self.s.q(
            "CREATE VECTOR INDEX kb_embedding IF NOT EXISTS FOR (n:KBText) ON (n.embedding) WITH [n.status] "
            f"OPTIONS {{indexConfig: {{`vector.dimensions`: {int(store.dim)}, `vector.similarity_function`: 'cosine'}}}}"
        )

    # ---- loading content (YAML) -----------------------------------------------------------
    def load(self, path: str | Path, author: str) -> dict:
        """Load boards, experts, references, topics, FAQs, CPMs and critical rules as drafts."""
        d = yaml.safe_load(Path(path).read_text())
        for b in d.get("boards", []):
            self.s.q("MERGE (b:Board {id:$id}) SET b.name=$n", id=b["id"], n=b["name"])
        for e in d.get("experts", []):
            self.s.q(
                "MERGE (x:Expert {id:$id}) SET x.name=$n, x.specialty=$sp "
                "WITH x MATCH (b:Board {id:$b}) MERGE (x)-[:MEMBER_OF]->(b)",
                id=e["id"],
                n=e["name"],
                sp=e.get("specialty"),
                b=e["board"],
            )
        for r in d.get("references", []):
            self.s.q(
                "MERGE (r:Reference {id:$id}) SET r.citation=$c, r.url=$u", id=r["id"], c=r["citation"], u=r.get("url")
            )
        for t in d.get("topics", []):
            self._upsert(
                "topic",
                t["id"],
                {"title": t["title"], "synopsis": t["synopsis"], "review_every_days": t.get("review_every_days", 365)},
                author,
            )
            self.s.q(
                "MATCH (t:Topic {id:$t}) WITH t MATCH (b:Board {id:$b}) MERGE (b)-[:OWNS]->(t)", t=t["id"], b=t["board"]
            )
            for x in t.get("experts", []):
                self.s.q(
                    "MATCH (t:Topic {id:$t}) WITH t MATCH (x:Expert {id:$x}) MERGE (x)-[:EXPERT_FOR]->(t)",
                    t=t["id"],
                    x=x,
                )
            for m in t.get("measures", []):
                self.s.q(
                    "MATCH (t:Topic {id:$t}) WITH t MATCH (m:Measure {id:$m}) MERGE (t)-[:CONCERNS]->(m)",
                    t=t["id"],
                    m=m,
                )
        for f in d.get("faqs", []):
            self._upsert("faq", f["id"], {"question": f["question"], "answer": f["answer"]}, author)
            self.s.q(
                "MATCH (f:FAQ {id:$f}) WITH f MATCH (t:Topic {id:$t}) MERGE (f)-[:ABOUT]->(t)", f=f["id"], t=f["topic"]
            )
            self._cite("FAQ", f["id"], f.get("references", []))
        for c in d.get("cpms", []):
            self._load_cpm(c, author)
        for r in d.get("critical_rules", []):
            eval_rule(re.sub(r"\bvalue\b", "0.0", r["rule"]), {})  # parse check up front
            self.s.q(
                "MERGE (c:CriticalRule {id:$id}) SET c.rule=$rule, c.message=$msg, c.measure=$m "
                "WITH c MATCH (b:Board {id:$b}) WITH c, b MATCH (m:Measure {id:$m}) MERGE (b)-[:OWNS]->(c) MERGE (c)-[:ON]->(m)",
                id=r["id"],
                rule=r["rule"],
                msg=r["message"],
                m=r["measure"],
                b=r["board"],
            )
        return {k: len(d.get(k, [])) for k in ("topics", "faqs", "cpms", "critical_rules")}

    def _upsert(self, kind: str, cid: str, props: dict, author: str):
        label = CONTENT_LABELS[kind]
        existing = self.s.one(f"MATCH (n:{label} {{id:$id}}) RETURN n.version AS v, n.status AS st", id=cid)
        if existing and existing["st"] == "approved":
            raise GovernanceError(f"{kind}:{cid} is approved; move it back to draft before editing")
        version = (existing["v"] + 1) if existing else 1
        self.s.q(
            f"MERGE (n:{label} {{id:$id}}) SET n += $p, n.version=$v, n.status='draft', n.updated=$today",
            id=cid,
            p=props,
            v=version,
            today=date.today().isoformat(),
        )
        self._revision(label, cid, version, author, "edited", None, "draft")

    def _revision(self, label, cid, version, by, note, frm, to):
        self.s.q(
            f"MATCH (n:{label} {{id:$id}}) CREATE (n)-[:HAS_REVISION]->(:Revision {{version:$v, by:$by, "
            "at:toString(datetime()), note:$note, from_status:$f, to_status:$t})",
            id=cid,
            v=version,
            by=by,
            note=note,
            f=frm,
            t=to,
        )

    def _cite(self, label, cid, refs):
        for r in refs:
            if not self.s.one(
                f"MATCH (n:{label} {{id:$id}}) WITH n MATCH (r:Reference {{id:$r}}) MERGE (n)-[:CITES]->(r) RETURN r.id AS id",
                id=cid,
                r=r,
            ):
                raise KeyError(f"unknown reference {r!r} on {label}:{cid}")

    def _load_cpm(self, c: dict, author: str):
        self._upsert("cpm", c["id"], {"title": c["title"]}, author)
        self.s.q("MATCH (c:CPM {id:$c}) WITH c MATCH (t:Topic {id:$t}) MERGE (c)-[:FOR]->(t)", c=c["id"], t=c["topic"])
        self.s.q("MATCH (:CPM {id:$c})-[:HAS_NODE]->(n:CPMNode) DETACH DELETE n", c=c["id"])  # draft rebuild
        keys = {n["id"] for n in c["nodes"]}
        for n in c["nodes"]:
            for e in n.get("next", []):
                if e["to"] not in keys:
                    raise KeyError(f"CPM {c['id']}: {n['id']} -> unknown node {e['to']}")
                if e.get("when"):
                    eval_rule(
                        e["when"],
                        {"latest": lambda m: 0, "score": lambda s: 0, "has": lambda m: True, "count": lambda m: 0},
                    )
            key = f"{c['id']}/{n['id']}"
            self.s.q(
                "MATCH (c:CPM {id:$c}) CREATE (c)-[:HAS_NODE]->(:CPMNode {key:$k, id:$id, kind:$kind, text:$t})",
                c=c["id"],
                k=key,
                id=n["id"],
                kind=n["kind"],
                t=n["text"],
            )
            for r in n.get("references", []):
                self.s.q(
                    "MATCH (x:CPMNode {key:$k}) WITH x MATCH (r:Reference {id:$r}) MERGE (x)-[:CITES]->(r)", k=key, r=r
                )
        for i, n in enumerate(c["nodes"]):
            for j, e in enumerate(n.get("next", [])):
                self.s.q(
                    "MATCH (a:CPMNode {key:$a}) WITH a MATCH (b:CPMNode {key:$b}) CREATE (a)-[:NEXT {when:$w, ord:$o, label:$l}]->(b)",
                    a=f"{c['id']}/{n['id']}",
                    b=f"{c['id']}/{e['to']}",
                    w=e.get("when"),
                    o=j,
                    l=e.get("label"),
                )
        self.s.q(
            "MATCH (c:CPM {id:$c}) WITH c MATCH (n:CPMNode {key:$k}) MERGE (c)-[:STARTS_AT]->(n)",
            c=c["id"],
            k=f"{c['id']}/{c['nodes'][0]['id']}",
        )

    # ---- governance ----------------------------------------------------------------------
    def transition(self, kind: str, cid: str, to: str, by: str, note: str = "") -> None:
        with span("governance", f"{kind}:{cid} → {to} by {by}", uses=[f"{kind}:{cid}"], by=by, to=to):
            return self._transition(kind, cid, to, by, note)

    def _transition(self, kind: str, cid: str, to: str, by: str, note: str = "") -> None:
        label = CONTENT_LABELS[kind]
        n = self.s.one(f"MATCH (n:{label} {{id:$id}}) RETURN n.status AS st, n.version AS v", id=cid)
        if not n:
            raise KeyError(f"{kind}:{cid}")
        if (n["st"], to) not in TRANSITIONS:
            raise GovernanceError(f"{kind}:{cid} cannot go from {n['st']} to {to}")
        if to == "approved":
            board = self._board_of(kind, cid)
            member = bool(
                self.s.one(
                    "MATCH (x:Expert {id:$by})-[:MEMBER_OF]->(b:Board {id:$b}) RETURN x.id AS id", by=by, b=board
                )
            )
            event(
                "governance.check",
                "approver is a member of the owning board",
                status="ok" if member else "failed",
                board=board,
                approver=by,
            )
            if not member:
                raise GovernanceError(f"{by} is not a member of the owning board {board}")
            editors = {
                r["by"]
                for r in self.s.q(
                    f"MATCH (:{label} {{id:$id}})-[:HAS_REVISION]->(r:Revision {{version:$v, note:'edited'}}) RETURN r.by AS by",
                    id=cid,
                    v=n["v"],
                )
            }
            event(
                "governance.check",
                "two-person rule: approver did not author this version",
                status="failed" if by in editors else "ok",
                authors=sorted(editors),
                approver=by,
                version=n["v"],
            )
            if by in editors:
                raise GovernanceError("the approver must not be an author of this version (two-person rule)")
        extra = ", n.approved_on=$today" if to == "approved" else ""
        self.s.q(f"MATCH (n:{label} {{id:$id}}) SET n.status=$to{extra}", id=cid, to=to, today=date.today().isoformat())
        self._revision(label, cid, n["v"], by, note or f"{n['st']} -> {to}", n["st"], to)
        if to == "approved":
            self._index(kind, cid)
        elif n["st"] == "approved":  # leaving approved: no longer served at the point of care
            self.s.q("MATCH (x:KBText {ref:$ref}) DETACH DELETE x", ref=f"{kind}:{cid}")

    def _board_of(self, kind, cid) -> str:
        q = {
            "topic": "MATCH (b:Board)-[:OWNS]->(:Topic {id:$id}) RETURN b.id AS b",
            "faq": "MATCH (b:Board)-[:OWNS]->(:Topic)<-[:ABOUT]-(:FAQ {id:$id}) RETURN b.id AS b",
            "cpm": "MATCH (b:Board)-[:OWNS]->(:Topic)<-[:FOR]-(:CPM {id:$id}) RETURN b.id AS b",
        }[kind]
        r = self.s.one(q, id=cid)
        if not r:
            raise GovernanceError(f"{kind}:{cid} has no owning board")
        return r["b"]

    def _index(self, kind, cid):
        """Make approved text searchable (vector + full-text), replacing any older indexed copy."""
        if kind == "faq":
            r = self.s.one("MATCH (f:FAQ {id:$id}) RETURN f.question + ' ' + f.answer AS t, f.version AS v", id=cid)
        elif kind == "topic":
            r = self.s.one("MATCH (t:Topic {id:$id}) RETURN t.title + '. ' + t.synopsis AS t, t.version AS v", id=cid)
        else:
            r = self.s.one("MATCH (c:CPM {id:$id}) RETURN c.title AS t, c.version AS v", id=cid)
        self.s.q("MATCH (x:KBText {ref:$ref}) DETACH DELETE x", ref=f"{kind}:{cid}")
        if self.embedder is None:
            return
        vec = self.embedder.embed_documents([r["t"]], [kind])[0]
        self.s.q(
            "CREATE (:KBText {ref:$ref, kind:$k, cid:$cid, version:$v, status:'approved', text:$t, "
            f"embedding: vector($e, {int(self.s.dim)}, FLOAT32)}})",
            ref=f"{kind}:{cid}",
            k=kind,
            cid=cid,
            v=r["v"],
            t=r["t"],
            e=[float(x) for x in vec],
        )

    def stale(self, today: str | None = None) -> list[dict]:
        """Approved topics past their review interval."""
        today = today or date.today().isoformat()
        rows = self.s.q(
            "MATCH (t:Topic {status:'approved'}) RETURN t.id AS id, t.title AS title, "
            "t.approved_on AS approved_on, t.review_every_days AS every LIMIT 1000"
        )
        out = []
        for r in rows:
            due = date.fromordinal(date.fromisoformat(r["approved_on"]).toordinal() + int(r["every"]))
            if due.isoformat() < today:
                out.append({**r, "review_due": due.isoformat()})
        return out

    # ---- reading ------------------------------------------------------------------------------
    def topic(self, tid: str, clinician: str | None = None) -> dict:
        t = self.s.one(
            "MATCH (t:Topic {id:$id}) OPTIONAL MATCH (b:Board)-[:OWNS]->(t) "
            "RETURN t.id AS id, t.title AS title, t.synopsis AS synopsis, t.status AS status, t.version AS version, b.name AS board",
            id=tid,
        )
        if not t:
            raise KeyError(tid)
        t["experts"] = self.s.q(
            "MATCH (x:Expert)-[:EXPERT_FOR]->(:Topic {id:$id}) RETURN x.id AS id, x.name AS name, "
            "x.specialty AS specialty ORDER BY name LIMIT 50",
            id=tid,
        )
        t["faqs"] = self.s.q(
            "MATCH (f:FAQ {status:'approved'})-[:ABOUT]->(:Topic {id:$id}) "
            "RETURN f.id AS id, f.question AS question, f.version AS version ORDER BY id LIMIT 100",
            id=tid,
        )
        t["cpms"] = self.s.q(
            "MATCH (c:CPM {status:'approved'})-[:FOR]->(:Topic {id:$id}) RETURN c.id AS id, c.title AS title, "
            "c.version AS version ORDER BY id LIMIT 50",
            id=tid,
        )
        self._log(clinician, "Topic", tid)
        return t

    def faq(self, fid: str, clinician: str | None = None) -> dict:
        f = self.s.one(
            "MATCH (f:FAQ {id:$id}) RETURN f.id AS id, f.question AS question, f.answer AS answer, "
            "f.status AS status, f.version AS version",
            id=fid,
        )
        if not f:
            raise KeyError(fid)
        f["references"] = self.s.q(
            "MATCH (:FAQ {id:$id})-[:CITES]->(r:Reference) RETURN r.id AS id, r.citation AS citation, "
            "r.url AS url ORDER BY id LIMIT 50",
            id=fid,
        )
        self._log(clinician, "FAQ", fid)
        return f

    # ---- grounded question answering ----------------------------------------------------------
    def ask(self, question: str, clinician: str | None = None, k: int = 3, min_score: float = 0.02) -> dict:
        with span("kb.ask", question) as sp:
            r = self._ask(question, clinician, k, min_score)
            add(sp, "produces", r.get("matched") or [])
            add(sp, "uses", [f"ref:{x}" for x in r.get("references") or []])
            sp["attrs"] = {"outcome": "answered" if r.get("answer") else "not covered", "related": r.get("related")}
            return r

    def _ask(self, question: str, clinician: str | None = None, k: int = 3, min_score: float = 0.02) -> dict:
        """Answer only from approved FAQs and synopses; cite each by id and version; refuse otherwise."""
        if self.embedder is None:
            raise RuntimeError("an embedder is required for search")
        words = " OR ".join([w for w in re.findall(r"[A-Za-z0-9]{3,}", question) if w.lower() not in STOP][:20]) or "_"
        hits = self.s.q(
            "CALL () { MATCH (n:KBText) SEARCH n IN (VECTOR INDEX kb_embedding FOR $v WHERE n.status = 'approved' LIMIT $k) "
            "SCORE AS sc WITH n ORDER BY sc DESC WITH collect(n) AS ns UNWIND range(0, size(ns)-1) AS r RETURN ns[r] AS n, r AS rank "
            "UNION ALL MATCH (n:KBText) SEARCH n IN (FULLTEXT INDEX kb_text FOR $q LIMIT $k3) SCORE AS sc WHERE n.status = 'approved' "
            "WITH n ORDER BY sc DESC WITH collect(n) AS ns UNWIND range(0, size(ns)-1) AS r RETURN ns[r] AS n, r AS rank } "
            "WITH n, sum(1.0 / (60 + rank)) AS score, count(*) AS lists WHERE score >= $min "
            "RETURN n.kind AS kind, n.cid AS id, n.version AS version, n.text AS text, score, lists "
            "ORDER BY lists DESC, score DESC LIMIT $k",
            v=[float(x) for x in self.embedder.embed_query(question)],
            q=words,
            k=k,
            k3=k * 3,
            min=min_score,
        )
        event(
            "kb.retrieve",
            f"{len(hits)} approved candidates (vector + full-text, RRF)",
            produces=[f"{h['kind']}:{h['id']}" for h in hits],
            scores={f"{h['kind']}:{h['id']}": [round(h["score"], 5), h["lists"]] for h in hits},
        )
        hits = [h for h in hits if h["lists"] == 2]  # answer only where meaning and wording agree; otherwise say so
        hits.sort(key=lambda h: (-h["lists"], {"faq": 0, "topic": 1, "cpm": 2}[h["kind"]], -h["score"]))
        related = [f"{h['kind']}:{h['id']} v{h['version']}" for h in hits[1:]]
        hits = hits[:1]  # answer from the single best approved item
        if not hits:
            return {"answer": None, "citations": [], "note": "No approved content covers this. Ask a topic expert."}
        parts, cites = [], []
        for h in hits:
            if h["kind"] == "faq":
                f = self.faq(h["id"], clinician)
                parts.append(f"{f['answer']} [faq:{f['id']} v{f['version']}]")
                cites += [r["id"] for r in f["references"]]
            elif h["kind"] == "topic":
                t = self.s.one("MATCH (t:Topic {id:$id}) RETURN t.synopsis AS s, t.version AS v", id=h["id"])
                parts.append(f"{t['s']} [topic:{h['id']} v{t['v']}]")
            else:
                parts.append(f"See care process model {h['id']} [cpm:{h['id']} v{h['version']}]")
        return {
            "answer": "\n\n".join(parts),
            "matched": [f"{h['kind']}:{h['id']}" for h in hits],
            "related": related,
            "references": sorted(set(cites)),
            "note": "Assembled verbatim from approved content; nothing generated.",
        }

    # ---- care process models -------------------------------------------------------------------
    def cpm_graph(self, cid: str) -> dict:
        nodes = self.s.q(
            "MATCH (:CPM {id:$c})-[:HAS_NODE]->(n:CPMNode) RETURN n.id AS id, n.kind AS kind, n.text AS text "
            "ORDER BY n.key LIMIT 500",
            c=cid,
        )
        edges = self.s.q(
            "MATCH (:CPM {id:$c})-[:HAS_NODE]->(a:CPMNode)-[e:NEXT]->(b:CPMNode) "
            "RETURN a.id AS src, b.id AS dst, e.when AS when, e.label AS label, e.ord AS ord ORDER BY src, ord LIMIT 1000",
            c=cid,
        )
        start = self.s.one("MATCH (:CPM {id:$c})-[:STARTS_AT]->(n) RETURN n.id AS id", c=cid)
        meta = self.s.one(
            "MATCH (c:CPM {id:$c}) RETURN c.title AS title, c.version AS version, c.status AS status", c=cid
        )
        return {"id": cid, **(meta or {}), "start": start and start["id"], "nodes": nodes, "edges": edges}

    def run_cpm(
        self,
        cid: str,
        subject: str,
        clinician: str | None = None,
        require_approved: bool = True,
        answers: dict | None = None,
    ) -> dict:
        with span("cpm.run", f"{cid} for {subject}", uses=[f"cpm:{cid}"]) as sp:
            r = self._run_cpm(cid, subject, clinician, require_approved, answers)
            add(sp, "uses", [f"obs:{o}" for o in r["observations_used"]])
            add(sp, "produces", [f"cpmnode:{cid}/{r['path'][-1]['node']}"])
            sp["attrs"] = {"status": r["status"], "needs": r["needs"], "version": r["version"]}
            return r

    def _run_cpm(
        self,
        cid: str,
        subject: str,
        clinician: str | None = None,
        require_approved: bool = True,
        answers: dict | None = None,
    ) -> dict:
        """Walk the CPM against the subject's records. `answers` fills facts the record lacks
        (e.g. {"has('dialysis')": False}); a missing fact stops the walk and says what is needed."""
        g = self.cpm_graph(cid)
        if not g.get("title"):
            raise KeyError(cid)
        if require_approved and g["status"] != "approved":
            raise GovernanceError(f"cpm:{cid} is {g['status']}; only approved models run at the point of care")
        answers = answers or {}
        used_obs: list[int] = []

        def latest(m):
            r = self.s.recent_observations(subject, m, 1)
            if not r:
                raise MissingData(f"latest('{m}')")
            used_obs.append(r[0]["id"])
            return r[0]["value"]

        def count(m):
            return len(self.s.recent_observations(subject, m, 100))

        def has(m):
            key = f"has('{m}')"
            if key in answers:
                return bool(answers[key])
            return count(m) > 0 if self.s.measure_unit(m) else _missing(key)

        def score(name):
            return SCORES[name](latest)

        env = {"latest": latest, "count": count, "has": has, "score": score}
        by_id = {n["id"]: n for n in g["nodes"]}
        out_edges: dict[str, list[dict]] = {}
        for e in g["edges"]:
            out_edges.setdefault(e["src"], []).append(e)
        path, cur, status, needs = [], g["start"], "complete", None
        for _ in range(200):
            node = by_id[cur]
            path.append({"node": cur, "kind": node["kind"], "text": node["text"]})
            nxt = out_edges.get(cur, [])
            if not nxt:
                break
            chosen = None
            before = len(used_obs)
            try:
                for e in nxt:
                    if not e["when"] or eval_rule(e["when"], env):
                        chosen = e
                        path[-1]["because"] = e["label"] or e["when"]
                        break
            except MissingData as m:
                status, needs = "needs_input", m.what
                event("cpm.step", f"{cur}: needs {m.what}", uses=[f"cpmnode:{cid}/{cur}"], status="needs_input")
                break
            if chosen is None:
                status = "no_branch_matched"
                break
            event(
                "cpm.step",
                f"{cur} → {chosen['dst']}",
                uses=[f"cpmnode:{cid}/{cur}"] + [f"obs:{o}" for o in used_obs[before:]],
                produces=[f"cpmnode:{cid}/{chosen['dst']}"],
                condition=chosen["when"],
                because=chosen["label"],
                values={
                    f"obs:{o}": self.s.one("MATCH (o:Observation {id:$id}) RETURN o.value AS v", id=o)["v"]
                    for o in used_obs[before:]
                },
            )
            cur = chosen["dst"]
        self._log(clinician, "CPM", cid)
        return {
            "cpm": cid,
            "version": g["version"],
            "status": status,
            "needs": needs,
            "path": path,
            "observations_used": sorted(set(used_obs)),
            "note": "Decision support from approved content; the clinician decides.",
        }

    def export_cpm(self, cid: str, fmt: str = "json") -> str:
        g = self.cpm_graph(cid)
        if fmt == "json":
            return json.dumps(g, indent=2)
        shape = {
            "start": ("([", "])"),
            "decision": ("{", "}"),
            "action": ("[", "]"),
            "end": ("([", "])"),
            "calc": ("[[", "]]"),
        }
        lines = ["flowchart TD"]
        for n in g["nodes"]:
            a, b = shape.get(n["kind"], ("[", "]"))
            lines.append(f'  {n["id"]}{a}"{n["text"].replace(chr(34), "")}"{b}')
        for e in g["edges"]:
            lab = (e["label"] or e["when"] or "").replace('"', "").replace("|", "/")
            lines.append(f'  {e["src"]} -->|"{lab}"| {e["dst"]}' if lab else f"  {e['src']} --> {e['dst']}")
        return "\n".join(lines)

    # ---- critical results -----------------------------------------------------------------------
    def check_critical(self, subject: str, since: str | None = None) -> list[dict]:
        with span("alerts.check", f"critical-result rules for {subject}") as sp:
            out = self._check_critical(subject, since)
            sp["attrs"] = {"alerts": len(out)}
            return out

    def _check_critical(self, subject: str, since: str | None = None) -> list[dict]:
        rules = self.s.q(
            "MATCH (b:Board)-[:OWNS]->(c:CriticalRule)-[:ON]->(m:Measure) "
            "RETURN c.id AS id, c.rule AS rule, c.message AS message, m.id AS measure, b.name AS board LIMIT 500"
        )
        alerts = []
        for r in rules:
            for o in self.s.recent_observations(subject, r["measure"], 20):
                if since and o["observed_at"] < since:
                    continue
                if eval_rule(re.sub(r"\bvalue\b", repr(float(o["value"])), r["rule"]), {}):
                    event(
                        "alert",
                        f"{r['id']}: {r['measure']} {o['value']} {o['unit']}",
                        uses=[f"obs:{o['id']}", f"rule:{r['id']}"],
                        produces=[f"alert:{r['id']}@obs:{o['id']}"],
                        status="alert",
                        rule=r["rule"],
                        owner=r["board"],
                        record_time=o["observed_at"],
                    )
                    alerts.append(
                        {
                            "rule": r["id"],
                            "measure": r["measure"],
                            "value": o["value"],
                            "unit": o["unit"],
                            "observed_at": o["observed_at"],
                            "observation": o["id"],
                            "message": r["message"],
                            "owner": r["board"],
                        }
                    )
        return sorted(alerts, key=lambda a: a["observed_at"], reverse=True)

    # ---- learning portfolio & analytics ---------------------------------------------------------
    def register_clinician(self, cid: str, role: str) -> None:
        self.s.q("MERGE (c:Clinician {id:$id}) SET c.role=$r", id=cid, r=role)

    def _log(self, clinician, label, cid):
        if clinician:
            self.s.q(
                f"MATCH (c:Clinician {{id:$c}}) WITH c MATCH (n:{label} {{id:$id}}) WITH c, n, n.version AS v CREATE (c)-[:VIEWED {{ts:toString(datetime()), "
                "version:v}]->(n)",
                c=clinician,
                id=cid,
            )

    def record_learning(self, clinician: str, faq_id: str, question: str, changed_practice: bool) -> None:
        """A point-of-care learning entry: what was asked, which answer, whether it changed care."""
        self.s.q(
            "MATCH (c:Clinician {id:$c}) WITH c MATCH (f:FAQ {id:$f}) WITH c, f, f.version AS v CREATE (c)-[:LEARNED {ts:toString(datetime()), question:$q, "
            "changed_practice:$ch, version:v}]->(f)",
            c=clinician,
            f=faq_id,
            q=question,
            ch=changed_practice,
        )

    def portfolio(self, clinician: str) -> dict:
        rows = self.s.q(
            "MATCH (:Clinician {id:$c})-[l:LEARNED]->(f:FAQ)-[:ABOUT]->(t:Topic) "
            "RETURN t.title AS topic, f.id AS faq, l.question AS question, l.changed_practice AS changed, l.ts AS ts "
            "ORDER BY ts DESC LIMIT 500",
            c=clinician,
        )
        return {
            "clinician": clinician,
            "entries": rows,
            "count": len(rows),
            "changed_practice": sum(1 for r in rows if r["changed"]),
        }

    def usage(self) -> list[dict]:
        return self.s.q(
            "MATCH (c:Clinician)-[v:VIEWED]->(n) "
            "RETURN labels(n)[0] AS kind, n.id AS id, c.role AS role, count(v) AS views "
            "ORDER BY views DESC, kind, id, role LIMIT 200"
        )


def _missing(key):
    raise MissingData(key)


# ---- risk scores usable inside CPM rules (public formulas; verify before clinical use) -------------
def _kdigo_g(latest) -> int:
    e = latest("egfr")
    return 1 if e >= 90 else 2 if e >= 60 else 3 if e >= 45 else 4 if e >= 30 else 5 if e >= 15 else 6


def _kdigo_a(latest) -> int:
    u = latest("uacr")
    return 1 if u < 30 else 2 if u <= 300 else 3


SCORES = {
    "kdigo_g": _kdigo_g,  # 1=G1, 2=G2, 3=G3a, 4=G3b, 5=G4, 6=G5
    "kdigo_a": _kdigo_a,  # 1=A1, 2=A2, 3=A3
}
