"""Ingestion: text documents -> chunks + vectors; lab-style lines and CSVs -> observation rows."""

from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path

from .db import GraphStore
from .trace import add, event, span

NUM = r"(-?\d+(?:\.\d+)?)"
# e.g. "HbA1c  7.2 %  (4.0-5.6) H  2026-03-02"  -- range, lab flag and date optional
LAB_LINE = re.compile(
    rf"^\s*(?P<name>[A-Za-z][A-Za-z0-9 /]*?)\s*[:\-]?\s+{NUM}\s*(?P<unit>[^\s(]+)?"
    rf"(?:\s*\(\s*{NUM}\s*[-–]\s*{NUM}\s*\))?(?:\s+(?P<flag>HH|LL|H|L))?(?:\s+(?P<date>\d{{4}}-\d{{2}}-\d{{2}}))?\s*$"
)


class UnitMismatch(ValueError):
    pass


def chunk_text(text: str, max_chars: int = 800) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) + 2 > max_chars:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


def add_observation(
    store,
    subject_id,
    measure_id,
    value,
    unit,
    observed_at,
    ref_low=None,
    ref_high=None,
    document_id=None,
    source_line=None,
) -> int:
    expected = store.measure_unit(measure_id)
    if expected is None:
        raise KeyError(measure_id)
    if unit and unit != expected:
        # No silent conversion: a wrong unit is the most dangerous ingestion error.
        event(
            "ingest.reject",
            f"{measure_id} {value} {unit}",
            uses=[f"doc:{document_id}"] if document_id else [],
            status="rejected",
            reason=f"unit {unit!r} is not the pack's {expected!r}",
            line=source_line,
        )
        raise UnitMismatch(f"{measure_id}: got {unit!r}, pack expects {expected!r}")
    oid = store.add_observation(
        subject_id, measure_id, value, expected, observed_at, ref_low, ref_high, document_id, source_line
    )
    event(
        "ingest.observation",
        f"{measure_id} = {value} {expected} on {observed_at}",
        uses=([f"doc:{document_id}"] if document_id else []) + [f"measure:{measure_id}"],
        produces=[f"obs:{oid}"],
        line=source_line,
        record_time=observed_at,
    )
    return oid


def ingest_text(
    store: GraphStore,
    embedder,
    subject_id: int,
    domain_id: str,
    title: str,
    text: str,
    default_date: str | None = None,
    source_path: str | None = None,
) -> dict:
    """Store a document, its chunks and vectors, and any lab-style lines as observations."""
    sha = hashlib.sha256(f"{subject_id}:{domain_id}:{text}".encode()).hexdigest()
    if store.document_exists(sha):
        return {"document_id": None, "chunks": 0, "observations": 0, "rejected": [], "duplicate": True}
    chunks = chunk_text(text)
    vecs = embedder.embed_documents(chunks, [title] * len(chunks))  # embed before the transaction opens
    with span("ingest.document", title, domain=domain_id, sha256=sha[:12]) as sp, store.tx():
        # the document, its chunks and its observations commit together or not at all
        r = _ingest_in_tx(store, subject_id, domain_id, title, text, sha, source_path, chunks, vecs, default_date)
        add(sp, "produces", [f"doc:{r['document_id']}"] + [f"chunk:{c}" for c in r.pop("chunk_ids")])
        return r


def _ingest_in_tx(store, subject_id, domain_id, title, text, sha, source_path, chunks, vecs, default_date):
    doc_id = store.add_document(subject_id, domain_id, title, sha, source_path)
    chunk_ids = [store.add_chunk(doc_id, i, c, subject_id, domain_id, v) for i, (c, v) in enumerate(zip(chunks, vecs))]

    # Date comes from the caller or the report's own "Collected/Date" header; it is never guessed.
    hdr = re.search(r"(?:collected|date)\s*:?\s*(\d{4}-\d{2}-\d{2})", text, re.I)
    default_date = default_date or (hdr.group(1) if hdr else None)
    n_obs, rejected = 0, []
    for line in text.splitlines():
        m = LAB_LINE.match(line)
        if not m:
            continue
        meas = store.measure_by_alias(m.group("name"), domain_id)
        date = m.group("date") or default_date
        if not meas or not date:
            continue
        value, lo, hi = m.group(2), m.group(4), m.group(5)
        try:
            add_observation(
                store,
                subject_id,
                meas["id"],
                value,
                m.group("unit"),
                date,
                float(lo) if lo else None,
                float(hi) if hi else None,
                doc_id,
                line.strip(),
            )
            n_obs += 1
        except UnitMismatch as e:
            rejected.append(str(e))
    return {
        "document_id": doc_id,
        "chunks": len(chunks),
        "observations": n_obs,
        "rejected": rejected,
        "duplicate": False,
        "chunk_ids": chunk_ids,
    }


def ingest_csv(store: GraphStore, subject_id: int, path: str | Path) -> int:
    """CSV columns: measure,value,unit,observed_at[,ref_low,ref_high]"""
    n = 0
    with span("ingest.csv", Path(path).name), open(path, newline="") as f, store.tx():
        for r in csv.DictReader(f):
            add_observation(
                store,
                subject_id,
                r["measure"],
                r["value"],
                r["unit"],
                r["observed_at"],
                float(r["ref_low"]) if r.get("ref_low") else None,
                float(r["ref_high"]) if r.get("ref_high") else None,
                source_line=f"{Path(path).name}:{n + 2}",
            )
            n += 1
    return n
