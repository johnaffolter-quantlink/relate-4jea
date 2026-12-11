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

export function encodeFile(doc, { title = 'workspace', counts = {} } = {}) {
  const header = { schema: 'sovws/1', encoding: 'yjs-update-v1', title, created: new Date().toISOString(), counts };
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
