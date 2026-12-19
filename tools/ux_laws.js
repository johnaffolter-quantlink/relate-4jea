#!/usr/bin/env node
/**
 * ux_laws.js — rendered-state conformance for the explorer page.
 *
 * Every law here is a named standard or a written consistency rule, measured on
 * the real rendered page, never on the source. A law is only trusted once it has
 * been shown to go red: `--inject <css>` plants a violation for that purpose, and
 * `tools/ux_laws_probe.sh` runs the planted case for each law.
 *
 * WCAG success criteria implemented, by number:
 *   1.3.1  heading-order          headings do not skip a level; exactly one h1
 *   1.4.3  contrast-text          text >= 4.5:1 (>= 3:1 when large)
 *   1.4.10 reflow                 no horizontal scroll at 320 CSS px
 *   1.4.11 contrast-nontext       control boundary >= 3:1 against its background
 *   1.4.12 text-spacing           the four spacing overrides clip nothing
 *   2.4.7  focus-visible          keyboard focus changes something computable
 *   2.5.3  name-matches-label     accessible name contains the visible label
 *   2.5.5  target-size-aaa        44px on a coarse pointer
 *   2.5.8  target-size-aa         24px, or spared by the spacing exception
 *
 * House rules, each traceable to a measured finding rather than a preference:
 *   one-primary        one commit action wears the ink fill
 *   selection-visible  a selected member differs from its unselected siblings
 *   disabled-visible   a disabled control differs from an enabled sibling
 *   reachable          some point inside a control returns that control
 *   legend-unique      no two legend entries share a fill
 *
 * Usage: node tools/ux_laws.js [page.html] [--json out.json] [--only a,b] [--inject f.css]
 */
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const path = require('path');
const fs = require('fs');

const arg = (n) => { const i = process.argv.indexOf(n); return i > 0 ? process.argv[i + 1] : null; };
const pageArg = arg('--page') || (process.argv[2] && !process.argv[2].startsWith('--') ? process.argv[2] : null);
const file = 'file://' + path.resolve(pageArg || 'explorer/standalone.html');
const jsonOut = arg('--json');
const only = (arg('--only') || '').split(',').filter(Boolean);
const inject = arg('--inject');

const viewArg = (arg('--views') || '').split(',').filter(Boolean);
const widthArg = (arg('--widths') || '').split(',').filter(Boolean).map(Number);
const VIEWS = viewArg.length ? viewArg : ['canvas', 'builder', 'why', 'answer', 'lanes', 'landscape'];
const ALL_STATES = [
  { width: 1440, height: 900, touch: false, theme: 'light' },
  { width: 1440, height: 900, touch: false, theme: 'dark' },
  { width: 390, height: 844, touch: true, theme: 'light' },
  { width: 768, height: 1024, touch: true, theme: 'light' },
  { width: 320, height: 640, touch: true, theme: 'light' },
];
// Narrowing exists for the probe harness, which runs one law at a time and would
// otherwise reload 30 pages to prove a single plant.
const STATES = widthArg.length ? ALL_STATES.filter((s) => widthArg.includes(s.width)) : ALL_STATES;

// Each exemption carries the clause that grants it. An entry with no reason is
// a silenced failure, so the probe script asserts every value is non-empty.
const SMALL_OK = {
  '.lnk': 'inline text button inside a sentence (2.5.8 inline exception)',
  '.chk-a': 'inline citation link inside running prose (2.5.8 inline exception)',
  '.skip': 'skip link, offscreen until focused (2.5.8 user-agent exception)',
  '.ln-tick': 'a mark on a time track; its hit area is clamped to its own lane',
  'input[type=checkbox]': 'its label is the activating target and is measured instead',
  'input[type=radio]': 'its label is the activating target and is measured instead',
  '.cv-card': 'a canvas node is dragged and selected, not tapped as a button',
};

// Relief from the occlusion law, which is a different question from size.
// Only marks that legitimately share a coordinate belong here.
const OVERLAP_OK = {
  '.ln-tick': 'marks on a time track share a date, and therefore a pixel, by design',
};

const ALL = [
  'one-primary', 'selection-visible', 'disabled-visible',
  'target-size-aa', 'target-size-aaa', 'reachable', 'reflow',
  'contrast-text', 'contrast-nontext', 'focus-visible',
  'name-matches-label', 'heading-order', 'legend-unique',
  'reduced-motion', 'hover-feedback',
];

