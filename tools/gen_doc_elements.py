"""Write ontology/doc-elements.json: every spec, doc and schema file as one typed element, with the links between them.

python3 tools/gen_doc_elements.py          write
python3 tools/gen_doc_elements.py --check  fail if the file is stale

WHY: the specs (openspec/), the docs (docs/, guides/) and the schemas (spec/, openapi/, ontology/*.json) were files a person had to
open one at a time. Each is now an element with a stable id (`file:<path>`), a kind, the parts a reader asks for (requirements and
scenarios, headings, schema keys), and links to the other elements it points at. The shape is Obsidian-like (frontmatter, wiki
links, relative links) and graph-like (nodes and edges, as the Relate store holds them), so a Builder block, a page slot or the
store can read the same file. Nothing is invented: every field is read from the file, and `sha` lets a consumer see that a
file changed after the element was made. No dates, so the output is the same on every run.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "ontology" / "doc-elements.json"
MD_DIRS = ["docs", "guides", "openspec"]
MD_TOP = ["README.md", "AGENTS.md", "USE-CASES.md"]
SCHEMA_GLOBS = [
    "spec/**/*",
    "openapi/*",
    "ontology/ui-catalog.json",
    "ontology/ui-bindings.json",
    "ontology/sources.json",
    "ontology/openapi.json",
    "docs/contracts/*.json",
]
SCHEMA_EXT = {".json": "json", ".yaml": "yaml", ".yml": "yaml", ".ttl": "shacl", ".cypher": "cypher", ".md": None}

FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
WIKI = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
MDLINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:12]


def split_front(text: str) -> tuple[dict, str]:
    m = FRONT.match(text)
    if not m:
        return {}, text
    try:
        fm = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return {}, text
    return (fm if isinstance(fm, dict) else {}), text[m.end() :]


def requirements(body: str) -> list[dict]:
    """OpenSpec: `### Requirement:` blocks, each with its statement and `#### Scenario:` WHEN/THEN lines."""
    out = []
    for blk in re.split(r"^### Requirement:\s*", body, flags=re.M)[1:]:
        name, _, rest = blk.partition("\n")
        text = re.split(r"^#### Scenario:", rest, flags=re.M)[0].strip()
        sc = []
        for s in re.split(r"^#### Scenario:\s*", rest, flags=re.M)[1:]:
            sname, _, srest = s.partition("\n")
            when = re.findall(r"^- (?:\*\*)?WHEN(?:\*\*)? (.*)$", srest, re.M)
            then = re.findall(r"^- (?:\*\*)?THEN(?:\*\*)? (.*)$", srest, re.M)
            for i, w in enumerate(when):  # "WHEN a, THEN b" on one line is both halves
                if ", THEN " in w:
                    when[i], _, tail = w.partition(", THEN ")
                    then.append(tail)
            sc.append({"name": sname.strip(), "when": when, "then": then})
        out.append({"name": name.strip(), "text": text, "scenarios": sc})
    return out


def md_element(p: Path) -> dict:
    raw = p.read_bytes()
    fm, body = split_front(raw.decode("utf-8"))
    r = rel(p)
    heads = [(len(h), t.strip()) for h, t in re.findall(r"^(#{1,4})\s+(.*)$", body, re.M)]
    title = str(fm.get("title") or next((t for lv, t in heads if lv == 1), p.stem))
    el: dict = {
        "id": "file:" + r,
        "path": r,
        "kind": "doc",
        "title": title,
        "sha": sha(raw),
        "frontmatter": fm,
        "headings": [t for lv, t in heads if lv in (2, 3) and not t.startswith(("Requirement:", "Scenario:"))][:40],
    }
    parts = p.parts[len(ROOT.parts) :]
    if parts[0] == "openspec" and len(parts) > 1:
        if p.name == "spec.md":
            el["kind"], el["capability"] = "openspec_spec", p.parent.name
            el["title"] = p.parent.name + " spec"
            el["change"] = parts[2] if parts[1] == "changes" else None
            el["requirements"] = requirements(body)
        elif p.name in ("proposal.md", "tasks.md", "design.md"):
            el["kind"], el["change"] = "openspec_" + p.stem, parts[2] if parts[1] == "changes" else None
            if p.name == "tasks.md":
                el["tasks"] = {
                    "done": len(re.findall(r"^\s*- \[x\]", body, re.M | re.I)),
                    "total": len(re.findall(r"^\s*- \[[ x]\]", body, re.M | re.I)),
                }
        elif p.name == "project.md":
            el["kind"] = "openspec_project"
    prose = re.sub(r"```.*?```|`[^`\n]*`", "", body, flags=re.S)  # a code sample is not a link
    el["_links"] = (sorted(set(WIKI.findall(prose))), sorted(set(MDLINK.findall(prose))))
    return el


def schema_element(p: Path) -> dict | None:
    fmt = SCHEMA_EXT.get(p.suffix)
    if fmt is None and p.suffix != ".md":
        return None
    if p.suffix == ".md":
        return None
    raw = p.read_bytes()
    r = rel(p)
    el: dict = {
        "id": "file:" + r,
        "path": r,
        "kind": "schema",
        "format": fmt,
        "title": p.name,
        "sha": sha(raw),
        "bytes": len(raw),
    }
    try:
        data = json.loads(raw) if fmt == "json" else yaml.safe_load(raw) if fmt == "yaml" else None
    except (ValueError, yaml.YAMLError):
        data = None
    if isinstance(data, dict):
        el["keys"] = sorted(map(str, data))[:30]
        for k in ("$id", "title", "schema", "openapi"):
            if isinstance(data.get(k), str):
                el["declares_" + k.strip("$")] = data[k]
    elif fmt == "shacl":
        el["shapes"] = sorted(set(re.findall(r"^(\S+)\s+a\s+sh:NodeShape", raw.decode(), re.M)))
    elif fmt == "cypher":
        el["statements"] = len(re.findall(r";\s*$", raw.decode(), re.M))
    return el


def build() -> dict:
    files: list[Path] = []
    for d in MD_DIRS:
        files += sorted((ROOT / d).rglob("*.md"))
    files += [ROOT / f for f in MD_TOP if (ROOT / f).exists()]
    els = {e["id"]: e for e in map(md_element, files)}
    seen = set()
    for g in SCHEMA_GLOBS:
        for p in sorted(ROOT.glob(g)):
            if p.is_file() and p.suffix and rel(p) not in seen and not rel(p).startswith("openspec/"):
                seen.add(rel(p))
                e = schema_element(p)
                if e:
                    els[e["id"]] = e
    by_stem = {}
    for e in els.values():
        by_stem.setdefault(Path(e["path"]).stem.lower(), []).append(e["id"])
    edges, dangling = [], []
    for e in els.values():
        wiki, md = e.pop("_links", ([], []))
        base = (ROOT / e["path"]).parent
        for w in wiki:
            hit = by_stem.get(Path(w).stem.lower(), [])
            (
                edges.append({"from": e["id"], "to": hit[0], "type": "wikilink"})
                if len(hit) == 1
                else dangling.append({"from": e["id"], "link": w, "why": "unknown" if not hit else "ambiguous"})
            )
        for m in md:
            if m.startswith(("http:", "https:", "mailto:")):
                continue
            t = (base / m).resolve()
            try:
                tid = "file:" + t.relative_to(ROOT).as_posix()
            except ValueError:
                continue
            if tid in els:
                edges.append({"from": e["id"], "to": tid, "type": "links_to"})
            elif not t.exists():
                dangling.append({"from": e["id"], "link": m, "why": "missing"})
    for e in els.values():
        if e["kind"] in ("openspec_spec", "openspec_proposal", "openspec_tasks", "openspec_design") and e.get("change"):
            edges.append({"from": e["id"], "to": "change:" + e["change"], "type": "part_of"})
    changes = sorted({e["change"] for e in els.values() if e.get("change")})
    nodes = sorted(els.values(), key=lambda x: x["id"])
    nodes += [
        {"id": "change:" + c, "kind": "openspec_change", "title": c, "path": "openspec/changes/" + c} for c in changes
    ]
    uniq = sorted({(x["from"], x["to"], x["type"]) for x in edges})
    kinds: dict = {}
    for n in nodes:
        kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
    return {
        "schema": "doc-elements/0.1",
        "kinds": dict(sorted(kinds.items())),
        "nodes": nodes,
        "edges": [{"from": a, "to": b, "type": t} for a, b, t in uniq],
        "dangling": sorted(dangling, key=lambda d: (d["from"], d["link"])),
    }


def main() -> int:
    text = json.dumps(build(), indent=1, ensure_ascii=False) + "\n"
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"{OUT.name} is stale: run python3 tools/gen_doc_elements.py")
            return 1
        print(f"{OUT.name} is current")
        return 0
    OUT.write_text(text)
    d = json.loads(text)
    print(
        f"{OUT.name}: {len(d['nodes'])} elements, {len(d['edges'])} links, {len(d['dangling'])} dangling; {d['kinds']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
