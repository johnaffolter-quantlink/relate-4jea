// Writes tests/fixtures/canvas.sovws with the browser workspace code, so Python tests read what the browser writes.
// node explorer/test/make_fixture.mjs
import { writeFileSync } from 'node:fs';
import { createWorkspace, Y } from '../src/ws/workspace.js';

const ws = createWorkspace(new Y.Doc());
ws.write({
  cards: {
    'statute:C.R.S. § 5-12-102': { kind: 'node', label: 'Statute', text: 'C.R.S. § 5-12-102', dom: 'law', x: 0, y: 0, locked: true },
    'opinion:cap:12565508': { kind: 'node', label: 'Opinion', text: 'Beren v. Goodyear', dom: 'law', x: 260, y: 0 },
  },
  links: [{ a: 'opinion:cap:12565508', b: 'statute:C.R.S. § 5-12-102', t: 'RESTS_ON', stale: true }],
  groups: [{ id: 'g1', name: 'Colorado interest', ids: ['statute:C.R.S. § 5-12-102', 'opinion:cap:12565508'] }],
});
await ws.review('opinion:cap:12565508', { verdict: 'confirmed', reason: 'amended after the decision', author: 'browser', evidence: [{ rests_on: 1, stale_up: 1 }] });
writeFileSync(new URL('../../tests/fixtures/canvas.sovws', import.meta.url), ws.exportFile('fixture'));
console.log('wrote tests/fixtures/canvas.sovws', JSON.stringify(ws.size()));
