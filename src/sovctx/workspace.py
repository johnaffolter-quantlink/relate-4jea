"""The workspace file (.sovws) from Python: read what a person built on the canvas, add to it, review it.

The browser keeps the canvas in a Yjs document (explorer/src/ws/workspace.js). A .sovws file is that document:

    line 1   SOVWS/1
    line 2   one JSON header: {schema, encoding, title, created, counts}
    rest     the Yjs document state, update format v1

pycrdt reads and writes the same format, so an agent can pin a finding or record a verdict in the workspace a
person opens in the browser, and two copies merge without losing either side. Install with
``pip install 'sovctx[workspace]'``; the rest of sovctx does not need pycrdt.

Item shapes (one Y.Map per item, keyed by a stable id; the browser writes the same fields):
    cards    kind, label, text, dom, x, y, locked, spec, col, note
    links    a, b, t, stale, col           (key "a\\u0000b\\u0000t")
    groups   name, ids, locked
    reviews  verdict, reason, author, at, evidence, receipt
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

MAGIC = b"SOVWS/1\n"
SCHEMA = "sovws/1"
ENCODING = "yjs-update-v1"
ROOTS = ("cards", "links", "groups", "reviews", "meta")
CARD_FIELDS = (
    "kind",
    "label",
    "text",
    "dom",
    "x",
    "y",
    "locked",
    "spec",
    "col",
    "note",
    "tone",
    "collapsed",
    "tpl",
    "bind",
)
# One set of verdicts across the repo: the reasoning layer, the shell receipts and the canvas.
VERDICTS = ("confirmed", "dismissed", "needs-info")


def _pycrdt():
    try:
        import pycrdt
    except ImportError as e:  # pragma: no cover - depends on the extra
        raise RuntimeError("The workspace needs pycrdt: pip install 'sovctx[workspace]'") from e
    return pycrdt


def decode(data: bytes) -> tuple[dict, bytes]:
    """Splits a .sovws file into its header and its Yjs update; refuses anything else."""
    if not data.startswith(MAGIC):
        raise ValueError("Not a sovctx workspace file (.sovws).")
    rest = data[len(MAGIC) :]
    nl = rest.find(b"\n")
    if nl < 0:
        raise ValueError("The workspace file has no header.")
    header = json.loads(rest[:nl])
    if header.get("schema") != SCHEMA:
        raise ValueError(f"Unknown workspace schema {header.get('schema')}.")
    if header.get("encoding") != ENCODING:
        raise ValueError(f"Unknown workspace encoding {header.get('encoding')}.")
    return header, rest[nl + 1 :]


def _js(v):
    """Plain values as JavaScript sees them: Yjs numbers are doubles, so 1.0 is written 1 (as JSON.stringify does)."""
    if isinstance(v, float) and v.is_integer() and abs(v) < 2**53:
        return int(v)
    if isinstance(v, dict) or hasattr(v, "items"):
        return {k: _js(x) for k, x in dict(v).items()}
    if isinstance(v, (list, tuple)):
        return [_js(x) for x in v]
    return v


def receipt(node_id: str, verdict: str, reason: str, author: str, at: str, evidence: list) -> str:
    """sha256 over the review as canonical JSON (keys sorted at every level), the bytes the browser hashes too."""
    body = json.dumps(
        {
            "nodeId": node_id,
            "verdict": verdict,
            "reason": reason,
            "author": author,
            "at": at,
            "evidence": _js(evidence),
        },
        separators=(",", ":"),
        ensure_ascii=False,
        sort_keys=True,
    )
    return "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


class Workspace:
    """One workspace document. Every change from here carries the origin ``python`` so browser undo skips it."""

    def __init__(self, update: bytes | None = None, title: str = "workspace"):
        pc = _pycrdt()
        self._pc = pc
        self.doc = pc.Doc()
        self.roots = {name: self.doc.get(name, type=pc.Map) for name in ROOTS}
        if update:
            self.doc.apply_update(update)
        self.title = title

    @classmethod
    def load(cls, path: str | Path) -> Workspace:
        header, update = decode(Path(path).read_bytes())
        return cls(update, header.get("title") or Path(path).stem)

    def merge(self, path: str | Path) -> dict:
        """Merges another copy of this workspace in; nothing on either side is lost."""
        header, update = decode(Path(path).read_bytes())
        self.doc.apply_update(update)
        return header

    def counts(self) -> dict:
        return {name: len(self.roots[name]) for name in ROOTS if name != "meta"}

    def _items(self, name: str) -> dict:
        return {k: dict(v) if isinstance(v, self._pc.Map) else v for k, v in self.roots[name].items()}

    def cards(self) -> dict:
        return self._items("cards")

    def reviews(self) -> dict:
        return self._items("reviews")

    def add_card(
        self,
        card_id: str,
        *,
        text: str,
        label: str = "Note",
        kind: str = "node",
        dom: str = "agents",
        x: float | None = None,
        y: float | None = None,
        note: str | None = None,
    ) -> dict:
        """Adds a card (or updates its fields). Without x/y it goes below the lowest card."""
        cards = self.roots["cards"]
        if x is None or y is None:
            ys = [dict(c).get("y", 0) for c in cards.values() if isinstance(c, self._pc.Map)]
            x, y = 0, (max(ys) + 120 if ys else 0)
        fields = {"kind": kind, "label": label, "text": text, "dom": dom, "x": x, "y": y}
        if note:
            fields["note"] = note
        with self.doc.transaction(origin="python"):
            m = cards.get(card_id)
            if not isinstance(m, self._pc.Map):
                m = self._pc.Map()
                cards[card_id] = m
            for k, v in fields.items():
                if m.get(k) != v:
                    m[k] = v
        return {"id": card_id, **fields}

    def review(
        self, node_id: str, verdict: str, *, reason: str = "", author: str = "agent", evidence: list | None = None
    ) -> dict:
        if verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")
        evidence = evidence or []
        at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        rec = {
            "verdict": verdict,
            "reason": reason,
            "author": author,
            "at": at,
            "evidence": evidence,
            "receipt": receipt(node_id, verdict, reason, author, at, evidence),
        }
        with self.doc.transaction(origin="python"):
            m = self._pc.Map()
            self.roots["reviews"][node_id] = m
            for k, v in rec.items():
                m[k] = v
        return {"nodeId": node_id, **rec}

    def verify(self) -> dict:
        """Recomputes every review's receipt; returns {node_id: True|False}."""
        out = {}
        for nid, r in self.reviews().items():
            ev = _js(r.get("evidence") or [])
            out[nid] = r.get("receipt") == receipt(
                nid, r["verdict"], r.get("reason", ""), r.get("author", ""), r["at"], ev
            )
        return out

    def to_bytes(self, title: str | None = None) -> bytes:
        header = {
            "schema": SCHEMA,
            "encoding": ENCODING,
            "title": title or self.title,
            "created": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "counts": self.counts(),
        }
        return MAGIC + json.dumps(header).encode() + b"\n" + self.doc.get_update()

    def save(self, path: str | Path, title: str | None = None) -> Path:
        p = Path(path)
        p.write_bytes(self.to_bytes(title))
        return p


