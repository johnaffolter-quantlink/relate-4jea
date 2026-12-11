/* sovctx workspace document: layout, block queries, notes and dispositions that merge without conflicts.
 *
 * Pure (no DOM, no Relate), so it runs under Node (tests/test_workspace_doc.py) and is inlined into the explorer's
 * module script by sovctx.export (placeholder __WORKSPACE_DOC_JS__), like workspace.js.
 *
 * Why not a bigger CRDT library: the document is small and its shape is simple, so a per-field last-writer-wins map
 * with a Lamport stamp gives the same merge guarantees the design asks of Yjs (two people changing different fields
 * of one block keep both changes; merging in any order, or twice, gives the same document) with no new dependency.
 * The shape is the one in openspec/changes/workspace-journeys/design.md, so a Yjs adapter can replace this later
 * without changing callers: `blocks` is id -> fields, dispositions are append-only, graph facts are never copied in.
 *
 *   field stamp   [lamport, site]   greater wins; the site id breaks ties, so every replica picks the same winner
 *   removal       a field `_gone` set the same way, so a later edit can bring a block back (the later stamp wins)
 *   dispositions  a set keyed by receipt id (a content hash), so adding one twice is one entry
 */

const WS_SCHEMA = 'sovctx-workspace/0.1'
const GONE = '_gone'

function newDoc(site) {
  if (!site || typeof site !== 'string') throw new Error('A document needs a site id.')
  return { site, clock: 0, meta: {}, blocks: {}, dispositions: {}, past: [], future: [] }
}

const newer = (a, b) => !b || a[0] > b[0] || (a[0] === b[0] && a[1] > b[1])

function tick(doc, seen) { doc.clock = Math.max(doc.clock, seen || 0) + 1; return [doc.clock, doc.site] }

function put(doc, map, key, value) {
  const prev = map[key]
  map[key] = { v: value, t: tick(doc, prev && prev.t[0]) }
  return prev
}

/** Sets one field of one block. One call is one undo step; `fields` sets several together as one step. */
function setFields(doc, blockId, fields) {
  const b = (doc.blocks[blockId] = doc.blocks[blockId] || {})
  const undo = []
  for (const [k, v] of Object.entries(fields)) {
    if (k === GONE) continue
    undo.push([blockId, k, b[k] ? { ...b[k] } : null])
    put(doc, b, k, v)
  }
  put(doc, b, GONE, false)
  doc.past.push(undo); doc.future = []
  return doc
}

function removeBlock(doc, blockId) {
  const b = doc.blocks[blockId]
  if (!b) return doc
  doc.past.push([[blockId, GONE, b[GONE] ? { ...b[GONE] } : null]]); doc.future = []
  put(doc, b, GONE, true)
  return doc
}

function setMeta(doc, key, value) { put(doc, doc.meta, key, value); return doc }

/** A disposition is immutable: the receipt is the record, and its id is its hash. Superseding is a new receipt. */
function addDisposition(doc, receipt) {
  if (!receipt || !receipt.id || !receipt.hash) throw new Error('A disposition needs a receipt with an id and a hash.')
  doc.dispositions[receipt.id] = receipt
  return doc
}

/** Restores the field values a step replaced, as new writes, so a merged replica sees the undo like any other edit. */
function revert(doc, step) {
  const redo = []
  for (const [blockId, k, prev] of step) {
    const b = (doc.blocks[blockId] = doc.blocks[blockId] || {})
    redo.push([blockId, k, b[k] ? { ...b[k] } : null])
    if (prev) put(doc, b, k, prev.v)
    else put(doc, b, k, k === GONE ? true : null)
  }
  return redo
}
function undo(doc) { const s = doc.past.pop(); if (!s) return false; doc.future.push(revert(doc, s)); return true }
function redo(doc) { const s = doc.future.pop(); if (!s) return false; doc.past.push(revert(doc, s)); return true }

/** Merges `b` into `a` and returns `a`. Commutative, associative and idempotent; undo history stays local. */
function merge(a, b) {
  const take = (into, from) => { for (const k of Object.keys(from)) if (newer(from[k].t, into[k] && into[k].t)) into[k] = { v: from[k].v, t: [...from[k].t] } }
  take(a.meta, b.meta)
  for (const id of Object.keys(b.blocks)) take((a.blocks[id] = a.blocks[id] || {}), b.blocks[id])
  for (const id of Object.keys(b.dispositions)) if (!a.dispositions[id]) a.dispositions[id] = b.dispositions[id]
  a.clock = Math.max(a.clock, b.clock)
  return a
}

