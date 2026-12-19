// The workspace: one Y.Doc per named workspace, holding what a person builds and decides.
//
//   cards    Y.Map<id, Y.Map>   a block on the canvas: kind, label, text, dom, x, y, locked, spec
//   links    Y.Map<key, Y.Map>  a connector, keyed `${a}|${b}|${t}` so the same link is never stored twice
//   groups   Y.Map<id, Y.Map>   a named set of card ids (ids is a plain array, replaced whole)
//   reviews  Y.Map<nodeId, Y.Map>  a disposition: verdict, reason, author, at, evidence[], receipt
//   meta     Y.Map              schema, title, created
//
// Practices (docs/WORKSPACE.md): one root map per item type; one nested Y.Map per item keyed by a stable id, so two
// people moving two cards never conflict; no Y.Array for items that reorder; every local write in one transaction
// with the LOCAL origin, so the UndoManager undoes only what this person did; remote and storage updates carry their
// own origin and are never undone here. Viewport and selection are per-person and live outside the doc.
import * as Y from 'yjs';
import { IndexeddbPersistence } from 'y-indexeddb';
import { encodeFile, decodeFile, readJsonWorkspace } from './format.js';

export const LOCAL = Symbol('local');
export const REMOTE = 'remote';
const ROOTS = ['cards', 'links', 'groups', 'reviews'];
const CARD_FIELDS = ['kind', 'label', 'text', 'dom', 'x', 'y', 'locked', 'spec', 'col', 'note', 'tone', 'collapsed', 'tpl', 'bind'];
// The repo's verdicts (src/sovctx/reason.py VERDICTS); a review with any other verdict is refused.
export const VERDICTS = ['confirmed', 'dismissed', 'needs-info'];
const LINK_FIELDS = ['a', 'b', 't', 'stale', 'col'];

const same = (a, b) => a === b || (typeof a === 'object' && a !== null && JSON.stringify(a) === JSON.stringify(b));
export const linkKey = (l) => `${l.a}|${l.b}|${l.t}`;

/** Writes `fields` of `value` into the nested map at `id`, creating it, and only where a field changed. */
function put(root, id, value, fields) {
  let m = root.get(id);
  if (!(m instanceof Y.Map)) {
    m = new Y.Map();
    root.set(id, m);
  }
  for (const f of fields) {
    const v = value[f];
    if (v === undefined) {
      if (m.has(f)) m.delete(f);
    } else if (!same(m.get(f), v)) m.set(f, v);
  }
}

/** Removes every id in `root` that `keep` does not have. */
function prune(root, keep) {
  for (const id of [...root.keys()]) if (!keep.has(id)) root.delete(id);
}

