# Workspace document: CRDT practices and portability

The graph is Relate and is not replicated. The workspace document holds only what people author: block layout, block
queries, selections worth keeping, annotations and dispositions. That keeps conflicts small and every fact checkable.

## Shape (Yjs)
- `doc.getMap('meta')`: schema `sovctx-workspace/0.1`, title, created, storeDigest.
- `doc.getMap('blocks')`: id -> `Y.Map { type, props(Y.Map), query{cypher,params}, x,y,w,h, parent }`. Fields are separate map
  keys so two people moving and retitling one block do not overwrite each other.
- `doc.getArray('order')`: block ids for z-order and keyboard order. Ids only; the block body lives in `blocks`.
- `doc.getMap('notes')`: id -> `Y.Text` (collaborative text with marks for evidence refs).
- `doc.getArray('dispositions')`: append-only `Y.Map { entity, decision, reason, receiptId, by, at }`. Never edited, only superseded.
- `Y.UndoManager` on `blocks` and `order`, `trackedOrigins` = local user edits only (remote and import changes are not undoable).

## Practices
- Mutate in `doc.transact(fn, origin)`; one user action is one transaction and one undo step. Origins name the writer
  (`'user'`, `'import'`, `'remote'`) so persistence and undo can filter.
- Stable ids (ULID or nanoid), never array indexes, for blocks and dispositions. Move = change `x,y` on the map, not delete and insert.
- Do not nest large JSON as one map value: it merges as last-writer-wins. Use `Y.Map` per entity and primitive values per field.
- Observe with `observeDeep` once at the root, batch renders in `requestAnimationFrame`. Brushing writes to the in-memory
  selection store, never to the Y.Doc; only "pin selection" writes.
- Garbage collection on for the live doc; a snapshot (`Y.snapshot`) is kept per review so a comparison can show the document as decided.
- Encoding: persist `Y.encodeStateAsUpdateV2` (smaller, faster than v1), merge stored updates with `Y.mergeUpdatesV2`,
  and compute deltas against a peer's `Y.encodeStateVector`. Compact the log into one update when it passes N entries.
- Awareness (cursor, selected block) is ephemeral, never persisted, never in the file.

## Runtimes and protocols (portable by design)
| Need | Choice | Notes |
| --- | --- | --- |
| Browser | Yjs + lib0, `y-indexeddb` shape (own tiny adapter over `indexedDB`) | persistence of v2 update log |
| Python (sovctx CLI, MCP) | read and write the envelope as JSON; optional `pycrdt` for live docs | no new core dependency |
| Rust / WASM | Yrs (`ywasm`, `yffi`) | same update bytes as Yjs; fits beside Relate WASM |
| Other runtimes | Yrs bindings (C FFI, Swift, .NET `ycs`, Ruby `yrb`), or Automerge/Loro if a tree or rich-text mark is needed | bytes are not interchangeable across engines |
| Sync protocol | `y-protocols` sync (step 1 state vector, step 2 diff, update) + awareness over any byte stream | WebSocket, WebRTC, BroadcastChannel (same-origin tabs, first), file |
| Offline-first transport | BroadcastChannel between tabs; file import/export | no server required |

