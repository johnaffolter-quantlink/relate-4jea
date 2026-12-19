// Lanes checks. node tools/lanes_check.js  (pure + WebAssembly vs JS conformance)   --browser adds the page run
const assert = require('assert'), fs = require('fs'), path = require('path');
const L = require('../explorer/lanes.js');
const wasmPath = path.join(__dirname, '..', 'explorer', 'vendor', 'lanes', 'lanes_core.wasm');
const eng = L.wasmEngine(fs.readFileSync(wasmPath)); assert.equal(eng.name, 'wasm');
function rng(s) { return () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296; }
{ // the Rust module and the JS twin agree on random boards, every filter
  const r = rng(42);
  for (let k = 0; k < 200; k++) {
    const nl = 1 + Math.floor(r() * 9), nt = Math.floor(r() * 60), nb = Math.floor(r() * 12), t = new Float64Array(nt * 5);
    for (let i = 0; i < nt; i++) t.set([Math.floor(r() * (nl + 1)), Math.floor(r() * 1000), 0, Math.floor(r() * 4), Math.floor(r() * 9)], i * 5);
    const since = Math.floor(r() * 300), until = since + Math.floor(r() * 800);
    for (let f = 0; f < 4; f++) {
      const a = eng.run(nl, t, since, until, f, nb), b = L.jsRun(nl, t, since, until, f, nb);
      for (const key of ['status', 'keep', 'counts', 'bins']) assert.deepEqual(Array.from(a[key]), Array.from(b[key]), `case ${k} filter ${f} ${key}`);
    }
  }
}
{ // the board from amendment rows
  const rows = [
    { id: 'event:stat:US-CO/crs/1:2025-06-01', w: '2025-06-01', n: 4, t: 'a' }, { id: 'event:stat:US-CO/crs/2:2010-01-01', w: '2010-01-01', n: 9, t: 'b' },
    { id: 'event:stat:US-TX/x/1:2025-01-01', w: '2025-01-01', n: 0, t: 'c' }, { id: 'event:stat:US-TX/x/2:2003-01-01', w: '2003-01-01', n: 2, t: 'd' }, { id: 'bad', w: 'nope', n: 1 }];
  const b = L.buildBoard(rows, { recent: 365 });
  assert.equal(b.lanes.length, 2); assert.equal(b.lanes[0].name, 'US-CO crs', 'the lane with something to review comes first');
  const st = Object.fromEntries(b.tasks.map((t) => [t.text, t.status]));
  assert.equal(st.a, L.WAITING); assert.equal(st.b, L.DONE, 'an old amendment is settled'); assert.equal(st.c, L.RUNNING, 'recent and nothing flagged'); assert.equal(st.d, L.DONE);
  assert.equal(L.laneOf('event:stat:US-CO/crs/1:2025'), 'US-CO crs'); assert.equal(L.laneOf('event:stat:US-CO'), 'US-CO'); assert.equal(L.dayOf(2021), L.dayOf('2021-01-01')); assert.equal(L.buildBoard([{ id: 'event:stat:US-TX/tax/1:2021', w: null, n: 1 }]).tasks.length, 1, 'a year in the id dates an amendment with no date field'); assert.equal(L.laneOf('opinion:x'), null);
  const o = eng.run(b.lanes.length, L.pack(b), b.until - 3650, b.until, 2, 4); assert.deepEqual(Array.from(o.counts), [2, 1, 1, 0]);
}
console.log('lanes_check: pure checks passed (wasm ' + fs.statSync(wasmPath).size + ' bytes, matches the JS twin on 800 random boards)');
if (process.argv.includes('--browser')) (async () => {
  const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
  const file = 'file://' + path.resolve(__dirname, '..', 'explorer', 'standalone.html') + '#lanes';
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  for (const [w, h] of [[1440, 900], [390, 844]]) {
    const p = await b.newPage({ viewport: { width: w, height: h } }); const errs = [];
    p.on('pageerror', (e) => errs.push(e.message)); p.on('console', (m) => m.type() === 'error' && errs.push(m.text()));
    await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    await p.goto(file); await p.waitForSelector('html[data-ready=true]', { timeout: 120000 }); await p.waitForSelector('#ln-lanes .ln-lane', { timeout: 60000 });
    assert.match(await p.textContent('#ln-eng'), /Rust, WebAssembly/, 'the Rust module is the engine in use');
    const all = await p.locator('.ln-lane').count(); assert.ok(all >= 5, 'lanes drawn');
    assert.ok((await p.locator('.ln-tick').count()) > 20, 'amendments drawn on the clock');
    await p.click('#ln-filter [data-f="2"]'); await p.waitForTimeout(150);
    const need = await p.locator('.ln-lane').count(); assert.ok(need > 0 && need < all, `filter keeps only jurisdictions that need review (${need} of ${all})`);
    assert.ok((await p.locator('.ln-card').count()) > 0, 'inbox lists what needs review');
    if (w === 1440) {
      await p.locator('.ln-card').first().hover(); await p.waitForTimeout(250);
      assert.ok((await p.locator('.ln-lane.dim').count()) === need - 1, 'hovering an inbox card fades every other lane');
      await p.mouse.move(2, 2); await p.click('#ln-filter [data-f="0"]');
      await p.selectOption('#ln-span', '36500'); await p.waitForTimeout(150);
      assert.ok((await p.locator('.ln-tick').count()) > 100, 'a longer reach shows more amendments');
      await p.click('#ln-pin'); await p.waitForSelector('#bd-page .bld-item table', { timeout: 30000 });
      assert.ok(await p.locator('[data-src=amendments]').count(), 'pinning from Radar adds its source to Build');
      assert.ok((await p.locator('#bd-links path').count()) >= 1, 'and a connection to the table');
      await p.evaluate(() => { location.hash = '#lanes'; }); await p.waitForSelector('#ln-lanes .ln-lane', { timeout: 30000 });
    }
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, w + ' no horizontal scroll');
    assert.deepEqual(errs, [], w + ' page errors');
    if (w === 1440) await p.screenshot({ path: process.env.LANES_SHOT || '/tmp/lanes.png' });
    console.log('lanes_check: ' + w + ' ok'); await p.close();
  }
  await b.close(); console.log('lanes_check: browser checks passed');
})().catch((e) => { console.error(e); process.exit(1); });
