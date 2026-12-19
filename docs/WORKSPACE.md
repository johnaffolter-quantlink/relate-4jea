# The workspace

What a person builds on the canvas (cards, links, groups) and what they decide in Review (verdicts with evidence)
is one Yjs document: the workspace. The browser keeps it in IndexedDB and in step across open tabs. On disk it is a
`.sovws` file that the browser, Python and Rust read and write. The Relate store (`store/sovctx.rl`) is never
changed by it.

## Items

One root map per item type. Inside each root, one `Y.Map` per item, keyed by a stable id.

| Root | Key | Fields |
|---|---|---|
| `cards` | graph node id (`statute:…`, `opinion:…`), `ans:…` for answer cards, `note:…` for notes | `kind`, `label`, `text`, `dom`, `x`, `y`, `locked`, `spec`, `col`, `note` |
| `links` | `a \0 b \0 t` | `a`, `b`, `t` (relationship type, or `NOTE`), `stale`, `col` |
| `groups` | random id | `name`, `ids`, `locked` |
| `reviews` | graph node id | `verdict`, `reason`, `author`, `at`, `evidence`, `receipt` |
| `meta` | | `schema: sovws/1`, `title` |

## The file

```
SOVWS/1
{"schema":"sovws/1","encoding":"yjs-update-v1","title":"…","created":"…","counts":{…},"spec":[{"id":…,"kind":…,"label":…}]}
<Yjs document state, update format v1>
```

Opening a file **merges** it: both sides keep their items, and the same item edited on both sides settles the same
way everywhere. Update format v1, not v2, because every Yjs port reads v1.

`spec` is the readable part: each card's id, kind and label, for a person opening the file in an editor. The Yjs state
after the header is what merges. An earlier JSON workspace (`schema: sovctx-workspace/0.1`, `explorer/workspace_doc.js`)
still opens, in the browser and with `sovctx ws`: its blocks become cards and each decision whose receipt checks out
becomes a review. A decision edited after it was signed is left out and named. Files are always written as `SOVWS/1`.

## Practices

- **A map per item, never an array of items.** Concurrent moves of two cards then touch two different maps and
  both survive. An array would make the second insert shift the first.
- **Stable ids.** Graph items use their graph id, so the same statute added by two people is one card. Other items
  use a random id (time + random), never a counter, which collides after a reload or across tabs.
- **Write the diff, in one transaction.** `write()` sets only fields that changed and deletes only items that went
  away. A write that changes nothing sends nothing.
- **Every transaction has an origin.** This person's writes carry `LOCAL`; the undo manager tracks only `LOCAL`, so
  undo never reverts what another tab, a file or an agent did. A new undo step starts at each action (`stop()`).
- **Per-person state stays out.** The viewport, the theme and the selection are not in the document.
- **Receipts are hashed over canonical JSON** (keys sorted at every level, no spaces). A CRDT map does not keep key
  order, and JavaScript writes `1` where Python reads `1.0`; canonical JSON with integral floats written as integers
  gives the same bytes in both runtimes.
- **Reads are bounded and parameterized.** The palette's graph search waits for a pause in typing and runs one query
  with `LIMIT 8`. Pointer movement and selection changes never query the store.

## The same operations in each runtime

| Operation | Browser (`yjs`, `explorer/src/ws/`) | Python (`pycrdt`, `sovctx.workspace`) | Rust (`yrs`, not used here yet) |
|---|---|---|---|
| New document | `new Y.Doc()` | `Doc()` | `Doc::new()` |
| Root map | `doc.getMap('cards')` | `doc.get('cards', type=Map)` | `doc.get_or_insert_map("cards")` |
| Change with an origin | `doc.transact(fn, LOCAL)` | `with doc.transaction(origin='python'):` | `doc.transact_mut_with("rust")` |
| Encode the state | `Y.encodeStateAsUpdate(doc)` | `doc.get_update()` | `txn.encode_state_as_update_v1(&StateVector::default())` |
| Apply a file or peer update | `Y.applyUpdate(doc, u, 'file')` | `doc.apply_update(u)` | `txn.apply_update(Update::decode_v1(&u)?)` |
| Undo own changes | `new Y.UndoManager(roots, {trackedOrigins: new Set([LOCAL])})` | `um = UndoManager(scopes=[...roots]); um.include_origin('python')` | `UndoManager::with_scope_and_options(…)` + `include_origin` |

## From Python

```bash
pip install 'sovctx[workspace]'
sovctx ws ls      canvas.sovws                        # cards and reviews as JSON
sovctx ws add     canvas.sovws note:check "Check the 2023 amendment against the decision date"
sovctx ws review  canvas.sovws opinion:cap:12565508 confirmed --reason "amended after the decision"
sovctx ws verify  canvas.sovws                        # recompute every receipt
sovctx ws merge   canvas.sovws other.sovws            # merge another copy in
```

```python
from sovctx.workspace import Workspace
ws = Workspace.load("canvas.sovws")
ws.add_card("note:agent", text="Found 3 more decisions on this statute")
ws.save("canvas.sovws")
```

Open the result on the canvas with More → *Open or merge a file*.

## Checks

- `node --test explorer/test/*.test.mjs`: round trip, merge, scoped undo, file refusal, receipts.
- `pytest tests/test_workspace.py`: Python reads the browser's file and verifies its receipt, two agents merge, and
  the browser code reads what Python wrote. `node explorer/test/make_fixture.mjs` rewrites the fixture.