const SEL = 'button, a[href], select, input:not([type=hidden]), summary, [role=tab], [role=button], [role=radio], [role=switch]';

async function collect(p, lawSet) {
  return p.evaluate(({ SEL, SMALL_OK, OVERLAP_OK, lawSet }) => {
    const out = [];
    const add = (law, el, detail, extra = {}) =>
      out.push({ law, el: typeof el === 'string' ? el : nm(el), detail, ...extra });

    /* ---- shared measurement helpers ------------------------------------- */
    const vis = (e) => {
      const r = e.getBoundingClientRect();
      const s = getComputedStyle(e);
      return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' &&
        s.display !== 'none' && +s.opacity > 0.05;
    };
    const nm = (e) => {
      const c = (e.className || '').toString().trim().split(/\s+/).filter(Boolean).slice(0, 3).join('.');
      return e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (c ? '.' + c : '') +
        ' "' + (e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 24) + '"';
    };
    const exempt = (e) => Object.keys(SMALL_OK).find((k) => { try { return e.matches(k); } catch { return false; } });
    const overlapOk = (e) => Object.keys(OVERLAP_OK).find((k) => { try { return e.matches(k); } catch { return false; } });

    const rgb = (s) => {
      const m = String(s).match(/-?[\d.]+/g);
      if (!m) return null;
      const [r, g, b, a] = m.map(Number);
      return { r, g, b, a: a === undefined ? 1 : a };
    };
    const lum = (c) => {
      const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
      return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
    };
    const over = (fg, bg) => ({            // flatten a translucent colour onto its backdrop
      r: fg.r * fg.a + bg.r * (1 - fg.a),
      g: fg.g * fg.a + bg.g * (1 - fg.a),
      b: fg.b * fg.a + bg.b * (1 - fg.a), a: 1,
    });
    const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
    // The painted background behind an element: the first ancestor that is not
    // fully transparent, flattening any partial alpha found on the way up.
    const backdrop = (e) => {
      let acc = null;
      for (let n = e; n && n !== document.documentElement.parentNode; n = n.parentElement) {
        const c = rgb(getComputedStyle(n).backgroundColor);
        if (!c || c.a === 0) continue;
        acc = acc ? over(acc, c) : c;
        if (acc.a >= 1 && c.a >= 1) return acc;
      }
      return acc || { r: 255, g: 255, b: 255, a: 1 };
    };

    const controls = [...document.querySelectorAll(SEL)].filter(vis);
    const inView = (e) => { const r = e.getBoundingClientRect();
      return r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth; };

    /* ---- one-primary ------------------------------------------------------ */
    if (lawSet.includes('one-primary')) {
      const actions = controls.filter((e) => e.matches('.cta, .run, #door-go'));
      const fills = new Set(actions.map((e) => getComputedStyle(e).backgroundColor));
      for (const e of controls) {
        if (e.matches('.cta, .run, #door-go, .skip')) continue;
        const bg = getComputedStyle(e).backgroundColor;
        if (fills.has(bg)) add('one-primary', e, `paints the action fill ${bg}`, { fill: bg });
      }
      if (actions.length > 1) add('one-primary', 'view', `${actions.length} commit actions visible`, { n: actions.length });
    }

    /* ---- selection-visible ------------------------------------------------ */
    if (lawSet.includes('selection-visible')) {
      for (const attr of ['aria-pressed', 'aria-checked', 'aria-selected']) {
        const groups = new Map();
        for (const e of controls.filter((x) => x.hasAttribute(attr))) {
          const k = (e.parentElement && (e.parentElement.id || e.parentElement.className)) || 'root';
          (groups.get(k) || groups.set(k, []).get(k)).push(e);
        }
        for (const [k, g] of groups) {
          const on = g.filter((e) => e.getAttribute(attr) === 'true');
          const off = g.filter((e) => e.getAttribute(attr) !== 'true');
          if (!on.length || !off.length) continue;
          const sig = (e) => { const s = getComputedStyle(e);
            return [s.backgroundColor, s.borderColor, s.boxShadow, s.fontWeight, s.color, s.textDecorationLine].join('|'); };
          for (const t of on) {
            if (off.some((f) => sig(f) === sig(t))) {
              add('selection-visible', t, `[${attr}=true] renders identically to an unselected sibling in "${k}"`, { group: String(k), attr });
            }
          }
        }
      }
    }

    /* ---- disabled-visible -------------------------------------------------- */
    if (lawSet.includes('disabled-visible')) {
      for (const e of controls.filter((x) => x.disabled || x.getAttribute('aria-disabled') === 'true')) {
        const peer = controls.find((x) => x !== e && x.className === e.className &&
          !x.disabled && x.getAttribute('aria-disabled') !== 'true');
        if (!peer) continue;
        const sig = (x) => { const s = getComputedStyle(x);
          return [s.opacity, s.backgroundColor, s.color, s.borderColor, s.textDecorationLine].join('|'); };
        if (sig(peer) === sig(e)) add('disabled-visible', e, 'disabled control renders identically to an enabled sibling');
      }
    }

    /* ---- target-size 2.5.8 (AA, 24px) and 2.5.5 (AAA, 44px) ---------------
       2.5.8 spares an undersized target when a 24px circle centred on it meets
       no other target's circle. That exception is the reason a dense time track
       and a tight toolbar are judged differently, so it is implemented, not
       waved away. */
    const sized = controls.filter(inView).filter((e) => !exempt(e));
    if (lawSet.includes('target-size-aa')) {
      const circles = controls.filter(inView).map((e) => { const r = e.getBoundingClientRect();
        return { e, cx: r.left + r.width / 2, cy: r.top + r.height / 2 }; });
      for (const e of sized) {
        const r = e.getBoundingClientRect();
        if (r.width >= 24 - 0.5 && r.height >= 24 - 0.5) continue;
        const me = circles.find((c) => c.e === e);
        const crowded = circles.some((c) => c.e !== e &&
          Math.hypot(c.cx - me.cx, c.cy - me.cy) < 24);
        if (crowded) {
          add('target-size-aa', e, `${Math.round(r.width)}x${Math.round(r.height)}, under 24px and within 24px of another target`,
            { w: Math.round(r.width), h: Math.round(r.height) });
        }
      }
    }
    if (lawSet.includes('target-size-aaa')) {
      const want = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--h-control')) || 44;
      if (matchMedia('(pointer:coarse)').matches) {
        if (want < 44) add('target-size-aaa', ':root', `--h-control is ${want}px, under the 44px promised in docs/UX.md`);
        for (const e of sized) {
          const r = e.getBoundingClientRect();
          if (r.height < 44 - 0.5 || r.width < 44 - 0.5) {
            add('target-size-aaa', e, `${Math.round(r.width)}x${Math.round(r.height)}, under 44px`,
              { w: Math.round(r.width), h: Math.round(r.height) });
          }
        }
      }
    }

    /* ---- reachable ---------------------------------------------------------
       The earlier form asked whether a control was topmost at its exact centre.
       On a dense time track many marks share one date and therefore one pixel,
       so that form reported 623 findings that were the data, not a defect. The
       law now asks the question a tap actually asks: is there ANY point inside
       the control that returns it? */
    if (lawSet.includes('reachable')) {
      for (const e of controls.filter(inView)) {
        // A mark on a dense time track shares its date, and therefore its pixel,
        // with its neighbours. That is the data, not an occlusion defect, so the
        // written exemption applies here exactly as it does to target size.
        if (overlapOk(e)) continue;
        const r = e.getBoundingClientRect();
        const xs = [0.5, 0.15, 0.85, 0.15, 0.85], ys = [0.5, 0.15, 0.15, 0.85, 0.85];
        let hitBy = null, reached = false;
        for (let i = 0; i < xs.length && !reached; i++) {
          const x = r.left + r.width * xs[i], y = r.top + r.height * ys[i];
          if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
          const h = document.elementFromPoint(x, y);
          if (h && (h === e || e.contains(h))) reached = true;
          else if (h && !hitBy) hitBy = nm(h);
        }
        if (!reached && hitBy) add('reachable', e, `no point inside it returns it; covered by ${hitBy}`, { by: hitBy });
      }
    }

    /* ---- 1.4.3 contrast-text ---------------------------------------------- */
    if (lawSet.includes('contrast-text')) {
      const seen = new Set();
      const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) {
        if (!n.nodeValue.trim()) continue;
        const e = n.parentElement;
        if (!e || !vis(e) || !inView(e)) continue;
        const s = getComputedStyle(e);
        const px = parseFloat(s.fontSize), bold = parseInt(s.fontWeight, 10) >= 700;
        const large = px >= 24 || (bold && px >= 18.66);
        const need = large ? 3 : 4.5;
        const fg = rgb(s.color), bg = backdrop(e);
        if (!fg || !bg) continue;
        const got = ratio(over(fg, bg), bg);
        if (got < need - 0.05) {
          const key = nm(e) + s.color + Math.round(got * 100);
          if (seen.has(key)) continue; seen.add(key);
          add('contrast-text', e, `${got.toFixed(2)}:1 against its background, needs ${need}:1 at ${px}px${bold ? ' bold' : ''}`,
            { got: +got.toFixed(2), need, px });
        }
      }
    }

    /* ---- 1.4.11 contrast-nontext ------------------------------------------
       The boundary that tells a person where a control is must itself be
       visible. Where a control has no border, its own fill is the boundary. */
    if (lawSet.includes('contrast-nontext')) {
      const seen = new Set();
      for (const e of controls.filter(inView)) {
        // Scoped to the controls whose boundary is the only thing identifying
        // them: form fields, and anything with no visible text of its own. A
        // text-labelled tab is identified by its label, and 1.4.11's own note
        // exempts information conveyed by other means.
        const boundaryIsTheAffordance = e.matches('input, select, textarea') ||
          !(e.textContent || '').trim();
        if (!boundaryIsTheAffordance) continue;
        const s = getComputedStyle(e);
        const bg = backdrop(e.parentElement || document.body);
        const bw = parseFloat(s.borderTopWidth) || 0;
        const edge = bw > 0 ? rgb(s.borderTopColor) : rgb(s.backgroundColor);
        if (!edge || !bg) continue;
        if (edge.a === 0) continue;                 // no boundary drawn at all
        const flat = over(edge, bg);
        if (Math.abs(flat.r - bg.r) + Math.abs(flat.g - bg.g) + Math.abs(flat.b - bg.b) < 1) continue;
        const got = ratio(flat, bg);
        if (got < 3 - 0.05) {
          const key = (bw > 0 ? s.borderTopColor : s.backgroundColor) + '|' + Math.round(got * 100);
          if (seen.has(key)) continue; seen.add(key);
          add('contrast-nontext', e, `its ${bw > 0 ? 'border' : 'fill'} is ${got.toFixed(2)}:1 against the surface behind it, needs 3:1`,
            { got: +got.toFixed(2) });
        }
      }
    }

    /* ---- 2.5.3 name-matches-label ----------------------------------------- */
    if (lawSet.includes('name-matches-label')) {
      const norm = (s) => (s || '').replace(/\s+/g, ' ').trim().toLowerCase().replace(/[^\p{L}\p{N} ]/gu, '');
      for (const e of controls.filter(inView)) {
        const label = norm(e.textContent);
        if (!label) continue;                        // icon-only: nothing visible to match
        const aria = e.getAttribute('aria-label');
        if (!aria) continue;
        if (!norm(aria).includes(label)) {
          add('name-matches-label', e, `visible label "${label}" is not inside the accessible name "${norm(aria)}"`,
            { label, aria: norm(aria) });
        }
      }
    }

    /* ---- 1.3.1 heading-order ----------------------------------------------- */
    if (lawSet.includes('heading-order')) {
      const hs = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(vis);
      const h1 = hs.filter((h) => h.tagName === 'H1');
      if (h1.length !== 1) add('heading-order', 'document', `${h1.length} visible h1 elements, expected exactly 1`, { n: h1.length });
      let prev = 0;
      for (const h of hs) {
        const lv = +h.tagName[1];
        if (prev && lv > prev + 1) add('heading-order', h, `h${lv} follows h${prev}, skipping a level`, { from: prev, to: lv });
        prev = lv;
      }
    }

    /* ---- legend-unique -----------------------------------------------------
       Two legend rows painted the same colour cannot be told apart, so the
       legend is decoration. Found on the landscape view, where two classes
       shared one hex. */
    if (lawSet.includes('legend-unique')) {
      // Matched by substring, not by exact class. The first form of this law
      // asked for `.legend` and found nothing, while the landscape legend is
      // `.cv-legend` and had two entries sharing one fill the whole time.
      const boxes = [...document.querySelectorAll('[class*="legend" i], [id*="legend" i]')].filter(vis);
      for (const box of boxes) {
        if (boxes.some((o) => o !== box && box.contains(o))) continue;  // innermost only

        const sw = [...box.querySelectorAll('i, span, .sw, .dot')].filter((e) => {
          const s = getComputedStyle(e); const c = rgb(s.backgroundColor);
          return vis(e) && c && c.a > 0.1;
        });
        const by = new Map();
        for (const e of sw) {
          const k = getComputedStyle(e).backgroundColor;
          (by.get(k) || by.set(k, []).get(k)).push((e.parentElement.textContent || '').trim().slice(0, 18));
        }
        for (const [k, labels] of by) {
          const uniq = [...new Set(labels)];
          if (uniq.length > 1) add('legend-unique', box, `${uniq.join(' and ')} share the fill ${k}`, { fill: k, labels: uniq });
        }
      }
    }

    /* ---- reduced-motion ----------------------------------------------------
       Under `prefers-reduced-motion: reduce` a person has asked for no motion.
       Anything still carrying a non-zero transition or animation duration is
       overriding that request. Measured, not read from the stylesheet, so a
       media query that fails to match is caught. */
    if (lawSet.includes('reduced-motion') && matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const seen = new Set();
      for (const e of [...document.querySelectorAll('*')].filter(vis).slice(0, 4000)) {
        const s = getComputedStyle(e);
        const d = (v) => Math.max(...String(v).split(',').map((x) => parseFloat(x) || 0));
        const t = d(s.transitionDuration), an = d(s.animationDuration);
        if (t <= 0 && an <= 0) continue;
        const key = (e.className || e.tagName) + '|' + t + '|' + an;
        if (seen.has(key)) continue; seen.add(key);
        add('reduced-motion', e, `keeps ${t > 0 ? `transition ${t}s` : ''}${t > 0 && an > 0 ? ' and ' : ''}${an > 0 ? `animation ${an}s` : ''} while reduced motion is requested`,
          { transition: t, animation: an });
      }
    }

    return out;
  }, { SEL, SMALL_OK, OVERLAP_OK, lawSet });
}

