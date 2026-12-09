"""Question -> safety check -> route -> graph + vector retrieval -> local model -> grounding check -> audit."""

from __future__ import annotations

import datetime as _dt
import os
import re
from dataclasses import dataclass, field

from .db import GraphStore

CITE = re.compile(r"\[(?:obs|trend|event|chunk|concern|link):[^\]]+\]")
NUMBER = re.compile(r"(?<![A-Za-z])-?\d+(?:\.\d+)?")


@dataclass
class Answer:
    text: str
    outcome: str  # answered | escalated | ungrounded
    domain: str | None
    model: str | None
    context_ids: list[str] = field(default_factory=list)
    unsupported_numbers: list[str] = field(default_factory=list)


def numbers_in(text: str) -> set[float]:
    return {float(n) for n in NUMBER.findall(text)}


def grounding_gaps(answer: str, context: str) -> list[str]:
    """Numbers in the answer that appear nowhere in the context. Citation ids are ignored."""
    allowed = numbers_in(context)
    return [n for n in NUMBER.findall(CITE.sub("", answer)) if float(n) not in allowed]


class Guide:
    def __init__(self, store: GraphStore, packs: dict, embedder, generator, k: int = 4):
        self.store, self.packs, self.embedder, self.gen, self.k = store, packs, embedder, generator, k

    # ---- routing & safety ----------------------------------------------------
    def red_flag(self, q: str) -> str | None:
        for p in self.packs.values():
            for rf in p.get("red_flags", []):
                if re.search(rf["pattern"], q, re.I):
                    return rf["message"]
        return None

    def route(self, q: str) -> str | None:
        ql = q.lower()
        scores = {}
        for did, p in self.packs.items():
            terms = list(p.get("keywords", []))
            for m in p["measures"]:
                terms += m.get("aliases", [])
            for c in p["concerns"]:
                terms += c["label"].lower().split()
            scores[did] = sum(1 for t in set(terms) if re.search(rf"\b{re.escape(t.lower())}\b", ql))
        best = max(scores, key=scores.get)
        return best if scores[best] > 0 else None

    def model_for(self, domain: str | None) -> str | None:
        if not domain:
            return None
        return os.environ.get(f"LOCALGUIDE_MODEL_{domain.upper()}", self.packs[domain]["model"])

    # ---- retrieval -------------------------------------------------------------
    def _measures_for_question(self, q: str, subject: str, domain: str) -> list[str]:
        ql = q.lower()
        st = self.store
        hits = {r["id"] for r in st.measure_aliases(domain) if re.search(rf"\b{re.escape(r['alias'])}\b", ql)}
        # A concern named in the question pulls in every measure it tracks.
        for ct in st.concern_types(domain):
            words = [w for w in ct["label"].lower().split() if len(w) > 3]
            if any(re.search(rf"\b{re.escape(w)}", ql) for w in words):
                hits |= set(st.measures_of_concern(ct["id"]))
        if not hits:  # broad question: everything tracked for the subject's active concerns
            hits = set(st.measures_of_active_concerns(subject, domain))
        return sorted(hits)

    def build_context(self, q: str, subject: str, domain: str | None) -> tuple[list[str], list[str]]:
        st = self.store
        # Evidence first (records, trends, dates), then the concern map, then free-text passages.
        order = {"obs": 0, "trend": 0, "event": 0, "concern": 1, "link": 1, "chunk": 2}
        items = []

        def add(cid, text):
            items.append((order[cid.split(":")[0]], len(items), cid, f"[{cid}] {text}"))

        if domain:
            for r in st.active_concerns(subject, domain):
                code = f" ({r['code_system']} {r['code']})" if r["code"] else ""
                add(f"concern:{r['id']}", f"Active concern: {r['label']}{code}")
            # Measures shared across several active concerns are where multi-condition care interacts.
            for r in st.shared_measures(subject, domain):
                add(f"link:{r['id']}", f"{r['label']} is tracked for {' and '.join(sorted(r['concerns']))}")

            for mid in self._measures_for_question(q, subject, domain):
                rows = st.recent_observations(subject, mid, 5)
                for o in rows:
                    rng, flag = "", ""
                    if o["ref_low"] is not None and o["ref_high"] is not None:
                        rng = f" (reference {o['ref_low']:g}-{o['ref_high']:g} on the source report)"
                        flag = (
                            " above range"
                            if o["value"] > o["ref_high"]
                            else " below range"
                            if o["value"] < o["ref_low"]
                            else " within range"
                        )
                    add(f"obs:{o['id']}", f"{o['label']} = {o['value']:g} {o['unit']} on {o['observed_at']}{rng}{flag}")
                if len(rows) >= 2:  # arithmetic is done here, never by the model
                    new, old = rows[0], rows[-1]
                    add(
                        f"trend:{mid}",
                        f"{new['label']} went from {old['value']:g} to {new['value']:g} {new['unit']} "
                        f"between {old['observed_at']} and {new['observed_at']} (change {new['value'] - old['value']:+g})",
                    )
            for e in st.upcoming_events(subject, domain, _dt.date.today().isoformat()):
                add(f"event:{e['id']}", f"{e['kind']}: {e['title']} on {e['at']}")

        for h in st.knn(self.embedder.embed_query(q), self.k, subject, domain, text=q):
            add(f"chunk:{h['id']}", h["text"].replace("\n", " ")[:600])
        items.sort()
        return [i[3] for i in items], [i[2] for i in items]

    # ---- answer ----------------------------------------------------------------
    def ask(self, q: str, subject: str, domain: str | None = None) -> Answer:
        sid = self.store.subject(subject)
        msg = self.red_flag(q)
        if msg:
            ans = Answer(msg, "escalated", domain, None)
            return self._audit(sid, q, ans)

        domain = domain or self.route(q)
        model = self.model_for(domain)
        lines, ids = self.build_context(q, sid, domain)
        if not lines:
            return self._audit(sid, q, Answer("I don't have records that answer this yet.", "answered", domain, model))

        context = "\n".join(lines)
        system = self.packs[domain]["system_prompt"] if domain else "Use only the numbered context items and cite them."
        text = self.gen.generate(model or "", system, f"CONTEXT:\n{context}\n\nQUESTION: {q}")
        gaps = grounding_gaps(text, context)
        if gaps:
            # Don't show a model answer containing numbers we can't trace; show the evidence instead.
            fallback = (
                "I couldn't verify every number in the drafted answer, so here are the records directly:\n"
                + "\n".join(lines[:8])
            )
            ans = Answer(fallback, "ungrounded", domain, model, ids, gaps)
        else:
            ans = Answer(text, "answered", domain, model, ids)
        return self._audit(sid, q, ans)

    def _audit(self, subject: str, q: str, a: Answer) -> Answer:
        self.store.audit(subject, a.domain, a.model, q, a.context_ids, a.text, a.outcome)
        return a
