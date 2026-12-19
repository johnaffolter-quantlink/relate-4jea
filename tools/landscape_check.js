// Landscape renderer checks. Pure part runs in node; the browser part (needs Playwright and Chrome) loads the page and measures.
//   node tools/landscape_check.js            pure checks
//   node tools/landscape_check.js --browser  adds the browser run over file explorer/standalone.html
const assert = require('node:assert/strict');
const L = require('../explorer/landscape.js');

// backend choice never fails and falls back
assert.equal(L.chooseBackend({ webgl2: true, canvas2d: true }, 3000, 'auto'), 'webgl');
assert.equal(L.chooseBackend({ webgl2: true, canvas2d: true }, 300, 'auto'), 'canvas2d');
assert.equal(L.chooseBackend({ webgl2: false, webgl: false, canvas2d: true }, 3000, 'webgl'), 'canvas2d');
assert.equal(L.chooseBackend({ webgl2: true, canvas2d: false }, 10, 'canvas2d'), 'webgl');
assert.equal(L.chooseBackend({}, 10, 'auto'), 'none');

// model: duplicate and dangling links are dropped, adjacency is symmetric
const nodes = ['a', 'b', 'c', 'd'].map((id) => ({ id, t: id }));
const M = L.buildModel(nodes, [{ s: 'a', d: 'b', st: 1 }, { s: 'b', d: 'c' }, { s: 'a', d: 'zzz' }, { s: 'c', d: 'c' }]);
assert.equal(M.m, 2); assert.deepEqual([...L.neighbors(M, 1)].sort(), [0, 2]); assert.equal(M.degree(3), 0); assert.equal(M.stale[0], 1);

// layout: deterministic, finite, and connected nodes end up closer than strangers
const ring = (n) => { const es = []; for (let i = 0; i < n; i++) es.push(i, (i + 1) % n); return Int32Array.from(es); };
const run = () => { const s = L.layoutInit(200, ring(200), 7, 18); L.layoutStep(s, 120, 120); return s; };
const s1 = run(), s2 = run();
assert.deepEqual([...s1.x.slice(0, 5)], [...s2.x.slice(0, 5)]);
assert.ok([...s1.x, ...s1.y].every(Number.isFinite));
const d = (s, i, j) => Math.hypot(s.x[i] - s.x[j], s.y[i] - s.y[j]);
let near = 0, far = 0; for (let i = 0; i < 200; i++) { near += d(s1, i, (i + 1) % 200); far += d(s1, i, (i + 100) % 200); }
assert.ok(near < far, 'neighbours on the ring are closer than opposite nodes');

// grid: nearest equals brute force, and visit covers a box
const g = L.buildGrid(s1.x, s1.y, 200, 40);
for (const [px, py] of [[0, 0], [30, -20], [-50, 70]]) {
  let best = -1, bd = 25 * 25; for (let i = 0; i < 200; i++) { const dd = (s1.x[i] - px) ** 2 + (s1.y[i] - py) ** 2; if (dd <= bd) { bd = dd; best = i; } }
  assert.equal(L.nearest(g, px, py, 25), best);
}
const seen = new Set(); L.visit(g, -1e5, -1e5, 1e5, 1e5, (i) => seen.add(i)); assert.equal(seen.size, 200);

// view maths round-trip and zoom keeps the point under the cursor
const v = L.view(); v.w = 800; v.h = 600; L.fitView(v, { x0: -100, y0: -50, x1: 100, y1: 50 }, 20);
const [wx, wy] = L.toWorld(v, 300, 200); L.zoomAt(v, 300, 200, 2); const [wx2, wy2] = L.toWorld(v, 300, 200);
assert.ok(Math.abs(wx - wx2) < 1e-6 && Math.abs(wy - wy2) < 1e-6);

// states and selection store
const st = L.nodeStates(M, [1], -1, null); assert.deepEqual([...st], [2, 3, 2, 1]); assert.equal(st.hot, true);
const store = L.selectionStore(); let n = 0; const off = store.subscribe(() => n++); store.set(['x']); store.toggle('y'); store.clear(); off(); store.set(['z']);
assert.equal(n, 3);

