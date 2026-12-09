"""Domain verifiers from the other workstreams, plugged into the one grounding score.

Each adapter turns a domain checker's output into grounding claims with the same statuses and flags, so the score,
verdict and badge stay one definition (grounding.py; definition machine-checked):

  geo     sovctx.geo.verify_claims(conn, text)        GEOIDs resolve, GEOID agrees with the county named, coordinates
                                                       in range, stated km recomputed with point.distance
  health  health_ground.ground_text(RelateGraph, text) ClinVar class at a date, nutrient-gene links, retractions,
                                                       risk flags, disclaimer, scope
  cypher  sovctx.cypher_guard.check(conn, stmt)        a ledger row produced by Cypher that names labels, types or
                                                       properties the store does not have is not evidence

Rules that keep the definition intact: a verifier can only make a claim *contradicted* or *unsupported* on its own.
It is *grounded* only if the verifier supports it AND the same identifier appeared in a result this session (cited).
Missing modules are skipped and reported in `available()`, never faked.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # relate-hack/
_CACHE: dict = {}


def _load(name, candidates):
    if name in _CACHE:
        return _CACHE[name]
    mod = None
    for c in candidates:
        try:
            if isinstance(c, str):
                mod = importlib.import_module(c)
            elif c.exists():
                modname = "sovctx.geo" if name == "geo" else name
                spec = importlib.util.spec_from_file_location(modname, c)
                mod = importlib.util.module_from_spec(spec)
                sys.modules.setdefault(modname, mod)
                spec.loader.exec_module(mod)
            if mod is not None:
                break
        except Exception:
            mod = None
    _CACHE[name] = mod
    return mod


def geo():
    m = _load("geo", ["sovctx.geo", Path(os.environ.get("SOVCTX_GEO", ROOT / "audit/geo-bundle/src/sovctx/geo.py"))])
    return m if m is not None and hasattr(m, "verify_claims") else None


def health():
    return _load(
        "health_ground", [Path(os.environ.get("SOVCTX_HEALTH_GROUND", ROOT / "harvest/health/tools/health_ground.py"))]
    )


def cypher_guard():
    m = _load("cypher_guard", ["sovctx.cypher_guard", ROOT / "audit/patch7/src/sovctx/cypher_guard.py"])
    return m if m is not None and hasattr(m, "check") else None


def finance():
    m = _load("fin_ground", [Path(os.environ.get("SOVCTX_FIN_GROUND", ROOT / "harvest/finance/grounding/ground.py"))])
    return m if m is not None and hasattr(m, "check_text") else None


def available() -> dict:
    return {
        "geo": geo() is not None,
        "health": health() is not None,
        "finance_xbrl": finance() is not None,
        "cypher_guard": cypher_guard() is not None,
    }


MONEY = re.compile(
    r"(?:\$\s?\d[\d,]*(?:\.\d+)?(?:\s*(?:million|billion|thousand|bn|m|k)\b)?|\b\d[\d,]*(?:\.\d+)?\s*(?:million|billion|thousand)\b|\b\d+(?:\.\d+)?\s?%)",
    re.I,
)


def money_claims(conn, text, ledger):
    """Amounts and percentages. The core extractor leaves them to this adapter; without the XBRL checker they block."""
    found = [m.group(0) for m in MONEY.finditer(text or "")]
    if not found:
        return []
    m = finance()
    if m is None:
        return [{**_claim("money", f, None, None, "no XBRL checker available"), "status": "untyped"} for f in found]
    cites = sorted(
        {
            v
            for e in ledger.entries
            for row in e["rows"]
            if isinstance(row, dict)
            for v in row.values()
            if isinstance(v, str) and v.startswith(("sec:", "xbrl:", "fact:"))
        }
    )
    r = m.check_text(conn, text, cites)
    out = []
    for n in r.get("numbers", []):
        if not MONEY.search(n["text"]) and not any(n["text"] in f for f in found):
            continue  # plain counts and dates stay with the core predicates
        ok = n["grounded"] and n.get("how") == "fact_value"
        entry = _in_ledger(ledger, next(iter(cites), None)) if ok else None
        out.append(
            _claim(
                "money",
                n["text"],
                True if ok else None,
                entry,
                f"XBRL check: {n.get('how') or 'no cited fact has this value'}",
            )
        )
    for e in r.get("cite_errors", []) + [f"cited after as-of: {x}" for x in r.get("cites_after_as_of", [])]:
        out.append({**_claim("money:cite", str(e), False, None, str(e)), "status": "contradicted"})
    return out


def _in_ledger(ledger, token):
    """The ledger entry whose rows contain the token, or None."""
    if not token:
        return None
    return next(
        (e for e in ledger.entries if str(token) in json.dumps(e["rows"], default=str, ensure_ascii=False)), None
    )


def _claim(kind, said, ok, entry, note, source=None, token=None):
    cited = entry is not None
    status = "contradicted" if ok is False else ("grounded" if cited and ok else "unsupported")
    ev = (
        {
            "ledger": entry["i"],
            "tool": entry["tool"],
            "query": entry["query"],
            "params": entry["params"],
            "column": None,
            "value": token or said,
        }
        if cited
        else None
    )
    return {
        "kind": kind,
        "said": said,
        "predicate": kind,
        "status": status,
        "cited": cited,
        "exists": ok is not False,
        "reproduced": ok is True,
        "fresh": True if cited else None,
        "schema_ok": ok is not False,
        "evidence": ev,
        "graph": {"verifier": kind, "note": note},
        "source": source,
    }


def geo_claims(conn, text, ledger):
    m = geo()
    if m is None or not re.search(
        r"\b\d{5}\b|\bcounty\b|\bkm\b|\b-?\d{1,3}\.\d+\s*,\s*-?\d{1,3}\.\d+", text or "", re.I
    ):
        return []
    out = []
    for c in m.verify_claims(conn, text).get("claims", []):
        tok = next(iter(re.findall(r"\b\d{5}\b", c["claim"])), None) or c["claim"]
        out.append(
            _claim("geo:" + c["kind"], c["claim"], bool(c["ok"]), _in_ledger(ledger, tok), c["claim"], token=tok)
        )
    return out


def health_claims(conn, text, ledger):
    m = health()
    if m is None:
        return []
    r = m.ground_text(m.RelateGraph(conn), text)
    out = []
    for x in r.get("claims", []):
        c = x["claim"]
        label = (
            c.get("ref") or c.get("variant") or c.get("gene") or c.get("snp") or c.get("paper") or json.dumps(c)[:60]
        )
        ok = {"supported": True, "contradicted": False}.get(
            x["status"]
        )  # unresolved/timing/out_of_scope -> not grounded
        entry = (
            next((y for y in (_in_ledger(ledger, e) for e in (x.get("evidence") or [label])) if y), None)
            if ok
            else None
        )
        cl = _claim(
            "health:" + str(c.get("kind")),
            str(label),
            ok,
            entry,
            f"{x['status']}: {x.get('note', '')}",
            x.get("source"),
        )
        if ok is None:
            cl["status"] = "unsupported"
        out.append(cl)
    for p in r.get(
        "problems", []
    ):  # policy problems (omits risk, missing disclaimer, out of scope) block acceptance too
        if p.startswith(("omits risk", "missing disclaimer", "out of scope")):
            out.append({**_claim("health:policy", p, False, None, p), "status": "contradicted"})
    return out


def untrusted_entries(conn, ledger) -> set:
    """Ledger entries produced by Cypher the guard rejects (invented schema) are not evidence."""
    m = cypher_guard()
    bad = set()
    if m is None:
        return bad
    for e in ledger.entries:
        q = e.get("query") or ""
        if q.startswith("cypher:"):
            try:
                if not m.check(conn, q[7:], e.get("params") or {}).ok:
                    bad.add(e["i"])
            except Exception:
                bad.add(e["i"])
    return bad


DEFAULT = (geo_claims, health_claims, money_claims)