def cli(argv: list[str]) -> int:
    """sovctx ws ls|add|review|verify|merge <file.sovws> ..."""
    import argparse

    ap = argparse.ArgumentParser(prog="sovctx ws", description="Read and add to a canvas workspace file (.sovws).")
    sub = ap.add_subparsers(dest="op", required=True)
    sub.add_parser("ls", help="list cards and reviews").add_argument("file")
    ad = sub.add_parser("add", help="add a card")
    ad.add_argument("file")
    ad.add_argument("id")
    ad.add_argument("text")
    ad.add_argument("--label", default="Note")
    ad.add_argument("--dom", default="agents")
    rv = sub.add_parser("review", help="record a verdict with a receipt")
    rv.add_argument("file")
    rv.add_argument("id")
    rv.add_argument("verdict", choices=VERDICTS)
    rv.add_argument("--reason", default="")
    rv.add_argument("--author", default="agent")
    sub.add_parser("verify", help="recompute every receipt").add_argument("file")
    mg = sub.add_parser("merge", help="merge another copy into the first file")
    mg.add_argument("file")
    mg.add_argument("other")
    a = ap.parse_args(argv)
    path = Path(a.file)
    ws = Workspace.load(path) if path.exists() else Workspace(title=path.stem)
    if a.op == "ls":
        print(
            json.dumps(
                {"title": ws.title, "counts": ws.counts(), "cards": ws.cards(), "reviews": ws.reviews()},
                indent=2,
                ensure_ascii=False,
                default=str,
            )
        )
        return 0
    if a.op == "verify":
        res = ws.verify()
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if all(res.values()) else 1
    if a.op == "add":
        print(json.dumps(ws.add_card(a.id, text=a.text, label=a.label, dom=a.dom), ensure_ascii=False))
    elif a.op == "review":
        print(json.dumps(ws.review(a.id, a.verdict, reason=a.reason, author=a.author), ensure_ascii=False))
    elif a.op == "merge":
        ws.merge(a.other)
        print(json.dumps(ws.counts()))
    ws.save(path)
    return 0
