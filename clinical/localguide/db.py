"""Graph store on Relate by Neo4j (embedded, single .rl file, Cypher + vector search in one engine).

All Cypher lives in this module; ingest.py and agent.py call methods, never raw queries.
"""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from pathlib import Path

import relate
import yaml

SCHEMA_VERSION = 3  # 1 = SQLite prototype, 2 = Relate graph, 3 = + causal/decision/provenance
PACK_DIR = Path(__file__).parent / "packs"
STATEMENT_TIMEOUT_S = 10  # relate skill: bound every statement
MAX_AGENT_ROWS = 100  # relate skill: agents never dump a whole graph
WRITE_RETRIES = 3  # retry only errors the engine marks retryable (write-write conflicts)
_BOUNDED = re.compile(r"\b(LIMIT|count|sum|avg|min|max)\b", re.I)


class QueryRejected(ValueError):
    """A statement the agent may not run (writes, unbounded reads)."""


class GraphStore:
    def __init__(self, path: str = ":memory:", dim: int = 256):
        self.dim = dim
        self.conn = relate.connect(path)  # default durability: sync before acknowledging commit
        self.conn.statement_timeout = STATEMENT_TIMEOUT_S
        for stmt in (Path(__file__).parent / "schema.cypher").read_text().split(";"):
            body = "\n".join(l for l in stmt.splitlines() if not l.strip().startswith("//")).strip()
            if body:
                self.q(body)
        self.q(
            "CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS FOR (c:Chunk) ON (c.embedding) "
            "WITH [c.subject, c.domain] OPTIONS {indexConfig: {`vector.dimensions`: $dim, "
            "`vector.similarity_function`: 'cosine'}}".replace("$dim", str(int(dim)))
        )
        meta = self.one(
            "MERGE (m:Meta {key:'schema'}) ON CREATE SET m.version=$v, m.dim=$d RETURN m.version AS v, m.dim AS d",
            v=SCHEMA_VERSION,
            d=dim,
        )
        if meta["d"] != dim:
            raise ValueError(f"store was built with {meta['d']}-d vectors, not {dim}")

    # ---- plumbing ----------------------------------------------------------------
    def q(self, cypher: str, **params) -> list[dict]:
        cur = self.conn.execute(cypher, params)
        return cur.fetchall() if cur.description else []

    def one(self, cypher: str, **params) -> dict | None:
        rows = self.q(cypher, **params)
        return rows[0] if rows else None

    def run_tx(self, fn, *args, **kwargs):
        """Run fn inside one transaction; rerun in a fresh one only on retryable (conflict) errors."""
        for attempt in range(WRITE_RETRIES):
            try:
                with self.tx():
                    return fn(*args, **kwargs)
            except relate.Error as e:
                if not getattr(e, "retryable", False) or attempt == WRITE_RETRIES - 1:
                    raise
                time.sleep(0.05 * 2**attempt)

    @contextmanager
    def tx(self):
        """One atomic commit (e.g. a whole document with its chunks and observations)."""
        self.conn.autocommit = False
        try:
            yield
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
        finally:
            self.conn.autocommit = True

    def next_id(self, name: str) -> int:
        return self.one("MERGE (s:Seq {name:$n}) ON CREATE SET s.v=0 SET s.v=s.v+1 RETURN s.v AS v", n=name)["v"]

    def close(self):
        self.conn.close()

    # ---- agent-facing read surface (relate skill: classify, bound, cap, parameters) -------
    def schema(self) -> dict:
        """Schema discovery as the relate skill recommends: indexes, constraints, node properties, edge types."""
        props = self.q("CALL db.schema.nodeTypeProperties() YIELD nodeType, propertyName RETURN nodeType, propertyName")
        labels: dict[str, list[str]] = {}
        for r in props:
            labels.setdefault(r["nodeType"].lstrip(":"), []).append(r["propertyName"])
        rels = [r["t"] for r in self.q("MATCH ()-[r]->() RETURN DISTINCT type(r) AS t ORDER BY t LIMIT 100")]
        idx = self.q("SHOW INDEXES YIELD name, type RETURN name, type")
        return {
            "labels": {k: sorted(set(v)) for k, v in sorted(labels.items())},
            "relationships": rels,
            "indexes": [i for i in idx if i["type"] != "LOOKUP"],
        }

    def read_query(self, cypher: str, params: dict | None = None, max_rows: int = MAX_AGENT_ROWS) -> dict:
        """Run agent-written Cypher only if the planner classifies it read-only and it is bounded."""
        params = params or {}
        kind = self.conn.classify(cypher, params).query_type  # plans without executing
        if kind != "r":
            raise QueryRejected(f"only read queries are allowed (planner says {kind!r})")
        if not _BOUNDED.search(cypher):
            raise QueryRejected("add LIMIT or an aggregate; unbounded reads are refused")
        rows = self.q(cypher, **params)
        return {"rows": rows[:max_rows], "truncated": len(rows) > max_rows, "row_count": len(rows)}

    # ---- packs --------------------------------------------------------------------
    def load_packs(self, pack_dir: Path = PACK_DIR) -> dict[str, dict]:
        packs = {}
        for f in sorted(pack_dir.glob("*.yaml")):
            p = yaml.safe_load(f.read_text())
            packs[p["id"]] = p
            self.q(
                "MERGE (d:Domain {id:$id}) SET d.name=$name, d.model=$model, d.pack_version=$v",
                id=p["id"],
                name=p["name"],
                model=p["model"],
                v=p["version"],
            )
            for m in p["measures"]:
                if m.get("shared"):  # defined by another pack; link it here without overwriting it
                    self.q(
                        "MATCH (d:Domain {id:$dom}) MERGE (m:Measure {id:$id}) ON CREATE SET m.label=$label, "
                        "m.unit=$unit, m.domain=$owner MERGE (m)-[:IN_DOMAIN]->(d)",
                        dom=p["id"],
                        id=m["id"],
                        label=m["label"],
                        unit=m["unit"],
                        owner=m["shared"],
                    )
                    continue
                self.q(
                    "MATCH (d:Domain {id:$dom}) MERGE (m:Measure {id:$id}) "
                    "SET m.label=$label, m.unit=$unit, m.code_system=$cs, m.code=$code, m.domain=$dom, m.aliases=$aliases "
                    "MERGE (m)-[:IN_DOMAIN]->(d)",
                    dom=p["id"],
                    id=m["id"],
                    label=m["label"],
                    unit=m["unit"],
                    cs=m.get("code_system"),
                    code=m.get("code"),
                    aliases=[a.lower() for a in m.get("aliases", [])],
                )
            for ct in p["concerns"]:
                self.q(
                    "MATCH (d:Domain {id:$dom}) MERGE (c:ConcernType {id:$id}) "
                    "SET c.label=$label, c.code_system=$cs, c.code=$code, c.domain=$dom MERGE (c)-[:IN_DOMAIN]->(d)",
                    dom=p["id"],
                    id=ct["id"],
                    label=ct["label"],
                    cs=ct.get("code_system"),
                    code=ct.get("code"),
                )
                for mid in ct["measures"]:
                    self.q(
                        "MATCH (c:ConcernType {id:$c}) WITH c MATCH (m:Measure {id:$m}) MERGE (c)-[:TRACKS]->(m)",
                        c=ct["id"],
                        m=mid,
                    )
        self.load_causal(packs)
        return packs

    # ---- subjects & concerns ----------------------------------------------------------
    def subject(self, name: str) -> str:
        self.q("MERGE (:Subject {name:$n})", n=name)
        return name

    def add_concern(self, subject: str, concern_type_id: str, since: str | None = None) -> None:
        if not self.one(
            "MATCH (s:Subject {name:$s}) WITH s MATCH (c:ConcernType {id:$c}) MERGE (s)-[h:HAS_CONCERN]->(c) "
            "ON CREATE SET h.status='active', h.since=$since RETURN c.id AS id",
            s=subject,
            c=concern_type_id,
            since=since,
        ):
            raise KeyError(f"unknown subject or concern type: {subject!r}, {concern_type_id!r}")

    def active_concerns(self, subject: str, domain: str) -> list[dict]:
        return self.q(
            "MATCH (:Subject {name:$s})-[h:HAS_CONCERN {status:'active'}]->(c:ConcernType {domain:$d}) "
            "RETURN c.id AS id, c.label AS label, c.code_system AS code_system, c.code AS code ORDER BY c.id",
            s=subject,
            d=domain,
        )

    def shared_measures(self, subject: str, domain: str) -> list[dict]:
        """Measures tracked by more than one of the subject's active concerns: where conditions interact."""
        return self.q(
            "MATCH (:Subject {name:$s})-[:HAS_CONCERN {status:'active'}]->(c:ConcernType {domain:$d})-[:TRACKS]->(m:Measure) "
            "WITH m, collect(c.label) AS concerns WHERE size(concerns) > 1 "
            "RETURN m.id AS id, m.label AS label, concerns ORDER BY m.id",
            s=subject,
            d=domain,
        )

    def concern_types(self, domain: str) -> list[dict]:
        return self.q("MATCH (c:ConcernType {domain:$d}) RETURN c.id AS id, c.label AS label ORDER BY c.id", d=domain)

    def measures_of_concern(self, concern_type_id: str) -> list[str]:
        return [
            r["id"]
            for r in self.q("MATCH (:ConcernType {id:$c})-[:TRACKS]->(m:Measure) RETURN m.id AS id", c=concern_type_id)
        ]

    def measures_of_active_concerns(self, subject: str, domain: str) -> list[str]:
        return [
            r["id"]
            for r in self.q(
                "MATCH (:Subject {name:$s})-[:HAS_CONCERN {status:'active'}]->(:ConcernType {domain:$d})-[:TRACKS]->(m:Measure) "
                "RETURN DISTINCT m.id AS id ORDER BY id",
                s=subject,
                d=domain,
            )
        ]

    # ---- measures -----------------------------------------------------------------------
    def measure_aliases(self, domain: str) -> list[dict]:
        return self.q("MATCH (m:Measure {domain:$d}) UNWIND m.aliases AS alias RETURN m.id AS id, alias", d=domain)

    def measure_by_alias(self, alias: str, domain: str) -> dict | None:
        return self.one(
            "MATCH (m:Measure {domain:$d}) WHERE $a IN m.aliases RETURN m.id AS id, m.unit AS unit, m.label AS label",
            a=alias.strip().lower(),
            d=domain,
        )

    def measure_unit(self, measure_id: str) -> str | None:
        r = self.one("MATCH (m:Measure {id:$m}) RETURN m.unit AS unit", m=measure_id)
        return r["unit"] if r else None

    # ---- documents, chunks, observations, events --------------------------------------
    def document_exists(self, sha: str) -> bool:
        return self.one("MATCH (d:Document {sha256:$h}) RETURN d.id AS id", h=sha) is not None

    def add_document(self, subject, domain, title, sha, source_path=None) -> int:
        did = self.next_id("document")
        self.q(
            "MATCH (s:Subject {name:$s}) CREATE (s)-[:OWNS]->(:Document {id:$id, domain:$dom, title:$t, sha256:$h, "
            "source_path:$p, ingested_at:toString(datetime())})",
            s=subject,
            id=did,
            dom=domain,
            t=title,
            h=sha,
            p=source_path,
        )
        return did

    def add_chunk(self, document_id, ord_, text, subject, domain, vec) -> int:
        cid = self.next_id("chunk")
        self.q(
            "MATCH (d:Document {id:$doc}) CREATE (:Chunk {id:$id, ord:$o, text:$t, subject:$s, domain:$dom, "
            f"embedding: vector($v, {int(self.dim)}, FLOAT32)}})-[:PART_OF]->(d)",
            doc=document_id,
            id=cid,
            o=ord_,
            t=text,
            s=subject,
            dom=domain,
            v=[float(x) for x in vec],
        )
        return cid

    def add_observation(
        self,
        subject,
        measure_id,
        value,
        unit,
        observed_at,
        ref_low=None,
        ref_high=None,
        document_id=None,
        source_line=None,
    ) -> int:
        oid = self.next_id("observation")
        r = self.one(
            "MATCH (s:Subject {name:$s}) WITH s MATCH (m:Measure {id:$m}) "
            "CREATE (s)-[:HAS_OBS]->(o:Observation {id:$id, value:$v, unit:$u, observed_at:$at, ref_low:$lo, ref_high:$hi, "
            "source_line:$line})-[:OF]->(m) "
            "WITH o OPTIONAL MATCH (d:Document {id:$doc}) FOREACH (_ IN CASE WHEN d IS NULL THEN [] ELSE [1] END | "
            "CREATE (o)-[:FROM]->(d)) RETURN o.id AS id",
            s=subject,
            m=measure_id,
            id=oid,
            v=float(value),
            u=unit,
            at=observed_at,
            lo=ref_low,
            hi=ref_high,
            line=source_line,
            doc=document_id,
        )
        if not r:
            raise KeyError(f"unknown subject or measure: {subject!r}, {measure_id!r}")
        return oid

    def add_event(self, subject, domain, kind, title, at, factor: str | None = None) -> int:
        """A dated event; `factor` links it to the causal graph (e.g. started an ACE inhibitor)."""
        eid = self.next_id("event")
        r = self.one(
            "MATCH (s:Subject {name:$s}) CREATE (s)-[:HAS_EVENT]->(e:Event {id:$id, domain:$d, kind:$k, title:$t, at:$at}) "
            "WITH e OPTIONAL MATCH (f:Factor {id:$f}) FOREACH (_ IN CASE WHEN f IS NULL THEN [] ELSE [1] END | "
            "CREATE (e)-[:CHANGES]->(f)) RETURN e.id AS id, f IS NOT NULL OR $f IS NULL AS linked",
            s=subject,
            id=eid,
            d=domain,
            k=kind,
            t=title,
            at=at,
            f=factor,
        )
        if not r or not r["linked"]:
            raise KeyError(f"unknown subject or factor: {subject!r}, {factor!r}")
        return eid

    def recent_observations(self, subject: str, measure_id: str, n: int = 5) -> list[dict]:
        return self.q(
            "MATCH (:Subject {name:$s})-[:HAS_OBS]->(o:Observation)-[:OF]->(m:Measure {id:$m}) "
            "RETURN o.id AS id, o.value AS value, o.unit AS unit, o.observed_at AS observed_at, "
            "o.ref_low AS ref_low, o.ref_high AS ref_high, m.label AS label "
            "ORDER BY o.observed_at DESC, o.id DESC LIMIT $n",
            s=subject,
            m=measure_id,
            n=n,
        )

    def upcoming_events(self, subject: str, domain: str, today: str, n: int = 5) -> list[dict]:
        return self.q(
            "MATCH (:Subject {name:$s})-[:HAS_EVENT]->(e:Event {domain:$d}) WHERE e.at >= $today "
            "RETURN e.id AS id, e.kind AS kind, e.title AS title, e.at AS at ORDER BY e.at LIMIT $n",
            s=subject,
            d=domain,
            today=today,
            n=n,
        )

    def knn(self, qv, k: int, subject: str, domain: str | None, text: str | None = None) -> list[dict]:
        """Hybrid recall (relatedb.ai cookbook): vector + full-text, fused by reciprocal rank.

        Vector filters run inside the index (declared WITH [subject, domain]) before LIMIT; full-text
        takes no inner WHERE, so it over-fetches and filters after, per the recipe.
        """
        dom = " AND c.domain = $d" if domain else ""
        vec = (
            f"MATCH (c:Chunk) SEARCH c IN (VECTOR INDEX chunk_embedding FOR $q WHERE c.subject = $s{dom} LIMIT $k) "
            "SCORE AS sc WITH c ORDER BY sc DESC WITH collect(c) AS cs UNWIND range(0, size(cs)-1) AS r RETURN cs[r] AS c, r AS rank"
        )
        if text and text.strip():
            ft = (
                "MATCH (c:Chunk) SEARCH c IN (FULLTEXT INDEX chunk_text FOR $t LIMIT $k3) SCORE AS sc "
                f"WHERE c.subject = $s{dom} "
                "WITH c ORDER BY sc DESC WITH collect(c) AS cs UNWIND range(0, size(cs)-1) AS r RETURN cs[r] AS c, r AS rank"
            )
            body = f"CALL () {{ {vec} UNION ALL {ft} }}"
        else:
            body = f"CALL () {{ {vec} }}"
        return self.q(
            f"{body} WITH c, sum(1.0 / (60 + rank)) AS score MATCH (c)-[:PART_OF]->(doc:Document) "
            "RETURN c.id AS id, c.text AS text, doc.title AS title, score ORDER BY score DESC, id LIMIT $k",
            q=[float(x) for x in qv],
            s=subject,
            d=domain,
            k=k,
            k3=k * 3,
            t=_fulltext_query(text or ""),
        )

    # ---- causal graph ---------------------------------------------------------------------
    def load_causal(self, packs: dict) -> None:
        """Factors and CAUSES edges from packs. Measures double as factors (label :Factor)."""
        for p in packs.values():
            self.q("MATCH (m:Measure {domain:$d}) SET m:Factor, m.kind='measure'", d=p["id"])
            for f in p.get("factors", []):
                self.q(
                    "MERGE (f:Factor {id:$id}) SET f.label=$label, f.kind=$kind, f.domain=$d, f.observed=$obs",
                    id=f["id"],
                    label=f["label"],
                    kind=f["kind"],
                    d=p["id"],
                    obs=f.get("observed", True),
                )
            for e in p.get("causal", []):
                r = self.one(
                    "MATCH (a:Factor {id:$a}) WITH a MATCH (b:Factor {id:$b}) MERGE (a)-[c:CAUSES]->(b) "
                    "SET c.sign=$sign, c.evidence=$ev, c.source=$src RETURN b.id AS id",
                    a=e["from"],
                    b=e["to"],
                    sign=int(e["sign"]),
                    ev=e.get("evidence", "assumption"),
                    src=e.get("source", f"pack:{p['id']}@{p['version']}"),
                )
                if not r:
                    raise KeyError(f"causal edge references unknown factor: {e}")
            self.q("MATCH (m:Measure {domain:$d}) WHERE m.observed IS NULL SET m.observed = true", d=p["id"])

    def causal_edges(self, domain: str | None = None) -> list[dict]:
        return self.q(
            "MATCH (a:Factor)-[c:CAUSES]->(b:Factor) WHERE $d IS NULL OR a.domain = $d "
            "RETURN a.id AS src, b.id AS dst, c.sign AS sign, c.evidence AS evidence ORDER BY src, dst",
            d=domain,
        )

    def factors(self, domain: str | None = None) -> list[dict]:
        return self.q(
            "MATCH (f:Factor) WHERE $d IS NULL OR f.domain = $d "
            "RETURN f.id AS id, coalesce(f.label, f.id) AS label, f.kind AS kind, f.observed AS observed ORDER BY id",
            d=domain,
        )

    def causal_paths(self, src: str, dst: str, max_hops: int = 5) -> list[dict]:
        """Every directed path src -> dst with its net sign (product of edge signs)."""
        return self.q(
            f"MATCH p=(a:Factor {{id:$a}})-[:CAUSES*1..{int(max_hops)}]->(b:Factor {{id:$b}}) "
            "RETURN [n IN nodes(p) | n.id] AS path, reduce(s = 1, r IN relationships(p) | s * r.sign) AS sign, "
            "[r IN relationships(p) | r.evidence] AS evidence ORDER BY size(path) LIMIT 50",
            a=src,
            b=dst,
        )

    def downstream(self, src: str, max_hops: int = 5) -> list[dict]:
        """What can move if src changes: each reachable factor with the set of path signs."""
        return self.q(
            f"MATCH p=(a:Factor {{id:$a}})-[:CAUSES*1..{int(max_hops)}]->(b:Factor) "
            "WITH b, collect(DISTINCT reduce(s = 1, r IN relationships(p) | s * r.sign)) AS signs, min(length(p)) AS hops "
            "RETURN b.id AS id, coalesce(b.label, b.id) AS label, signs, hops ORDER BY hops, id LIMIT 100",
            a=src,
        )

    def factor_events(self, subject: str, factors: list[str], start: str, end: str) -> list[dict]:
        return self.q(
            "MATCH (:Subject {name:$s})-[:HAS_EVENT]->(e:Event)-[:CHANGES]->(f:Factor) "
            "WHERE f.id IN $fs AND e.at >= $a AND e.at <= $b "
            "RETURN e.id AS id, e.title AS title, e.at AS at, f.id AS factor ORDER BY e.at LIMIT 100",
            s=subject,
            fs=factors,
            a=start,
            b=end,
        )

    def event(self, event_id: int) -> dict | None:
        return self.one(
            "MATCH (e:Event {id:$id}) OPTIONAL MATCH (e)-[:CHANGES]->(f:Factor) "
            "RETURN e.id AS id, e.title AS title, e.at AS at, e.kind AS kind, f.id AS factor",
            id=event_id,
        )

    # ---- decisions --------------------------------------------------------------------------
    def save_decision(self, subject: str, spec: dict, result: dict) -> int:
        did = self.next_id("decision")
        self.q(
            "MATCH (s:Subject {name:$s}) CREATE (s)-[:FACES]->(:Decision {id:$id, question:$qn, domain:$d, "
            "best:$best, evpi:$evpi, minimax_regret:$mr, created:toString(datetime())})",
            s=subject,
            id=did,
            qn=spec["question"],
            d=spec.get("domain"),
            best=result["best"],
            evpi=result["evpi"],
            mr=result["minimax_regret"],
        )
        for sc in spec["scenarios"]:
            self.q(
                "MATCH (d:Decision {id:$id}) CREATE (d)-[:HAS_SCENARIO]->(:Scenario {name:$n, p:$p, p_source:$src})",
                id=did,
                n=sc["name"],
                p=float(sc["p"]),
                src=sc["source"],
            )
        for o in spec["options"]:
            self.q(
                "MATCH (d:Decision {id:$id}) CREATE (d)-[:HAS_OPTION]->(o:Option {name:$n, payoffs:$pay, ev:$ev}) "
                "WITH o OPTIONAL MATCH (f:Factor {id:$f}) FOREACH (_ IN CASE WHEN f IS NULL THEN [] ELSE [1] END | "
                "CREATE (o)-[:ACTS_ON]->(f))",
                id=did,
                n=o["name"],
                pay=[float(o["payoffs"][sc["name"]]) for sc in spec["scenarios"]],
                ev=result["expected_values"][o["name"]],
                f=o.get("factor"),
            )
        return did

    # ---- tool-call provenance (relatedb.ai cookbook) ----------------------------------------
    def start_session(self, subject: str) -> str:
        sid = f"s{self.next_id('session')}"
        self.q(
            "MATCH (u:Subject {name:$s}) CREATE (u)-[:OPENED]->(:Session {id:$id, started:toString(datetime())})",
            s=subject,
            id=sid,
        )
        return sid

    def record_call(
        self,
        session: str,
        seq: int,
        name: str,
        ask: str,
        status: str,
        rows: int,
        error: str | None,
        touched: dict[str, list[int]],
    ) -> None:
        self.q(
            "MATCH (s:Session {id:$sess}) CREATE (s)-[:HAS_CALL {ts:$ts}]->(c:ToolCall {session:$sess, seq:$seq, "
            "name:$name, ask:$ask, status:$status, rows:$rows, error:$err}) "
            "WITH c OPTIONAL MATCH (o:Observation) WHERE o.id IN $obs "
            "FOREACH (x IN CASE WHEN o IS NULL THEN [] ELSE [o] END | MERGE (c)-[:TOUCHED]->(x)) "
            "WITH DISTINCT c OPTIONAL MATCH (k:Chunk) WHERE k.id IN $chunks "
            "FOREACH (x IN CASE WHEN k IS NULL THEN [] ELSE [k] END | MERGE (c)-[:TOUCHED]->(x)) "
            "WITH DISTINCT c OPTIONAL MATCH (f:Factor) WHERE f.id IN $factors "
            "FOREACH (x IN CASE WHEN f IS NULL THEN [] ELSE [f] END | MERGE (c)-[:TOUCHED]->(x))",
            sess=session,
            seq=seq,
            ts=int(time.time() * 1000),
            name=name,
            ask=ask,
            status=status,
            rows=rows,
            err=error,
            obs=touched.get("obs", []),
            chunks=touched.get("chunk", []),
            factors=touched.get("factor", []),
        )

    # ---- audit --------------------------------------------------------------------------
    def audit(self, subject, domain, model, question, context_ids, answer, outcome, session: str | None = None) -> int:
        aid = self.next_id("answer")
        obs = [int(c.split(":")[1]) for c in context_ids if c.startswith("obs:")]
        chunks = [int(c.split(":")[1]) for c in context_ids if c.startswith("chunk:")]
        self.q(
            "MATCH (s:Subject {name:$s}) CREATE (s)-[:ASKED]->(a:Answer {id:$id, ts:toString(datetime()), domain:$d, model:$m, "
            "question:$qn, context_ids:$ctx, answer:$ans, outcome:$out}) "
            "WITH a OPTIONAL MATCH (o:Observation) WHERE o.id IN $obs FOREACH (x IN CASE WHEN o IS NULL THEN [] ELSE [o] END | CREATE (a)-[:CITED]->(x)) "
            "WITH DISTINCT a OPTIONAL MATCH (c:Chunk) WHERE c.id IN $chunks FOREACH (x IN CASE WHEN c IS NULL THEN [] ELSE [c] END | CREATE (a)-[:CITED]->(x))",
            s=subject,
            id=aid,
            d=domain,
            m=model,
            qn=question,
            ctx=list(context_ids),
            ans=answer,
            out=outcome,
            obs=obs,
            chunks=chunks,
        )
        if session:
            self.q(
                "MATCH (a:Answer {id:$a}) WITH a MATCH (s:Session {id:$s}) CREATE (a)-[:IN_SESSION]->(s)",
                a=aid,
                s=session,
            )
        return aid


def _fulltext_query(text: str) -> str:
    """Plain words joined with OR, so user punctuation can't become full-text query syntax."""
    words = re.findall(r"[A-Za-z0-9]{3,}", text)
    return " OR ".join(words[:20]) or "_"