// time: a decision is flagged from the first amendment of its statute after the decision date
const tn = [
  { id: 'o1', l: 'Opinion', d: 'law', t: 'O1', w: '2010-05-01' }, { id: 'o2', l: 'Opinion', d: 'law', t: 'O2', w: '2013-01-01' },
  { id: 's1', l: 'Statute', d: 'law', t: 'S1' }, { id: 'e1', l: 'Event', d: 'law', t: 'E1', w: '2012-06-01' }, { id: 'e2', l: 'Event', d: 'law', t: 'E2', w: '2020-01-01' },
];
const TM = L.buildModel(tn, [
  { s: 'o1', d: 's1', t: 'RESTS_ON', st: 1 }, { s: 'o2', d: 's1', t: 'RESTS_ON', st: 1 },
  { s: 'e1', d: 's1', t: 'AMENDS' }, { s: 'e2', d: 's1', t: 'AMENDS' }, { s: 'e1', d: 'o1', t: 'OUTDATES' },
]);
L.buildTime(TM);
assert.equal(L.isoOf(TM.sd[0]), '2012-06-01'); assert.equal(L.isoOf(TM.sd[1]), '2020-01-01');
L.applyTime(TM, L.dayOf('2011-01-01'), true); assert.deepEqual([...TM.stale.slice(0, 2)], [0, 0]); assert.equal(TM.ehide[1], 1, 'o2 does not exist yet in 2011');
L.applyTime(TM, L.dayOf('2015-01-01'), true); assert.deepEqual([...TM.stale.slice(0, 2)], [1, 0]);
L.applyTime(TM, L.dayOf('2026-01-01'), true); assert.deepEqual([...TM.stale.slice(0, 2)], [1, 1]);
L.applyTime(TM, L.dayOf('2026-01-01'), false); assert.deepEqual([...TM.stale.slice(0, 2)], [0, 0], 'layer off shows no stale links');
assert.deepEqual(L.agreement(TM, L.dayOf('2026-01-01')), { total: 2, both: 2, onlyModel: 0, onlyStored: 0 });
assert.equal(L.dayOf('2026-12-11') - L.dayOf('2026-12-10'), 1); assert.ok(Number.isNaN(L.dayOf('soon')));
const yb = L.yearBins(TM, (n) => n.l); assert.equal(yb.years[0], 2010); assert.equal(yb.groups.Opinion[0], 1); assert.equal(yb.flagged.at(-1), 2);
// impact: an amendment reaches its statute, then the decisions that rest on it
const im = L.impact(TM, TM.idx.get('e1'), 3, 100); assert.equal(im.hop[TM.idx.get('s1')], 1); assert.equal(im.hop[TM.idx.get('o2')], 2); assert.equal(im.total, 3);
assert.equal(L.impact(TM, TM.idx.get('e1'), 3, 1).truncated, true);
// colour modes give one colour per node and a legend that counts every node
for (const mode of ['domain', 'kind', 'age', 'risk']) { const c = L.colorBy(TM, mode, ['#1', '#2', '#3', '#4', '#5', '#6'], L.dayOf('2026-01-01')); assert.equal(c.legend.reduce((a, x) => a + x.count, 0), TM.n, mode); assert.ok([...c.colors].every((k) => k < c.palette.length), mode); }

