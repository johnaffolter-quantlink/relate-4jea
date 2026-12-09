"""Parse corpus/ into node and edge lists, then load them into a Relate store.

Pure parsing (parse_corpus) is separate from loading (load) so it is testable without a database.
All edges are derived from file content.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

STD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable|unsafe)\s+)*"
    r"(theorem|lemma|def|abbrev|structure|instance|class)\s+([^\s:({\[]+)"
)
NS_RE = re.compile(r"^\s*namespace\s+(\S+)")
END_RE = re.compile(r"^\s*end(?:\s+(\S+))?\s*$")
SEC_RE = re.compile(r"^\s*section\b")
IMPORT_RE = re.compile(r"^\s*import\s+(\S+)")
TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.']*")
REQ_RE = re.compile(r"^###\s+Requirement:\s*(.+)$")
SCN_RE = re.compile(r"^####\s+Scenario:\s*(.+)$")
TASK_RE = re.compile(r"^\s*-\s*\[( |x|X)\]\s*(.+)$")
EXTRA_PROJECTS: list[str] = []


@dataclass
class Graph:
    nodes: dict = field(default_factory=dict)  # id -> (label, props)
    edges: list = field(default_factory=list)  # (src, rel, dst, props)

    def node(self, label, id_, **props):
        if id_ in self.nodes:
            self.nodes[id_][1].update({k: v for k, v in props.items() if v is not None})
        else:
            self.nodes[id_] = (label, {"id": id_, **{k: v for k, v in props.items() if v is not None}})
        return id_

    PROV = {
        "USES": "name-match",
        "USES_AXIOM": "AXIOMS.txt",
        "REFERENCES": "text-mention",
        "PROVEN_BY": "claims.yaml",
        "IMPORTS": "lean-import",
    }

    def edge(self, src, rel, dst, **props):
        props.setdefault("prov", self.PROV.get(rel, "structural"))
        self.edges.append((src, rel, dst, props))


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def parse_lean(g: Graph, proj: str, root: Path):
    decls = {}  # full name -> (file_id, body)
    file_imports = []
    for f in sorted(root.rglob("*.lean")):
        if ".lake" in f.parts:
            continue
        rel = f.relative_to(root).as_posix()
        fid = g.node("LeanFile", f"file:{proj}:{rel}", path=rel, project=proj)
        ns, cur = [], None
        for line in _read(f).splitlines():
            m = IMPORT_RE.match(line)
            if m:
                file_imports.append((fid, m.group(1), proj))
                continue
            m = NS_RE.match(line)
            if m:
                ns.append(m.group(1))
                cur = None
                continue
            if SEC_RE.match(line):
                ns.append(None)
                cur = None
                continue
            m = END_RE.match(line)
            if m and ns:
                ns.pop()
                cur = None
                continue
            m = DECL_RE.match(line)
            if m:
                prefix = ".".join(n for n in ns if n)
                name = m.group(2)
                full = f"{prefix}.{name}" if prefix and not name.startswith(prefix + ".") else name
                cur = full
                decls[full] = [fid, [], m.group(1), ".".join(n for n in ns if n)]
                continue
            if cur:
                decls[cur][1].append(line)
    for full, (fid, body, kind, nsp) in decls.items():
        g.node("Decl", f"decl:{full}", name=full, kind=kind, project=proj)
        g.edge(f"decl:{full}", "DEFINED_IN", fid)
    for full, (fid, body, kind, nsp) in decls.items():
        text = "\n".join(body)
        text = re.sub(r"--[^\n]*", "", text)
        seen = set()
        for tok in TOKEN_RE.findall(text):
            cands = [tok] + [f"{'.'.join(nsp.split('.')[:i])}.{tok}" for i in range(len(nsp.split(".")), 0, -1) if nsp]
            for c in cands:
                if c in decls and c != full and c not in seen:
                    seen.add(c)
                    g.edge(f"decl:{full}", "USES", f"decl:{c}")
                    break
    # imports: module name -> file by path suffix
    by_mod = {
        Path(n[0].split(":", 2)[2]).with_suffix("").as_posix().replace("/", "."): n[0]
        for n in [(i,) for i in g.nodes if i.startswith(f"file:{proj}:")]
    }
    for fid, mod, _ in file_imports:
        if mod in by_mod:
            g.edge(fid, "IMPORTS", by_mod[mod])
    return set(decls)


def parse_axioms(g: Graph, proj: str, path: Path):
    if not path.exists():
        return
    for line in _read(path).splitlines():
        m = re.match(r"^(\S+):\s*\[(.*)\]\s*$", line)
        if not m or f"decl:{m.group(1)}" not in g.nodes:
            continue
        for ax in [a.strip() for a in m.group(2).split(",") if a.strip()]:
            g.node("Axiom", f"axiom:{ax}", name=ax, standard=ax in STD_AXIOMS)
            g.edge(f"decl:{m.group(1)}", "USES_AXIOM", f"axiom:{ax}")


def parse_claims(g: Graph, proj: str, path: Path, lean_names: set):
    if not path.exists():
        return
    data = yaml.safe_load(_read(path))
    topic = data.get("paper") or data.get("topic") or proj
    for c in data.get("claims", []):
        cid = g.node(
            "Claim",
            f"claim:{proj}:{c['id']}",
            cid=c["id"],
            text=c.get("text"),
            status=c.get("status"),
            blocker=c.get("blocker") or c.get("note"),
            test=c.get("test"),
            topic=topic,
            project=proj,
            dangling=False,
        )
        g.edge(f"proj:{proj}", "HAS_CLAIM", cid)
        for ln in c.get("lean", []) or []:
            if ln in lean_names:
                g.edge(cid, "PROVEN_BY", f"decl:{ln}")
            else:
                g.nodes[cid][1]["dangling"] = True
                g.nodes[cid][1]["missing"] = (g.nodes[cid][1].get("missing", "") + " " + ln).strip()


def parse_openspec(g: Graph, proj: str, root: Path):
    base = root / "openspec" / "changes"
    if not base.exists():
        return
    for ch in sorted(p for p in base.iterdir() if p.is_dir()):
        chid = g.node("Change", f"change:{proj}:{ch.name}", name=ch.name, project=proj)
        g.edge(f"proj:{proj}", "HAS_CHANGE", chid)
        prop = ch / "proposal.md"
        if prop.exists():
            first = _read(prop).splitlines()[0].lstrip("# ").strip()
            g.nodes[chid][1]["title"] = first
        tasks = ch / "tasks.md"
        if tasks.exists():
            for i, line in enumerate(_read(tasks).splitlines()):
                m = TASK_RE.match(line)
                if m:
                    tid = g.node(
                        "Task",
                        f"task:{proj}:{ch.name}:{i}",
                        text=m.group(2).strip(),
                        done=m.group(1).lower() == "x",
                        project=proj,
                    )
                    g.edge(chid, "HAS_TASK", tid)
        for spec in sorted((ch / "specs").glob("*/spec.md")):
            cap, req = spec.parent.name, None
            for i, line in enumerate(_read(spec).splitlines()):
                m = REQ_RE.match(line)
                if m:
                    req = g.node(
                        "Requirement",
                        f"req:{proj}:{ch.name}:{cap}:{m.group(1).strip()[:60]}",
                        text=m.group(1).strip(),
                        capability=cap,
                        project=proj,
                    )
                    g.edge(chid, "SPECIFIES", req)
                    continue
                m = SCN_RE.match(line)
                if m and req:
                    sid = g.node(
                        "Scenario", f"scn:{req[4:]}:{m.group(1).strip()[:40]}", text=m.group(1).strip(), project=proj
                    )
                    g.edge(req, "HAS_SCENARIO", sid)


def parse_manifest(g: Graph, proj: str, root: Path):
    for name in ("MANIFEST.json", "manifest.json"):
        p = root / name
        if p.exists():
            try:
                m = json.loads(_read(p))
            except json.JSONDecodeError:
                return
            props = {
                k: m[k]
                for k in ("version", "theorems", "sorry", "created", "lean")
                if k in m and not isinstance(m[k], (dict, list))
            }
            g.node("Project", f"proj:{proj}", **props)
            return


def parse_rights(g: Graph, proj: str, root: Path):
    for p in root.rglob("rights.yaml"):
        d = yaml.safe_load(_read(p)) or {}
        did = g.node(
            "Dataset",
            f"dataset:{d.get('dataset_id', p.parent.name)}",
            name=d.get("dataset_id"),
            legal_basis=d.get("legal_basis"),
            data_class=d.get("data_class"),
            third_party_personal_data=d.get("third_party_personal_data"),
            permitted_uses=",".join(d.get("permitted_uses", []) or []),
            notes=d.get("notes"),
        )
        g.edge(f"proj:{proj}", "HAS_DATASET", did)


def parse_references(g: Graph, projects: list[str], corpus: Path):
    for proj in projects:
        text = ""
        for p in (corpus / proj).rglob("*.md"):
            text += _read(p) + "\n"
        for other in sorted(set(projects) | set(EXTRA_PROJECTS)):
            if other != proj and re.search(rf"(?<![\w-]){re.escape(other)}(?![\w-])", text):
                if f"proj:{other}" not in g.nodes:
                    g.node("Project", f"proj:{other}", name=other, external=True)
                g.edge(f"proj:{proj}", "REFERENCES", f"proj:{other}")


def parse_corpus(corpus: Path) -> Graph:
    g = Graph()
    projects = sorted(p.name for p in corpus.iterdir() if p.is_dir())
    for proj in projects:
        root = corpus / proj
        g.node("Project", f"proj:{proj}", name=proj, external=False)
        parse_manifest(g, proj, root)
        names = parse_lean(g, proj, root)
        parse_axioms(g, proj, root / "AXIOMS.txt")
        parse_claims(g, proj, root / "claims.yaml", names)
        parse_openspec(g, proj, root)
        parse_rights(g, proj, root)
    parse_references(g, projects, corpus)
    from .domains import parse_domains

    parse_domains(g, corpus.parent / "data")
    return g


VEC_LABELS = {
    "Claim": "text",
    "Requirement": "text",
    "Task": "text",
    "Change": "title",
    "Decl": "name",
    "Opinion": "text",
    "Statute": "text",
    "Recommendation": "text",
    "Rule": "text",
}


# Equality filters the query layer runs on labels with hundreds of nodes; found by tools/cypher_lint.py (notification 03C91).
SECONDARY_INDEXES = [
    ("Jurisdiction", "level"),
    ("Jurisdiction", "geoid"),
    ("Event", "precision"),
    ("Statute", "canon"),
    ("Event", "statute"),
    ("Event", "domain"),
    ("Event", "kind"),
]


def ensure_secondary_indexes(conn):
    """Idempotent: safe on a fresh build and on the committed store."""
    for label, prop in SECONDARY_INDEXES:
        conn.execute(f"CREATE INDEX idx_{label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) ON (n.{prop})")


def load(g: Graph, conn, batch: int = 500):
    from .embed import backend_name, dim_of, embed_many, split_ident

    backend = backend_name()
    dim = dim_of(backend)
    conn.execute("CREATE (:Meta {id: 'meta:embed', backend: $b, dim: $d})", {"b": backend, "d": dim})
    by_label: dict = {}
    for id_, (label, props) in g.nodes.items():
        by_label.setdefault(label, []).append(props)
    for label, rows in by_label.items():
        conn.execute(f"CREATE INDEX FOR (n:{label}) ON (n.id)")
        if label in VEC_LABELS:
            field = VEC_LABELS[label]
            texts = []
            for r in rows:
                t = r.get(field) or ""
                if label == "Opinion" and r.get("holding"):
                    t = f"{t}. {r['holding']}"
                texts.append(split_ident(t) if label == "Decl" else t)
            for r, v in zip(rows, embed_many(texts, backend)):
                r["vec"] = v
            for i in range(0, len(rows), batch):
                conn.execute(
                    f"UNWIND $rows AS r CREATE (n:{label}) SET n = r, n.vec = vector(r.vec, {dim}, FLOAT32)",
                    {"rows": rows[i : i + batch]},
                )
            conn.execute(
                f"CREATE VECTOR INDEX vec_{label.lower()} IF NOT EXISTS FOR (n:{label}) ON (n.vec) "
                f"OPTIONS {{indexConfig: {{`vector.dimensions`: {dim}, `vector.similarity_function`: 'cosine'}}}}"
            )
        else:
            for i in range(0, len(rows), batch):
                conn.execute(f"UNWIND $rows AS r CREATE (n:{label}) SET n = r", {"rows": rows[i : i + batch]})
    # Group by (relationship, source label, target label) so each MATCH uses the label's id index.
    # An unlabeled `MATCH (a {id: ...})` is an AllNodesScan per row: O(edges x nodes).
    by_rel: dict = {}
    for s, rel, d, props in g.edges:
        if s not in g.nodes or d not in g.nodes:
            continue
        key = (rel, g.nodes[s][0], g.nodes[d][0])
        by_rel.setdefault(key, []).append({"s": s, "d": d, "p": props})
    for (rel, src_label, dst_label), rows in by_rel.items():
        for i in range(0, len(rows), batch):
            conn.execute(
                f"UNWIND $rows AS r MATCH (a:{src_label} {{id: r.s}}) MATCH (b:{dst_label} {{id: r.d}}) "
                f"CREATE (a)-[e:{rel}]->(b) SET e = r.p",
                {"rows": rows[i : i + batch]},
            )
    from .events_geo import POINT_INDEX_STATEMENT, TYPED_STATEMENTS

    for stmt in [*TYPED_STATEMENTS, POINT_INDEX_STATEMENT]:
        conn.execute(stmt)
    ensure_secondary_indexes(conn)
    for label in ("Opinion", "Statute"):  # full-text over text: search that needs no model
        conn.execute(f"CREATE FULLTEXT INDEX {label.lower()}_t IF NOT EXISTS FOR (n:{label}) ON EACH [n.text]")
    from .hybrid2 import FULLTEXT as HOLDING_FT  # decisions by text and holding, for hybrid recall

    conn.execute(HOLDING_FT)
