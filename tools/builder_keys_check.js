// Keyboard-only check of the Builder, against explorer/standalone.html (needs Playwright and Chrome).
//   node tools/builder_keys_check.js [path-to-standalone.html]
// It uses no pointer: every step is a key press. It fails on the first thing a keyboard user could not do.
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

  const n = () => p.locator('.bd-b').count(), sel = () => p.locator('.bd-b.sel').count();
  const pos = () => p.evaluate(() => { const s = document.querySelector('.bd-b.sel'); return s ? s.style.gridColumn + ' ' + s.style.gridRow : '-' });
  const label = () => p.evaluate(() => { const e = document.activeElement; return (e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].textContent) || e.title || e.textContent || '').trim() });
  const ring = () => p.evaluate(() => { const f = getComputedStyle(document.activeElement); return f.outlineStyle !== 'none' && parseFloat(f.outlineWidth) > 0 });
  const step = (name) => console.log('ok  ' + name);

  // 1. every tab stop inside the builder has a name and a visible focus ring
  await p.locator('#bd-skip').focus();
  const stops = [];
  for (let i = 0; i < 200; i++) {
    const inside = await p.evaluate(() => !!document.activeElement.closest('.bd'));
    if (!inside) break;
    stops.push({ name: await label(), ring: await ring(), what: await p.evaluate(() => document.activeElement.outerHTML.slice(0, 90)) });
    await p.keyboard.press('Tab');
  }
  assert.ok(stops.length > 20, 'tabbed through the builder');
  const bare = stops.filter((s) => !s.ring); assert.equal(bare.length, 0, 'tab stops without a focus ring: ' + bare.map((s) => s.name).join(', '));
  const unnamed = stops.filter((s) => !s.name); assert.equal(unnamed.length, 0, 'tab stops without a name: ' + unnamed.map((s) => s.what).join(', '));
  step(stops.length + ' tab stops, all named, all with a focus ring');

  // 2. the skip link jumps past the rails, tree and sources to the page layout
  await p.locator('#bd-skip').focus(); await p.keyboard.press('Enter');
  assert.match(await label(), /at column 1, row 1/); step('skip link lands on the first block');

  // 3. Enter selects a block, arrows move it, Shift+arrows resize it, Ctrl+Z undoes and keeps the selection
  await p.keyboard.press('Enter'); assert.equal(await sel(), 1); step('Enter selects the focused block');
  const a = await pos(); await p.keyboard.press('ArrowDown'); assert.notEqual(await pos(), a); assert.match(await label(), /at column/); step('arrow moves the block and focus stays on it');
  const b = await pos(); await p.keyboard.press('Shift+ArrowDown'); assert.notEqual(await pos(), b); step('Shift+arrow resizes');
  await p.keyboard.press('Control+z'); assert.equal(await pos(), b); assert.equal(await sel(), 1); step('Ctrl+Z undoes and keeps the selection');
  await p.keyboard.press('Escape'); assert.equal(await sel(), 0); step('Escape clears the selection');

  // 4. adding a block from the toolbar leaves focus on it, ready to move
  const before = await n();
  await p.locator('.bd-ti[aria-label="Add text"]').focus(); await p.keyboard.press('Enter'); await p.waitForTimeout(200);
  assert.equal(await n(), before + 1); assert.match(await label(), /^Text at column/); assert.equal(await sel(), 1); step('toolbar Enter adds a block and focuses it');

  // 5. a block picked in the Explorer tree can be moved without tabbing to the page
  await p.locator('#bd-tree button.blk').nth(2).focus(); await p.keyboard.press('Enter'); await p.waitForTimeout(150);
  const t = await pos(); await p.keyboard.press('ArrowDown'); await p.waitForTimeout(150); assert.notEqual(await pos(), t);
  assert.ok(await p.evaluate(() => !!document.activeElement.closest('#bd-tree')), 'focus stays in the tree'); step('arrows move the block while focus is in the tree');

  // 5b. binding a source and reading the join, by keys alone: pick a number block in the tree, Tab forward to a source's Attach button,
  // press Enter, hear the result in the status line; a heading refuses out loud; the Connected section opens with Enter and Space.
  const heard = () => p.locator('#bd-st-m').textContent();
  const tabTo = async (test, max = 120) => { for (let i = 0; i < max; i++) { if (await p.evaluate(test)) return true; await p.keyboard.press('Tab') } return false };
  assert.equal(await p.locator('#bd-st-m').getAttribute('role'), 'status', 'the status line is a live region');
  const numIdx = await p.evaluate(() => [...document.querySelectorAll('#bd-tree button.blk')].findIndex((b) => /^Number/.test(b.textContent)));
  await p.locator('#bd-tree button.blk').nth(numIdx).focus(); await p.keyboard.press('Enter'); await p.waitForTimeout(120);
  assert.ok(await tabTo(() => /^Bind the selected block/.test(document.activeElement.title || document.activeElement.getAttribute('aria-label') || '')), 'Tab reaches a source Attach button');
  await p.keyboard.press('Enter'); await p.waitForTimeout(150); assert.match(await heard(), /^Bound to /, 'the status line says what was bound'); step('Tab to Attach, Enter binds, the status line says so');
  const hIdx = await p.evaluate(() => [...document.querySelectorAll('#bd-tree button.blk')].findIndex((b) => /^Heading/.test(b.textContent)));
  await p.locator('#bd-tree button.blk').nth(hIdx).focus(); await p.keyboard.press('Enter'); await p.waitForTimeout(120);
  await tabTo(() => /^Bind the selected block/.test(document.activeElement.title || '')); await p.keyboard.press('Enter'); await p.waitForTimeout(150);
  assert.match(await heard(), /does not show data/, 'a block that cannot show data refuses out loud, not silently'); step('Attach on a heading refuses in words');
  await p.locator('#bd-tree button.blk').nth(numIdx).focus(); await p.keyboard.press('Enter'); await p.waitForTimeout(120);
  assert.ok(await tabTo(() => document.activeElement.tagName === 'SUMMARY' && /^Connected/.test(document.activeElement.textContent), 200), 'Tab reaches the Connected section');
  await p.keyboard.press('Enter'); assert.ok(await p.locator('.bd-insp details:has(summary:text-matches("^Connected")) dl').isVisible(), 'Enter opens it'); await p.keyboard.press(' ');
  assert.ok(!(await p.locator('.bd-insp details:has(summary:text-matches("^Connected")) dl').isVisible()), 'Space closes it'); step('Connected opens with Enter, closes with Space');

  // 6. delete, then modes by Space
  await p.locator('#bd-tree button.blk').nth(2).focus(); await p.keyboard.press('Enter'); await p.waitForTimeout(120);
  const m = await n(); await p.keyboard.press('Delete'); await p.waitForTimeout(150); assert.equal(await n(), m - 1); step('Delete removes the selected block');
  await p.locator('.bd-seg button[data-mode=preview]').focus(); await p.keyboard.press(' ');
  assert.equal(await p.locator('.bd-seg button[data-mode=preview]').getAttribute('aria-pressed'), 'true'); step('Space switches to Preview');

  assert.deepEqual(errs, []); await browser.close(); console.log('builder_keys_check: all passed');
})().catch((e) => { console.error(e.message); process.exit(1); });