/** The wire form: everything that merges, nothing local (no undo stacks). */
function encode(doc) { return { schema: WS_SCHEMA, site: doc.site, clock: doc.clock, meta: doc.meta, blocks: doc.blocks, dispositions: doc.dispositions } }
function decode(data, site) {
  if (!data || data.schema !== WS_SCHEMA) throw new Error('Not a sovctx workspace (schema ' + (data && data.schema) + ').')
  const d = newDoc(site || data.site || 'import')
  d.clock = Number(data.clock) || 0
  d.meta = data.meta || {}; d.blocks = data.blocks || {}; d.dispositions = data.dispositions || {}
  return d
}

const val = (b, k) => (b[k] ? b[k].v : undefined)

/** The readable projection: live blocks in z order, each as a plain object, ready for the ui-catalog renderer. */
function projectSpec(doc) {
  return Object.keys(doc.blocks)
    .filter((id) => !val(doc.blocks[id], GONE))
    .map((id) => {
      const o = { id }
      for (const k of Object.keys(doc.blocks[id])) if (k !== GONE) o[k] = val(doc.blocks[id], k)
      return o
    })
    .sort((x, y) => (Number(x.z) || 0) - (Number(y.z) || 0) || (x.id < y.id ? -1 : 1))
}

/** Each block's statement must be a bounded, parameterised read: LIMIT present, no string-built parameters, no writes. */
function blockQueryProblems(blocks) {
  const out = []
  for (const b of blocks) {
    const q = b.query && b.query.cypher
    if (!q) continue
    if (/\b(CREATE|MERGE|DELETE|SET|REMOVE|DROP|DETACH)\b/i.test(q)) out.push(b.id + ': a block query must only read')
    if (!/\bLIMIT\s+(\$\w+|\d+)/i.test(q)) out.push(b.id + ': a block query needs a LIMIT')
  }
  return out
}

/** The `.sovws` file: the readable spec beside the lossless state, so a person can read it and a program can merge it. */
function exportSovws(doc, o) {
  o = o || {}
  return JSON.stringify({ ...encode(doc), storeDigest: o.storeDigest || null, spec: projectSpec(doc), exportedAt: o.at || null }, null, 1)
}

/**
 * Reads a `.sovws` file. `verify` (workspace.js verifyReceipt) is run on every disposition; an edited one is dropped and
 * named in `rejected`, never merged. A store digest that differs is reported in `warnings` and does not block.
 */
async function importSovws(text, o) {
  o = o || {}
  let data
  try { data = JSON.parse(text) } catch (e) { throw new Error('This file is not JSON.') }
  const doc = decode(data, o.site)
  const rejected = []
  if (o.verify) {
    for (const id of Object.keys(doc.dispositions)) {
      if (!(await o.verify(doc.dispositions[id]))) { rejected.push(id); delete doc.dispositions[id] }
    }
  }
  const warnings = []
  if (o.storeDigest && data.storeDigest && o.storeDigest !== data.storeDigest) warnings.push('This workspace was made on a different store; its saved results may differ.')
  const projected = JSON.stringify(data.spec || null)
  if (data.spec && projected !== JSON.stringify(projectSpec(doc))) warnings.push('The readable spec and the saved state disagree; the saved state was used.')
  const problems = blockQueryProblems(projectSpec(doc))
  return { doc, rejected, warnings, problems }
}

/**
 * Keeps replicas of one document in step through a channel with postMessage and onmessage (a BroadcastChannel between
 * tabs, a WebSocket wrapper, a test double). It sends the whole encoded state, which is small, and merges what arrives.
 * `changed` is called after a merge that altered the document, so the page repaints once.
 */
function attachChannel(doc, channel, changed) {
  const sig = () => JSON.stringify([doc.meta, doc.blocks, Object.keys(doc.dispositions).sort()])
  channel.onmessage = (ev) => {
    const before = sig()
    try { merge(doc, decode(ev.data, 'peer')) } catch (e) { return }
    if (sig() !== before && changed) changed(doc)
  }
  const send = () => channel.postMessage(encode(doc))
  send()
  return { send, close: () => { channel.onmessage = null } }
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { WS_SCHEMA, newDoc, setFields, removeBlock, setMeta, addDisposition, undo, redo, merge, encode, decode, projectSpec, blockQueryProblems, exportSovws, importSovws, attachChannel }
}
