"""Build data/align/authority.json: for every provision cited in the bundled data, its public-corpus authority id and amendment events.

Input (read-only, public): the statute corpus (a corpus.jsonl.gz of Texas Tax Code, C.R.S. title 39, Cal. Rev. & Tax Code, 26 U.S.C., 26 C.F.R.).
Output is committed, so a build needs no access to the corpus.   python3 tools/make_authority.py [corpus.jsonl.gz]
Event extraction is regex over the legislature's own history notes; each event records its source text so it can be checked.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sovctx.align import canon_key  # noqa: E402

MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
DATE = r"((?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?)\s+(\d{1,2}),\s+(\d{4})"


def _iso(mon: str, day: str, year: str) -> str:
    return f"{int(year):04d}-{MONTHS[mon[:3].lower()]:02d}-{int(day):02d}"


def events_from(attrs: dict) -> list[dict]:
    out: dict[str, dict] = {}

    def add(at, prec, note, kind="amended"):
        k = at
        if k not in out or (prec == "day" and out[k]["precision"] != "day"):
            out[k] = {"at": at, "precision": prec, "kind": kind, "evidence": note[:160]}

    for h in attrs.get("history") or []:  # Texas: "Acts 1993, ... eff. Sept. 1, 1994." / "... eff. September 28, 2011."
        for seg in re.split(r";\s*|(?=Acts \d{4})", h):
            seg = seg.strip()
            ym = re.match(r"Acts (\d{4})", seg)
            dm = re.search(r"eff\.\s+" + DATE, seg)
            kind = "added" if re.match(r"Added by", h) and seg.startswith("Added by") else "amended"
            if dm:
                add(_iso(*dm.groups()), "day", seg, kind)
            elif ym and 1900 <= int(ym.group(1)) <= 2030:
                add(ym.group(1), "year", seg, kind)
    for n in (
        attrs.get("notes") or []
    ):  # Colorado: "L. 2009: (1)(f) added, ..., effective February 26; L. 2024: ... effective July 1, 2025."
        for seg in re.split(r"(?=L\. \d{4}(?:, \d+\w* Ex\. Sess\.)?:)", n):
            ym = re.match(r"L\. (\d{4})", seg)
            if not ym:
                continue
            y = ym.group(1)
            for em in re.finditer(r"effective\s+(?:" + DATE + r"|([A-Z][a-z]+)\s+(\d{1,2})(?!,?\s*\d{4}))", seg):
                if em.group(1):
                    add(_iso(em.group(1), em.group(2), em.group(3)), "day", seg[:160])
                elif em.group(4)[:3].lower() in MONTHS:
                    add(_iso(em.group(4), em.group(5), y), "day", seg[:160])
            if not re.search(r"effective", seg):
                add(y, "year", seg[:160])
            elif not any(e["at"].startswith(y) for e in out.values()):
                add(y, "year", seg[:160])
    return sorted(out.values(), key=lambda e: e["at"])


def wanted() -> dict[str, str]:
    keys: dict[str, str] = {}
    for line in (ROOT / "data/law/opinions-sample.jsonl").read_text().splitlines():
        d = json.loads(line)
        for s in d["statutes"]:
            k = canon_key(s["canonical"])
            if k:
                keys.setdefault(k, s["canonical"])
        for c in d.get("amended_after") or {}:
            k = canon_key(c)
            if k:
                keys.setdefault(k, c)
    for f in ("state-base-rates", "state-filing-rules"):
        for r in json.loads((ROOT / f"data/finance/{f}.json").read_text()).get("rates", []) + json.loads(
            (ROOT / f"data/finance/{f}.json").read_text()
        ).get("rules", []):
            k = canon_key(r["cite"])
            if k:
                keys.setdefault(k, r["cite"])
    return keys


def main(corpus: str):
    keys = wanted()
    found: dict[str, dict] = {}
    releases: dict[str, str] = {}
    with gzip.open(corpus, "rt") as fh:
        for line in fh:
            if line.startswith('{"bytes"') or '"kind": "source"' in line[:80]:
                d = json.loads(line)
                if d.get("kind") == "source":
                    releases[d["id"]] = (d.get("retrieved_at") or "")[:10]
                continue
            if not line.startswith('{"attrs"'):
                continue
            d = json.loads(line)
            if d["id"] in keys:
                found[d["id"]] = {
                    "corpus_id": d["id"],
                    "citation": d["citation"],
                    "status": d.get("status"),
                    "source": d["source"],
                    "chars": len(d.get("text") or ""),
                    "retrieved": releases.get(d["source"]),
                    "events": events_from(d.get("attrs") or {}),
                }
    out = {
        "generated_from": "public statute corpus; events parsed from legislature history notes",
        "cited": len(keys),
        "aligned": len(found),
        "statutes": found,
    }
    (ROOT / "data/align/authority.json").write_text(json.dumps(out, indent=1, sort_keys=True))
    ev = sum(len(v["events"]) for v in found.values())
    print(
        f"cited {len(keys)}, aligned to corpus {len(found)}, events {ev}, with day precision {sum(e['precision'] == 'day' for v in found.values() for e in v['events'])}"
    )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "corpus.jsonl.gz")
