"""Load the research analysis into a Relate graph so it can be queried with the rest of the record.

Nodes: Investigator, Institution, ResearchGroup (co-authorship community), Funder, Topic, Work, Trial, Sponsor.
Edges: AFFILIATED_WITH, MEMBER_OF, COAUTHOR (weight), CITES_AUTHOR (count), ABOUT, AUTHORED, FUNDED,
       SPONSORS, COLLABORATES, OFFICIAL_ON, STUDIED_WITH (topic co-study count).
Every node keeps its source id (OpenAlex or NCT) as `src` so any answer can link back.
"""

from __future__ import annotations

import json

from localguide.db import GraphStore


def load(store: GraphStore, R: dict) -> dict:
    q = store.q
    authors = R["authors"]
    q(
        "UNWIND $rows AS r MERGE (a:Investigator {src:r.id}) SET a.name=r.name, a.orcid=r.orcid, a.works=r.works, "
        "a.cites=r.cites, a.first=r.first, a.last=r.last, a.since=r.span[0], a.until=r.span[1]",
        rows=authors,
    )
    q(
        "UNWIND $rows AS r MATCH (a:Investigator {src:r.id}) UNWIND r.institutions AS i "
        "MERGE (n:Institution {name:i}) MERGE (a)-[:AFFILIATED_WITH]->(n)",
        rows=authors,
    )
    groups = [
        {"i": i, "label": f"Group {i + 1}: " + ", ".join(c["institutions"][:2]), "ids": c["ids"], "cites": c["cites"]}
        for i, c in enumerate(R["communities"])
    ]
    q(
        "UNWIND $rows AS g MERGE (c:ResearchGroup {id:g.i}) SET c.label=g.label, c.cites=g.cites "
        "WITH c, g UNWIND g.ids AS aid MATCH (a:Investigator {src:aid}) MERGE (a)-[:MEMBER_OF]->(c)",
        rows=groups,
    )
    name = {a["id"]: a["name"] for a in authors}
    co = [{"a": a["id"], "b": b} for a in authors for b in a["coauthors"]]
    by_name = {a["name"]: a["id"] for a in authors}
    co = [{"a": r["a"], "b": by_name[r["b"]]} for r in co if r["b"] in by_name and by_name[r["b"]] != r["a"]]
    q(
        "UNWIND $rows AS r MATCH (a:Investigator {src:r.a}), (b:Investigator {src:r.b}) MERGE (a)-[:COAUTHOR]->(b)",
        rows=co,
    )
    ce = [{"a": x, "b": y, "k": k} for x, y, k in R["author_cites"] if x in name and y in name]
    q(
        "UNWIND $rows AS r MATCH (a:Investigator {src:r.a}), (b:Investigator {src:r.b}) "
        "MERGE (a)-[e:CITES_AUTHOR]->(b) SET e.count=r.k",
        rows=ce,
    )
    topics = [{"id": t, "group": v["group"], "works": v["works"], "top": v["top"]} for t, v in R["topics"].items()]
    q("UNWIND $rows AS t MERGE (n:Topic {id:t.id}) SET n.group=t.group, n.works=t.works", rows=topics)
    works = [dict(w, topic=t["id"]) for t in topics for w in t["top"]]
    q(
        "UNWIND $rows AS w MERGE (n:Work {src:w.id}) SET n.title=w.title, n.year=w.year, n.cites=w.cites, "
        "n.journal=w.journal, n.doi=w.doi WITH n, w MATCH (t:Topic {id:w.topic}) MERGE (n)-[:ABOUT]->(t)",
        rows=works,
    )
    q(
        "UNWIND $rows AS r MATCH (a:Topic {id:r[0]}), (b:Topic {id:r[1]}) MERGE (a)-[e:STUDIED_WITH]->(b) SET e.works=r[2]",
        rows=R["topic_pairs"],
    )
    q("UNWIND $rows AS f MERGE (n:Funder {name:f.name}) SET n.works=f.works", rows=R["funders"])
    tr = R["trials_index"]
    q(
        "UNWIND $rows AS t MERGE (n:Trial {src:t.nct}) SET n.title=t.title, n.phase=t.phase, n.status=t.status, "
        "n.start=t.start, n.enrolled=t.n, n.masking=t.masking, n.allocation=t.allocation "
        "MERGE (s:Sponsor {name:t.lead}) SET s.class=t.lead_class MERGE (s)-[:SPONSORS]->(n)",
        rows=tr,
    )
    col = [{"t": t["nct"], "c": c, "k": k} for t in tr for c, k in t["collab"]]
    q(
        "UNWIND $rows AS r MATCH (n:Trial {src:r.t}) MERGE (s:Sponsor {name:r.c}) SET s.class=r.k "
        "MERGE (s)-[:COLLABORATES]->(n)",
        rows=col,
    )
    off = [{"t": t["nct"], "n": o[0], "aff": o[1], "role": o[2]} for t in tr for o in t["officials"] if o[0]]
    q(
        "UNWIND $rows AS r MATCH (n:Trial {src:r.t}) MERGE (p:TrialOfficial {name:r.n}) SET p.affiliation=r.aff "
        "MERGE (p)-[e:OFFICIAL_ON]->(n) SET e.role=r.role",
        rows=off,
    )
    return {
        k: store.one(f"MATCH (n:{k}) RETURN count(n) AS n")["n"]
        for k in (
            "Investigator",
            "Institution",
            "ResearchGroup",
            "Topic",
            "Work",
            "Funder",
            "Trial",
            "Sponsor",
            "TrialOfficial",
        )
    }


if __name__ == "__main__":
    from localguide.cliargs import paths

    src, store = paths("python -m localguide.research.graph <research.json> <store.rl>", 2, 2)
    R = json.loads(src.read_text())
    s = GraphStore(str(store))
    print(load(s, R))
    print(
        s.q(
            "MATCH (s:Sponsor)-[:SPONSORS]->(t:Trial) RETURN s.class AS cls, count(t) AS trials "
            "ORDER BY trials DESC LIMIT 6"
        )
    )
    print(
        s.q(
            "MATCH (a:Investigator)-[e:CITES_AUTHOR]->(b:Investigator) RETURN a.name AS who, b.name AS cites, "
            "e.count AS n ORDER BY n DESC LIMIT 5"
        )
    )
    s.close()