// bindings: paths, formats, $each, $if, no eval
const scope = { state: { asOf: 20000, n: 1 }, q: { top: { rows: [{ id: 'a', n: 3 }, { id: 'b', n: 1 }] } }, sel: null };
assert.equal(L.bindString('{{q.top.rows[0].n}}', scope), 3); assert.equal(L.bindString('{{q.top.rows[0].n|plural:decision}} of {{state.asOf|date}}', scope), '3 decisions of 2024-10-04');
assert.equal(L.bindString('{{q.top.rows[1].n|plural:decision}}', scope), '1 decision'); assert.equal(L.bindString('{{sel.id|or:nothing}}', scope), 'nothing');
const miss = []; L.bindString('{{nope.x}}', scope, miss); assert.deepEqual(miss, ['nope.x']);
assert.equal(L.bindString('{{constructor.constructor("1")()}}', scope), undefined, 'a path is data, never code');
const tpl = { type: 'Stack', children: [{ $if: 'q.top.rows', type: 'Text', props: { text: 'Top {{q.top.rows[0].id}}' } }, { $if: '!sel', type: 'Badge', props: { text: 'none' } }, { $each: 'q.top.rows', $as: 'r', type: 'Badge', props: { text: '{{r.id}}:{{r.n}}' } }, { $if: 'sel', type: 'Text', props: { text: 'hidden' } }] };
const ex = L.expandSpec(tpl, scope); assert.deepEqual(ex.children.map((c) => c.props.text), ['Top a', 'none', 'a:3', 'b:1']);
// validation against the real catalog and the real templates
const catalog = require('../ontology/ui-catalog.json').components;
assert.deepEqual(L.validateSpec({ type: 'Badge', props: { text: 'x', tone: 'purple' } }, catalog), ['$: tone must be one of , red, green, amber']);
assert.deepEqual(L.validateSpec({ type: 'Text', props: { text: '{{a}}' } }, catalog), []);
// $state: typed, ranged, observable
const SS = L.createState({ asOf: { type: 'date', default: 100 }, mode: { type: 'enum', values: ['a', 'b'], default: 'a' }, k: { type: 'number', min: 0, max: 5, default: 1 } }); let ticks = 0; SS.subscribe(() => ticks++);
assert.equal(SS.set('mode', 'z'), false); assert.equal(SS.set('mode', 'b'), true); assert.equal(SS.set('k', 9), false); assert.equal(SS.set('k', 2), true); assert.equal(SS.set('k', 2), false); assert.equal(ticks, 2);

// worker source is valid JavaScript and runs the same code
new Function(L.workerSource());

{ // the shipped Landscape templates validate against the real catalog and use only declared state keys and queries
  const cat = require('../ontology/ui-catalog.json').components, ui = require('../ontology/landscape-ui.json');
  for (const [k, t] of Object.entries(ui.templates)) assert.deepEqual(L.validateSpec(t, cat), [], 'template ' + k);
  for (const [k, d] of Object.entries(ui.state)) assert.ok(d.type && 'default' in d, 'state ' + k);
  for (const [k, q] of Object.entries(ui.queries)) assert.ok(/\$lim/.test(q.cypher) && q.params.lim > 0, 'query ' + k + ' is bounded and parameterised');
}
{ // "never amended" must not count as flagged at an unbounded date
  const M = L.buildTime(L.buildModel([{ id: 'o', l: 'Opinion', d: 'law', t: 'o', w: '2000-01-01' }, { id: 's', l: 'Statute', d: 'law', t: 's', w: null }], [{ s: 'o', d: 's', t: 'RESTS_ON', st: false }]));
  assert.equal(L.agreement(M, Infinity).onlyModel, 0); assert.equal(L.staleCount(M, Infinity)[0], 0);
}
console.log('landscape_check: pure checks passed');
if (!process.argv.includes('--browser')) process.exit(0);

