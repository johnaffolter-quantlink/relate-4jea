// End to end check of the Trend and Calendar blocks against explorer/standalone.html (needs Playwright and Chrome).
//   node tools/builder_blocks_check.js [path-to-standalone.html]
// A saved document with a bound Trend and a bound Calendar is opened in the real Builder; the data comes from the real store through the
// real sources. It checks the page, the month and day keys, a source dragged onto each block, and the exported HTML file.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { chromium } = require('playwright');

(async () => {
  const file = path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
  const browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  const step = (n) => console.log('ok  ' + n);
  const doc = { v: 1, pages: [{ id: 'p1', name: 'Blocks', blocks: [
    { id: 'tr', type: 'trend', x: 0, y: 0, w: 6, h: 5, props: { title: 'Amendments per year', periods: 3 }, src: { id: 'q:amend_all_years', shape: { as: 'chart', x: 'y', y: 'n' } } },
    { id: 'ca', type: 'calendar', x: 6, y: 0, w: 6, h: 6, props: { title: 'Dated amendments' }, src: { id: 'q:amend_dates', shape: { as: 'calendar', title: 'id', start: 'at' } } },
  ] }] };
  const idx = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'ontology', 'doc-elements.json'), 'utf8')), spec = idx.nodes.find((n) => n.kind === 'openspec_spec')
  doc.pages[0].blocks.push({ id: 'dc', type: 'doc', x: 0, y: 6, w: 6, h: 6, props: { title: '', element: spec.id } })
  await p.goto('file://' + file);
  await p.waitForFunction(() => document.documentElement.dataset.ready === 'true', null, { timeout: 120000 });
  await p.evaluate((d) => { localStorage.clear(); localStorage.setItem('sovctx-builder-v1', JSON.stringify(d)) }, doc);
  await p.reload(); await p.waitForFunction(() => document.documentElement.dataset.ready === 'true', null, { timeout: 120000 });
  await p.evaluate(() => { location.hash = '#builder' }); await p.waitForSelector('.bd-b');
  const got = p.getByRole('button', { name: 'Got it' }); if (await got.isVisible().catch(() => false)) await got.click();

  // 1. both blocks draw real data, with no error text and no page errors
  await p.waitForSelector('.cv-cal-t'); await p.waitForSelector('.cv-trend svg');
  const head = await p.locator('.cv-cal-bar b').textContent();
  assert.match(head, /^[A-Z][a-z]+ \d{4} \(\d+\)$/, 'month heading: ' + head); assert.ok(!/ \(0\)$/.test(head))
  const trendKeys = await p.locator('.cv-trend-k').textContent(); const yr = new Date().getUTCFullYear(); assert.ok(!trendKeys.includes('Latest (' + yr + ')'), 'the unfinished year is not the latest figure'); assert.match(trendKeys, /Latest \(\d{4}\)/); assert.match(await p.locator('.cv-trend').textContent(), new RegExp(yr + ' left out: the year is not over')); assert.match(trendKeys, /Next, average of last 3/)
  const cells = await p.locator('.cv-cal-i').evaluateAll((l) => l.map((x) => [x.textContent, x.title])); assert.ok(cells.length >= 2, 'event labels are drawn'); assert.equal(new Set(cells.map((c) => c[0])).size, cells.length, 'two days do not read alike: ' + JSON.stringify(cells)); cells.forEach(([t, full]) => { assert.ok(!/^C\.R/.test(t), 'cell shows the tail, not the shared start: ' + t); assert.ok(full.length >= t.replace('\u2026', '').length && full.length > 0, 'tooltip keeps the full title') })
  const dtxt = await p.locator('.cv-doc').innerText(); assert.ok(dtxt.toLowerCase().includes(spec.title.toLowerCase()), 'doc block names the element'); spec.requirements.forEach((r) => assert.ok(dtxt.includes(r.name), 'requirement shown: ' + r.name))
  assert.equal(await p.locator('.cv-doc > ul').first().locator('li').count(), spec.requirements.length, 'one line per requirement'); assert.ok(dtxt.includes('Links to'), 'the spec shows what it belongs to')
  await p.locator('.bd-b').filter({ has: p.locator('.cv-doc') }).click({ position: { x: 20, y: 20 } })
  const picker = p.locator('select').filter({ has: p.locator('option', { hasText: 'Choose a document' }) }); await picker.waitFor()
  assert.equal(await picker.locator('option').count(), idx.nodes.length + 1, 'the picker lists every element'); assert.equal(await picker.inputValue(), spec.id, 'the picker shows the chosen document')
  const other = idx.nodes.find((n) => n.kind === 'schema'); await picker.selectOption(other.id); await p.waitForFunction((t) => document.querySelector('.cv-doc .cv-bt').textContent.toLowerCase() === t.toLowerCase(), other.title)
  await picker.selectOption(spec.id); await p.waitForFunction((t) => document.querySelector('.cv-doc .cv-bt').textContent.toLowerCase() === t.toLowerCase(), spec.title); step('Doc picker lists every element and changes the block')
  assert.equal(await p.locator('.bd-b .cv-note').count(), 0, 'a block fell back to its empty message'); step('Trend and Calendar draw the real store: ' + head)

  // 2. month paging goes only to months that have rows, by mouse and keyboard
  const prev = p.getByRole('button', { name: 'Earlier month with rows' }), next = p.getByRole('button', { name: 'Later month with rows' })
  assert.ok(await next.isDisabled(), 'opens on the latest month, so there is no later one')
  await prev.focus(); await p.keyboard.press('Enter')
  const head2 = await p.locator('.cv-cal-bar b').textContent(); assert.notEqual(head2, head)
  assert.ok(await next.isEnabled()); assert.equal(await p.evaluate(() => document.activeElement.getAttribute('aria-label')), 'Earlier month with rows', 'focus stays on the button used')
  await next.click(); assert.equal(await p.locator('.cv-cal-bar b').textContent(), head); step('month paging skips empty months and keeps focus: ' + head2 + ' then back')

  // 3. a day with rows opens its list; Escape closes it; every day button has a name
  const dayBtn = p.locator('.cv-cal-t button.cv-cal-d').first()
  assert.match(await dayBtn.getAttribute('aria-label'), /^\d{4}-\d{2}-\d{2}: \d+ items?$/)
  await dayBtn.focus(); await p.keyboard.press('Enter'); assert.equal(await p.locator('.cv-cal-day li').count() > 0, true)
  assert.equal(await dayBtn.getAttribute('aria-expanded'), 'true'); await p.keyboard.press('Escape')
  assert.equal(await p.locator('.cv-cal-day').count(), 0); step('day opens with Enter and closes with Escape')

  // 4. tap targets
  const small = await p.evaluate(() => [...document.querySelectorAll('.cv-cal-nav,.cv-cal-t button.cv-cal-d')].filter((b) => { const r = b.getBoundingClientRect(); return r.width < 24 || r.height < 24 }).length)
  assert.equal(small, 0, 'targets under 24px'); step('calendar targets are at least 24px')

  // 5. exported page holds both blocks as plain HTML with real numbers
  await p.getByRole('button', { name: 'Page', exact: true }).click().catch(() => {})
  const [dl] = await Promise.all([p.waitForEvent('download', { timeout: 15000 }), p.locator('#bd-exp1').click()])
  const out = fs.readFileSync(await dl.path(), 'utf8')
  assert.ok(out.includes('<figcaption>' + spec.title + '</figcaption>') && out.includes(spec.requirements[0].name), 'exported HTML has the doc block'); assert.match(out, /<table class="cal">/); assert.match(out, /<td class="has">/); assert.match(out, /Latest \(\d{4}\)/); assert.match(out, new RegExp(new Date().getUTCFullYear() + ' left out: the year is not over')); assert.match(out, /<polyline /)
  assert.ok(!/No dated rows|Not enough history/.test(out)); step('exported HTML has the month grid and the trend: ' + out.length + ' bytes')

  // 6. with the bindings removed, a dated source dropped on the Calendar binds it; a source with no date column is refused
  await p.evaluate(() => { const d = JSON.parse(localStorage.getItem('sovctx-builder-v1')); d.pages[0].blocks.forEach((b) => { delete b.src }); localStorage.setItem('sovctx-builder-v1', JSON.stringify(d)) })
  await p.reload(); await p.waitForFunction(() => document.documentElement.dataset.ready === 'true', null, { timeout: 120000 })
  await p.setViewportSize({ width: 1440, height: 3200 })
  await p.evaluate(() => { location.hash = '#builder' }); await p.waitForSelector('.bd-b')
  const tagOf = async (i) => ((await p.locator('.bd-b').nth(i).locator('.bd-tag').first().textContent().catch(() => '')) || '')
  let cal = -1; for (let i = 0; i < await p.locator('.bd-b').count(); i++) if (/^Calendar/.test(await tagOf(i))) cal = i
  assert.ok(cal >= 0, 'an unbound Calendar block is on the page')
  const drag = async (id) => {
    const src = p.locator('.bd-src[data-src="' + id + '"]'); assert.equal(await src.count(), 1, id + ' is listed as a source'); await p.evaluate(() => window.scrollTo(0, 0))
    const sb = await src.boundingBox(), tb = await p.locator('.bd-b').nth(cal).boundingBox()
    await p.mouse.move(sb.x + 20, sb.y + 10); await p.mouse.down()
    await p.mouse.move(tb.x + tb.width / 2, tb.y + tb.height / 2, { steps: 8 }); await p.mouse.move(tb.x + tb.width / 2 + 4, tb.y + tb.height / 2 + 4, { steps: 3 })
    const lit = await p.locator('.bd-b.drop').count(), refused = await p.locator('.bd-b.refuse').count()
    await p.mouse.up(); await p.waitForTimeout(400); return { lit, refused }
  }
  const shapeAt = () => p.evaluate((i) => { const b = JSON.parse(localStorage.getItem('sovctx-builder-v1')).pages[0].blocks.find((x) => x.type === 'calendar'); return b && b.src ? b.src.shape : null }, cal)
  const no = await drag('q:amend_sources'); assert.deepEqual(no, { lit: 1, refused: 0 }, 'a data block takes the drag, and the drop is checked against its columns'); assert.equal(await shapeAt(), null, 'the undated source did not bind')
  const yes = await drag('q:amend_dates'); assert.deepEqual(yes, { lit: 1, refused: 0 }, 'the dated source lights the Calendar'); assert.deepEqual(await shapeAt(), { as: 'calendar', title: 'id', start: 'at' })
  await p.locator('.cv-cal-t').first().waitFor(); step('dated source binds the Calendar; an undated one is refused')
  assert.deepEqual(errs, [], 'page errors: ' + errs.join('; '))
  await browser.close(); console.log('builder_blocks_check: all passed')
})().catch((e) => { console.error(e); process.exit(1) })
