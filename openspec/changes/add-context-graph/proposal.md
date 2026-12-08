# Change: add context graph over specs, ontologies, Lean claims, datasets

## Why
Agents working across many spec-driven projects lose track of which claim rests on which theorem, which spec
is unfinished, and which dataset may be used. Flat file search answers none of "what depends on this".

## What changes
New package `sovctx`: ingests a project snapshot (OpenSpec changes, claims.yaml, Lean sources, AXIOMS.txt,
manifests, rights.yaml) into a single-file Relate store `store/sovctx.rl`; exposes agent-ready queries
(impact, proof trace, stale, rights, notes) as JSON envelopes with row limits and corrective errors.

## Out of scope
Embeddings/vector search, remote Neo4j sync, any non-project-owned data.