export function createWorkspace(doc = new Y.Doc()) {
  const roots = Object.fromEntries(ROOTS.map((r) => [r, doc.getMap(r)]));
  const meta = doc.getMap('meta');
  if (!meta.has('schema')) doc.transact(() => {
    meta.set('schema', 'sovws/1');
    meta.set('created', new Date().toISOString());
  }, REMOTE);
  const undo = new Y.UndoManager(ROOTS.map((r) => roots[r]), { trackedOrigins: new Set([LOCAL]), captureTimeout: 400 });

  /** The canvas state as plain objects, in the shape the canvas draws. */
  function read() {
    const cards = {};
    roots.cards.forEach((m, id) => {
      if (m instanceof Y.Map) cards[id] = { id, ...m.toJSON() };
    });
    const links = [];
    roots.links.forEach((m) => {
      if (m instanceof Y.Map) links.push(m.toJSON());
    });
    links.sort((x, y) => (linkKey(x) < linkKey(y) ? -1 : 1));
    const groups = [];
    roots.groups.forEach((m, id) => {
      if (m instanceof Y.Map) groups.push({ id, name: m.get('name') || id, ids: m.get('ids') || [], ...(m.get('locked') ? { locked: true } : {}) });
    });
    groups.sort((x, y) => (x.id < y.id ? -1 : 1));
    return { cards, links, groups };
  }

  /** Brings the doc to `state` in one undoable step, touching only what differs. */
  function write(state, origin = LOCAL) {
    doc.transact(() => {
      const cards = state.cards || {};
      prune(roots.cards, new Set(Object.keys(cards)));
      for (const [id, c] of Object.entries(cards)) put(roots.cards, id, c, CARD_FIELDS);
      const links = new Map((state.links || []).map((l) => [linkKey(l), l]));
      prune(roots.links, new Set(links.keys()));
      for (const [k, l] of links) put(roots.links, k, l, LINK_FIELDS);
      const groups = new Map((state.groups || []).map((g) => [g.id, g]));
      prune(roots.groups, new Set(groups.keys()));
      for (const [id, g] of groups) put(roots.groups, id, g, ['name', 'ids', 'locked']);
    }, origin);
  }

  /** Records a disposition for a node, with its evidence and a receipt that hashes both. */
  async function review(nodeId, { verdict, reason = '', author = 'you', evidence = [] }) {
    if (verdict && !VERDICTS.includes(verdict)) throw new Error('unknown verdict: ' + verdict);
    const at = new Date().toISOString();
    const body = canonical({ nodeId, verdict, reason, author, at, evidence });
    const receipt = await sha256(body);
    doc.transact(() => {
      if (!verdict) roots.reviews.delete(nodeId);
      else put(roots.reviews, nodeId, { verdict, reason, author, at, evidence, receipt }, ['verdict', 'reason', 'author', 'at', 'evidence', 'receipt']);
    }, LOCAL);
    return verdict ? { nodeId, verdict, reason, author, at, evidence, receipt } : null;
  }
  const reviews = () => {
    const out = {};
    roots.reviews.forEach((m, id) => {
      if (m instanceof Y.Map) out[id] = m.toJSON();
    });
    return out;
  };

  /** The readable summary written into a file's header: each card's id, kind and label, in a stable order. */
  const specOf = () => {
    const out = [];
    roots.cards.forEach((m, id) => {
      if (m instanceof Y.Map) out.push({ id, kind: m.get('kind') ?? null, label: m.get('label') ?? null });
    });
    return out.sort((a, b) => (a.id < b.id ? -1 : 1)).slice(0, 500);
  };

  return {
    doc,
    roots,
    meta,
    read,
    write,
    review,
    reviews,
    undo: () => undo.undo(),
    redo: () => undo.redo(),
    canUndo: () => undo.undoStack.length > 0,
    canRedo: () => undo.redoStack.length > 0,
    /** Starts a new undo step even if the last write was a moment ago (a click after a drag). */
    stop: () => undo.stopCapturing(),
    /** Calls `fn(origin)` after every change from anywhere: this person, another tab, a file, storage. */
    onChange(fn) {
      const h = (_e, tx) => fn(tx.origin === LOCAL ? 'local' : tx.origin instanceof IndexeddbPersistence ? 'storage' : String(tx.origin ?? 'remote'));
      doc.on('afterTransaction', h);
      return () => doc.off('afterTransaction', h);
    },
    size: () => ({ cards: roots.cards.size, links: roots.links.size, groups: roots.groups.size, reviews: roots.reviews.size }),
    exportFile: (title) =>
      encodeFile(doc, {
        title: title ?? meta.get('title') ?? 'workspace',
        counts: { cards: roots.cards.size, links: roots.links.size, groups: roots.groups.size, reviews: roots.reviews.size },
        spec: specOf(),
      }),
    /**
     * Opens an earlier JSON workspace (sovctx-workspace/0.1) into this one: its blocks become cards and each decision
     * whose receipt `verify` accepts becomes a review (the latest per node). An edited decision is named in `rejected`
     * and left out. One undo step.
     */
    async importJson(text, { verify } = {}) {
      const { title, cards, dispositions } = readJsonWorkspace(text);
      const ok = [];
      const rejected = [];
      for (const r of dispositions) (verify && (await verify(r)) ? ok : rejected).push(r);
      const latest = {};
      for (const r of ok) if (VERDICTS.includes(r.verdict) && (!latest[r.node] || r.at > latest[r.node].at)) latest[r.node] = r;
      const recs = [];
      for (const r of Object.values(latest)) {
        const rec = { verdict: r.verdict, reason: r.reason || '', author: r.author || 'local', at: r.at, evidence: [r.id] };
        recs.push([r.node, { ...rec, receipt: await sha256(canonical({ nodeId: r.node, ...rec })) }]);
      }
      let maxY = -Infinity;
      roots.cards.forEach((m) => {
        if (m instanceof Y.Map && !(m.get('x') === undefined)) maxY = Math.max(maxY, Number(m.get('y')) || 0);
      });
      const ys = Object.values(cards).map((c) => Number(c.y) || 0);
      const dy = maxY === -Infinity || !ys.length ? 0 : maxY + 160 - Math.min(...ys);
      doc.transact(() => {
        for (const [id, c0] of Object.entries(cards)) {
          const c = roots.cards.has(id) ? c0 : { ...c0, y: (Number(c0.y) || 0) + dy };
          // A block names its widget `type` and may carry a query; a card needs a kind, label and position.
          const q = c.query && c.query.cypher;
          const card = { ...c, kind: c.kind || 'node', label: c.type || c.label || 'Block', text: c.text || c.label || c.title || id, x: Number(c.x) || 0, y: Number(c.y) || 0 };
          if (q && !card.note) card.note = 'Query: ' + q;
          put(roots.cards, id, card, CARD_FIELDS);
        }
        for (const [id, rec] of recs) put(roots.reviews, id, rec, ['verdict', 'reason', 'author', 'at', 'evidence', 'receipt']);
      }, LOCAL);
      return { title, cards: Object.keys(cards).length, reviews: recs.length, rejected: rejected.map((r) => r.id || '?') };
    },
    /** Merges a .sovws file into this workspace (CRDT merge: nothing here is lost; the file's items are added). */
    importFile(bytes) {
      const { header, update } = decodeFile(bytes);
      Y.applyUpdate(doc, update, 'file');
      return header;
    },
  };
}

