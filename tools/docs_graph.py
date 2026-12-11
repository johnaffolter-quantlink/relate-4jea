"""Build this repo's docs/ pages into a Relate docs graph (Page, Section, Term).

Relationships: PREREQUISITE, RELATED, LINKS_TO (Page to Page), HAS_SECTION, USES_TERM.
Writes a new store (default: a temp file) and prints counts and one question answered.
Run: python3 tools/docs_graph.py [--out docs.rl]
"""

import os
import re
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path[:0] = [os.path.join(ROOT, "src")]
from sovctx.db import open_store  # noqa: E402

DOCS = os.path.join(ROOT, "docs")


def parse():
    pages, sections, terms = {}, [], {}
    for f in sorted(os.listdir(DOCS)):
        if not f.endswith(".md"):
            continue
        s = open(os.path.join(DOCS, f), encoding="utf-8").read()
        m = re.match(r"---\n(.*?)\n---\n", s, re.S)
        fm, body = (m.group(1), s[m.end() :]) if m else ("", s)
        lists = {"prerequisites": [], "related": []}
        cur = None
        for ln in fm.splitlines():
            k = re.match(r"(\w+):\s*(.*)", ln)
            if k and k.group(1) in lists:
                cur = k.group(1)
            elif cur and ln.strip().startswith("- "):
                lists[cur].append(os.path.basename(ln.strip()[2:]))
            elif k:
                cur = None
        title = re.search(r"^title:\s*(.*)$", fm, re.M)
        typ = re.search(r"^type:\s*(.*)$", fm, re.M)
        pid = f
        pages[pid] = {
            "title": (title.group(1) if title else body.splitlines()[0].lstrip("# ")).strip(),
            "type": typ.group(1).strip() if typ else "",
            "pre": lists["prerequisites"],
            "rel": lists["related"],
            "links": sorted(set(re.findall(r"\]\(([A-Z]+\.md)(?:#[^)]*)?\)", body))),
            "body": body,
        }
        for i, h in enumerate(re.findall(r"^##+ (.+)$", body, re.M)):
            sections.append((f"{pid}#{i}", pid, h.strip(), i))
        if f == "GLOSSARY.md":
            for t in re.findall(r"^- \*\*(.+?)\*\*:", body, re.M):
                terms[t] = t
    return pages, sections, terms


def build(out):
    pages, sections, terms = parse()
    with open_store(out) as c:
        cur = c.cursor()

        def run(q, **p):
            cur.execute(q, p)

        for pid, p in pages.items():
            run("CREATE (:Page {id:$i,title:$t,type:$y})", i=pid, t=p["title"], y=p["type"])
        for sid, pid, h, pos in sections:
            run(
                "MATCH (p:Page {id:$p}) CREATE (p)-[:HAS_SECTION]->(:Section {id:$s,heading:$h,position:$n})",
                p=pid,
                s=sid,
                h=h,
                n=pos,
            )
        for t in terms:
            run("CREATE (:Term {id:$i})", i=t)
        for pid, p in pages.items():
            for kind, key in (("PREREQUISITE", "pre"), ("RELATED", "rel"), ("LINKS_TO", "links")):
                for o in p[key]:
                    if o in pages and o != pid:
                        run(f"MATCH (a:Page {{id:$a}}),(b:Page {{id:$b}}) MERGE (a)-[:{kind}]->(b)", a=pid, b=o)
            for t in terms:
                if pid != "GLOSSARY.md" and re.search(re.escape(t), p["body"]):
                    run("MATCH (a:Page {id:$a}),(b:Term {id:$b}) MERGE (a)-[:USES_TERM]->(b)", a=pid, b=t)
        run("MATCH (n) RETURN count(n) AS n")
        nodes = cur.fetchall()[0]["n"]
        run("MATCH ()-[r]->() RETURN count(r) AS n")
        rels = cur.fetchall()[0]["n"]
        run("MATCH (p:Page)-[:PREREQUISITE*1..5]->(q:Page {id:'MAP.md'}) RETURN count(DISTINCT p) AS n")
        need_map = cur.fetchall()[0]["n"]
    return nodes, rels, need_map


if __name__ == "__main__":
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else os.path.join(tempfile.mkdtemp(), "docs.rl")
    n, r, m = build(out)
    print(f"docs graph: {n} nodes, {r} relationships -> {out}")
    print(f"pages that need MAP.md first (PREREQUISITE, any depth): {m}")