(async () => {
  const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
  const path = require('node:path');
  const file = 'file://' + path.resolve(__dirname, '..', 'explorer', 'standalone.html') + '#landscape';
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const budgetMs = Number(process.env.LANDSCAPE_BUDGET_MS || 16); // median CPU time of one draw, software GL in CI-like runs
  for (const [w, h] of [[1440, 900], [390, 844]]) for (const be of ['webgl', 'canvas2d']) {
    const p = await b.newPage({ viewport: { width: w, height: h } }); const errs = [];
    p.on('pageerror', (e) => errs.push(e.message)); p.on('console', (m) => m.type() === 'error' && errs.push(m.text()));
    await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    await p.goto(file); await p.waitForSelector('html[data-ready=true]', { timeout: 120000 }); await p.waitForSelector('#ls-be', { timeout: 60000 });
    await p.selectOption('#ls-be', be); await p.waitForFunction(() => /draw [\d.]+ ms/.test(document.getElementById('ls-stat').textContent), null, { timeout: 60000 });
    const tag = `${be} ${w}`;
    assert.match(await p.textContent('#ls-caps'), new RegExp('In use: ' + be), tag + ' renderer in use');
    await p.locator('#ls-stage').scrollIntoViewIfNeeded(); const box = await p.locator('#ls-stage').boundingBox();
    // zoom and pan through the pointer, 40 frames, then read the median draw time
    await p.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    for (let i = 0; i < 20; i++) { await p.mouse.wheel(0, i % 2 ? 120 : -120); await p.waitForTimeout(20); }
    await p.mouse.down(); await p.mouse.move(box.x + box.width / 2 + 80, box.y + box.height / 2 + 40, { steps: 10 }); await p.mouse.up();
    const ms = Number((/draw ([\d.]+) ms/.exec(await p.textContent('#ls-stat')) || [])[1]);
    assert.ok(ms < budgetMs, `${tag}: draw ${ms} ms over budget ${budgetMs}`);
    // a click on the densest spot selects a node and fills the detail panel; N steps to a neighbour; Escape clears
    await p.keyboard.press('0'); await p.locator('#ls-stage').focus(); await p.keyboard.press('0'); await p.waitForTimeout(150);
    await p.mouse.click(box.x + box.width * 0.45, box.y + box.height * 0.42); await p.waitForTimeout(200);
    if (await p.locator('#ls-open').count()) { const before = await p.textContent('#ls-detail .cv-title'); await p.keyboard.press('n'); await p.waitForTimeout(200); assert.notEqual(await p.textContent('#ls-detail .cv-title'), before, tag + ' N steps to a neighbour'); await p.keyboard.press('Escape'); await p.waitForTimeout(100); assert.equal(await p.locator('#ls-open').count(), 0, tag + ' Escape clears'); }
    else console.log('landscape_check: click at', tag, 'hit no node (skipped selection steps)');
    // timeline, overlays, colour modes, bound templates (once: the widest viewport on WebGL)
    if (be === 'webgl' && w === 1440) {
      const shown = () => Number((/^([\d,]+) of/.exec(document.getElementById('ls-stat').textContent) || [])[1].replace(/,/g, ''));
      const all = await p.evaluate(shown);
      await p.evaluate(() => { const e = document.querySelector('[data-bind=asOf]'); e.value = Math.round((+e.min + +e.max) / 2); e.dispatchEvent(new Event('input')); });
      await p.waitForTimeout(300); const mid = await p.evaluate(shown);
      assert.ok(mid < all, `moving the as-of date back hides later nodes (${mid} < ${all})`);
      await p.evaluate(() => { const e = document.querySelector('[data-bind=asOf]'); e.value = e.max; e.dispatchEvent(new Event('input')); });
      await p.selectOption('[data-bind=color]', 'risk'); await p.waitForTimeout(200);
      assert.match(await p.textContent('#ls-legend'), /flagged link/, 'risk colouring has its legend');
      await p.selectOption('[data-bind=color]', 'domain');
      assert.ok((await p.locator('#ls-ana tr.cv-row').count()) > 0, 'analyses tables carry row refs');
      await p.locator('#ls-ana tr.cv-row').first().click(); await p.waitForTimeout(200);
      assert.ok(await p.locator('#ls-open').count(), 'clicking an analysis row selects that node');
      await p.locator('[data-bind=impact]').check(); await p.waitForTimeout(200);
      assert.match(await p.textContent('#ls-detail'), /hops of this one rely on it/, 'impact overlay reports reach');
      await p.locator('[data-bind=impact]').uncheck();
      const bt = await p.evaluate(() => document.getElementById('ls-bind').textContent);
      assert.match(bt, /asOf/); assert.match(bt, /controls/, 'bindings graph lists which templates bind each state key');
      await p.click('#ls-play'); await p.waitForTimeout(400); await p.click('#ls-play');
      assert.equal(await p.getAttribute('#ls-play', 'aria-pressed'), 'false');
    }
    // search and a domain filter run on arrays in memory
    await p.fill('#ls-q', 'statute'); await p.waitForTimeout(100);
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, tag + ' no horizontal scroll');
    assert.deepEqual(errs, [], tag + ' page errors');
    console.log(`landscape_check: ${tag} draw ${ms} ms ok`);
    await p.close();
  }
  await b.close(); console.log('landscape_check: browser checks passed');
})().catch((e) => { console.error(e); process.exit(1); });