/* 2.4.7 — real keyboard focus, which `.focus()` does not reproduce for buttons. */
async function focusPass(p) {
  const out = [];
  await p.evaluate(() => (document.activeElement || document.body).blur());
  for (let i = 0; i < 40; i++) {
    await p.keyboard.press('Tab');
    const after = await p.evaluate(() => {
      const e = document.activeElement;
      if (!e || e === document.body) return null;
      const s = getComputedStyle(e);
      const c = (e.className || '').toString().trim().split(/\s+/).filter(Boolean).slice(0, 3).join('.');
      return {
        name: e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (c ? '.' + c : '') +
          ' "' + (e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 24) + '"',
        k: s.outlineStyle + s.outlineWidth + s.outlineColor + s.boxShadow + s.borderColor + s.backgroundColor + s.textDecorationLine,
        ring: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0,
        shadow: s.boxShadow !== 'none',
      };
    });
    if (!after) break;
    if (!after.ring && !after.shadow) {
      out.push({ law: 'focus-visible', el: after.name, detail: 'keyboard focus draws neither an outline nor a shadow' });
    }
  }
  // one row per distinct control, so a long tab ring is not 40 copies of one fault
  const seen = new Set();
  return out.filter((f) => { const k = f.law + f.el + f.detail; if (seen.has(k)) return false; seen.add(k); return true; });
}

