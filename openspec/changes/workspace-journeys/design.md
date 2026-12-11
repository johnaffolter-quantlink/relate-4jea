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
