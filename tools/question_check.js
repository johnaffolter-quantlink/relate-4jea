// Real browser round trips through the unified question workspace and the read-only native backend.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawn } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '..');
const file = 'file://' + path.resolve(process.argv[2] || path.join(root, 'explorer/standalone.html'));
const ask = 'What changed in C.R.S. 5-12-102?';
const hash = () => crypto.createHash('sha256').update(fs.readFileSync(path.join(root, 'store/sovctx.rl'))).digest('hex');
async function nav(p, name, width) { if (width <= 800) await p.click('#nav-toggle'); await p.click(`#nav .tab[aria-label="${name}"]`); }
async function traceJson(p) {
  const wait = p.waitForEvent('download'); await p.click('#trace-download'); const d = await wait;
  return JSON.parse(fs.readFileSync(await d.path(), 'utf8'));
}
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  let server;
  try {
    for (const theme of ['light', 'dark']) for (const width of [1440, 768, 390, 320]) {
      const p = await b.newPage({ viewport: { width, height: 900 } }); const errors = [];
      p.on('pageerror', e => errors.push(e.message));
      await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
      await p.goto(file); await p.waitForSelector('html[data-ready=true]', { timeout: 120000 });
      assert.match(p.url(), /#answer$/); assert.equal(await p.locator('#nav .tab').count(), 6);
      assert.equal(await p.locator('#nav .tab[aria-label="Query lab"]').count(), 0);
      await p.evaluate(t => document.documentElement.dataset.theme = t, theme);
      if (width <= 800) {
        await p.click('#nav-toggle'); assert.equal(await p.locator('#nav-toggle').getAttribute('aria-expanded'), 'true');
        await p.keyboard.press('Escape'); assert.equal(await p.locator('#nav-toggle').getAttribute('aria-expanded'), 'false');
      }
      await p.fill('#door-q', ask); await p.press('#door-q', 'Enter');
      await p.click('#door-trace'); const first = await traceJson(p);
      assert.equal(first.browser.question, ask); assert.equal(first.browser.queries.length, 1); assert.equal(first.backend, null);
      assert.equal(first.browser.queries[0].params.statute, 'statute:C.R.S. § 5-12-102');
      await p.click('#trace-back'); await p.locator('#door-out .cv-btn').first().click(); await p.waitForSelector('#gx-detail');
      await nav(p, 'Ask', width); assert.equal(await p.inputValue('#door-q'), ask);
      await p.click('#door-trace'); const returned = await traceJson(p); assert.equal(returned.browser.id, first.browser.id);
      await p.locator('.trace-query button').first().click();
      assert.equal(await p.inputValue('#query-cy'), first.browser.queries[0].cy);
      await p.fill('#query-cy', 'RETURN 7 AS count'); await p.fill('#query-params', '{}'); await p.click('#query-run');
      await p.waitForFunction(() => document.querySelector('#query-status').textContent.startsWith('1 rows'));
      await p.click('#query-trace'); const edited = await traceJson(p);
      assert.notEqual(edited.browser.id, first.browser.id); assert.equal(edited.browser.queries[0].rows[0].count, 7);
      await p.click('#trace-back'); assert.equal(await p.inputValue('#query-cy'), 'RETURN 7 AS count');
      await p.fill('#query-cy', "CREATE (:Note {id:'note:blocked'})"); assert.equal(await p.locator('#query-trace').isDisabled(), true);
      await p.click('#query-run'); await p.waitForFunction(() => document.querySelector('#query-status').textContent.startsWith('Check this'));
      await p.click('#query-trace'); const failed = await traceJson(p); assert.match(failed.browser.queries[0].error, /read-only/);
      await p.click('#trace-back'); await p.locator('#query-parameters').evaluate(e=>e.open=true); await p.fill('#query-params', '[]'); await p.click('#query-run'); assert.equal(await p.locator('#query-trace').isDisabled(), true);
      await p.click('#nav .sub:has-text("Templates")'); await p.selectOption('#tp-sel', 'latest-events'); await p.fill('[data-k="n"]', '3'); await p.click('#tp-run');
      await p.waitForFunction(() => document.querySelector('#tp-stat').textContent.startsWith('3 rows'));
      await p.click('#tp-trace'); const template = await traceJson(p); assert.equal(template.browser.queries[0].params.n, 3);
      await p.click('#trace-back'); assert.equal(await p.inputValue('[data-k="n"]'), '3');
      if (theme === 'light' && width === 1440) {
        await p.locator('details').filter({has:p.locator('#tp-proto')}).evaluate(e=>e.open=true);
        await p.selectOption('#tp-proto','http');
        await p.route('http://127.0.0.1:7474/**',route=>route.fulfill({headers:{'Access-Control-Allow-Origin':'*'},contentType:'application/json',body:JSON.stringify({data:{fields:['count'],values:[[7]]}})}));
        await p.click('#tp-run'); await p.waitForFunction(()=>document.querySelector('#tp-stat').textContent.startsWith('1 row'));
        await p.click('#tp-trace'); const remote=await traceJson(p); assert.equal(remote.browser.queries[0].transport,'http');
        assert.equal(remote.browser.queries[0].endpoint,'http://127.0.0.1:7474/db/neo4j/query/v2');
        assert.match(await p.locator('.trace-query').innerText(),/Relate HTTP/); assert.doesNotMatch(await p.locator('.trace-query').innerText(),/Relate WASM/);
        await p.click('#trace-back'); await p.selectOption('#tp-proto','wasm');
      }

      await p.fill('#tp-cy','NOT A QUERY'); await p.click('#tp-run'); await p.waitForSelector('#tp-out .err'); await p.click('#tp-trace');
      const badTemplate=await traceJson(p); assert.ok(badTemplate.browser.queries[0].error); assert.equal(badTemplate.browser.queries[0].cy,'NOT A QUERY');
      await p.click('#trace-back'); await p.getByText('Insert a graph name',{exact:true}).click(); await p.selectOption('#tp-ins',':Statute'); assert.equal(await p.locator('#tp-trace').isDisabled(),true); assert.equal(await p.locator('#tp-out').innerText(),'');
      await nav(p, 'Ask', width); assert.equal(await p.inputValue('#door-q'), ask);
      assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1), false);
      assert.deepEqual(errors, []); await p.close(); console.log(`question_check: ${theme} ${width}, question/source/query/template/error/trace round trips passed`);
    }
    const example = await b.newPage(); await example.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    await example.goto(file + '#trace'); await example.waitForSelector('#trace-example', { timeout: 120000 }); await example.click('#trace-example');
    assert.match(await example.locator('#app').innerText(), /Recorded example from the repository/); assert.equal(await example.locator('#trace-check').count(), 0); await example.close();
    for (const width of [320,1280]) {
      const tour=await b.newPage({viewport:{width,height:900}}); await tour.addInitScript(()=>localStorage.setItem('sovctx-notice-v1','1')); await tour.goto(file); await tour.waitForSelector('#gear',{timeout:120000}); await tour.click('#gear'); await tour.click('#tour-b0');
      const headings=['Start with a question','Views','Templates','Query','Trace','Overview','Canvas','Settings'];
      for (const title of headings) { await tour.waitForFunction(t=>document.querySelector('#tour-c h2')?.textContent===t,title); assert.equal(await tour.locator('#tour-c').evaluate(e=>{const r=e.getBoundingClientRect();return r.left<0||r.right>innerWidth+1||r.top<0||r.bottom>innerHeight+1}),false); await tour.click('#tr-n'); }
      assert.equal(await tour.locator('#tour-c').count(),0); await tour.close();
    }
    console.log('question_check: all guided tour steps fit at phone and desktop sizes');

    const before = hash();
    const code = "from http.server import ThreadingHTTPServer\nfrom sovctx.serve import make_handler\ns=ThreadingHTTPServer(('127.0.0.1',0),None)\ns.RequestHandlerClass=make_handler('store/sovctx.rl',s.server_port,True)\nprint(s.server_port,flush=True)\ns.serve_forever()";
    server = spawn(process.env.PYTHON || 'python3', ['-u', '-c', code], { cwd: root, stdio: ['ignore', 'pipe', 'pipe'] });
    const port = await new Promise((resolve, reject) => { server.stdout.once('data', x => resolve(Number(x.toString().trim()))); server.once('exit', x => reject(new Error('server exited ' + x))); server.stderr.on('data', x => process.stderr.write(x)); });
    const p = await b.newPage({ viewport: { width: 390, height: 900 } }); await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    await p.goto('http://127.0.0.1:' + port); await p.waitForSelector('#door-q', { timeout: 120000 });
    await p.fill('#door-q', 'Is Williams v. Lara still good law?'); await p.press('#door-q', 'Enter'); await p.click('#door-trace');
    await p.waitForFunction(() => document.querySelector('#trace-check') && !document.querySelector('#trace-check').disabled);
    let release, received; const gate = new Promise(r=>release=r), ready = new Promise(r=>received=r);
    await p.route('**/api/trace?*', async route=>{const response=await route.fetch();received();await gate;await route.fulfill({response});});
    await p.click('#trace-check'); await ready; await p.click('#trace-back'); await p.click('#door-trace'); assert.equal(await p.locator('#trace-check').isDisabled(),true); release();
    await p.waitForFunction(() => document.querySelector('#trace-status').textContent.startsWith('Local backend checks completed'), null, { timeout: 120000 });
    assert.equal(await p.locator('#trace-native .trace-section').count(),1);
    const full = await traceJson(p); assert.equal(full.backend.schema, 'sovctx-answer-trace/0.1'); assert.equal(full.backend.verdict, 'answer'); assert.equal(Object.keys(full.backend.gates).length, 7);
    assert.equal(full.backend.question, full.browser.question); assert.match(await p.locator('#trace-native').innerText(), /separate backend execution/i);
    assert.equal(hash(), before); await p.close(); console.log('question_check: recorded labeling and real read-only local backend checks passed; committed store unchanged');
  } finally { if (server) server.kill('SIGTERM'); await b.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
