// Writes tests/fixtures/workspace-v0.json: an earlier JSON workspace (sovctx-workspace/0.1) with one live block, one
// removed block, one good decision and one edited after it was signed. Run: node explorer/test/make_json_fixture.cjs
const D = require(__dirname + "/../.." + '/explorer/workspace_doc.js');
const W = require(__dirname + "/../.." + '/explorer/workspace.js');
(async () => {
  const doc = D.newDoc('site-a');
  D.setMeta(doc, 'title', 'brief check');
  D.setFields(doc, 'b1', { type: 'Table', label: 'Flagged decisions', x: 16, y: 24, query: { cypher: 'MATCH (d:Decision) RETURN d LIMIT 10' } });
  D.setFields(doc, 'b2', { type: 'Text', text: 'gone' });
  D.removeBlock(doc, 'b2');
  const good = await W.makeReceipt({ node: 'opinion:cap:1', verdict: 'confirmed', reason: 'amended after', evidence: { rests_on: 1 } });
  const bad = { ...(await W.makeReceipt({ node: 'opinion:cap:2', verdict: 'dismissed', reason: 'fine' })), reason: 'edited later' };
  D.addDisposition(doc, good); D.addDisposition(doc, bad);
  require("fs").writeFileSync(__dirname + "/../../tests/fixtures/workspace-v0.json", D.exportSovws(doc, { at: "2026-12-19T00:00:00Z" }) + "\n");
})();