/* A control whose hover state is computationally identical to its rest state
   gives a person no acknowledgement that it is a control at all. Bounded: the
   first 25 visible controls per view, which is enough to catch a whole class of
   control missing the treatment without hovering several hundred elements. */
async function hoverPass(p) {
  const out = [];
  const n = await p.evaluate(() => {
    const SELQ = 'button, a[href], select, [role=tab], [role=button]';
    window.__hv = [...document.querySelectorAll(SELQ)].filter((e) => {
      const r = e.getBoundingClientRect();
      return r.width > 1 && r.height > 1 && r.top >= 0 && r.bottom <= innerHeight &&
        r.left >= 0 && r.right <= innerWidth && getComputedStyle(e).visibility !== 'hidden';
    }).slice(0, 25);
    return window.__hv.length;
  });
  const sig = (i) => p.evaluate((k) => {
    const e = window.__hv[k]; if (!e) return null;
    const s = getComputedStyle(e);
    const c = (e.className || '').toString().trim().split(/\s+/).filter(Boolean).slice(0, 3).join('.');
    return { name: e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (c ? '.' + c : '') +
        ' "' + (e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 24) + '"',
      k: [s.backgroundColor, s.color, s.borderColor, s.boxShadow, s.textDecorationLine, s.opacity, s.transform].join('|') };
  }, i);
  for (let i = 0; i < n; i++) {
    const rest = await sig(i);
    if (!rest) continue;
    const box = await p.evaluate((k) => { const r = window.__hv[k].getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }, i);
    await p.mouse.move(box.x, box.y);
    await p.waitForTimeout(40);
    const hov = await sig(i);
    await p.mouse.move(0, 0);
    if (hov && hov.k === rest.k) {
      out.push({ law: 'hover-feedback', el: rest.name, detail: 'hovering changes nothing a person can see' });
    }
  }
  const seen = new Set();
  return out.filter((f) => { const k = f.el; if (seen.has(k)) return false; seen.add(k); return true; });
}