## File type: `.sovws`
JSON envelope, one file, human-diffable:
`{ "$schema":"sovctx-workspace/0.1", "storeDigest", "spec": <ui-catalog node tree>, "update": "<base64 Yjs v2 update>",
"dispositions": [...], "receipts": [...] }`. `spec` is the readable projection; `update` is the lossless CRDT state. On
import, if both exist and disagree, `update` wins and the difference is reported. `storeDigest` mismatch warns, never blocks.
Also exported: CSV (a block's rows), Markdown (findings with citations), JSON receipt.

## Universal logic
Block run = pure function `(statement, params, storeDigest) -> {columns, rows, rowIds, ms}`; a receipt is its hash plus the
decision. The same function runs in the browser (WASM), the CLI and the MCP tool, so a receipt checks anywhere.

## Local plus mesh hybrid
Three tiers, one document and one receipt format. Each tier is optional and adds to the one below; none is required.

| Tier | Runs | Reads the graph from | Syncs the workspace via |
| --- | --- | --- | --- |
| 1 Local | the browser page, offline | bundled Relate WASM on `store/sovctx.rl` | BroadcastChannel between tabs; `.sovws` files |
| 2 Local+ | tier 1 plus a Relate container for stores too big for WASM | Query API v2 on `127.0.0.1` (read-only, `RELATE_AUTH`) | same |
| 3 Mesh | tier 1 or 2 plus a relay | each peer's own store, checked by `storeDigest` | y-protocols over WebSocket relay and/or WebRTC |

- **Relay holds no meaning.** It forwards opaque update bytes per room and keeps a bounded log so a late peer can catch up.
  Updates are encrypted in the browser (WebCrypto AES-GCM); the room key lives in the URL fragment and never reaches the relay.
  The relay needs no Yjs, no store and no secrets, so it can run as a tiny container on a LAN or behind a TLS proxy.
- **Peers agree on the store, not by copying it.** On connect each peer sends `{storeDigest, engine, version}`. Same digest:
  receipts are comparable. Different digest: the workspace still syncs, receipts show "store differs", nothing is claimed as verified.
- **Same query path everywhere.** `execute(proto, cypher, params)` already abstracts WASM, HTTP Query API v2 and MCP; tier 2 is a
  new `proto` value, not a new code path. Bounded, parameterised, read-only statements only.
- **Docker.** `compose.yaml` gains profiles: `relate` (existing service, unchanged defaults) and `mesh` (relay, loopback by
  default). Neither starts without its profile. There is still no published Relate image; the owner builds `relate:1.6.0`.
- **Failure behaviour.** Relay down: edits continue locally and queue as updates. Relay back: state vectors exchange, nothing is lost.
  Tier 2 down: the page falls back to WASM and says so.

Verification needs a container runtime. This session's sandbox has the Docker client but no daemon, so compose files and the
relay are written but not run here; they are checked on a machine with a daemon (task 12).

## Labels, examples, templates and bindings are graph data
Today the page's questions, labels and examples are JavaScript constants (`DOM`, `GROUPS`, `SUBNAME`, `ICON` in
`explorer/wasm_template.html`). They move into the graph, so the explorer, the CLI, MCP and a model that generates UI all
read one source, and a label can be traced like any other fact.

| Graph term | Holds | Source file (one each, built into the store) |
| --- | --- | --- |
| `(:UiComponent {id, slot_field})` | a catalog component and its typed props | `ontology/ui-catalog.json` |
| `(:UiLabel {key, text, icon, tone})` | a named, translatable label with its icon | `ontology/ui-labels.json` |
| `(:UiExample {id, domain, question, why, statement})` | an example question and its bounded statement | `ontology/query-templates.json` and the `DOM` questions |
| `(:UiTemplate {id, tree})` | a component tree with slots, refs and bindings | `ontology/section-templates.json` |
| `(:UiBinding {id, expr, kind})` | one binding from a prop to data | inside the template tree |
| `(:UiState {scope, key, default})` | a `$state` slot (selection, range, sort, open) | catalog `state.persisted` / `derived` |

Relationships: `(:UiTemplate)-[:RENDERS]->(:UiComponent)`, `(:UiBinding)-[:BINDS]->(:UiState)`, `(:UiBinding)-[:READS]->(:UiExample)`,
`(:UiLabel)-[:LABELS]->(:UiComponent|:UiExample|node id)`, `(:UiTemplate)-[:REFERS_TO]->(any node)` for every `ref`.

**Binding grammar (closed, no script evaluation):** `$state.<scope>.<key>`, `$row.<column>`, `$param.<name>`, `$ref:<node id>`,
`$t:<label key>`. A tree that uses anything else fails `uiCheck`. A model can generate a tree; it is validated against the
catalog before it renders, and a binding to a missing state, label or ref shows a visible placeholder, not a blank.

**Buttons and icons.** Every action is an icon button with a visible or tooltip label and `aria-label` from its `UiLabel`;
icons come from one closed set, so an unknown icon key fails the check. Navigation, canvas toolbar, review actions and
inspector tabs are all built from `UiLabel` rows, not from strings in code.

**Dynamic examples.** An example's entity (a statute, a court, a date) is a `$param` or `$ref`, filled from the current
selection or the first row of the live store, so an example never names data the store does not hold.
