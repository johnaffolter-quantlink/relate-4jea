"""sovctx maps itself: every module, test, doc, spec, tool, pack and page becomes a node, and the links between them become edges.

The graph answers "where do I fix next?" the way the Relate cookbook answers codebase questions (codebase-context-graph): IDF-weighted
full-text seeds pick where to start, short bounded hops bring in the rest. Static and deterministic: ast for imports, regexes for
backticked references in prose, no model, no network. Heuristics are labelled as such in the report.

  sovctx selfmap                      scan the repo, load a scratch graph, print the next fixes
  sovctx selfmap --ask "who imports queries and is it tested"
  sovctx selfmap --out DIR            also write a pack (nodes.jsonl, edges.jsonl, pack.json)
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

SKIP_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    "corpus",
    "data",
    "store",
    "vendor",
    "target",
    ".venv",
    ".pytest_cache",
    "work",
    "cache",
    "raw",
}
TEXT_EXT = {
    ".py",
    ".md",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ttl",
    ".cypher",
    ".txt",
    ".html",
    ".js",
    ".sh",
    ".jsonld",
    "",
}
MAX_READ = 1_000_000
PY_ROOTS = (("src", ""), ("harness/src", ""), ("tools", "tools"), ("bench", "bench"), ("harness/bench", "bench"))
ROOT_DOCS = {"README.md", "AGENTS.md", "USE-CASES.md", "DEVPOST.md", "Makefile", "pyproject.toml"}
OK_ACRONYMS = {
    "US",
    "USA",
    "CA",
    "TX",
    "CO",
    "FAQ",
    "URL",
    "PDF",
    "API",
    "ID",
    "IDS",
    "UI",
    "AI",
    "NOT",
    "AND",
    "THE",
    "FOR",
    "NEW",
    "ALL",
    "YES",
    "N/A",
    "OK",
    "SEE",
    "NWS",
}


def _h(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:10]


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8") if p.stat().st_size <= MAX_READ and p.suffix in TEXT_EXT else ""
    except (OSError, UnicodeDecodeError):
        return ""


def _kind(rel: str, p: Path) -> str:
    parts = rel.split("/")
    if parts[0] in ("tests",) or "/tests/" in rel:
        return "Test" if p.name.startswith("test_") and p.suffix == ".py" else "File"
    if p.suffix == ".py":
        return "Tool" if parts[0] in ("tools",) or "/bench/" in "/" + rel or parts[0] == "bench" else "Module"
    if parts[0] == "openspec" and "/specs/" in rel and p.name == "spec.md":
        return "Spec"
    if parts[0] == "spec" and p.suffix in (".yaml", ".ttl", ".json", ".cypher"):
        return "Spec"
    if p.suffix == ".md" or rel in ROOT_DOCS:
        return "Doc"
    return "File"


def _modname(rel: str) -> str | None:
    for root, prefix in PY_ROOTS:
        if rel.startswith(root + "/") and rel.endswith(".py"):
            name = rel[len(root) + 1 : -3].replace("/", ".")
            name = name[:-9] if name.endswith(".__init__") else name
            return f"{prefix}.{name}".strip(".") if prefix else name
    return None


def _docstring(src: str) -> str:
    try:
        return (ast.get_docstring(ast.parse(src)) or "")[:400]
    except SyntaxError:
        return ""


def _imports(src: str, mod: str | None, known: set[str]) -> set[str]:
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return set()
    out: set[str] = set()
    pkg = mod.rsplit(".", 1)[0] if mod and "." in mod else (mod or "")
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out |= {m for m in (a.name, a.name.rsplit(".", 1)[0]) if m in known}
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                parts = pkg.split(".") if pkg else []
                parts = parts[: len(parts) - (n.level - 1)] if n.level > 1 else parts
                base = ".".join([*parts, *([base] if base else [])])
            if base in known:
                out.add(base)
            for a in n.names:
                if f"{base}.{a.name}" in known:
                    out.add(f"{base}.{a.name}")
    return out


def scan(root: str | Path) -> tuple[list[dict], list[dict], dict]:
    root = Path(root).resolve()
    files: list[tuple[str, Path]] = []
    walked = []
    for dp, dns, fns in os.walk(root):  # prune before descending: corpus/ and data/ are huge
        dns[:] = sorted(d for d in dns if d not in SKIP_DIRS and not d.endswith(".egg-info"))
        walked += [Path(dp) / f for f in sorted(fns)]
    for p in sorted(walked):
        rel = p.relative_to(root).as_posix()
        parts = rel.split("/")
        if p.suffix in (".whl", ".rl", ".pyc", ".parquet"):
            continue
        if (
            parts[0] == "packs"
            and len(parts) > 2
            and parts[-1] not in ("pack.json", "README.md", "VALIDATION.md", "USE-CASES.md")
        ):
            continue  # pack data lives in the pack; the map records the pack, not its rows
        files.append((rel, p))
    nodes: dict[str, dict] = {}
    texts: dict[str, str] = {}
    mods: dict[str, str] = {}  # dotted -> node id
    for rel, p in files:
        kind = _kind(rel, p)
        src = _read(p)
        texts[rel] = src
        nid = f"{kind.lower()}:{rel}"
        name = _modname(rel) if p.suffix == ".py" else None
        text = _docstring(src) if p.suffix == ".py" else (re.sub(r"\s+", " ", src[:500]) if src else "")
        nodes[nid] = {
            "id": nid,
            "label": kind,
            "path": rel,
            "name": name or p.name,
            "bytes": p.stat().st_size,
            "lines": src.count("\n") + 1 if src else 0,
            "text": f"{name or rel} {text}".strip(),
            "sha": _h(src) if src else "",
        }
        if name and kind in ("Module", "Tool"):
            mods[name] = nid
    for pj in sorted((root / "packs").glob("*/pack.json")):
        try:
            meta = json.loads(pj.read_text())
        except ValueError:
            continue
        pid = meta.get("id") or pj.parent.name
        nodes[f"pack:{pid}"] = {
            "id": f"pack:{pid}",
            "label": "Pack",
            "path": f"packs/{pj.parent.name}",
            "name": pid,
            "status": meta.get("status", ""),
            "version": meta.get("version", ""),
            "text": f"{pid} {meta.get('claim', '')}"[:400],
            "bytes": pj.stat().st_size,
            "lines": 0,
            "sha": "",
        }
    glossary = set()
    gp = root / "ontology" / "glossary.json"
    if gp.exists():
        glossary = set(json.loads(gp.read_text()))
    for pj in sorted((root / "page_slots").glob("*.json")):
        try:
            d = json.loads(pj.read_text())
        except ValueError:
            continue
        for pg in d.get("pages", []):
            vis = " ".join(_visible(pg))
            nodes[f"page:{pg['id']}"] = {
                "id": f"page:{pg['id']}",
                "label": "Page",
                "path": f"page_slots/{pj.name}",
                "name": pg["id"],
                "kind": pg.get("kind", ""),
                "domain": pg.get("domain", ""),
                "text": f"{pg['id']} {vis}"[:400],
                "bytes": len(vis),
                "lines": 0,
                "sha": _h(vis),
                "_visible": vis,
            }
    for n in nodes.values():
        n.setdefault("also", ["File"])
    edges: list[dict] = []
    known = set(mods)
    by_base: dict[str, list[str]] = defaultdict(list)
    for dotted, nid in mods.items():
        by_base[dotted.rsplit(".", 1)[-1]].append(nid)
    path_ids = {n["path"]: nid for nid, n in nodes.items() if n["label"] != "Page" and n["label"] != "Pack"}
    pack_ids = {n["name"]: nid for nid, n in nodes.items() if n["label"] == "Pack"}
    for n in list(nodes.values()):
        src = texts.get(n["path"], "")
        if n["label"] in ("Module", "Tool") and src:
            for m in _imports(src, _modname(n["path"]), known):
                if mods[m] != n["id"]:
                    edges.append({"src": n["id"], "type": "IMPORTS", "dst": mods[m]})
        if n["label"] == "Test" and src:
            used = _imports(src, None, known) | {m for m in known if re.search(rf"\b{re.escape(m)}\b", src)}
            for m in sorted(used):
                edges.append({"src": n["id"], "type": "TESTS", "dst": mods[m]})
    dead: dict[str, list[str]] = defaultdict(list)
    make_targets = set(re.findall(r"^([a-z][a-z0-9-]*):", texts.get("Makefile", ""), re.M))
    for n in list(nodes.values()):
        if n["label"] not in ("Doc", "Spec"):
            continue
        src = texts.get(n["path"], "")
        refs = set()
        for tok in re.findall(r"`([^`\n]{2,80})`", src) + re.findall(
            r"\b((?:src|tools|tests|docs|packs|bench|harness|page_slots|spec|openspec)/[\w./\-]+)", src
        ):
            tok = tok.strip().rstrip(".,;:)")
            if tok in path_ids:
                refs.add(path_ids[tok])
            elif re.fullmatch(r"(?:src/sovctx/|tools/)?[\w\-]+\.py", tok):
                base = tok.rsplit("/", 1)[-1][:-3]
                cand = [i for i in by_base.get(base, []) if tok.endswith(nodes[i]["path"].rsplit("/", 1)[-1])]
                if len(cand) == 1 or (len(cand) > 1 and "/" in tok and any(nodes[i]["path"] == tok for i in cand)):
                    refs.add(cand[0])
                elif not cand and "/" in tok:
                    dead[n["id"]].append(tok)
            elif tok.startswith("sovctx.") and tok in mods:
                refs.add(mods[tok])
            elif tok.startswith("packs/") and tok.split("/")[1] in {
                nodes[i]["path"].split("/")[1] for i in pack_ids.values()
            }:
                refs.add(next(i for i in pack_ids.values() if nodes[i]["path"] == "packs/" + tok.split("/")[1]))
            elif (
                re.fullmatch(
                    r"(?:src|tools|tests|packs|bench|harness|page_slots|spec)/[\w./\-]+\.(?:py|md|json|jsonl|yaml|yml|toml|cypher|sh)",
                    tok,
                )
                and "*" not in tok
                and "<" not in tok
                and "/fixtures/" not in tok
            ):
                if (
                    not any(k.startswith(tok.rstrip("/")) or k.endswith("/" + tok) for k in path_ids)
                    and not (root / tok).exists()
                ):
                    dead[n["id"]].append(tok)
        for t in re.findall(r"`make ([a-z][a-z0-9-]*)`", src):
            if t not in make_targets and "Makefile" in texts:
                dead[n["id"]].append(f"make {t}")
        for pid, nid in pack_ids.items():
            if re.search(rf"\b{re.escape(pid)}\b", src):
                refs.add(nid)
        for r in sorted(refs):
            if r == n["id"]:
                continue
            edges.append({"src": n["id"], "type": "DOCUMENTS" if n["label"] == "Doc" else "SPECIFIES", "dst": r})
        n["dead_refs"] = sorted(set(dead.get(n["id"], [])))[:12]
    # Module -[:IMPLEMENTS_SPEC]-> Spec: the spec (or its change's tasks/proposal) names the module
    for n in nodes.values():
        if n["label"] != "Spec":
            continue
        ctx = texts.get(n["path"], "")
        if n["path"].startswith("openspec/changes/"):
            base = "/".join(n["path"].split("/")[:3])
            ctx += " ".join(texts.get(f"{base}/{f}", "") for f in ("tasks.md", "proposal.md"))
        for dotted, nid in mods.items():
            leaf = dotted.rsplit(".", 1)[-1]
            if nodes[nid]["label"] == "Module" and (f"{leaf}.py" in ctx or f"`{dotted}`" in ctx):
                edges.append({"src": nid, "type": "IMPLEMENTS_SPEC", "dst": n["id"]})
    # Module -[:RENDERS]-> Page: heuristic, a module or tool that reads page_slots renders every page
    for dotted, nid in mods.items():
        if "page_slots" in texts.get(nodes[nid]["path"], ""):
            for pid, pn in nodes.items():
                if pn["label"] == "Page":
                    edges.append({"src": nid, "type": "RENDERS", "dst": pid})
    # Make targets: RUNS -> tool/module/test files the recipe mentions
    mk = texts.get("Makefile", "")
    for m in re.finditer(r"^([a-z][a-z0-9-]*):[^\n]*\n((?:\t[^\n]*\n?)*)", mk, re.M):
        tid = f"make:{m.group(1)}"
        nodes[tid] = {
            "id": tid,
            "label": "Make",
            "path": "Makefile",
            "name": m.group(1),
            "text": f"make {m.group(1)} " + re.sub(r"\s+", " ", m.group(2))[:200],
            "bytes": 0,
            "lines": 0,
            "sha": "",
            "also": [],
        }
        for p in re.findall(r"((?:tools|bench|harness/bench|tests)/[\w./\-]+)", m.group(2)):
            if p in path_ids:
                edges.append({"src": tid, "type": "RUNS", "dst": path_ids[p]})
    # glossary: visible page text that uses a jargon-shaped word the glossary does not define
    for n in nodes.values():
        if n["label"] == "Page":
            vis = n.pop("_visible", "")
            cand = sorted(
                {w for w in re.findall(r"\b[A-Z][A-Z_]{2,}\b", vis) if w not in glossary and w not in OK_ACRONYMS}
            )
            n["glossary_missing"] = cand[:10]
    uniq = {(e["src"], e["type"], e["dst"]): e for e in edges}
    stats = {
        "files": len(files),
        "nodes": len(nodes),
        "edges": len(uniq),
        "glossary_terms": len(glossary),
        "root": str(root),
    }
    return list(nodes.values()), list(uniq.values()), stats


def _visible(pg: dict) -> list[str]:
    """Visible strings of a page: hero, cta labels, section headings and text; never ids, routes or form numbers."""
    out = []

    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in (
                    "id",
                    "route",
                    "target",
                    "source",
                    "as_of",
                    "unit",
                    "kind",
                    "form",
                    "number",
                    "code",
                    "rows",
                    "href",
                    "url",
                ):
                    continue
                walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str) and len(x) > 3 and not x.startswith("#"):
            out.append(x)

    for k in ("hero", "cta", "cta_secondary", "sections", "footer"):
        walk(pg.get(k), k)
    return out


# ---- graph -----------------------------------------------------------------------------------------------------------

FULLTEXT = "CREATE FULLTEXT INDEX selfmap_t IF NOT EXISTS FOR (n:File) ON EACH [n.text]"


def load(conn, nodes: list[dict], edges: list[dict]) -> dict:
    by = defaultdict(list)
    for n in nodes:
        by[(n["label"], tuple(n.get("also", ["File"])))].append(n)
    conn.execute("CREATE CONSTRAINT selfmap_file IF NOT EXISTS FOR (n:File) REQUIRE n.id IS UNIQUE")
    for (lab, also), rows in by.items():
        labs = ":".join([lab, *also])
        for i in range(0, len(rows), 400):
            chunk = [
                {
                    "id": r["id"],
                    "p": {k: v for k, v in r.items() if k not in ("id", "label", "also") and v not in (None,)},
                }
                for r in rows[i : i + 400]
            ]
            conn.execute(f"UNWIND $rows AS r MERGE (n:{labs} {{id: r.id}}) SET n += r.p", {"rows": chunk})
    label_of = {n["id"]: n["label"] for n in nodes}
    grp = defaultdict(list)
    for e in edges:
        if e["src"] in label_of and e["dst"] in label_of:
            grp[(e["type"], label_of[e["src"]], label_of[e["dst"]])].append(e)
    for (t, sl, dl), rows in grp.items():
        conn.execute(
            f"UNWIND $rows AS r MATCH (a:{sl} {{id: r.s}}) MATCH (b:{dl} {{id: r.d}}) MERGE (a)-[:{t}]->(b)",
            {"rows": [{"s": e["src"], "d": e["dst"]} for e in rows]},
        )
    conn.execute(FULLTEXT)
    return {"nodes": len(nodes), "edges": sum(len(v) for v in grp.values())}


# ---- git history: hotspots, co-change, owners ---------------------------------------------------------------------------------
# Same model as Relate's first-party git-to-graph extension (Person -AUTHORED-> Commit -TOUCHED-> File, File -CO_CHANGED{count}-> File, merges left out,
# commits over MAX_CHANGESET files add no pair). With `relate` and the extension installed the extension does the read and its store is queried
# (paths keyed the same way: pass the checkout as DIR); otherwise `git log` is read directly. Authors are never stored: only author-1, author-2, ...
MAX_CHANGESET = 50


def _git_log(root: Path, max_commits: int) -> list[dict]:
    out = subprocess.run(
        [
            "git",
            "-c",
            "safe.directory=*",
            "-C",
            str(root),
            "log",
            "--no-merges",
            f"--max-count={max_commits}",
            "--name-only",
            "--format=%x1e%H%x1f%ae%x1f%aI",
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    commits = []
    for rec in out.split("\x1e")[1:]:
        head, _, files = rec.partition("\n")
        sha, em, at = (head.split("\x1f") + ["", "", ""])[:3]
        commits.append(
            {
                "sha": sha,
                "who": hashlib.sha1(em.lower().encode()).hexdigest()[:8],
                "at": at,
                "files": [f for f in files.split("\n") if f.strip()],
            }
        )
    return commits


def _ext_log(root: Path, max_commits: int) -> list[dict] | None:
    """Read through git-to-graph when installed; None when not (caller falls back to git log). Untested here: the sandbox has no relate CLI."""
    if not shutil.which("relate"):
        return None
    import relate

    db = str(Path(tempfile.mkdtemp(prefix="g2g-")) / "git.rl")
    r = subprocess.run(
        [
            "relate",
            "run",
            "git-to-graph",
            str(root),
            "--max-commits",
            str(max_commits),
            "--max-changeset",
            str(MAX_CHANGESET),
            "-d",
            db,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode:
        return None
    c = relate.connect(db, read_only=True)
    try:
        rows = c.execute(
            "MATCH (p:Person)-[:AUTHORED]->(m:Commit)-[:TOUCHED]->(f:File) RETURN m.sha AS sha, p.email AS who, toString(m.authored_at) AS at, collect(f.path) AS files"
        ).fetchall()
    finally:
        c.close()
    return [
        {
            "sha": x["sha"],
            "who": hashlib.sha1(str(x["who"]).encode()).hexdigest()[:8],
            "at": x["at"],
            "files": list(x["files"]),
        }
        for x in rows
    ]


def git_signal(root: str | Path, nodes: list[dict], max_commits: int = 2000) -> dict:
    """Per file: commits, owner (top author share), last change; plus CO_CHANGED pairs. Only paths that are nodes of the map are kept."""
    root = Path(root)
    commits = _ext_log(root, max_commits)
    source = "git-to-graph"
    if commits is None:
        commits, source = _git_log(root, max_commits), "git log"
    ids = {n["path"]: n["id"] for n in nodes if n["label"] not in ("Page", "Pack", "Make")}
    who_idx: dict[str, int] = {}
    per: dict[str, dict] = defaultdict(lambda: {"commits": 0, "by": defaultdict(int), "last": ""})
    pair: dict[tuple[str, str], int] = defaultdict(int)
    for c in commits:
        fs = sorted({f for f in c["files"] if f in ids})
        a = who_idx.setdefault(c["who"], len(who_idx) + 1)
        for f in fs:
            d = per[f]
            d["commits"] += 1
            d["by"][a] += 1
            d["last"] = max(d["last"], c["at"][:10])
        if len(c["files"]) <= MAX_CHANGESET:
            for i, x in enumerate(fs):
                for y in fs[i + 1 :]:
                    pair[(x, y)] += 1
    props = {
        ids[f]: {
            "commits": d["commits"],
            "owner": f"author-{max(d['by'], key=lambda k: (d['by'][k], -k))}",
            "owner_share": round(max(d["by"].values()) / d["commits"], 2),
            "last_changed": d["last"],
        }
        for f, d in per.items()
    }
    edges = [{"src": ids[a], "dst": ids[b], "count": n} for (a, b), n in pair.items() if n >= 2]
    return {"source": source, "commits": len(commits), "authors": len(who_idx), "props": props, "co": edges}


def load_git(conn, sig: dict) -> None:
    rows = [{"id": k, "p": v} for k, v in sig["props"].items()]
    for i in range(0, len(rows), 400):
        conn.execute("UNWIND $rows AS r MATCH (n:File {id: r.id}) SET n += r.p", {"rows": rows[i : i + 400]})
    for i in range(0, len(sig["co"]), 400):
        conn.execute(
            "UNWIND $rows AS r MATCH (a:File {id: r.src}) MATCH (b:File {id: r.dst}) MERGE (a)-[c:CO_CHANGED]->(b) SET c.count = r.count",
            {"rows": sig["co"][i : i + 400]},
        )


QUERIES = {
    "untested_modules": (
        "Modules no test imports or names, biggest and most-imported first",
        "MATCH (m:Module) WHERE NOT EXISTS { (:Test)-[:TESTS]->(m) } "
        "RETURN m.id AS id, m.lines AS lines, COUNT { (:File)-[:IMPORTS]->(m) } AS imported_by "
        "ORDER BY imported_by DESC, lines DESC, id LIMIT $n",
    ),
    "specs_without_implementation": (
        "Specs no module names (spec text or its change's tasks/proposal)",
        "MATCH (s:Spec) WHERE NOT EXISTS { (:Module)-[:IMPLEMENTS_SPEC]->(s) } RETURN s.id AS id, s.lines AS lines ORDER BY id LIMIT $n",
    ),
    "orphan_tools": (
        "Tools and benchmarks no Make target runs, no doc names, no module or test imports",
        "MATCH (t:Tool) WHERE NOT EXISTS { (:Make)-[:RUNS]->(t) } AND NOT EXISTS { (:Doc)-[:DOCUMENTS]->(t) } AND NOT EXISTS { (:File)-[:IMPORTS|TESTS]->(t) } "
        "RETURN t.id AS id, t.lines AS lines ORDER BY lines DESC, id LIMIT $n",
    ),
    "docs_with_dead_references": (
        "Docs that name a path, module or make target that does not exist",
        "MATCH (d:Doc|Spec) WHERE size(d.dead_refs) > 0 RETURN d.id AS id, d.dead_refs AS dead ORDER BY size(d.dead_refs) DESC, id LIMIT $n",
    ),
    "pages_missing_glossary_terms": (
        "Pages whose visible text uses a jargon-shaped word (ALL CAPS) the glossary does not define (heuristic)",
        "MATCH (p:Page) WHERE size(p.glossary_missing) > 0 RETURN p.id AS id, p.glossary_missing AS missing ORDER BY size(p.glossary_missing) DESC, id LIMIT $n",
    ),
    "undocumented_modules": (
        "Modules no doc names",
        "MATCH (m:Module) WHERE NOT EXISTS { (:Doc)-[:DOCUMENTS]->(m) } RETURN m.id AS id, m.lines AS lines, COUNT { (:File)-[:IMPORTS]->(m) } AS imported_by ORDER BY imported_by DESC, lines DESC, id LIMIT $n",
    ),
    "hotspots_untested": (
        "Most-changed modules that no test covers (needs git history)",
        "MATCH (m:Module) WHERE m.commits >= 3 AND NOT EXISTS { (:Test)-[:TESTS]->(m) } RETURN m.id AS id, m.commits AS commits, m.owner AS owner ORDER BY commits DESC, id LIMIT $n",
    ),
    "co_change_without_import": (
        "File pairs that change together 3+ times with no import between them: hidden coupling (needs git history)",
        "MATCH (a:Module)-[c:CO_CHANGED]->(b:Module) WHERE c.count >= 3 AND NOT EXISTS { (a)-[:IMPORTS]-(b) } RETURN a.id AS a, b.id AS b, c.count AS times ORDER BY times DESC, a LIMIT $n",
    ),
    "owner_concentration": (
        "Modules where one author made 90%+ of 5+ commits (needs git history)",
        "MATCH (m:Module) WHERE m.commits >= 5 AND m.owner_share >= 0.9 RETURN m.id AS id, m.owner AS owner, m.commits AS commits ORDER BY commits DESC, id LIMIT $n",
    ),
    "unreferenced_packs": (
        "Packs no doc names",
        "MATCH (p:Pack) WHERE NOT EXISTS { (:Doc)-[:DOCUMENTS]->(p) } RETURN p.id AS id, p.status AS status ORDER BY id LIMIT $n",
    ),
}

DRIFT_RE = [
    (re.compile(r"\b(\d[\d,]*)\s+(?:data\s+)?packs\b", re.I), "packs"),
    (re.compile(r"\b(\d[\d,]*)\s+tests\b", re.I), "tests"),
]


def drift(root: str | Path, nodes: list[dict]) -> list[dict]:
    """Numbers a doc states that disagree with the repo. packs: directories with a pack.json (exact). tests: the Facts block in docs/MAP.md
    (tools/facts.py --write), the one place that runs pytest collection; without that block tests are not checked."""
    root = Path(root)
    truth = {"packs": sum(1 for n in nodes if n["label"] == "Pack")}
    m = root / "docs" / "MAP.md"
    if m.exists():
        mt = re.search(r"- tests: (\d+)", m.read_text())
        if mt:
            truth["tests"] = int(mt.group(1))
    out = []
    for n in nodes:
        if (
            n["label"] != "Doc"
            or "/" in n["path"].replace("docs/", "", 1)
            or n["path"].startswith(("harness/", "clinical/", "openspec/"))
        ):
            continue  # the facts block counts this repo's own suite; sub-project READMEs and change tasks state their own numbers
        for lineno, line in enumerate((root / n["path"]).read_text(errors="ignore").splitlines(), 1):
            for rx, key in DRIFT_RE:
                for g in rx.findall(line):
                    v = int(g.replace(",", ""))
                    if key in truth and v != truth[key] and v > 3:
                        out.append(
                            {
                                "doc": n["id"],
                                "line": lineno,
                                "says": f"{v} {key}",
                                "facts": truth[key],
                                "text": line.strip()[:120],
                            }
                        )
    return out


def run_queries(conn, n: int = 10) -> dict:
    return {
        k: {"about": d, "rows": [dict(r) for r in conn.execute(c, {"n": n}).fetchall()]}
        for k, (d, c) in QUERIES.items()
    }


def next_fixes(conn, root, nodes, n: int = 8) -> list[dict]:
    """One ranked list across the checks. Score = how much depends on it: importers for modules, 1 for docs and pages, 0.5 for tools."""
    q = run_queries(conn, 50)
    fixes = []
    for r in q["untested_modules"]["rows"]:
        fixes.append(
            {
                "kind": "add_test",
                "target": r["id"],
                "score": 3 + r["imported_by"] + r["lines"] / 400,
                "why": f"untested, imported by {r['imported_by']}, {r['lines']} lines",
                "do": "write tests/test_<module>.py",
            }
        )
    for r in q["docs_with_dead_references"]["rows"]:
        fixes.append(
            {
                "kind": "fix_doc",
                "target": r["id"],
                "score": 4 + len(r["dead"]),
                "why": "names things that do not exist: " + ", ".join(r["dead"][:3]),
                "do": "correct or remove the reference",
            }
        )
    for d in drift(root, nodes):
        fixes.append(
            {
                "kind": "fix_number",
                "target": d["doc"],
                "score": 6,
                "why": f"line {d['line']} says {d['says']}, facts say {d['facts']}",
                "do": "run tools/facts.py --write and quote the Facts block",
            }
        )
    for r in q["specs_without_implementation"]["rows"]:
        fixes.append(
            {
                "kind": "spec_gap",
                "target": r["id"],
                "score": 2,
                "why": "no module names this spec",
                "do": "name the implementing module in the spec or its tasks.md, or mark the spec planned",
            }
        )
    for r in q["orphan_tools"]["rows"]:
        fixes.append(
            {
                "kind": "orphan_tool",
                "target": r["id"],
                "score": 1 + r["lines"] / 800,
                "why": "nothing runs, documents or imports it",
                "do": "add a make target and a doc line, or delete it",
            }
        )
    for r in q["pages_missing_glossary_terms"]["rows"]:
        fixes.append(
            {
                "kind": "glossary",
                "target": r["id"],
                "score": 1 + len(r["missing"]) / 5,
                "why": "undefined terms: " + ", ".join(r["missing"][:4]),
                "do": "add to ontology/glossary.json or reword",
            }
        )
    for r in q["hotspots_untested"]["rows"]:
        fixes.append(
            {
                "kind": "hotspot_test",
                "target": r["id"],
                "score": 4 + r["commits"] / 5,
                "why": f"changed in {r['commits']} commits, no test",
                "do": "write tests/test_<module>.py first: this file moves most",
            }
        )
    for r in q["co_change_without_import"]["rows"][:3]:
        fixes.append(
            {
                "kind": "hidden_coupling",
                "target": r["a"],
                "score": 2 + r["times"] / 5,
                "why": f"changes with {r['b']} {r['times']} times, no import between them",
                "do": "name the shared contract in a doc or test",
            }
        )
    best: dict[tuple, dict] = {}
    for f in (
        fixes
    ):  # one line per target and action family: a hotspot with no test is also an untested module, keep the stronger
        k = (f["target"], "test" if "test" in f["kind"] else f["kind"])
        if k not in best or f["score"] > best[k]["score"]:
            best[k] = f
    fixes = list(best.values())
    fixes.sort(key=lambda f: (-f["score"], f["target"]))
    return [{**f, "score": round(f["score"], 2)} for f in fixes[:n]]


# ---- ask: IDF seeds + bounded hops -------------------------------------------------------------------------------------

STOP = set(
    "a an and are as at be by do does for from has have how in is it of on or that the this to was what when where which who whom with it's import imports imported test tests tested testing doc docs documented uses use used who which module modules file files".split()
)


def ask(conn, question: str, k: int = 5) -> dict:
    """Where is it, who uses it, is it tested, is it documented. Seeds: one SEARCH per term, weighted by IDF; anchors within 85% of the best."""
    # the index lowercases and splits on anything but letters and digits, with no stemming: do the same, search each word as a prefix
    terms = list(dict.fromkeys(w for w in re.findall(r"[a-z0-9]+", question.lower()) if w not in STOP and len(w) > 2))
    total = max(conn.execute("MATCH (n:File) RETURN count(n) AS c").fetchall()[0]["c"], 2)
    acc: dict[str, dict] = {}
    for t in terms:
        rows = conn.execute(
            "MATCH (n:File) SEARCH n IN (FULLTEXT INDEX selfmap_t FOR $t LIMIT 2000) SCORE AS s RETURN n.id AS id, s AS s",
            {"t": t + "*" if len(t) >= 4 else t},
        ).fetchall()
        if not rows:
            continue
        idf = math.log(total / len(rows))
        for r in rows:
            a = acc.setdefault(r["id"], {"id": r["id"], "score": 0.0, "bm25": 0.0, "matched": []})
            a["score"] += idf
            a["bm25"] += r["s"]
            a["matched"].append(t)
    ranked = sorted(acc.values(), key=lambda a: (-a["score"], -a["bm25"], a["id"]))
    best = ranked[0]["score"] if ranked else 0
    # a word that is a module, tool, pack or page name is an anchor by itself (the way a citation is in the codebase recipe); trailing s allowed
    names = {t.rstrip("s") for t in terms} | set(terms)
    named = [
        r
        for r in conn.execute("MATCH (n:File) WHERE n.path IS NOT NULL RETURN n.id AS id, n.path AS path").fetchall()
        if Path(str(r["path"])).stem.lower() in names and not str(r["id"]).startswith(("doc:", "file:", "spec:"))
    ]
    anc = [{"id": r["id"], "score": best + 1.0, "bm25": 0.0, "matched": ["name"]} for r in named][:k]
    anc += [a for a in ranked if a["score"] >= 0.85 * best and a["id"] not in {x["id"] for x in anc}][
        : max(k - len(anc), 0)
    ]
    ev = []
    for a in anc:
        row = conn.execute(
            "MATCH (n:File {id: $i}) RETURN n.id AS id, labels(n)[0] AS kind, n.lines AS lines, "
            "[x IN COLLECT { MATCH (n)<-[:IMPORTS]-(m) RETURN m.id ORDER BY m.id LIMIT 8 }] AS imported_by, "
            "[x IN COLLECT { MATCH (n)-[:IMPORTS]->(m) RETURN m.id ORDER BY m.id LIMIT 8 }] AS imports, "
            "[x IN COLLECT { MATCH (n)<-[:TESTS]-(t) RETURN t.id ORDER BY t.id LIMIT 8 }] AS tested_by, "
            "[x IN COLLECT { MATCH (n)<-[:DOCUMENTS]-(d) RETURN d.id ORDER BY d.id LIMIT 8 }] AS documented_in, "
            "[x IN COLLECT { MATCH (n)-[:IMPLEMENTS_SPEC]->(s) RETURN s.id ORDER BY s.id LIMIT 8 }] AS specs",
            {"i": a["id"]},
        ).fetchall()
        ev.append(dict(row[0]) if row else {"id": a["id"]})
    return {
        "question": question,
        "terms": terms,
        "anchors": anc,
        "evidence": ev,
        "engine": "relate (full-text seeds, bounded hops)",
    }


def write_pack(out: str | Path, nodes: list[dict], edges: list[dict], stats: dict) -> None:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    built = datetime.now(UTC).date().isoformat()
    lic = "project-original"
    with (out / "nodes.jsonl").open("w") as fh:
        for n in nodes:
            row = {k: v for k, v in n.items() if k not in ("also", "text") or k == "text"}
            fh.write(
                json.dumps(
                    {
                        **row,
                        "prov": "sovctx selfmap",
                        "license": lic,
                        "available_at": built,
                        "source_id": "sovctx:selfmap",
                    },
                    sort_keys=True,
                )
                + "\n"
            )
    with (out / "edges.jsonl").open("w") as fh:
        for e in edges:
            fh.write(
                json.dumps(
                    {
                        **e,
                        "prov": "sovctx selfmap",
                        "license": lic,
                        "available_at": built,
                        "source_id": "sovctx:selfmap",
                    },
                    sort_keys=True,
                )
                + "\n"
            )
    (out / "pack.json").write_text(
        json.dumps(
            {
                "id": "selfmap",
                "version": "0.1.0",
                "built": built,
                "domain": "meta",
                "status": "READY",
                "claim": "The sovctx repository as a graph: modules, tests, docs, specs, tools, packs, pages and the links between them.",
                "sources": [{"name": "sovctx repository", "url": "local", "license": lic}],
                "allowed_licenses": [lic],
                "stats": stats,
                "caveats": [
                    "static analysis: imports by ast, doc references by backticked path or name; RENDERS is a heuristic"
                ],
            },
            indent=1,
        )
    )


def run(
    root: str | Path = ".",
    out: str | None = None,
    ask_q: str | None = None,
    n: int = 8,
    db: str | None = None,
    git: bool = True,
) -> dict:
    import relate

    nodes, edges, stats = scan(root)
    path = db or str(Path(tempfile.mkdtemp(prefix="selfmap-")) / "selfmap.rl")
    conn = relate.connect(path)
    try:
        stats["loaded"] = load(conn, nodes, edges)
        if git:
            sig = git_signal(root, nodes)
            load_git(conn, sig)
            stats["git"] = {k: sig[k] for k in ("source", "commits", "authors")} | {"co_change_pairs": len(sig["co"])}
        res = {
            "stats": stats,
            "next": next_fixes(conn, root, nodes, n),
            "checks": {k: len(v["rows"]) for k, v in run_queries(conn, 200).items()},
            "drift": len(drift(root, nodes)),
            "store": path,
        }
        if ask_q:
            res["ask"] = ask(conn, ask_q)
    finally:
        conn.close()
    if out:
        write_pack(out, nodes, edges, stats)
    return res


S = {"type": "string"}
VERBS = {
    "selfmap": (
        lambda conn, question=None, n=8, root=".": run(root, None, question, int(n)),
        [],
        ["question", "n", "root"],
    )
}
MCP_TOOLS = {
    "sovctx_selfmap": (
        "Map this repository into a graph (modules, tests, docs, specs, tools, packs, pages) and return the next fixes ranked by what depends on them; with `question`, answer where/who-uses/is-it-tested from the graph.",
        {"question": S, "n": {"type": "integer"}, "root": S},
        [],
    )
}


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(
        prog="sovctx selfmap", description="Map this repository as a graph and print the next fixes."
    )
    ap.add_argument("--root", default=".")
    ap.add_argument("--ask", help="where/who-uses/is-it-tested question over the map")
    ap.add_argument("-n", type=int, default=8, help="fixes to show")
    ap.add_argument("--out", help="also write a pack (nodes.jsonl, edges.jsonl, pack.json) here")
    ap.add_argument("--no-git", action="store_true", help="skip hotspot, co-change and owner signals")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = run(a.root, a.out, a.ask, a.n, git=not a.no_git)
    if a.json:
        print(json.dumps(res, indent=1, default=str))
        return 0
    st = res["stats"]
    print(
        f"map: {st['nodes']} nodes, {st['edges']} edges from {st['files']} files"
        + (f"; git: {st['git']['commits']} commits via {st['git']['source']}" if "git" in st else "")
    )
    print("checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items()) + f", number_drift={res['drift']}")
    print("next fixes:")
    for i, f in enumerate(res["next"], 1):
        print(f"  {i}. [{f['kind']}] {f['target']}  ({f['score']})\n     {f['why']}\n     do: {f['do']}")
    if "ask" in res:
        for e in res["ask"]["evidence"]:
            print(
                f"ask: {e['id']} tested_by={e.get('tested_by')} imported_by={e.get('imported_by')} documented_in={e.get('documented_in')}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
