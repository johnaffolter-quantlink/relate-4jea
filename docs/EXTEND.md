---
title: Extend sovctx: add data, link it, reach it from other systems
description: "Add data, link it and reach it from other systems"
type: how-to
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/PLUGINS.md
  - docs/SERVE.md
  - docs/FORKS.md
---
# Extend sovctx: add data, link it, reach it from other systems

## 1. Add a source (about 5 minutes)
Put a CSV, JSONL or JSON file next to a small mapping file. [`examples/import/`](../examples/import/) has a worked example.
```yaml
source: decisions.csv
label: Opinion                    # use an existing label so the Ontology Graph Spec accepts it
id: "opinion:synthetic:{case_id}"
props: {text: title, decided: decided}
date_props: [decided_d]           # typed date copy of `decided`
rests_on: {column: cites, sep: ";", rel: RESTS_ON}   # citations in any spelling -> Statute nodes by canonical key
stale_from: decided_d             # flag edges whose statute has an amendment event after this date
domain: law
```
```bash
sovctx fork --out /tmp/try.rl --agent me
sovctx --db /tmp/try.rl import examples/import/decisions.mapping.yaml           # dry run: new, matched, unmatched citations
sovctx --db /tmp/try.rl import examples/import/decisions.mapping.yaml --apply
sovctx --db /tmp/try.rl why opinion:synthetic:d2                                # proof for the new node
```
Rules: nodes are `MERGE`d on `id`, so re-running changes nothing; existing properties are never overwritten; every node and edge carries `prov: import:<file>`; a `Meta` run node records counts; citations that cannot be aligned are listed, never guessed. Citation forms understood: TX, CO and CA codes, 26 USC, IRC, 26 CFR (`src/sovctx/align.py`). A new jurisdiction means adding one pattern there.

## 1b. Load a verified data pack
`sovctx pack <dir>` loads a folder of `nodes.jsonl` and `edges.jsonl` by MERGE on id (dry run by default). `packs/health-retractions` is a real example: 40 retracted papers and the articles that cite them (OpenAlex and Crossref, CC0); see its README.

## 2. Align and sync
- Entity alignment: `sovctx resolve "<citation>"` shows the canonical key, statute node, authority id and aliases.
- Share a fork: `fork` → work → `delta` → `merge` (idempotent) or `delta-cypher` for Neo4j. Semantics: [`FORKS.md`](FORKS.md).
- Push the whole store to Neo4j or Aura with `relate push` (preview with `--dry-run`), or load `export-neo4j` output into any Neo4j 5.

## 3. Reach it from other systems
| Need | Use |
|---|---|
| An agent client (Claude, Cursor) | `mcp.json`: `sovctx`; optionally also `relate serve --mcp stdio --read-only` (Relate CLI) (intent-level tools; call `sovctx_schema` first). Writes are tools marked `readOnlyHint: false`. |
| A script or service | `python3 -m sovctx.serve` (local HTTP on 127.0.0.1: `/agenda`, `/why`, `/plan`, `/render`) or `relate serve` for Bolt and the HTTP Query API on the same file. |
| A UI | `sovctx render brief|why|plan` emits a json-render spec (`{root, elements, state}`); the validator is `src/sovctx/render.py`. The UI element names are assumptions until checked against your UI schema. |
| A browser, no install | `explorer/standalone.html` (Relate WASM). |
| Another domain | New importer mapping + one ontology line in `ontology/sovctx.ogs.yaml` + a question in the page's domain list. |

See also: [PLUGINS](PLUGINS.md), [SERVE](SERVE.md), [FORKS](FORKS.md). Terms: [GLOSSARY](GLOSSARY.md).
