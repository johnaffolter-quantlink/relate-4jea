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

// worker source is valid JavaScript and runs the same code
new Function(L.workerSource());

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
    const box = await p.locator('#ls-stage').boundingBox();
    // zoom and pan through the pointer, 40 frames, then read the median draw time
    await p.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    for (let i = 0; i < 20; i++) { await p.mouse.wheel(0, i % 2 ? 120 : -120); await p.waitForTimeout(20); }
    await p.mouse.down(); await p.mouse.move(box.x + box.width / 2 + 80, box.y + box.height / 2 + 40, { steps: 10 }); await p.mouse.up();
    const ms = Number((/draw ([\d.]+) ms/.exec(await p.textContent('#ls-stat')) || [])[1]);
    assert.ok(ms < budgetMs, `${tag}: draw ${ms} ms over budget ${budgetMs}`);
    // a click on the densest spot selects a node and fills the detail panel; N steps to a neighbour; Escape clears
    await p.keyboard.press('0'); await p.locator('#ls-stage').focus(); await p.keyboard.press('0'); await p.waitForTimeout(150);
    await p.mouse.click(box.x + box.width * 0.45, box.y + box.height * 0.42); await p.waitForTimeout(200);
    if (await p.locator('#ls-open').count()) { const before = await p.textContent('#ls-detail h2'); await p.keyboard.press('n'); await p.waitForTimeout(200); assert.notEqual(await p.textContent('#ls-detail h2'), before, tag + ' N steps to a neighbour'); await p.keyboard.press('Escape'); await p.waitForTimeout(100); assert.equal(await p.locator('#ls-open').count(), 0, tag + ' Escape clears'); }
    else console.log('landscape_check: click at', tag, 'hit no node (skipped selection steps)');
    // search and a domain filter run on arrays in memory
    await p.fill('#ls-q', 'statute'); await p.waitForTimeout(100);
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, tag + ' no horizontal scroll');
    assert.deepEqual(errs, [], tag + ' page errors');
    console.log(`landscape_check: ${tag} draw ${ms} ms ok`);
    await p.close();
  }
  await b.close(); console.log('landscape_check: browser checks passed');
})().catch((e) => { console.error(e); process.exit(1); });
