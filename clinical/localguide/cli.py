"""localguide CLI. Example:
  python -m localguide.cli --db me.rl add-concern --subject me t2d ckd
  python -m localguide.cli --db me.rl ingest --subject me --domain health --date 2026-03-02 labs.txt
  python -m localguide.cli --db me.rl ask --subject me "How are my kidney numbers trending?"
  python -m localguide.cli --db me.rl event --subject me --domain health --factor ace_arb "Started lisinopril" 2025-07-01
  python -m localguide.cli --db me.rl causal sbp egfr
  python -m localguide.cli --db me.rl effect --subject me 1 sbp
  python -m localguide.cli --db me.rl decide --subject me decision.yaml
  python -m localguide.cli --db me.rl agent --subject me "Did starting lisinopril change my blood pressure?"
Add --offline-test to use the hash embedder and extractive generator (no models needed).
"""

import argparse
import json
from pathlib import Path

import yaml

from .agent import Guide
from .db import GraphStore
from .ingest import ingest_csv, ingest_text
from .models import EmbeddingGemma2, ExtractiveGenerator, HashEmbedder, OllamaGenerator


def main(argv=None):
    ap = argparse.ArgumentParser(prog="localguide")
    ap.add_argument("--db", default="localguide.rl")
    ap.add_argument("--dim", type=int, default=256)
    ap.add_argument("--offline-test", action="store_true")
    ap.add_argument("--embedder-path", default="google/embeddinggemma-2")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add-concern")
    s.add_argument("--subject", required=True)
    s.add_argument("concerns", nargs="+")
    s = sub.add_parser("ingest")
    s.add_argument("--subject", required=True)
    s.add_argument("--domain", required=True)
    s.add_argument("--date")
    s.add_argument("files", nargs="+")
    s = sub.add_parser("ask")
    s.add_argument("--subject", required=True)
    s.add_argument("--domain")
    s.add_argument("question")
    s = sub.add_parser("event")
    s.add_argument("--subject", required=True)
    s.add_argument("--domain", required=True)
    s.add_argument("--factor")
    s.add_argument("--kind", default="change")
    s.add_argument("title")
    s.add_argument("date")
    s = sub.add_parser("causal")
    s.add_argument("treatment")
    s.add_argument("outcome")
    s = sub.add_parser("effect")
    s.add_argument("--subject", required=True)
    s.add_argument("event_id", type=int)
    s.add_argument("measure")
    s = sub.add_parser("decide")
    s.add_argument("--subject", required=True)
    s.add_argument("spec")
    s = sub.add_parser("agent")
    s.add_argument("--subject", required=True)
    s.add_argument("--domain")
    s.add_argument("question")
    s = sub.add_parser("audit", help="check the properties this system claims about itself")
    s.add_argument("only", nargs="*", help="a kind (reproducible, grounded, ...) or a property name")
    s.add_argument("--verbose", action="store_true", help="show the evidence behind the ones that hold too")
    s.add_argument("--properties", help="a properties file other than the built-in one")

    s = sub.add_parser("kb-load")
    s.add_argument("--author", required=True)
    s.add_argument("file")
    s = sub.add_parser("kb-review")
    s.add_argument("kind", choices=["topic", "faq", "cpm"])
    s.add_argument("id")
    s.add_argument("to", choices=["draft", "in_review", "approved", "retired"])
    s.add_argument("--by", required=True)
    s = sub.add_parser("kb-ask")
    s.add_argument("--clinician")
    s.add_argument("question")
    s = sub.add_parser("cpm")
    s.add_argument("--subject", required=True)
    s.add_argument("id")
    s.add_argument("--mermaid", action="store_true")
    s = sub.add_parser("alerts")
    s.add_argument("--subject", required=True)
    s = sub.add_parser("reason")
    s.add_argument("--subject", required=True)
    s.add_argument("--cpm", action="append", default=[])
    s.add_argument("--lean-dir", default="proofs")
    s = sub.add_parser("ontology")
    s.add_argument("--lean", metavar="FILE")
    a = ap.parse_args(argv)

    if a.cmd == "audit":
        # The audit reads the rules and the packs off disk and runs the pipeline in subprocesses; it needs
        # neither the graph store nor an embedder, so it is answered before either is built.
        from . import checks  # noqa: F401  importing it registers the checkers
        from .audit import load, run, table

        results = run(load(a.properties), set(a.only) or None)
        print(table(results, verbose=a.verbose))
        return 0 if all(r.held is not False for r in results) else 1

    if a.cmd in ("kb-load", "kb-review", "kb-ask", "cpm", "alerts", "reason", "ontology"):
        from .kb import KnowledgeBase
        from .ontology import Upper
        from .reasoning import decide

        store = GraphStore(a.db, dim=a.dim)
        packs = store.load_packs()
        emb = HashEmbedder(a.dim) if a.offline_test else EmbeddingGemma2(a.embedder_path, a.dim)
        kb = KnowledgeBase(store, emb)
        if a.cmd == "kb-load":
            out = kb.load(a.file, a.author)
        elif a.cmd == "kb-review":
            kb.transition(a.kind, a.id, a.to, a.by)
            out = {"ok": True}
        elif a.cmd == "kb-ask":
            out = kb.ask(a.question, a.clinician)
        elif a.cmd == "cpm":
            out = kb.export_cpm(a.id, "mermaid") if a.mermaid else kb.run_cpm(a.id, a.subject)
        elif a.cmd == "alerts":
            out = kb.check_critical(a.subject)
        elif a.cmd == "reason":
            out = decide(store, a.subject, kb, cpms=a.cpm, lean_dir=Path(a.lean_dir))
        else:
            up = Upper()
            up.install(store, packs)
            out = up.validate(store)
            if a.lean:
                Path(a.lean).write_text(up.to_lean())
                out["lean_file"] = a.lean
        print(out if isinstance(out, str) else json.dumps(out, indent=2, default=str))
        store.close()
        return

    if a.cmd in ("event", "causal", "effect", "decide", "agent"):
        from .causal import CausalGraph, estimate_effect
        from .decision import analyze, monitor_plan
        from .tools import ToolAgent

        store = GraphStore(a.db, dim=a.dim)
        packs = store.load_packs()
        out = None
        if a.cmd == "event":
            store.subject(a.subject)
            out = {"event_id": store.add_event(a.subject, a.domain, a.kind, a.title, a.date, a.factor)}
        elif a.cmd == "causal":
            out = CausalGraph.from_store(store).identify(a.treatment, a.outcome)
            out["paths"] = store.causal_paths(a.treatment, a.outcome)
        elif a.cmd == "effect":
            out = estimate_effect(store, a.subject, a.event_id, a.measure, CausalGraph.from_store(store))
        elif a.cmd == "decide":
            spec = yaml.safe_load(open(a.spec))
            store.subject(a.subject)
            out = analyze(spec)
            out["monitor"] = monitor_plan(store, spec)
            out["decision_id"] = store.save_decision(a.subject, spec, out)
        else:
            guide = Guide(store, packs, None, None)
            dom = a.domain or guide.route(a.question)
            from .kb import KnowledgeBase

            kb = KnowledgeBase(store, EmbeddingGemma2(a.embedder_path, a.dim))
            ans = ToolAgent(store, OllamaGenerator(), guide.model_for(dom) or "gemma4-e4b", kb=kb).ask(
                a.question, a.subject, dom
            )
            print(ans.text)
            print(f"\n-- {ans.outcome} | domain={ans.domain} | model={ans.model}")
        if out is not None:
            print(json.dumps(out, indent=2, default=str))
        store.close()
        return

    store = GraphStore(a.db, dim=a.dim)
    packs = store.load_packs()
    sid = store.subject(a.subject)
    emb = HashEmbedder(a.dim) if a.offline_test else EmbeddingGemma2(a.embedder_path, a.dim)
    if a.cmd == "add-concern":
        for c in a.concerns:
            store.add_concern(sid, c)
        print("ok")
    elif a.cmd == "ingest":
        for f in a.files:
            p = Path(f)
            if p.suffix == ".csv":
                print(f, ingest_csv(store, sid, p), "observations")
            else:
                print(f, ingest_text(store, emb, sid, a.domain, p.stem, p.read_text(), a.date, str(p)))
    else:
        gen = ExtractiveGenerator() if a.offline_test else OllamaGenerator()
        ans = Guide(store, packs, emb, gen).ask(a.question, a.subject, a.domain)
        print(ans.text)
        print(
            f"\n-- {ans.outcome} | domain={ans.domain} | model={ans.model} | sources={', '.join(ans.context_ids[:8])}"
        )


if __name__ == "__main__":
    main()
