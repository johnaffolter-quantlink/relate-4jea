// Pointer check of the Builder's drag, drop and resize, against explorer/standalone.html (needs Playwright and Chrome).
//   node tools/builder_drag_check.js [path-to-standalone.html]
// Palette and source drags show a ghost on the grid where the block will land; a block drag lifts, snaps to the grid, can be cancelled
// with Escape, and carries the page with it near an edge; a dropped source flashes the block it bound.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const file = path.resolve(process.argv[2] || path.join(__dirname, '..', 'explorer', 'standalone.html'));
  const browser = await chromium.launch();
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  await p.goto('file://' + file);
  await p.waitForFunction(() => document.documentElement.dataset.ready === 'true', null, { timeout: 120000 });
  await p.evaluate(() => { localStorage.clear(); location.hash = '#builder' });
  await p.waitForSelector('.bd-b');
  const got = p.getByRole('button', { name: 'Got it' }); if (await got.isVisible().catch(() => false)) await got.click();
  await p.waitForTimeout(300);
  await p.addStyleTag({ content: 'html{scroll-behavior:auto!important}' })  // smooth scrolling would move targets under a pointer that has already measured them
  const step = (name) => console.log('ok  ' + name);
  const box = (sel) => p.locator(sel).first().boundingBox();
  const cell = (b) => b.evaluate((n) => n.style.gridColumn + ' ' + n.style.gridRow);
  const count = () => p.locator('.bd-b').count();

  // 1. dragging a palette item over the stage shows a ghost on the grid, and dropping places the block under it
  const n0 = await count(), pal = p.locator('.bd-ti[draggable=true]').nth(3), st = await box('#bd-stage')
  await pal.hover()
  const from = await pal.boundingBox()
  await p.mouse.move(from.x + 8, from.y + 8); await p.mouse.down(); await p.mouse.move(st.x + 300, st.y + 400, { steps: 8 }); await p.mouse.move(st.x + 310, st.y + 410, { steps: 3 }); await p.waitForSelector('.bd-ghost', { timeout: 3000 }).catch(() => {})
  assert.ok(await p.locator('.bd-ghost').count() === 1, 'a ghost shows while a palette item is over the stage')
  const g = await box('.bd-ghost'); assert.ok(g.width > 40 && g.height > 20, 'the ghost has the size of the block')
  assert.ok(await p.locator('#bd-stage.armed').count() === 1, 'the stage is marked as the drop target')
  await p.mouse.up(); await p.waitForTimeout(200)
  assert.equal(await p.locator('.bd-ghost').count(), 0, 'the ghost goes away on drop'); assert.equal(await count(), n0 + 1, 'the block was added')
  step('palette drag: ghost on the grid, target marked, block added, ghost cleared')

  // 2. moving a block lifts it, snaps it to the grid and Escape puts it back
  const b = p.locator('.bd-b').first(), before = await cell(b), bb = await b.boundingBox()
  await p.mouse.move(bb.x + bb.width / 2, bb.y + 10); await p.mouse.down(); await p.mouse.move(bb.x + bb.width / 2 + 200, bb.y + 140, { steps: 10 })
  assert.ok(await p.locator('.bd-b.lift').count() >= 1, 'the carried block is lifted')
  assert.equal(await p.evaluate(() => getComputedStyle(document.querySelector('#bd-stage')).cursor), 'grabbing', 'the cursor says grabbing while carrying')
  await p.keyboard.press('Escape'); await p.mouse.up(); await p.waitForTimeout(250)
  assert.equal(await cell(p.locator('.bd-b').first()), before, 'Escape put the block back where it was')
  assert.equal(await p.locator('.bd-b.lift').count(), 0, 'nothing stays lifted')
  step('block drag: lifts, cursor grabbing, Escape restores the cell')

  // 3. a real move lands on a new cell (the block is followed by id: reading order changes with position) and can be undone
  const id = await p.locator('.bd-b').first().getAttribute('data-id'), me = () => p.locator('.bd-b[data-id="' + id + '"]')
  const c0 = await cell(me()), r2 = await me().boundingBox()
  await p.mouse.move(r2.x + r2.width / 2, r2.y + 10); await p.mouse.down(); await p.mouse.move(r2.x + r2.width / 2 + 160, r2.y + 110, { steps: 10 }); await p.mouse.up(); await p.waitForTimeout(250)
  const c1 = await cell(me()); assert.notEqual(c1, c0, 'the block moved'); assert.ok(/span/.test(c1), 'it still sits on whole grid cells')
  await p.keyboard.press('Control+z'); await p.waitForTimeout(150)
  assert.equal(await cell(me()), c0, 'undo restores it')
  step('block drag: snaps to whole cells, undo restores')

  // 4. a source dragged over a block that can show it lights that block up; over one that cannot, the block says no
  await p.setViewportSize({ width: 1440, height: 1400 })  // tall enough that the source list and the page are on screen together
  await p.evaluate(() => window.scrollTo(0, 0)); await p.evaluate(() => { const s = document.querySelector('.bd-side'); if (s) s.scrollTop = 0 })
  const src = p.locator('.bd-src[draggable=true]').first(), sb = await src.boundingBox(); assert.ok(sb && sb.y < 1380, 'a source card is on screen to drag')
  const vis = async (re) => { const all = p.locator('.bd-b'); for (let i = 0; i < await all.count(); i++) { const t = (await all.nth(i).locator('.bd-tag').first().textContent().catch(() => '')) || '', r = await all.nth(i).boundingBox(); if (re.test(t) && r && r.y > 0 && r.y + r.height < 1380) return all.nth(i) } return null }
  const num = await vis(/^Number/), head = await vis(/^Heading/); assert.ok(num && head, 'a number block and a heading are on screen')
  const over = async (loc) => { const tb = await loc.boundingBox(); await p.mouse.move(tb.x + tb.width / 2, tb.y + tb.height / 2, { steps: 6 }); await p.mouse.move(tb.x + tb.width / 2 + 4, tb.y + tb.height / 2 + 4, { steps: 3 }) }
  await p.mouse.move(sb.x + 20, sb.y + 10); await p.mouse.down()
  await over(num); assert.equal(await p.locator('.bd-b.drop').count(), 1, 'the block that can show the source lights up'); assert.equal(await p.locator('.bd-ghost').count(), 0, 'no ghost over a block that takes the drop')
  await over(head); assert.equal(await p.locator('.bd-b.refuse').count(), 1, 'a block that cannot show it says no'); assert.equal(await p.locator('.bd-b.drop').count(), 0, 'and does not light up'); assert.equal(await p.locator('.bd-ghost').count(), 0, 'and no ghost promises a drop that would be refused')
  await p.mouse.up(); await p.waitForTimeout(200); assert.equal(await p.locator('.bd-b.refuse').count(), 0, 'nothing is left marked after the drop')
  step('source drag: receiving block lights up, a block that cannot show it refuses, state clears')

  assert.deepEqual(errs, [], 'page errors: ' + errs.join('; '))
  await browser.close(); console.log('builder_drag_check: all passed')
})().catch((e) => { console.error('FAIL', e.message); process.exit(1) })
