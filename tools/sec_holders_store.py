"""Build the source store for the finance-holders-13f pack straight from the SEC's public bulk data sets.

Inputs, all public on sec.gov (US public record):
  - Insider Transactions Data Sets (Forms 3/4/5), one zip per quarter, 2022 Q4 to 2026 Q3
  - Form 13F Data Sets, one zip per three-month window, December 2024 to August 2026
  - packs/finance-holders-13f/universe.csv: the fixed list of 130 issuers (ticker, CIKs, name, CUSIPs)

Every fact carries `known_at`, the day the SEC made its filing public, so an as-of view can hide what was not yet
knowable. Read only: Forms 3/4/5 owner names, relationships and titles (street addresses are never read), and 13F
share positions in universe CUSIPs (put and call rows dropped; share classes of one issuer summed).

Managers kept: the 250 largest by universe value in the earliest 13F period most managers filed for, decided from that
period alone, plus every 13F filer that filed Forms 3/4/5 for a universe issuer by 2025-05-20 (later filings would be
look-ahead for the choice).

    python3 tools/sec_holders_store.py download --dir sec-data      # about 680 MB of zips, polite to sec.gov
    python3 tools/sec_holders_store.py build --dir sec-data --out /tmp/holders.rl
    python3 tools/knowable_pack.py --store /tmp/holders.rl --universe packs/finance-holders-13f/universe.csv \\
        --out packs/finance-holders-13f --quarter 2026-06-30

`download` needs SEC_USER_AGENT ("name contact@example.org", as sec.gov asks); it fetches one file at a time, at most one
request per second, backs off on 403/429/503, and skips files already on disk.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parents[1]
UNIVERSE = ROOT / "packs" / "finance-holders-13f" / "universe.csv"
F345 = [f"{y}q{q}" for y in range(2022, 2027) for q in range(1, 5)]
F345 = F345[F345.index("2022q4") : F345.index("2026q3") + 1]
F13 = ["01dec2024-28feb2025", "01mar2025-31may2025", "01jun2025-31aug2025", "01sep2025-30nov2025",
       "01dec2025-28feb2026", "01mar2026-31may2026", "01jun2026-31aug2026"]  # fmt: skip
BASE_345 = "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{}_form345.zip"
BASE_13F = "https://www.sec.gov/files/structureddata/data/form-13f-data-sets/{}_form13f.zip"
FIRST_DECISION = "2025-05-20"
csv.field_size_limit(sys.maxsize)


# ---------- download (rate-limited, resumable) ----------
def download(dest: Path, min_interval=1.0, tries=5):
    ua = os.environ.get("SEC_USER_AGENT")
    if not ua or "@" not in ua:
        raise SystemExit('set SEC_USER_AGENT="your-name contact@example.org" (sec.gov asks every client for one)')
    dest.mkdir(parents=True, exist_ok=True)
    urls = [BASE_345.format(q) for q in F345] + [BASE_13F.format(w) for w in F13]
    last = 0.0
    for url in urls:
        out = dest / url.rsplit("/", 1)[1]
        if out.exists() and zipfile.is_zipfile(out):
            continue
        for attempt in range(tries):
            time.sleep(max(0.0, min_interval - (time.time() - last)))
            last = time.time()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}), timeout=300) as r:
                    data = r.read()
                break
            except urllib.error.HTTPError as e:
                if e.code not in (403, 429, 500, 502, 503) or attempt == tries - 1:
                    raise
                time.sleep(min(60, 5 * 2**attempt))  # sec.gov's fair-access limit: back off, never hammer
        tmp = out.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.rename(out)
        print(f"{out.name}: {len(data) / 1e6:.0f} MB", file=sys.stderr)


# ---------- parse ----------
def sec_date(s: str):
    try:
        return datetime.strptime(s.strip(), "%d-%b-%Y").date().isoformat()
    except ValueError:
        return None


def trim_cik(s: str) -> str:
    return s.strip().lstrip("0")


def tsv(source, name):
    """Rows of one table, from an unzipped directory or straight from the zip."""
    if Path(source).is_dir():
        fh = open(Path(source) / name, encoding="utf-8", errors="replace", newline="")
    else:
        z = zipfile.ZipFile(source)
        member = next(m for m in z.namelist() if m.rsplit("/", 1)[-1] == name)
        fh = io.TextIOWrapper(z.open(member), encoding="utf-8", errors="replace", newline="")
    return csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)


def load_universe(path=UNIVERSE):
    out = []
    for r in csv.DictReader(open(path)):
        out.append({"ticker": r["ticker"], "name": r["name"], "ciks": [c for c in r["ciks"].split(";") if c],
                    "cusips": [c for c in r["cusips"].split(";") if c]})  # fmt: skip
    return out


def read_form345(src, uni):
    by_cik = {trim_cik(k): c["ticker"] for c in uni for k in c["ciks"]}
    filings = {}
    for r in tsv(src, "SUBMISSION.tsv"):
        t = by_cik.get(trim_cik(r["ISSUERCIK"]))
        filed, period = sec_date(r["FILING_DATE"]), sec_date(r["PERIOD_OF_REPORT"])
        if t and filed and period:
            filings[r["ACCESSION_NUMBER"]] = {"accession": r["ACCESSION_NUMBER"], "form": r["DOCUMENT_TYPE"], "filed": filed,
                                              "period": period, "ticker": t, "owners": []}  # fmt: skip
    for r in tsv(src, "REPORTINGOWNER.tsv"):  # street addresses in this file are deliberately not read
        f = filings.get(r["ACCESSION_NUMBER"])
        if f is not None:
            roles = [x.strip() for x in (r["RPTOWNER_RELATIONSHIP"] or "").split(",") if x.strip()]
            f["owners"].append({"cik": trim_cik(r["RPTOWNERCIK"]), "name": (r["RPTOWNERNAME"] or "").strip(),
                                "roles": roles, "title": (r.get("RPTOWNER_TITLE") or "").strip()})  # fmt: skip
    return [f for f in filings.values() if f["owners"]]


def read_form13f(src, uni):
    by_cusip = {k.upper(): c["ticker"] for c in uni for k in c["cusips"]}
    reps = {}
    for r in tsv(src, "SUBMISSION.tsv"):
        form = r["SUBMISSIONTYPE"].strip()
        filed, period = sec_date(r["FILING_DATE"]), sec_date(r["PERIODOFREPORT"])
        if form in ("13F-HR", "13F-HR/A") and filed and period:
            reps[r["ACCESSION_NUMBER"]] = {"accession": r["ACCESSION_NUMBER"], "form": form, "filed": filed, "period": period,
                                           "manager_cik": trim_cik(r["CIK"]), "manager_name": "", "kind": "original", "positions": []}  # fmt: skip
    for r in tsv(src, "COVERPAGE.tsv"):
        rep = reps.get(r["ACCESSION_NUMBER"])
        if rep is None:
            continue
        rep["manager_name"] = (r["FILINGMANAGER_NAME"] or "").strip()
        if (r["ISAMENDMENT"] or "").strip() == "Y":
            rep["kind"] = "restatement" if (r["AMENDMENTTYPE"] or "").strip() == "RESTATEMENT" else "new_holdings"
    agg = defaultdict(lambda: [0.0, 0.0])
    for r in tsv(src, "INFOTABLE.tsv"):
        if (r["SSHPRNAMTTYPE"] or "").strip() != "SH" or (r["PUTCALL"] or "").strip():
            continue
        t = by_cusip.get((r["CUSIP"] or "").strip().upper())
        if t is None or r["ACCESSION_NUMBER"] not in reps:
            continue
        e = agg[(r["ACCESSION_NUMBER"], t)]
        e[0] += _num(r["SSHPRNAMT"])
        e[1] += _num(r["VALUE"])
    for (acc, t), (sh, v) in agg.items():
        reps[acc]["positions"].append({"ticker": t, "shares": sh, "value_usd": v})
    out = [r for r in reps.values() if r["positions"]]
    for r in out:
        r["positions"].sort(key=lambda p: p["ticker"])
    return sorted(out, key=lambda r: r["accession"])


def _num(s):
    try:
        return float((s or "").strip())
    except ValueError:
        return 0.0


def pick_managers(reports, insiders, top_n=250):
    """The top_n managers by universe value in the earliest period most managers filed for, decided from that period
    alone, plus every manager that is also an insider (cut by the caller at the first decision date)."""
    per = defaultdict(int)
    for r in reports:
        per[r["period"]] += 1
    first = next((p for p in sorted(per) if per[p] >= 500), "")
    size = defaultdict(float)
    for r in reports:
        if r["period"] == first and r["kind"] == "original":
            size[r["manager_cik"]] += sum(p["value_usd"] for p in r["positions"])
    keep = {k for k, _ in sorted(size.items(), key=lambda kv: -kv[1])[:top_n]}
    keep |= {r["manager_cik"] for r in reports if r["manager_cik"] in insiders}
    return keep


# ---------- write ----------
def edgar_url(acc, cik):
    return f"https://www.sec.gov/Archives/edgar/data/{cik.lstrip('0')}/{acc}-index.htm"


EARLIEST = "CASE WHEN x.known_at IS NULL OR d < x.known_at THEN d ELSE x.known_at END"
SCHEMA = [
    "CREATE CONSTRAINT company_ticker IF NOT EXISTS FOR (c:Company) REQUIRE c.ticker IS UNIQUE",
    "CREATE CONSTRAINT filer_cik IF NOT EXISTS FOR (f:Filer) REQUIRE f.cik IS UNIQUE",
    "CREATE CONSTRAINT filing_acc IF NOT EXISTS FOR (f:Filing) REQUIRE f.accession IS UNIQUE",
    "CREATE INDEX filing_known IF NOT EXISTS FOR (f:Filing) ON (f.known_at)",
]
INSIDERS = f"""
UNWIND $rows AS f
WITH f, date(f.filed) AS d
MATCH (c:Company {{ticker: f.ticker}})
CREATE (fl:Filing {{accession: f.accession, form: f.form, filed: d, period: date(f.period), known_at: d, url: f.url}})-[:ABOUT {{known_at: d}}]->(c)
WITH f, fl, c, d
UNWIND f.owners AS o
MERGE (x:Filer {{cik: o.cik}})
SET x:Owner,
    x.name = CASE WHEN x.known_at IS NULL OR d < x.known_at THEN o.name ELSE x.name END,
    x.owner_known_at = CASE WHEN x.owner_known_at IS NULL OR d < x.owner_known_at THEN d ELSE x.owner_known_at END,
    x.known_at = {EARLIEST}
