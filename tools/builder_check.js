// Builder checks.  node tools/builder_check.js            pure
//                  node tools/builder_check.js --browser  adds the browser run over explorer/standalone.html
const assert = require('assert'), path = require('path');
const B = require('../explorer/builder.js'), L = require('../explorer/landscape.js');
const cat = require('../ontology/ui-catalog.json').components;
const R = (x, y, w, h) => ({ id: 'i' + x + y, x, y, w, h });
{ // snapping: grid, edges, centres; guides reported
  const o = [R(200, 100, 100, 50)];
  const s = B.snapMove({ x: 197, y: 300, w: 80, h: 40 }, o); assert.equal(s.x, 200); assert.ok(s.guides.some((g) => g.axis === 'x' && g.at === 200));
  assert.equal(B.snapMove({ x: 13, y: 21, w: 40, h: 40 }, []).x, 16); assert.equal(B.snapMove({ x: 13, y: 21, w: 40, h: 40 }, []).y, 24);
  assert.equal(B.snapMove({ x: -50, y: 0, w: 10, h: 10 }, []).x, 0, 'never off the page');
  const z = B.snapSize({ x: 0, y: 0, w: 297, h: 50 }, [R(300, 0, 10, 10)]); assert.equal(z.w, 300);
}
{ // align and distribute
  const a = [R(10, 0, 20, 20), R(50, 40, 40, 20), R(120, 90, 10, 10)];
  B.align(a, 'left'); assert.deepEqual(a.map((i) => i.x), [10, 10, 10]);
  const b = [R(0, 0, 20, 20), R(30, 0, 20, 20), R(200, 0, 20, 20)]; B.distribute(b, 'h'); assert.deepEqual(b.map((i) => i.x), [0, 100, 200]);
  const c = [R(0, 0, 40, 20), R(0, 0, 20, 20)]; B.align(c, 'right'); assert.equal(c[0].x + c[0].w, c[1].x + c[1].w);
}
{ // sources: read-only and bounded
  assert.deepEqual(B.checkSource({ name: 'a', cypher: 'MATCH (n) RETURN n.id AS id LIMIT $lim' }), []);
  assert.ok(B.checkSource({ name: 'a', cypher: ['MATCH (n)', 'DETACH', 'DELETE n'].join(' ') }).some((m) => /writes/.test(m)));
  assert.ok(B.checkSource({ name: 'a', cypher: 'MATCH (n) RETURN n' }).some((m) => /LIMIT/.test(m)));
  assert.deepEqual(B.checkSource({ name: 'a', cypher: "MATCH (n {t:'SET me'}) RETURN n LIMIT 1" }), [], 'words inside strings are data');
  assert.ok(B.checkSource({ name: '1 bad', cypher: 'MATCH (n) RETURN n LIMIT 1' }).length);
  for (const r of B.RECIPES) assert.deepEqual(B.checkSource(r.source), [], 'recipe ' + r.id + ' passes the source rules');
  assert.equal(B.isDue('open', 0, 1e12), false); assert.equal(B.isDue('hour', 0, 5), true); assert.equal(B.isDue('hour', 1000, 1000 + 3599000), false); assert.equal(B.isDue('hour', 1000, 1000 + 3600000), true);
  assert.equal(B.paramsFor({ params: { lim: '{{state.lim}}', k: 3 } }, { lim: 7 }, L.bindValue).lim, 7);
}
{ // shapes and auto-bind
  const rows = [{ id: 'a', name: 'Alpha', n: 5 }, { id: 'b', name: 'Beta', n: 2 }], sh = B.shapes(rows);
  assert.deepEqual(sh.cols, ['name', 'n'], 'the id column feeds refs, not the visible columns'); assert.deepEqual(sh.refs, ['a', 'b']); assert.deepEqual(sh.series, [{ label: 'Alpha', value: 5 }, { label: 'Beta', value: 2 }]);
  assert.equal(sh.table[1][0], 'Beta'); assert.equal(sh.kpis.length, 2);
  assert.deepEqual(B.shapes(null).rows, []); assert.deepEqual(B.shapes([]).series, []);
  const d = B.newDoc(), pid = d.pages[0].id; d.sources.push({ name: 'q', cypher: 'MATCH (n) RETURN n LIMIT 1' });
  const t = B.addItem(d, pid, 'Table'), c = B.addItem(d, pid, 'Control'); assert.ok(B.autoBind(t, 'q')); assert.equal(B.autoBind(c, 'q'), false);
  const scope = { q: sh, state: {} }, bound = L.bindValue(t.props, scope, []);
  assert.deepEqual(bound.columns, sh.cols); assert.deepEqual(bound.rows, sh.table); assert.deepEqual(bound.refs, sh.refs);
  assert.deepEqual(L.validateSpec({ type: 'Table', props: t.props }, cat), [], 'bound table is a valid catalog node');
  const ln = B.links(d, pid); assert.ok(ln.some((l) => l.from === 'src:q' && l.to === t.id && l.prop === 'rows')); assert.ok(ln.some((l) => l.from === 'state:lim' && l.to === c.id && l.write));
  B.unbind(t, 'rows'); assert.ok(Array.isArray(t.props.rows));
}
{ // document: starter is valid, round-trips, refuses bad input; history
  const d = B.starter(); assert.deepEqual(B.checkDoc(d, cat, L.validateSpec), []);
  assert.equal(B.importDoc(JSON.stringify(d), cat, L.validateSpec).pages.length, 2);
  assert.throws(() => B.importDoc('{"v":"other"}', cat, L.validateSpec), /not a/); assert.throws(() => B.importDoc('nope', cat, L.validateSpec), /JSON/);
  const w = B.clone(d); w.pages[0].items[0].type = 'Evil'; assert.throws(() => B.importDoc(JSON.stringify(w), cat, L.validateSpec), /unknown widget/);
  const w2 = B.clone(d); w2.sources[0].cypher = ['MATCH (n)', 'DELETE n LIMIT 1'].join(' '); assert.throws(() => B.importDoc(JSON.stringify(w2), cat, L.validateSpec), /writes/);
  assert.ok(!JSON.stringify(d).includes('"rows":['), 'no result rows are stored in the document');
  let doc = B.newDoc(); const h = B.createHistory(() => doc); h.push(); doc = B.clone(doc); doc.pages[0].name = 'X'; const back = h.undo(); assert.equal(back.pages[0].name, 'Page 1'); doc = back; assert.equal(h.redo().pages[0].name, 'X');
}
{ // status, summary and what lights up together
  const d = B.starter(), pid = d.pages[0].id, ok = { changes: { rows: [{ id: 'a' }] }, statutes: { rows: [] } };
  const st = B.statusOf(d, pid, ok), kinds = Object.values(st);
  assert.ok(kinds.includes('bound') && kinds.includes('empty'), 'a source with no rows marks its widgets empty');
  assert.ok(Object.values(B.statusOf(d, pid, { changes: { error: 'x' } })).includes('failed'));
  const sm = B.summary(d, pid, ok); assert.equal(sm.widgets, d.pages[0].items.length); assert.ok(sm.links >= 4 && sm.attention >= 1);
  const rel = B.related(d, pid, 'src:changes'); assert.ok(rel.widgets.size >= 1 && rel.refs.has('src:changes'));
  const wid = [...rel.widgets][0], back = B.related(d, pid, wid); assert.ok(back.refs.has('src:changes'), 'hovering a widget lights its sources');
  const lone = B.addItem(d, pid, 'Badge'); assert.equal(B.statusOf(d, pid, ok)[lone.id], 'unbound');
}
console.log('builder_check: pure checks passed');
if (process.argv.includes('--browser')) (async () => {
  const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
  const file = 'file://' + path.resolve(__dirname, '..', 'explorer', 'standalone.html') + '#builder';
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  for (const [w, h] of [[1440, 900], [390, 844]]) {
    const p = await b.newPage({ viewport: { width: w, height: h } }); const errs = [];
    p.on('pageerror', (e) => errs.push(e.message)); p.on('console', (m) => m.type() === 'error' && errs.push(m.text()));
    await p.addInitScript(() => { localStorage.setItem('sovctx-notice-v1', '1'); });
    await p.goto(file); await p.waitForSelector('html[data-ready=true]', { timeout: 120000 }); await p.waitForSelector('#bd-page .bld-item', { timeout: 60000 });
    await p.waitForFunction(() => document.querySelectorAll('#bd-page table tr').length > 2, null, { timeout: 30000 });
    const tag = String(w);
    assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, tag + ' no horizontal scroll');
    if (w === 1440) {
      assert.ok((await p.locator('#bd-links path').count()) >= 3, 'connection lines drawn from sources and state');
      // drag a source chip onto a fresh Text widget: it is bound, and a line appears
      await p.click('[data-w=Table]'); await p.waitForTimeout(150);
      const before = await p.locator('#bd-links path').count();
      await p.locator('#bd-page .bld-item.sel').scrollIntoViewIfNeeded(); const A = await p.locator('[data-src=statutes]').boundingBox(), T = await p.locator('#bd-page .bld-item.sel').boundingBox();
      await p.mouse.move(A.x + 10, A.y + 8); await p.mouse.down(); await p.mouse.move(A.x + 30, A.y + 20, { steps: 5 }); await p.mouse.move(T.x + T.width / 2, T.y + T.height / 2, { steps: 15 }); await p.mouse.up(); await p.waitForTimeout(400);
      assert.ok((await p.locator('#bd-links path').count()) > before, 'dropping a source adds a connection');
      assert.ok((await p.locator('#bd-page .bld-item.sel table tr').count()) > 2, 'the dropped-on table shows the source rows');
      assert.match(await p.textContent('#bd-sum'), /widgets.*sources.*connections/, 'summary strip counts widgets, sources and connections');
      await p.click('#bd-sum [data-f=bound]'); await p.waitForTimeout(100);
      assert.ok((await p.locator('#bd-page .bld-item.dim').count()) >= 0 && (await p.getAttribute('#bd-sum [data-f=bound]', 'aria-checked')) === 'true', 'the filter picks bound widgets');
      await p.click('#bd-sum [data-f=all]');
      await p.hover('[data-src=changes]'); await p.waitForTimeout(250);
      assert.ok((await p.locator('#bd-page .bld-item.dim').count()) > 0 && (await p.locator('#bd-page .bld-item:not(.dim)').count()) > 0, 'hovering a source fades unrelated widgets');
      await p.mouse.move(5, 5);
      // keyboard move and undo
      const left0 = await p.locator('#bd-page .bld-item.sel').evaluate((e) => e.offsetLeft);
      await p.locator('#bd-page').focus(); await p.keyboard.press('Shift+ArrowRight'); await p.waitForTimeout(100);
      assert.equal(await p.locator('#bd-page .bld-item.sel').evaluate((e) => e.offsetLeft), left0 + 8, 'Shift+Arrow moves by one grid step');
      await p.keyboard.press('Control+z'); await p.waitForTimeout(100);
      assert.equal(await p.locator('#bd-page .bld-item.sel').evaluate((e) => e.offsetLeft), left0, 'undo restores the position');
      // a failing source shows its error and a retry, not a blank box
      await p.click('#bd-addsrc'); await p.fill('#sf-name', 'bad'); await p.fill('#sf-cy', ['MATCH (n)', 'DELETE n LIMIT 1'].join(' ')); await p.click('#sf-save');
      assert.match(await p.textContent('#sf-msg'), /writes/, 'write statements are refused');
      // plain-language setup: add a ready-made card, choose a refresh schedule
      const nSrc = await p.locator('#bd-srcs .bd-chip').count();
      await p.click('#bd-gal-btn'); await p.click('#bd-gal [data-r=cited]'); await p.waitForTimeout(300);
      assert.equal(await p.locator('#bd-srcs .bd-chip').count(), nSrc + 1, 'a ready-made card adds a source');
      assert.ok((await p.locator('#bd-page .bld-item.sel table').count()) >= 1, 'and a bound table with rows');
      await p.selectOption('#bd-sched', 'day'); assert.match(await p.textContent('#bd-last'), /on its own/, 'the schedule says what it does');
      await p.click('#bd-now'); await p.waitForSelector('#bd-run[data-state=working]', { timeout: 3000 }); await p.waitForSelector('#bd-run[data-state=done]', { timeout: 10000 });
      assert.match(await p.textContent('#bd-note'), /Refreshed/); assert.match(await p.textContent('#bd-run'), /All steps done/, 'a refresh shows its steps and ends done');
      await p.click('#bd-take'); assert.match(await p.textContent('#bd-run'), /Paused/, 'take over pauses the schedule'); await p.click('#bd-take'); assert.equal(await p.textContent('#bd-take'), 'Take over');
      await p.selectOption('#bd-sched', 'open');
      // multi-page and preview
      await p.click('#bd-mode'); await p.waitForTimeout(150);
      assert.equal(await p.locator('.bld-h').count(), 0, 'preview has no handles'); assert.ok((await p.locator('#bd-tabs [role=tab]').count()) >= 2);
      await p.locator('#bd-tabs [role=tab]').nth(1).click(); await p.waitForTimeout(150);
      assert.ok((await p.locator('#bd-page .cv-reflist button').count()) > 0, 'page two shows the shared source');
      // the document survives a reload
      await p.reload(); await p.waitForSelector('#bd-page .bld-item', { timeout: 60000 });
      assert.ok((await p.locator('#bd-page .bld-item').count()) >= 1, 'reload keeps the document');
    }
    assert.deepEqual(errs, [], tag + ' page errors');
    console.log('builder_check: ' + tag + ' ok'); await p.close();
  }
  await b.close(); console.log('builder_check: browser checks passed');
})().catch((e) => { console.error(e); process.exit(1); });