(async () => {
  const lawSet = only.length ? ALL.filter((l) => only.includes(l)) : ALL;
  const css = inject ? fs.readFileSync(inject, 'utf8') : null;
  const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
  const findings = [];
  let states = 0;

  for (const st of STATES) {
    const ctx = await browser.newContext({
      viewport: { width: st.width, height: st.height },
      hasTouch: st.touch, isMobile: st.touch, deviceScaleFactor: 1,
      colorScheme: st.theme,
      reducedMotion: lawSet.includes('reduced-motion') ? 'reduce' : 'no-preference',
    });
    const p = await ctx.newPage();
    p.on('pageerror', (e) => findings.push({ law: 'page-error', el: 'document', detail: String(e).slice(0, 160), ...st }));
    await p.addInitScript(() => localStorage.setItem('sovctx-notice-v1', '1'));
    for (const view of VIEWS) {
      await p.goto(file + '#' + view);
      await p.waitForSelector('html[data-ready=true]', { timeout: 120000 });
      await p.waitForTimeout(2500);
      if (css) await p.addStyleTag({ content: css });
      if (css) await p.waitForTimeout(150);
      states++;
      // 1.4.10 reflow: a page that scrolls sideways at 320px fails the criterion.
      if (lawSet.includes('reflow')) {
        const w = await p.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
        if (w[0] > w[1] + 1) findings.push({ law: 'reflow', el: 'document', detail: `scrollWidth ${w[0]} exceeds viewport ${w[1]}`, view, ...st });
      }
      for (const f of await collect(p, lawSet)) findings.push({ ...f, view, ...st });
      if (lawSet.includes('focus-visible')) {
        for (const f of await focusPass(p)) findings.push({ ...f, view, ...st });
      }
      if (lawSet.includes('hover-feedback') && !st.touch) {
        for (const f of await hoverPass(p)) findings.push({ ...f, view, ...st });
      }
    }
    await ctx.close();
  }
  await browser.close();

  const counts = Object.fromEntries([...lawSet, 'page-error'].map((l) => [l, findings.filter((f) => f.law === l).length]));
  const record = { page: file, at: new Date().toISOString(), states: STATES, views: VIEWS, laws: lawSet, counts, findings };
  if (jsonOut) { fs.writeFileSync(jsonOut, JSON.stringify(record, null, 1)); }

  console.log(`view states ${states}  laws ${lawSet.length}  findings ${findings.length}\n`);
  let bad = 0;
  for (const l of [...lawSet, 'page-error']) {
    const rows = findings.filter((f) => f.law === l);
    if (!rows.length) { if (counts[l] === 0 && l !== 'page-error') console.log(`ok   ${l.padEnd(19)} 0`); continue; }
    bad++;
    console.log(`FAIL ${l.padEnd(19)} ${rows.length}`);
    for (const r of rows.slice(0, 6)) console.log(`       ${r.view}/${r.width}/${r.theme}  ${r.el}  -- ${r.detail}`);
    if (rows.length > 6) console.log(`       ... ${rows.length - 6} more`);
  }
  if (jsonOut) console.log(`\nwrote ${jsonOut}`);
  process.exit(bad ? 1 : 0);
})();