CREATE (x)-[:FILED {{known_at: d}}]->(fl)
WITH x, o, c, d
UNWIND (CASE WHEN size(o.roles) = 0 THEN ['Other'] ELSE o.roles END) AS role
MERGE (x)-[r:INSIDER_OF {{role: role}}]->(c)
SET r.title = CASE WHEN r.known_at IS NULL OR d < r.known_at THEN o.title ELSE r.title END,
    r.known_at = CASE WHEN r.known_at IS NULL OR d < r.known_at THEN d ELSE r.known_at END"""
HOLDINGS = f"""
UNWIND $rows AS r
WITH r, date(r.filed) AS d
MERGE (x:Filer {{cik: r.manager_cik}})
SET x:Manager,
    x.name = CASE WHEN x.known_at IS NULL OR d < x.known_at THEN r.manager_name ELSE x.name END,
    x.manager_known_at = CASE WHEN x.manager_known_at IS NULL OR d < x.manager_known_at THEN d ELSE x.manager_known_at END,
    x.known_at = {EARLIEST}
CREATE (x)-[:FILED {{known_at: d}}]->(fl:Filing {{accession: r.accession, form: r.form, filed: d,
        period: date(r.period), known_at: d, kind: r.kind, url: r.url}})
WITH r, x, d
UNWIND r.positions AS p
MATCH (c:Company {{ticker: p.ticker}})
CREATE (x)-[:HELD {{period: date(r.period), shares: p.shares, value_usd: p.value_usd, known_at: d,
        accession: r.accession, kind: r.kind}}]->(c)"""


def build(src: Path, out: Path, top_n=250):
    uni = load_universe()
    insiders, reports = [], []
    for n in F345:
        p = next((x for x in (src / f"{n}_form345.zip", src / "form345" / n, src / n) if x.exists()), None)
        if p:
            insiders += read_form345(p, uni)
    for n in F13:
        p = next((x for x in (src / f"{n}_form13f.zip", src / "form13f" / n, src / n) if x.exists()), None)
        if p:
            reports += read_form13f(p, uni)
    if not insiders or not reports:
        raise SystemExit(f"no SEC data found in {src}: run `download` first")
    early = {o["cik"] for f in insiders if f["filed"] <= FIRST_DECISION for o in f["owners"]}
    keep = pick_managers(reports, early, top_n)
    reports = [r for r in reports if r["manager_cik"] in keep]
    insiders.sort(key=lambda f: (f["filed"], f["accession"]))
    reports.sort(key=lambda r: (r["filed"], r["accession"]))
    for f in insiders:
        f["url"] = edgar_url(f["accession"], f["owners"][0]["cik"])
    for r in reports:
        r["url"] = edgar_url(r["accession"], r["manager_cik"])
    if out.exists():
        raise SystemExit(f"{out} exists; pick a new path")
    conn = relate.connect(str(out))
    for s in SCHEMA:
        conn.execute(s)
    conn.execute("UNWIND $rows AS r MERGE (c:Company {ticker: r.ticker}) SET c.name = r.name, c.ciks = r.ciks, c.cusips = r.cusips",
                 {"rows": uni})  # fmt: skip
    for i in range(0, len(insiders), 500):
        conn.execute(INSIDERS, {"rows": insiders[i : i + 500]})
    for i in range(0, len(reports), 200):
        conn.execute(HOLDINGS, {"rows": reports[i : i + 200]})
    got = conn.execute("MATCH (f:Filing) RETURN count(f) AS f").fetchall()[0]["f"]
    held = conn.execute("MATCH ()-[h:HELD]->() RETURN count(h) AS h").fetchall()[0]["h"]
    conn.close()
    want_f, want_h = len(insiders) + len(reports), sum(len(r["positions"]) for r in reports)
    print(f"filings source {want_f} store {got}; holdings source {want_h} store {held}; managers {len(keep)}")
    if (got, held) != (want_f, want_h):
        raise SystemExit("store counts do not match the parsed source")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download")
    d.add_argument("--dir", default="sec-data")
    b = sub.add_parser("build")
    b.add_argument("--dir", default="sec-data")
    b.add_argument("--out", required=True)
    b.add_argument("--top", type=int, default=250)
    a = ap.parse_args()
    if a.cmd == "download":
        download(Path(a.dir))
    else:
        build(Path(a.dir), Path(a.out), a.top)


if __name__ == "__main__":
    main()
