// node --test explorer/test: the workspace store and its file format, with no browser.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as Y from 'yjs';
import { createWorkspace } from '../src/ws/workspace.js';
import { decodeFile } from '../src/ws/format.js';

const card = (id, x = 0, y = 0) => ({ id, kind: 'node', label: 'Statute', text: id, dom: 'law', x, y });
const state = (...cards) => ({ cards: Object.fromEntries(cards.map((c) => [c.id, c])), links: [], groups: [] });

test('writes and reads back the canvas, only touching what changed', () => {
  const ws = createWorkspace();
  ws.write({ ...state(card('a'), card('b', 200)), links: [{ a: 'a', b: 'b', t: 'RESTS_ON', stale: true }], groups: [{ id: 'g1', name: 'G', ids: ['a', 'b'] }] });
  const s = ws.read();
  assert.deepEqual(Object.keys(s.cards).sort(), ['a', 'b']);
  assert.equal(s.links.length, 1);
  assert.equal(s.groups[0].name, 'G');
  let changes = 0;
  ws.doc.on('update', () => changes++);
  ws.write(s); // nothing differs
  assert.equal(changes, 0);
});

test('a link is stored once however often it is written', () => {
  const ws = createWorkspace();
  const l = { a: 'a', b: 'b', t: 'RESTS_ON' };
  ws.write({ ...state(card('a'), card('b')), links: [l, { ...l }] });
  assert.equal(ws.read().links.length, 1);
});

test('undo reverts only this person’s writes, never another tab’s', () => {
  const ws = createWorkspace();
  ws.write(state(card('a')));
  ws.stop();
  Y.applyUpdate(ws.doc, (() => {
    const other = createWorkspace();
    Y.applyUpdate(other.doc, Y.encodeStateAsUpdate(ws.doc));
    other.write({ ...other.read(), cards: { ...other.read().cards, z: card('z', 500) } });
    return Y.encodeStateAsUpdate(other.doc);
  })(), 'tab');
  ws.write({ ...ws.read(), cards: { ...ws.read().cards, b: card('b', 200) } });
  assert.deepEqual(Object.keys(ws.read().cards).sort(), ['a', 'b', 'z']);
  ws.undo();
  assert.deepEqual(Object.keys(ws.read().cards).sort(), ['a', 'z']);
  ws.redo();
  assert.deepEqual(Object.keys(ws.read().cards).sort(), ['a', 'b', 'z']);
});

test('two people moving two different cards both keep their move', () => {
  const one = createWorkspace();
  one.write(state(card('a'), card('b')));
  const two = createWorkspace();
  Y.applyUpdate(two.doc, Y.encodeStateAsUpdate(one.doc));
  const s1 = one.read();
  s1.cards.a.x = 100;
  one.write(s1);
  const s2 = two.read();
  s2.cards.b.y = 300;
  two.write(s2);
  Y.applyUpdate(one.doc, Y.encodeStateAsUpdate(two.doc));
  Y.applyUpdate(two.doc, Y.encodeStateAsUpdate(one.doc));
  assert.deepEqual(one.read(), two.read());
  assert.equal(one.read().cards.a.x, 100);
  assert.equal(one.read().cards.b.y, 300);
});

test('a .sovws file round-trips and merges into another workspace', () => {
  const ws = createWorkspace();
  ws.write(state(card('a'), card('b')));
  const bytes = ws.exportFile('Law review');
  const { header } = decodeFile(bytes);
  assert.equal(header.schema, 'sovws/1');
  assert.equal(header.encoding, 'yjs-update-v1');
  assert.equal(header.counts.cards, 2);
  const other = createWorkspace();
  other.write(state(card('c')));
  other.importFile(bytes);
  assert.deepEqual(Object.keys(other.read().cards).sort(), ['a', 'b', 'c']);
  assert.throws(() => decodeFile(new TextEncoder().encode('{"not":"a workspace"}')), /Not a sovctx workspace/);
});

test('a disposition keeps its evidence and a receipt over both', async () => {
  const ws = createWorkspace();
  const r = await ws.review('opinion:1', { verdict: 'confirmed', reason: 'checked the amendment', evidence: ['statute:x', 'event:y'] });
  assert.match(r.receipt, /^sha256:[0-9a-f]{64}$/);
  assert.deepEqual(ws.reviews()['opinion:1'].evidence, ['statute:x', 'event:y']);
  ws.undo();
  assert.equal(ws.reviews()['opinion:1'], undefined);
});