/**
 * Canonical JSON for receipts: keys sorted at every level, no spaces. A CRDT map does not keep key order, so a
 * receipt must not depend on it; Python's json.dumps(sort_keys=True, separators=(',', ':')) gives the same bytes.
 */
export function canonical(v) {
  if (Array.isArray(v)) return '[' + v.map(canonical).join(',') + ']';
  if (v && typeof v === 'object') return '{' + Object.keys(v).sort().map((k) => JSON.stringify(k) + ':' + canonical(v[k])).join(',') + '}';
  return JSON.stringify(v ?? null);
}

/** True when a review's receipt is the hash of its own fields (any runtime: browser, file, Python). */
export async function verifyReview(nodeId, r) {
  if (!r || !r.receipt) return false;
  const { verdict, reason = '', author = '', at, evidence = [] } = r;
  return r.receipt === (await sha256(canonical({ nodeId, verdict, reason, author, at, evidence })));
}

async function sha256(text) {
  try {
    const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return 'sha256:' + [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');
  } catch {
    return 'sha256:unavailable';
  }
}

/**
 * Opens a named workspace in this browser: IndexedDB keeps it across visits, and a BroadcastChannel keeps every open
 * tab of it in step. Either may be unavailable (a private window, a file:// page with storage blocked); the workspace
 * still works for this visit and `status` says what is missing.
 */
export async function openWorkspace(name, { storage = true, tabs = true } = {}) {
  const ws = createWorkspace();
  const status = { stored: false, tabs: false, name };
  if (storage) {
    try {
      const idb = new IndexeddbPersistence('sovws:' + name, ws.doc);
      await Promise.race([idb.whenSynced, new Promise((_, no) => setTimeout(() => no(new Error('timeout')), 3000))]);
      status.stored = true;
      ws.destroyStorage = () => idb.clearData();
    } catch {
      status.stored = false;
    }
  }
  if (tabs && typeof BroadcastChannel !== 'undefined') {
    try {
      const ch = new BroadcastChannel('sovws:' + name);
      ws.doc.on('update', (u, origin) => {
        if (origin !== 'tab') ch.postMessage(u);
      });
      ch.onmessage = (e) => Y.applyUpdate(ws.doc, new Uint8Array(e.data), 'tab');
      // Ask the other tabs for what they have that this one does not.
      ch.postMessage(Y.encodeStateAsUpdate(ws.doc));
      status.tabs = true;
    } catch {
      status.tabs = false;
    }
  }
  ws.status = status;
  return ws;
}

export { Y };
