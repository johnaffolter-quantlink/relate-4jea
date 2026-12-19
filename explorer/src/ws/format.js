// The .sovws file: a workspace any runtime can open (browser yjs, Python pycrdt, Rust yrs).
//
//   line 1   SOVWS/1
//   line 2   one JSON header: {schema, encoding, title, created, counts}
//   rest     the Yjs document state, update format v1 (Y.encodeStateAsUpdate; pycrdt Doc.get_update; yrs encode_v1)
//
// v1, not v2, because every Yjs port reads v1. Two files of the same workspace merge without loss, in any order.
import * as Y from 'yjs';

const MAGIC = 'SOVWS/1\n';
const enc = new TextEncoder();
const dec = new TextDecoder();

export function encodeFile(doc, { title = 'workspace', counts = {}, spec } = {}) {
  const header = { schema: 'sovws/1', encoding: 'yjs-update-v1', title, created: new Date().toISOString(), counts };
  // The readable part: what a person sees when they open the file in an editor. The state below is what merges.
  if (spec) header.spec = spec;
  const head = enc.encode(MAGIC + JSON.stringify(header) + '\n');
  const update = Y.encodeStateAsUpdate(doc);
  const out = new Uint8Array(head.length + update.length);
  out.set(head, 0);
  out.set(update, head.length);
  return out;
}

export function decodeFile(bytes) {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const magic = enc.encode(MAGIC);
  for (let i = 0; i < magic.length; i++) if (b[i] !== magic[i]) throw new Error('Not a sovctx workspace file (.sovws).');
  const nl = b.indexOf(10, magic.length);
  if (nl < 0) throw new Error('The workspace file has no header.');
  const header = JSON.parse(dec.decode(b.subarray(magic.length, nl)));
  if (header.schema !== 'sovws/1') throw new Error(`Unknown workspace schema ${header.schema}.`);
  if (header.encoding !== 'yjs-update-v1') throw new Error(`Unknown workspace encoding ${header.encoding}.`);
  return { header, update: b.subarray(nl + 1) };
}

// The earlier JSON workspace (schema sovctx-workspace/0.1, explorer/workspace_doc.js): per-field {v, t} stamps, a
// `_gone` field for removed blocks, and decisions keyed by receipt id. It is read, never written: opening one turns it
// into this document, so there is one format on disk.
export const JSON_SCHEMA = 'sovctx-workspace/0.1';

export function isJsonWorkspace(text) {
  try {
    const d = JSON.parse(text);
    return !!d && d.schema === JSON_SCHEMA;
  } catch (e) {
    return false;
  }
}

/** Plain cards and decisions from a JSON workspace; nothing is verified here (that needs the receipt check). */
export function readJsonWorkspace(text) {
  const d = JSON.parse(text);
  if (!d || d.schema !== JSON_SCHEMA) throw new Error(`Not a ${JSON_SCHEMA} file.`);
  const cards = {};
  for (const [id, fields] of Object.entries(d.blocks || {})) {
    const o = {};
    for (const [k, f] of Object.entries(fields || {})) if (f && typeof f === 'object' && 'v' in f) o[k] = f.v;
    if (o._gone) continue;
    delete o._gone;
    cards[id] = o;
  }
  return { title: (d.meta && d.meta.title && d.meta.title.v) || 'workspace', cards, dispositions: Object.values(d.dispositions || {}) };
}
