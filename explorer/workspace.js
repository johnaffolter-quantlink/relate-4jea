/* sovctx workspace layer: one selection, one evidence view, one palette, receipts you can check.
 *
 * Inlined into the explorer's module script by sovctx.export (placeholder __WORKSPACE_JS__), so it shares `Q`, `go`,
 * `$`, `esc`, `APPS`, `cur` and `ASOF` with the template. The first half is pure (no DOM, no Relate) and is unit
 * tested under Node (tests/test_workspace_js.py). The second half builds the DOM and only runs in the page.
 *
 * Why it exists: Ask, Canvas and Review each had their own way to look at a node. This gives them one evidence view
 * (live Cypher, bounded and parameterized, nothing run on pointer movement) and one record of a decision: a receipt
 * that carries the evidence it was made on and a hash, so a later reader can tell it was not edited.
 */

/* ------------------------------------------------------------------ pure core */

/** JSON with object keys sorted, so the same facts always hash the same. */
function canonicalJson(v) {
  if (v === null || typeof v !== 'object') return JSON.stringify(v === undefined ? null : v)
  if (Array.isArray(v)) return '[' + v.map(canonicalJson).join(',') + ']'
  return '{' + Object.keys(v).sort().filter((k) => v[k] !== undefined).map((k) => JSON.stringify(k) + ':' + canonicalJson(v[k])).join(',') + '}'
}

/** SHA-256 as hex through WebCrypto; `fnv1a:` (a checksum, not a hash) where WebCrypto is unavailable (an insecure origin). */
async function sovDigest(text) {
  try {
    if (typeof crypto !== 'undefined' && crypto.subtle) {
      const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
      return 'sha256:' + [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('')
    }
  } catch (e) { /* fall through to the checksum */ }
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0 }
  return 'fnv1a:' + h.toString(16).padStart(8, '0')
}

const VERDICTS = ['confirmed', 'dismissed', 'needs-info']

/**
 * A decision, with the evidence it was made on. The hash covers everything except `id` and `hash`, and the id is
 * derived from the hash, so changing any field (the reason, a support, a date) is detectable by `verifyReceipt`.
 */
async function makeReceipt({ node, verdict, reason, evidence, at, asof, author }) {
  if (!node) throw new Error('A receipt needs the node it is about.')
  if (!VERDICTS.includes(verdict)) throw new Error('Verdict must be one of ' + VERDICTS.join(', ') + '.')
  const why = String(reason || '').trim()
  if (!why) throw new Error('A reason is required.')
  const body = { v: 1, node, verdict, reason: why, author: author || 'local', at: at || new Date().toISOString(), asof: asof || null, evidence: evidence || {} }
  const hash = await sovDigest(canonicalJson(body))
  return { ...body, id: 'rcpt:' + hash.replace(/^[a-z0-9]+:/, '').slice(0, 12), hash }
}

/** True when the receipt still hashes to what it says. */
async function verifyReceipt(r) {
  if (!r || !r.hash) return false
  const { id, hash, ...body } = r
  return (await sovDigest(canonicalJson(body))) === hash && id === 'rcpt:' + hash.replace(/^[a-z0-9]+:/, '').slice(0, 12)
}

/**
 * Order commands for a typed query: a whole-word start beats a prefix of the label beats a substring, and ties keep
 * the order given (so destinations stay above nodes). An empty query keeps everything in order.
 */
function rankCommands(items, query) {
  const q = String(query || '').trim().toLowerCase()
  if (!q) return items.slice()
  const scored = []
  items.forEach((it, i) => {
    const t = (it.label + ' ' + (it.hint || '')).toLowerCase()
    const label = it.label.toLowerCase()
    let s = -1
    if (label === q) s = 0
    else if (label.startsWith(q)) s = 1
    else if (t.split(/[^a-z0-9§.]+/).some((w) => w.startsWith(q))) s = 2
    else if (t.includes(q)) s = 3
    if (s >= 0) scored.push([s, i, it])
  })
  return scored.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((x) => x[2])
}

/** Year of a date-ish value ("2023", "2023-06-01", 2023) or null. */
function yearOf(v) {
  const m = /^(\d{4})/.exec(String(v == null ? '' : v))
  return m ? +m[1] : null
}

/**
 * Plot dated changes against an as-of year. Pure: returns marks in 0..1 plus which side of the as-of line each is on,
 * so dragging the slider redraws without touching the database.
 */
function timelineModel(events, decided, asOf) {
  const ys = events.map((e) => yearOf(e.at)).filter((y) => y != null)
  if (decided != null) ys.push(decided)
  if (!ys.length) return { empty: true }
  const lo = Math.min(...ys), hi = Math.max(...ys, lo + 1)
  const x = (y) => (y - lo) / (hi - lo)
  return {
    empty: false, lo, hi, asOf: Math.min(Math.max(asOf == null ? hi : asOf, lo), hi),
    decided: decided == null ? null : { year: decided, x: x(decided) },
    marks: events.map((e) => ({ id: e.id, kind: e.kind, year: yearOf(e.at), x: yearOf(e.at) == null ? null : x(yearOf(e.at)), after: decided != null && yearOf(e.at) != null && yearOf(e.at) > decided })).filter((m) => m.x != null),
    seen: (y) => y <= Math.min(Math.max(asOf == null ? hi : asOf, lo), hi),
  }
}

/** Receipts as CSV, one row per receipt, quotes doubled. */
function receiptsCsv(list) {
  const q = (v) => '"' + String(v == null ? '' : v).split('"').join('""') + '"'
  const cols = ['id', 'node', 'verdict', 'reason', 'at', 'asof', 'author', 'hash']
  return cols.join(',') + '\n' + list.map((r) => cols.map((c) => q(r[c])).join(',')).join('\n')
}

/* ---- canvas tools: pure parts (unit tested) ---- */

/** Ray casting. `poly` is [[x,y],...]; fewer than 3 points encloses nothing. */
function pointInPolygon(x, y, poly) {
  if (!poly || poly.length < 3) return false
  let inside = false
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j]
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside
  }
  return inside
}

/** Ids of cards whose centre lies inside the lasso. `rects` is {id:{x,y,w,h}}. */
function cardsInPolygon(rects, poly) {
  return Object.keys(rects).filter((id) => { const r = rects[id]; return pointInPolygon(r.x + r.w / 2, r.y + r.h / 2, poly) })
}

/** Drop points closer than `min` to the previous kept one, so a long lasso stays cheap to test and draw. */
function thinPoints(points, min) {
  const out = []
  for (const p of points) { const q = out[out.length - 1]; if (!q || Math.hypot(p[0] - q[0], p[1] - q[1]) >= min) out.push(p) }
  return out
}

/** A new link list with a→b of type `t`, or null when it would be a self link or a repeat. */
function addLink(links, a, b, t) {
  if (!a || !b || a === b) return null
  if (links.some((l) => l.a === a && l.b === b && l.t === t)) return null
  return links.concat([{ a, b, t }])
}

/** Groups left after ungrouping `ids`: any group holding a selected card goes. Frozen cards keep their groups. */
function ungroupIds(groups, ids, frozen) {
  const s = new Set(ids), fz = frozen || new Set()
  return groups.filter((g) => !g.ids.some((i) => s.has(i) && !fz.has(i)))
}

/**
 * The order a run visits cards: each start, then whatever its TRIGGERS links lead to, breadth first, each card once,
 * so a trigger cycle ends. Only ids in `exists` are visited.
 */
function planRun(links, starts, exists) {
  const next = {}
  links.forEach((l) => { if (l.t === 'TRIGGERS') (next[l.a] = next[l.a] || []).push(l.b) })
  const seen = new Set(), order = []
  const q = starts.filter((s) => exists(s))
  while (q.length) {
    const id = q.shift()
    if (seen.has(id) || !exists(id)) continue
    seen.add(id); order.push(id)
    ;(next[id] || []).forEach((n) => q.push(n))
  }
  return order
}

/** Cards that no TRIGGERS link points at: where a run with nothing selected begins. */
function triggerRoots(ids, links) {
  const hit = new Set(links.filter((l) => l.t === 'TRIGGERS').map((l) => l.b))
  return ids.filter((i) => !hit.has(i))
}

/* ---- analysis helpers (pure, unit tested) ---- */

/** Counts of `values` per bin of width `size`, as [{label, value, from}] ordered by bin. Non-numbers are ignored. */
function histogram(values, size) {
  const nums = values.filter((v) => typeof v === 'number' && isFinite(v) && v >= 0)
  const bins = new Map()
  nums.forEach((v) => { const k = Math.floor(v / size) * size; bins.set(k, (bins.get(k) || 0) + 1) })
  return [...bins.keys()].sort((a, b) => a - b).map((k) => ({ from: k, label: k + '-' + (k + size), value: bins.get(k) }))
}

function median(values) {
  const v = values.filter((x) => typeof x === 'number' && isFinite(x)).sort((a, b) => a - b)
  if (!v.length) return null
  const m = v.length >> 1
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2
}

/**
 * What a card looked like as of a year, from dated facts only.
 * An opinion decided after the year is 'future'; one whose support was amended after it was decided and by the year is
 * 'outdated'. Other cards with an amendment by the year are 'amended'. Nothing dated: 'undated'.
 */
function cardStateAsOf(card, eventYears, asOf) {
  const ev = (eventYears || []).filter((y) => y != null)
  if (card.label === 'Opinion' || card.label === 'Event' || card.label === 'Study') {
    if (card.year == null) return 'undated'
    if (card.year > asOf) return 'future'
    if (card.label === 'Opinion' && ev.some((y) => y > card.year && y <= asOf)) return 'outdated'
    return 'ok'
  }
  if (!ev.length) return 'undated'
  return ev.some((y) => y <= asOf) ? 'amended' : 'ok'
}

/**
 * Place cards on a time axis: x by year, one lane per kind, stacked tracks where cards would overlap. Undated cards go
 * in a column left of the axis. Returns positions plus what the axis needs to draw itself.
 */
function timelineLayout(items, o) {
  o = Object.assign({ px: 28, w: 192, h: 64, gap: 12, laneGap: 40, order: ['Statute', 'Opinion', 'Event'] }, o || {})
  const dated = items.filter((i) => i.year != null), undated = items.filter((i) => i.year == null)
  const lo = dated.length ? Math.min(...dated.map((i) => i.year)) : 0, hi = dated.length ? Math.max(...dated.map((i) => i.year)) : 0
  const labels = [...new Set(items.map((i) => i.label))].sort((a, b) => { const x = o.order.indexOf(a), y = o.order.indexOf(b); return (x < 0 ? 99 : x) - (y < 0 ? 99 : y) || a.localeCompare(b) })
  const pos = {}, lanes = []
  let y = 0
  const undatedX = -(o.w + 80)
  labels.forEach((lab) => {
    const mine = items.filter((i) => i.label === lab)
    const tracks = []
    const place = (it, x) => {
      let k = tracks.findIndex((end) => x >= end + 8)
      if (k < 0) { k = tracks.length; tracks.push(-Infinity) }
      tracks[k] = x + o.w; pos[it.id] = { x, y: y + k * (o.h + o.gap) }
    }
    mine.filter((i) => i.year != null).sort((a, b) => a.year - b.year || String(a.id).localeCompare(String(b.id))).forEach((i) => place(i, Math.round((i.year - lo) * o.px)))
    const ud = mine.filter((i) => i.year == null)
    ud.forEach((i, n) => { const k = Math.floor(n / 1); const track = Math.max(0, tracks.length) + k; pos[i.id] = { x: undatedX, y: y + (n) * (o.h + o.gap) } })
    const rows = Math.max(tracks.length, ud.length, 1)
    lanes.push({ label: lab, y, h: rows * (o.h + o.gap) })
    y += rows * (o.h + o.gap) + o.laneGap
  })
  return { pos, lanes, axis: dated.length ? { lo, hi, px: o.px } : null, undated: undated.length }
}

/** Tick years for an axis: about `n` round steps between lo and hi. */
function axisTicks(lo, hi, n) {
  const span = Math.max(1, hi - lo), raw = span / (n || 8), steps = [1, 2, 5, 10, 20, 25, 50], step = steps.find((s) => s >= raw) || 100
  const out = []
  for (let y = Math.ceil(lo / step) * step; y <= hi; y += step) out.push(y)
  if (!out.length || out[0] !== lo) out.unshift(lo)
  return out
}

/* ---- generative UI bindings: pure resolver, tested under Node ----
 * A prop may be a binding object instead of a literal. Resolved before the catalog check, so the catalog still validates
 * real values. See ontology/ui-catalog.json "$bindings" and ontology/ui-bindings.json. */

const isBinding = (v) => !!v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).some((k) => k[0] === '$')

/** Turn query rows into the value a prop wants. `b` carries the binding's options (div, fixed, strip). */
function shapeRows(rows, as, b) {
  b = b || {}
  const [kind, argStr] = String(as || 'rows').split(/:(.*)/s), args = (argStr || '').split(',').map((s) => s.trim()).filter(Boolean)
  const div = b.div || 1, col = (r, c) => r[c]
  const num = (c) => rows.map((r) => col(r, c)).filter((v) => typeof v === 'number' && isFinite(v))
  const fix = (v) => (v == null ? v : b.fixed != null ? Number(v).toFixed(b.fixed) : v)
  switch (kind) {
    case 'rows': return rows
    case 'count': return rows.length
    case 'value': case 'first': return rows.length ? fix(rows[0][args[0]]) : null
    case 'col': return rows.map((r) => r[args[0]])
    case 'sum': return num(args[0]).reduce((a, v) => a + v, 0)
    case 'peak': { if (!rows.length) return null; const m = rows.reduce((a, r) => (r[args[1]] > a[args[1]] ? r : a), rows[0]); return m[args[0]] + ' (' + m[args[1]] + ')' }
    case 'median': { const m = median(num(args[0]).map((v) => v / div)); return m == null ? null : fix(m) }
    case 'countlt': return num(args[0]).filter((v) => v / div < Number(args[1])).length
    case 'chart': return rows.map((r) => ({ label: String(r[args[0]]), value: r[args[1]] }))
    case 'table': return rows.map((r) => args.map((c) => { const v = r[c]; return b.strip && typeof v === 'string' && v.startsWith(b.strip) ? v.slice(b.strip.length) : v }))
    case 'hist': return histogram(num(args[0]).map((v) => v / div), Number(args[1]) || 1).map((h) => ({ label: h.label, value: h.value }))
    case 'join': return rows.map((r) => r[args[0]] + ' from ' + r[args[1]]).join(', ')
    default: throw new Error('unknown shape ' + as)
  }
}

/** env: { q(id, params) -> rows, state(name) -> value, ref(name) -> value|null, label(term, plural) -> text } */
function resolveValue(v, env, depth) {
  depth = depth || 0
  if (depth > 12) throw new Error('bindings nest too deeply')
  if (Array.isArray(v)) return v.map((x) => resolveValue(x, env, depth + 1))
  if (!v || typeof v !== 'object') return v
  if (!isBinding(v)) { const o = {}; Object.keys(v).forEach((k) => { o[k] = resolveValue(v[k], env, depth + 1) }); return o }
  if ('$q' in v) return shapeRows(env.q(v.$q, resolveValue(v.params || {}, env, depth + 1)), v.as, v)
  if ('$state' in v) { const x = env.state(v.$state); if (x == null) throw new Error('state ' + v.$state + ' has no value'); return v.as === 'text' ? String(x) : x }
  if ('$ref' in v) { const x = env.ref(v.$ref); if (x == null) { if (v.optional) return null; throw new Error('Select a card first.') } return x }
  if ('$label' in v) return env.label(v.$label, !!v.plural)
  if ('$tpl' in v) { const w = {}; Object.keys(v.with || {}).forEach((k) => { w[k] = resolveValue(v.with[k], env, depth + 1) }); return String(v.$tpl).replace(/\{\{(\w+)\}\}/g, (m, k) => (k in w && w[k] != null ? String(w[k]) : '')) }
  throw new Error('unknown binding ' + Object.keys(v).filter((k) => k[0] === '$').join(','))
}

/** Resolve a component tree. A node whose binding fails becomes a red Callout saying why, so one bad query cannot blank the card. */
function resolveSpec(node, env) {
  if (!node || typeof node !== 'object') return node
  let props
  try { props = resolveValue(node.props || {}, env) } catch (e) { return { type: 'Callout', props: { text: 'Cannot draw ' + node.type + ': ' + (e.message || e), tone: 'red' } } }
  const out = { type: node.type, props }
  if (node.children) out.children = node.children.map((c) => resolveSpec(c, env))
  return out
}

/** Every binding in a template with where it sits, for writing its edges into the graph. */
function collectBindings(spec, path, out) {
  out = out || []; path = path || ''
  const walk = (v, p) => {
    if (Array.isArray(v)) { v.forEach((x, i) => walk(x, p + '[' + i + ']')); return }
    if (!v || typeof v !== 'object') return
    if (isBinding(v)) {
      if ('$q' in v) out.push({ path: p, kind: 'query', target: v.$q, as: v.as || 'rows' })
      if ('$state' in v) out.push({ path: p, kind: 'state', target: 'state:' + v.$state })
      if ('$ref' in v) out.push({ path: p, kind: 'ref', target: v.$ref })
      if ('$label' in v) out.push({ path: p, kind: 'label', target: v.$label })
      if ('$tpl' in v) out.push({ path: p, kind: 'template', target: v.$tpl })
      Object.keys(v).forEach((k) => { if (k[0] !== '$' && !['as', 'div', 'fixed', 'strip', 'params', 'with', 'plural', 'optional'].includes(k)) walk(v[k], p + '.' + k) })
      if (v.params) walk(v.params, p + '.params')
      if (v.with) walk(v.with, p + '.with')
      return
    }
    Object.keys(v).forEach((k) => walk(v[k], p ? p + '.' + k : k))
  }
  if (spec && spec.type) {
    const node = (n, p) => { walk(n.props || {}, p + '.props'); (n.children || []).forEach((c, i) => node(c, p + '.children[' + i + ']')) }
    node(spec, path || 'spec')
  }
  return out
}

/** A copy of the spec with every {$ref} replaced by the id it names now, so a saved card keeps pointing at what it was made for. */
function pinRefs(v, env) {
  if (Array.isArray(v)) return v.map((x) => pinRefs(x, env))
  if (!v || typeof v !== 'object') return v
  if ('$ref' in v && isBinding(v)) { const x = env.ref(v.$ref); if (x == null) throw new Error('Select a card first.'); return x }
  const o = {}; Object.keys(v).forEach((k) => { o[k] = pinRefs(v[k], env) }); return o
}

/** Component types a template draws, so USES edges can point at the catalog. */
function componentTypes(spec, out) { out = out || new Set(); if (spec && spec.type) { out.add(spec.type); (spec.children || []).forEach((c) => componentTypes(c, out)) } return out }

/** Node labels a query reads, from its pattern, for READS_KIND edges (label tokens in parentheses). */
function queryKinds(cypher) { return [...new Set([...String(cypher).matchAll(/\(\s*\w*\s*:(\w+)/g)].map((m) => m[1]))] }

const LINK_TYPES = [['NOTE', 'Note'], ['TRIGGERS', 'Triggers'], ['FEEDS', 'Feeds']]
const TONES = ['amber', 'red', 'teal', 'blue']

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { canonicalJson, sovDigest, makeReceipt, verifyReceipt, rankCommands, yearOf, timelineModel, receiptsCsv, VERDICTS, pointInPolygon, cardsInPolygon, thinPoints, addLink, ungroupIds, planRun, triggerRoots, LINK_TYPES, TONES, histogram, median, cardStateAsOf, timelineLayout, axisTicks, isBinding, shapeRows, resolveValue, resolveSpec, collectBindings, componentTypes, queryKinds, pinRefs }
}

/* ------------------------------------------------------------------ the page */

/* ---- canvas tools: the part that touches the canvas. Called once from renderCanvas with its internals. ---- */
function installCanvasTools(api) {
  const { S, cv, W, rect, toW, commit, draw, persist, getSel, setSel, Q, go, fit, flash, GRID, menu, uiEl, bbox } = api
  const T = { mode: 'pointer', linkType: 'NOTE', runs: {}, token: 0, pending: null }
  const btn = (label, key, title) => { const b = uiEl('button', 'cv-btn cv-rb-btn', label); b.type = 'button'; b.dataset.t = key; b.title = title || label; b.setAttribute('aria-label', title || label); return b }
  const rail = uiEl('div', 'cv-rail'); rail.setAttribute('role', 'toolbar'); rail.setAttribute('aria-label', 'Canvas tools'); rail.setAttribute('aria-orientation', 'vertical')
  // Fifteen tools in one column is fifteen things to read before choosing one. They
  // were already separated into four by '|' markers, but an unlabelled 1px line is a
  // weak signal and a screen reader got a flat list of fifteen. Naming each group and
  // spacing them apart means the eye picks a group first and the choice inside it is
  // one of three or four (Hick), and the same four names reach assistive software.
  const GROUPS = [
    ['Select', [['Pointer', 'mode:pointer', 'Pointer (V)'], ['Lasso', 'mode:lasso', 'Lasso select (L). Alt-drag also lassos'], ['Connect', 'mode:connect', 'Connect two cards (C)']]],
    ['Arrange', [['Freeze', 'freeze', 'Freeze or unfreeze the selection (F)'], ['Group', 'group', 'Group the selection (G)'], ['Ungroup', 'ungroup', 'Ungroup the selection (Shift G)'], ['Format', 'format', 'Colour and size of the selection']]],
    ['Run', [['Run', 'run', 'Run the selection, or everything (R)'], ['Stop', 'stop', 'Stop the run (Esc)'], ['Review', 'review', 'Select what needs review']]],
    ['View', [['Overlay', 'overlay', 'Colour cards by staleness, age or a year'], ['By time', 'bytime', 'Lay the cards out along a time axis'], ['Zoom to', 'zoomsel', 'Zoom to the selection (Z)'], ['Keys', 'keys', 'Keyboard shortcuts (?)']]],
  ]
  const btns = {}
  const lab = (group, term, text, hint) => { const x = api.labelFor && api.labelFor(term, false, group, true); return x ? [x.text, x.hint || x.text] : [text, hint || text] }
  GROUPS.forEach(([name, items]) => {
    const g = uiEl('div', 'cv-rgroup'); g.setAttribute('role', 'group'); g.setAttribute('aria-label', name)
    items.forEach((d) => { const [txt, ttl] = lab('tool', d[1].replace('mode:', ''), d[0], d[2]); const b = btn(txt, d[1], ttl); btns[d[1]] = b; g.appendChild(b) })
    rail.appendChild(g)
  })
  cv.appendChild(rail)
  const lasso = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); lasso.setAttribute('class', 'cv-lasso'); lasso.setAttribute('aria-hidden', 'true'); lasso.hidden = true
  lasso.innerHTML = '<polygon class="cv-lp"/><line class="cv-ll" x1="0" y1="0" x2="0" y2="0" hidden/>'
  cv.appendChild(lasso)
  const mm = document.createElement('canvas'); mm.className = 'cv-mm'; mm.width = 168; mm.height = 108; mm.setAttribute('aria-label', 'Minimap. Click or drag to move the view.'); mm.setAttribute('role', 'img'); cv.appendChild(mm)

  const sel = () => [...getSel()].filter((i) => S.cards[i])
  const movable = (ids) => ids.filter((i) => !S.cards[i].locked)

  /* ---- modes ---- */
  function setMode(m) {
    T.mode = m; T.pending = null
    cv.dataset.mode = m
    cv.style.cursor = m === 'pointer' ? '' : 'crosshair'
    sync(); draw()
  }

  /* ---- lasso and connect: capture-phase so the canvas's own drag never starts ---- */
  let gesture = null
  const clientToLocal = (e) => { const R = cv.getBoundingClientRect(); return [e.clientX - R.left, e.clientY - R.top] }
  cv.addEventListener('pointerdown', (e) => {
    if (e.target.closest('.cv-bar,.cv-top,.cv-insp,.cv-menu,.cv-rail,.cv-mm,input,select,textarea')) return
    const lassoNow = T.mode === 'lasso' || (T.mode === 'pointer' && e.altKey)
    const ce = e.target.closest('.cv-card')
    if (lassoNow) {
      e.stopImmediatePropagation(); e.preventDefault()
      gesture = { t: 'lasso', pts: [toW(e.clientX, e.clientY)], add: e.shiftKey, base: new Set(getSel()) }
      lasso.hidden = false; cv.setPointerCapture(e.pointerId); cv.focus({ preventScroll: true }); return
    }
    if (T.mode === 'connect') {
      e.stopImmediatePropagation(); e.preventDefault(); cv.focus({ preventScroll: true })
      if (!ce) { T.pending = null; sync(); return }
      const id = ce.dataset.id
      if (T.pending && T.pending !== id) { finishLink(T.pending, id); return }
      T.pending = id; gesture = { t: 'link', from: id, moved: false }; cv.setPointerCapture(e.pointerId)
      const L = lasso.querySelector('.cv-ll'); L.hidden = false; lasso.hidden = false
      const c = rect(S.cards[id]), p = S.vp; const x = (c.x + c.w / 2) * p.k + p.x, y = (c.y + c.h / 2) * p.k + p.y
      L.setAttribute('x1', x); L.setAttribute('y1', y); L.setAttribute('x2', x); L.setAttribute('y2', y); sync()
    }
  }, true)
  cv.addEventListener('pointermove', (e) => {
    if (!gesture) return
    if (gesture.t === 'lasso') {
      const w = toW(e.clientX, e.clientY), last = gesture.pts[gesture.pts.length - 1]
      if (Math.hypot(w.x - last.x, w.y - last.y) * S.vp.k < 3) return
      gesture.pts.push(w); paintLasso()
    } else if (gesture.t === 'link') {
      const [x, y] = clientToLocal(e); const L = lasso.querySelector('.cv-ll'); L.setAttribute('x2', x); L.setAttribute('y2', y); gesture.moved = true
    }
  }, true)
  const up = (e) => {
    if (!gesture) return
    const g = gesture; gesture = null
    if (g.t === 'lasso') {
      const poly = g.pts.map((p) => [p.x, p.y])
      const rects = {}; Object.keys(S.cards).forEach((i) => { rects[i] = rect(S.cards[i]) })
      const hit = cardsInPolygon(rects, poly)
      setSel(new Set(g.add ? [...g.base, ...hit] : hit))
      lasso.hidden = true; lasso.querySelector('.cv-lp').setAttribute('points', '')
      if (T.mode === 'lasso') flash(hit.length ? hit.length + ' selected.' : 'Nothing inside the loop. Draw around card centres.')
      draw(); return
    }
    if (g.t === 'link') {
      lasso.querySelector('.cv-ll').hidden = true; lasso.hidden = true
      const el = document.elementFromPoint(e.clientX, e.clientY), ce = el && el.closest && el.closest('.cv-card')
      if (g.moved && ce && ce.dataset.id !== g.from) finishLink(g.from, ce.dataset.id)
      else if (!g.moved) sync()
      else { T.pending = null; sync() }
    }
  }
  cv.addEventListener('pointerup', up, true); cv.addEventListener('pointercancel', up, true)
  function paintLasso() {
    const p = S.vp, pts = gesture.pts.map((q) => (q.x * p.k + p.x).toFixed(1) + ',' + (q.y * p.k + p.y).toFixed(1)).join(' ')
    lasso.querySelector('.cv-lp').setAttribute('points', pts)
  }
  function finishLink(a, b) {
    const next = addLink(S.links, a, b, T.linkType)
    T.pending = null
    if (!next) { flash('Those two are already connected that way.'); sync(); return }
    S.links = next; commit(); flash('Connected: ' + T.linkType.toLowerCase() + '.')
  }


  /* ---- overlay: facts per card (one batched read), then layers drawn from them ---- */
  const FQ = {
    props: 'MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n)[0] AS label, n.year AS y, n.at AS at LIMIT 2000',
    stale: 'MATCH (n)-[r:RESTS_ON]->() WHERE n.id IN $ids RETURN n.id AS id, count(r) AS c, sum(CASE WHEN r.stale = true THEN 1 ELSE 0 END) AS s LIMIT 2000',
    ownEv: 'MATCH (e:Event)-[:AMENDS]->(n) WHERE n.id IN $ids RETURN n.id AS id, e.at AS at LIMIT 5000',
    supEv: 'MATCH (n)-[:RESTS_ON]->(s)<-[:AMENDS]-(e:Event) WHERE n.id IN $ids RETURN n.id AS id, e.at AS at LIMIT 5000',
  }
  T.layer = 'none'; T.asOf = null; T.facts = {}; T.factsKey = ''; T.range = null
  const nodeIds = () => Object.keys(S.cards).filter((i) => S.cards[i].kind === 'node')
  function loadFacts() {
    const ids = nodeIds(); T.factsKey = ids.slice().sort().join('|'); T.facts = {}
    if (!ids.length) return
    const f = T.facts; ids.forEach((i) => { f[i] = { label: S.cards[i].label, year: null, supports: 0, stale: 0, ev: [] } })
    try {
      Q(FQ.props, { ids }).forEach((r) => { const x = f[r.id]; if (x) x.year = r.y != null ? r.y : yearOf(r.at) })
      Q(FQ.stale, { ids }).forEach((r) => { const x = f[r.id]; if (x) { x.supports = r.c || 0; x.stale = r.s || 0 } })
      Q(FQ.ownEv, { ids }).concat(Q(FQ.supEv, { ids })).forEach((r) => { const x = f[r.id], y = yearOf(r.at); if (x && y != null) x.ev.push(y) })
    } catch (e) { flash('Overlay data failed: ' + (e.message || e)) }
    const ys = []; Object.values(f).forEach((x) => { if (x.year != null) ys.push(x.year); x.ev.forEach((y) => ys.push(y)) })
    T.range = ys.length ? [Math.min(...ys), Math.max(...ys)] : null
    if (T.range && (T.asOf == null || T.asOf < T.range[0] || T.asOf > T.range[1])) T.asOf = T.range[1]
  }
  const lerp = (a, b, k) => Math.round(a + (b - a) * k)
  const ramp = (k) => 'rgb(' + lerp(255, 142, k) + ',' + lerp(245, 42, k) + ',' + lerp(232, 30, k) + ')'
  function overlayStyle(c) {
    const f = T.facts[c.id]; if (!f || T.layer === 'none') return null
    if (T.layer === 'stale') { if (!f.supports) return { c: null, dim: false, note: 'rests on nothing' }; const k = Math.min(1, f.stale / Math.max(1, f.supports)); return { c: f.stale ? ramp(0.25 + 0.75 * k) : null, note: f.stale + ' of ' + f.supports + ' supports stale' } }
    if (T.layer === 'age') { if (f.year == null || !T.range || T.range[0] === T.range[1]) return { c: null, note: 'undated' }; const k = (f.year - T.range[0]) / (T.range[1] - T.range[0]); return { c: 'rgb(' + lerp(214, 47, k) + ',' + lerp(228, 74, k) + ',' + lerp(240, 107, k) + ')', note: 'dated ' + f.year } }
    if (T.layer === 'asof') {
      const s = cardStateAsOf(f, f.ev, T.asOf)
      return { c: s === 'outdated' ? ramp(0.8) : s === 'amended' ? 'rgb(245,215,150)' : null, dim: s === 'future', note: s + ' as of ' + T.asOf }
    }
    return null
  }
  const LAYERS = [['none', 'No overlay'], ['stale', 'Stale supports'], ['age', 'Age of the decision'], ['asof', 'As of a year']].map(([k, l]) => [k, lab('layer', k, l)[0]])
  function pickLayer() {
    menu(btns.overlay, LAYERS.map(([k, l]) => [(T.layer === k ? '✓ ' : '') + l, () => { T.layer = k; if (k !== 'none') loadFacts(); drawStrip(); draw() }]))
  }
  /* the year strip: dated changes as a histogram, a slider for "as of", and a legend for the layer */
  const strip = uiEl('div', 'cv-strip'); strip.hidden = true; strip.setAttribute('role', 'group'); strip.setAttribute('aria-label', 'Overlay controls')
  const sCanvas = document.createElement('canvas'); sCanvas.width = 520; sCanvas.height = 44; sCanvas.setAttribute('aria-hidden', 'true')
  const sRange = document.createElement('input'); sRange.type = 'range'; sRange.setAttribute('aria-label', 'As-of year')
  const sNote = uiEl('p', 'cv-strip-n'); sNote.setAttribute('aria-live', 'polite')
  strip.append(sCanvas, sRange, sNote); cv.appendChild(strip)
  sRange.oninput = () => { T.asOf = +sRange.value; drawStrip(); draw() }
  function drawStrip() {
    strip.hidden = T.layer === 'none'
    if (strip.hidden) return
    const f = Object.values(T.facts)
    if (T.layer !== 'asof') {
      sCanvas.hidden = true; sRange.hidden = true
      sNote.textContent = T.layer === 'stale' ? 'Redder means a larger share of what the card rests on is marked stale. ' + f.filter((x) => x.stale).length + ' of ' + f.length + ' cards have at least one.' : (T.range ? 'Darker means a later date, from ' + T.range[0] + ' to ' + T.range[1] + '. ' + f.filter((x) => x.year == null).length + ' undated.' : 'No dated cards on the canvas.')
      return
    }
    sCanvas.hidden = false; sRange.hidden = false
    if (!T.range) { sCanvas.hidden = true; sRange.hidden = true; sNote.textContent = 'No dated cards on the canvas.'; return }
    const [lo, hi] = T.range; sRange.min = lo; sRange.max = hi; sRange.value = T.asOf
    const cs = getComputedStyle(cv), ink = cs.getPropertyValue('--ink2').trim() || '#555', blue = cs.getPropertyValue('--blue').trim() || '#2F4A6B', red = cs.getPropertyValue('--red').trim() || '#8E2A1E'
    const g = sCanvas.getContext('2d'), Wd = sCanvas.width, Hd = sCanvas.height; g.clearRect(0, 0, Wd, Hd)
    const counts = {}; f.forEach((x) => x.ev.forEach((y) => { counts[y] = (counts[y] || 0) + 1 }))
    const span = Math.max(1, hi - lo), mx = Math.max(1, ...Object.values(counts)), bw = Math.max(2, Wd / (span + 1) - 1)
    for (let y = lo; y <= hi; y++) { const n = counts[y] || 0; if (!n) continue; const h = Math.max(2, (n / mx) * (Hd - 6)); g.fillStyle = y <= T.asOf ? red : ink; g.globalAlpha = y <= T.asOf ? 0.9 : 0.35; g.fillRect(((y - lo) / (span + 1)) * Wd, Hd - h, bw, h) }
    g.globalAlpha = 1; g.fillStyle = blue; g.fillRect(((T.asOf - lo + 0.5) / (span + 1)) * Wd - 1, 0, 2, Hd)
    const st = { future: 0, outdated: 0, amended: 0, ok: 0, undated: 0 }; f.forEach((x) => { st[cardStateAsOf(x, x.ev, T.asOf)]++ })
    sNote.textContent = 'As of ' + T.asOf + ': ' + st.outdated + ' decisions outdated by a later amendment, ' + st.amended + ' statutes amended, ' + st.future + ' not yet decided, ' + st.ok + ' unaffected.'
  }

  /* ---- time axis layout ---- */
  const axisEl = uiEl('div', 'cv-axis'); axisEl.setAttribute('aria-hidden', 'true'); W.appendChild(axisEl)
  function drawAxis(L) {
    axisEl.textContent = ''
    if (!L) return
    L.lanes.forEach((ln) => { const d = uiEl('div', 'cv-lane', ln.label); d.style.cssText = 'top:' + (ln.y - 22) + 'px;width:' + (L.axis ? (L.axis.hi - L.axis.lo) * L.axis.px + 260 : 260) + 'px'; axisEl.appendChild(d) })
    if (L.axis) {
      const bottom = L.lanes.length ? L.lanes[L.lanes.length - 1].y + L.lanes[L.lanes.length - 1].h : 0
      axisTicks(L.axis.lo, L.axis.hi, 10).forEach((y) => { const d = uiEl('div', 'cv-tick'); d.style.cssText = 'left:' + (y - L.axis.lo) * L.axis.px + 'px;height:' + (bottom + 40) + 'px'; d.appendChild(uiEl('span', null, String(y))); axisEl.appendChild(d) })
    }
  }
  function byTime() {
    const ids = nodeIds(); if (!ids.length) { flash('Add cards first.'); return }
    if (T.factsKey !== ids.slice().sort().join('|')) loadFacts()
    const items = ids.map((i) => ({ id: i, label: S.cards[i].label, year: T.facts[i] ? T.facts[i].year : null }))
    const L = timelineLayout(items, { w: 192, h: 64 })
    const keep = Object.keys(S.cards).filter((i) => S.cards[i].kind !== 'node')
    ids.forEach((i) => { const c = S.cards[i]; if (c.locked) return; c.x = L.pos[i].x; c.y = L.pos[i].y })
    // answer and agent cards stay out of the way, to the right of the timeline
    let rx = L.axis ? (L.axis.hi - L.axis.lo) * L.axis.px + 260 : 260; keep.forEach((i, n) => { if (!S.cards[i].locked) { S.cards[i].x = rx; S.cards[i].y = n * 160 } })
    drawAxis(L); commit(); fit()
    flash('Placed by year' + (L.undated ? '; ' + L.undated + ' undated card' + (L.undated === 1 ? '' : 's') + ' in the left column' : '') + '. Frozen cards stayed put.')
  }

  /* ---- freeze, group, ungroup, format ---- */
  function freeze() {
    const ids = sel(); if (!ids.length) { flash('Select cards to freeze.'); return }
    const to = !ids.every((i) => S.cards[i].locked)
    ids.forEach((i) => { if (to) S.cards[i].locked = true; else delete S.cards[i].locked })
    commit(); flash((to ? 'Frozen: ' : 'Unfrozen: ') + ids.length + (to ? '. They will not move or be deleted.' : '.'))
  }
  function group() { const ids = sel(); if (ids.length < 2) { flash('Select two or more cards to group.'); return } api.addGroup(ids); commit() }
  function ungroup() {
    const ids = sel(); const before = S.groups.length
    S.groups = ungroupIds(S.groups, ids, new Set(ids.filter((i) => S.cards[i].locked)))
    if (S.groups.length === before) { flash('No group holds the selection.'); return }
    commit(); flash('Ungrouped.')
  }
  function format() {
    const ids = sel(); if (!ids.length) { flash('Select cards to format.'); return }
    const items = [['No colour', () => { ids.forEach((i) => delete S.cards[i].tone); commit() }]]
    TONES.forEach((tn) => items.push([tn[0].toUpperCase() + tn.slice(1), () => { ids.forEach((i) => { S.cards[i].tone = tn }); commit() }]))
    const col = ids.every((i) => S.cards[i].collapsed)
    items.push([col ? 'Expand details' : 'Collapse to title', () => { ids.forEach((i) => { if (col) delete S.cards[i].collapsed; else S.cards[i].collapsed = true }); commit() }])
    menu(btns.format, items)
  }

  /* ---- run, stop, review ---- */
  const RUNQ = {
    rests: 'MATCH (n {id: $i})-[r:RESTS_ON]->() RETURN count(r) AS c, sum(CASE WHEN r.stale = true THEN 1 ELSE 0 END) AS s',
    dep: 'MATCH ()-[r:RESTS_ON]->(n {id: $i}) RETURN count(r) AS c, sum(CASE WHEN r.stale = true THEN 1 ELSE 0 END) AS s',
    chg: 'MATCH (e:Event)-[:AMENDS]->(n {id: $i}) RETURN count(e) AS c',
  }
  const tick = () => new Promise((r) => setTimeout(r, 0))
  function runOne(id) {
    const c = S.cards[id]
    if (!c || c.kind !== 'node') return { state: 'skipped', at: Date.now() }
    const t0 = performance.now()
    const a = Q(RUNQ.rests, { i: id })[0] || {}, b = Q(RUNQ.dep, { i: id })[0] || {}, k = Q(RUNQ.chg, { i: id })[0] || {}
    return { state: 'done', at: Date.now(), ms: Math.round(performance.now() - t0), rests: a.c || 0, restedOn: b.c || 0, stale: (a.s || 0) + (b.s || 0), changes: k.c || 0 }
  }
  async function run() {
    if (T.running) { flash('A run is already going. Stop it first.'); return }
    const ids = sel(), all = Object.keys(S.cards)
    const starts = ids.length ? ids : triggerRoots(all, S.links)
    const order = planRun(S.links, starts, (i) => !!S.cards[i])
    if (!order.length) { flash('Nothing to run.'); return }
    const token = ++T.token; T.running = true; order.forEach((i) => { T.runs[i] = { state: 'queued' } }); sync(); draw()
    const t0 = performance.now(); let done = 0, bad = 0, stopped = false
    for (const id of order) {
      if (token !== T.token) { stopped = true; break }
      T.runs[id] = { state: 'running' }; draw(); await tick()
      if (token !== T.token) { stopped = true; break }
      try { T.runs[id] = runOne(id); done++ } catch (e) { T.runs[id] = { state: 'error', msg: String(e.message || e).slice(0, 120) }; bad++ }
      draw()
    }
    if (stopped) order.forEach((i) => { if (T.runs[i] && (T.runs[i].state === 'queued' || T.runs[i].state === 'running')) delete T.runs[i] })
    T.running = false; sync(); draw()
    const need = order.filter((i) => T.runs[i] && T.runs[i].stale > 0).length
    flash((stopped ? 'Stopped after ' : 'Ran ') + done + ' of ' + order.length + ' in ' + Math.round(performance.now() - t0) + ' ms' + (bad ? ', ' + bad + ' failed' : '') + '. ' + (need ? need + ' need review.' : 'Nothing stale.'))
  }
  function stop() { if (!T.running) return false; T.token++; return true }
  function review() {
    const flagged = Object.keys(S.cards).filter((i) => T.runs[i] && T.runs[i].stale > 0)
    if (!flagged.length) { flash(Object.keys(T.runs).length ? 'Nothing stale in the last run.' : 'Run first: Review selects what a run found stale.'); return }
    setSel(new Set(flagged)); draw(); flash(flagged.length + ' need review. Open one to see its evidence and record a decision.')
  }
  function zoomSel() {
    const ids = sel(); if (!ids.length) { fit(); return }
    const b = bbox(ids), R = cv.getBoundingClientRect(), w = Math.max(1, b.x1 - b.x0), h = Math.max(1, b.y1 - b.y0)
    const k = Math.max(0.25, Math.min(1.6, Math.min((R.width - 120) / w, (R.height - 220) / h)))
    S.vp = { k, x: (R.width - w * k) / 2 - b.x0 * k, y: (R.height - h * k) / 2 - b.y0 * k - 20 }; draw(); persist()
  }
  function keys() {
    const rows = [['V / L / C', 'Pointer, lasso, connect'], ['Alt-drag', 'Lasso from the pointer'], ['F', 'Freeze or unfreeze'], ['G / Shift G', 'Group / ungroup'], ['R / Esc', 'Run / stop'], ['Z', 'Zoom to selection'], ['0', 'Fit everything'], ['+ / −', 'Zoom'], ['Shift-wheel', 'Scroll sideways'], ['Arrows', 'Move selection, or scroll the view']]
    flash(rows.map((r) => r[0] + ' ' + r[1]).join(' · '))
  }
  rail.addEventListener('click', (e) => {
    const b = e.target.closest('[data-t]'); if (!b) return
    const k = b.dataset.t
    if (k.startsWith('mode:')) setMode(k.slice(5)); else if (k === 'freeze') freeze(); else if (k === 'group') group(); else if (k === 'ungroup') ungroup()
    else if (k === 'format') format(); else if (k === 'run') run(); else if (k === 'stop') { if (!stop()) flash('Nothing is running.') } else if (k === 'review') review()
    else if (k === 'overlay') pickLayer(); else if (k === 'bytime') byTime(); else if (k === 'zoomsel') zoomSel(); else if (k === 'keys') keys()
  })
  // arrow keys inside the rail move between its buttons
  rail.addEventListener('keydown', (e) => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
    const list = [...rail.querySelectorAll('button:not(:disabled)')], i = list.indexOf(document.activeElement); if (i < 0) return
    e.preventDefault(); const n = e.key === 'Home' ? 0 : e.key === 'End' ? list.length - 1 : (i + (e.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length; list[n].focus()
  })
  // connect type picker lives in the rail while connecting
  const typeSel = document.createElement('select'); typeSel.className = 'cv-rtype'; typeSel.setAttribute('aria-label', 'Link type')
  LINK_TYPES.forEach(([v, l]) => { const o = document.createElement('option'); o.value = v; const [tx, hi] = lab('link', v, l); o.textContent = tx; o.title = hi; typeSel.appendChild(o) })
  typeSel.onchange = () => { T.linkType = typeSel.value }
  btns['mode:connect'].parentNode.insertBefore(typeSel, btns['mode:connect'].nextSibling)

  /* ---- keyboard (capture so the canvas's own handler sees only what is left) ---- */
  cv.addEventListener('keydown', (e) => {
    if (e.target.closest('input,textarea,select') || e.metaKey || e.ctrlKey) return
    const k = e.key, ids = sel()
    const eat = () => { e.preventDefault(); e.stopImmediatePropagation() }
    if (k === 'v' || k === 'V') { eat(); setMode('pointer') } else if (k === 'l') { eat(); setMode('lasso') } else if (k === 'c') { eat(); setMode('connect') }
    else if (k === 'f') { eat(); freeze() } else if (k === 'g') { eat(); group() } else if (k === 'G') { eat(); ungroup() }
    else if (k === 'r') { eat(); run() } else if (k === 'z') { eat(); zoomSel() } else if (k === '0') { eat(); fit() } else if (k === '?') { eat(); keys() }
    else if (k === '+' || k === '=') { eat(); api.zoomAt(cv.clientWidth / 2, cv.clientHeight / 2, 1.2) } else if (k === '-') { eat(); api.zoomAt(cv.clientWidth / 2, cv.clientHeight / 2, 1 / 1.2) }
    else if (k === 'Escape') { if (stop()) { eat(); flash('Stopping.') } else if (T.mode !== 'pointer') { eat(); setMode('pointer') } }
    else if ((k === 'Delete' || k === 'Backspace') && ids.some((i) => S.cards[i].locked)) {
      eat(); const del = movable(ids); if (!del.length) { flash('Frozen cards cannot be deleted. Unfreeze them first.'); return }
      del.forEach((i) => delete S.cards[i]); S.links = S.links.filter((l) => S.cards[l.a] && S.cards[l.b]); setSel(new Set(ids.filter((i) => S.cards[i]))); commit()
    } else if (k.indexOf('Arrow') === 0) {
      if (!ids.length) { eat(); const d = e.shiftKey ? 240 : 60; if (k === 'ArrowLeft') S.vp.x += d; if (k === 'ArrowRight') S.vp.x -= d; if (k === 'ArrowUp') S.vp.y += d; if (k === 'ArrowDown') S.vp.y -= d; draw(); persist() }
      else if (ids.some((i) => S.cards[i].locked)) {
        eat(); const m = movable(ids); const d = e.shiftKey ? GRID * 5 : GRID
        m.forEach((i) => { const c = S.cards[i]; if (k === 'ArrowLeft') c.x -= d; if (k === 'ArrowRight') c.x += d; if (k === 'ArrowUp') c.y -= d; if (k === 'ArrowDown') c.y += d })
        if (m.length) commit(); else flash('Frozen cards do not move.')
      }
    }
  }, true)
  // shift-wheel scrolls sideways; the canvas's own wheel handler keeps plain wheel for zoom
  cv.addEventListener('wheel', (e) => { if (!e.shiftKey || e.ctrlKey) return; e.preventDefault(); e.stopImmediatePropagation(); S.vp.x -= (e.deltaX || e.deltaY); draw(); persist() }, { capture: true, passive: false })

  /* ---- minimap ---- */
  let mmRaf = 0
  function drawMini() {
    mmRaf = 0
    const ids = Object.keys(S.cards), g = mm.getContext('2d'), W = mm.width, H = mm.height
    g.clearRect(0, 0, W, H)
    const cs = getComputedStyle(cv), ink = cs.getPropertyValue('--ink').trim() || '#222', line = cs.getPropertyValue('--line').trim() || '#ccc', blue = cs.getPropertyValue('--blue').trim() || '#2F4A6B', red = cs.getPropertyValue('--red').trim() || '#8E2A1E'
    const R = cv.getBoundingClientRect(), vw = R.width / S.vp.k, vh = R.height / S.vp.k, vx = -S.vp.x / S.vp.k, vy = -S.vp.y / S.vp.k
    let x0 = vx, y0 = vy, x1 = vx + vw, y1 = vy + vh
    if (ids.length) { const b = bbox(ids); x0 = Math.min(x0, b.x0); y0 = Math.min(y0, b.y0); x1 = Math.max(x1, b.x1); y1 = Math.max(y1, b.y1) }
    const pad = 20, sc = Math.min((W - 8) / (x1 - x0 + pad * 2), (H - 8) / (y1 - y0 + pad * 2)), ox = 4 - (x0 - pad) * sc, oy = 4 - (y0 - pad) * sc
    mm._m = { sc, ox, oy }
    const s = getSel()
    ids.forEach((i) => { const r = rect(S.cards[i]); g.fillStyle = s.has(i) ? blue : (T.runs[i] && T.runs[i].stale > 0 ? red : ink); g.globalAlpha = s.has(i) ? 1 : 0.55; g.fillRect(r.x * sc + ox, r.y * sc + oy, Math.max(2, r.w * sc), Math.max(2, r.h * sc)) })
    g.globalAlpha = 1; g.strokeStyle = blue; g.lineWidth = 1.5; g.strokeRect(vx * sc + ox, vy * sc + oy, vw * sc, vh * sc)
    g.strokeStyle = line; g.lineWidth = 1; g.strokeRect(0.5, 0.5, W - 1, H - 1)
  }
  let mmDrag = false
  const mmGo = (e) => { const m = mm._m; if (!m) return; const R = mm.getBoundingClientRect(), cx = ((e.clientX - R.left) * mm.width) / R.width, cy = ((e.clientY - R.top) * mm.height) / R.height; const wx = (cx - m.ox) / m.sc, wy = (cy - m.oy) / m.sc, V = cv.getBoundingClientRect(); S.vp.x = V.width / 2 - wx * S.vp.k; S.vp.y = V.height / 2 - wy * S.vp.k; draw() }
  mm.addEventListener('pointerdown', (e) => { e.stopPropagation(); mmDrag = true; mm.setPointerCapture(e.pointerId); mmGo(e) })
  mm.addEventListener('pointermove', (e) => { if (mmDrag) mmGo(e) })
  mm.addEventListener('pointerup', () => { mmDrag = false; persist() })

  /* ---- hooks the canvas calls ---- */
  function paintCard(c, e) {
    e.classList.toggle('locked', !!c.locked)
    e.classList.toggle('collapsed', !!c.collapsed)
    TONES.forEach((tn) => e.classList.toggle('tone-' + tn, c.tone === tn))
    e.classList.toggle('link-from', T.pending === c.id)
    const ov = c.kind === 'node' ? overlayStyle(c) : null
    e.classList.toggle('ov', !!(ov && ov.c)); e.classList.toggle('ov-dim', !!(ov && ov.dim)); if (ov && ov.c) e.style.setProperty('--ov', ov.c); else e.style.removeProperty('--ov')
    if (ov) e.dataset.ov = ov.note; else e.removeAttribute('data-ov')
    const r = T.runs[c.id]; let b = e.querySelector(':scope>.cv-rb')
    if (!r || c.kind === 'answer') { if (b) b.remove(); e.removeAttribute('data-run'); return }
    if (!b) { b = uiEl('span', 'cv-rb'); e.appendChild(b) }
    e.dataset.run = r.state
    b.textContent = r.state === 'running' ? 'running' : r.state === 'queued' ? 'queued' : r.state === 'error' ? 'error' : r.state === 'skipped' ? 'skipped' : (r.stale ? r.stale + ' stale' : 'clear')
    b.title = r.state === 'done' ? 'rests on ' + r.rests + ', rested on by ' + r.restedOn + ', ' + r.changes + ' dated changes, ' + r.ms + ' ms' : (r.msg || r.state)
  }
  function sync() {
    Object.keys(btns).forEach((k) => { if (k.startsWith('mode:')) { const on = T.mode === k.slice(5); btns[k].classList.toggle('on', on); btns[k].setAttribute('aria-pressed', String(on)) } })
    const ids = sel(), fz = ids.length && ids.every((i) => S.cards[i].locked)
    btns.freeze.textContent = fz ? 'Unfreeze' : 'Freeze'; btns.freeze.disabled = !ids.length
    btns.group.disabled = ids.length < 2; btns.ungroup.disabled = !ids.length || !S.groups.some((g) => g.ids.some((i) => ids.includes(i)))
    btns.format.disabled = !ids.length; btns.zoomsel.disabled = !Object.keys(S.cards).length
    btns.run.disabled = !!T.running; btns.stop.disabled = !T.running; btns.run.textContent = T.running ? 'Running' : 'Run'
    typeSel.hidden = T.mode !== 'connect'
    if (T.layer !== 'none') { const k = nodeIds().slice().sort().join('|'); if (k !== T.factsKey) { loadFacts(); drawStrip(); draw() } }
    if (!mmRaf) mmRaf = requestAnimationFrame(drawMini)
  }
  function inspExtras(el, ids) {
    if (ids.length !== 1) return
    const c = S.cards[ids[0]], r = T.runs[ids[0]]
    const box = uiEl('div', 'cv-xtra')
    if (c.locked) box.appendChild(uiEl('p', 'cv-is', 'Frozen. It will not move or be deleted.'))
    const gs = S.groups.filter((g) => g.ids.includes(c.id))
    if (gs.length) { const p = uiEl('p', 'cv-is', 'In group ' + gs.map((g) => g.name).join(', ') + '. '); const b = uiEl('button', 'cv-btn', 'Select group'); b.type = 'button'; b.onclick = () => { setSel(new Set(gs[0].ids.filter((i) => S.cards[i]))); draw() }; p.appendChild(b); box.appendChild(p) }
    if (r && r.state === 'done') box.appendChild(uiEl('p', 'cv-is', 'Last run: rests on ' + r.rests + ', rested on by ' + r.restedOn + ', ' + r.stale + ' stale, ' + r.changes + ' dated changes (' + r.ms + ' ms).'))
    const out = S.links.filter((l) => l.a === c.id && l.t === 'TRIGGERS').length
    if (out) box.appendChild(uiEl('p', 'cv-is', 'Triggers ' + out + ' other card' + (out === 1 ? '' : 's') + ' when run.'))
    if (box.childElementCount) el.appendChild(box)
  }
  setMode('pointer'); sync()
  return { paintCard, sync, inspExtras, afterPaint: () => { if (!mmRaf) mmRaf = requestAnimationFrame(drawMini) }, state: T }
}

/* ---- the binding graph: seed Ui* nodes into the in-tab graph, then read labels, queries and templates back from it ---- */
const UI_REL = [['UiLabel', 'labels'], ['UiQuery', 'queries'], ['UiState', 'states'], ['UiTemplate', 'templates']]
function seedUiGraph(db, UIG, UISPEC) {
  const run = (cy, p) => { const r = JSON.parse(db.execute(cy, p == null ? null : JSON.stringify(p))); if (r.error) throw new Error(r.error); return r }
  const nodes = {
    UiComponent: Object.keys(UISPEC).map((n) => ({ id: 'ui:' + n, name: n, props: JSON.stringify(UISPEC[n].props), slots: JSON.stringify(UISPEC[n].slots || []), ui: true })),
    UiLabel: UIG.labels.map((l) => ({ id: l.id, term: l.term, text: l.text, plural: l.plural, hint: l.hint, grp: l.group, ui: true })),
    UiQuery: UIG.queries.map((q) => ({ id: q.id, title: q.title, cypher: q.cypher, shape: q.shape, limit: q.limit, params: JSON.stringify(q.params), ui: true })),
    UiState: UIG.states.map((s) => ({ id: s.id, name: s.name, default_json: JSON.stringify(s.default), persist: !!s.persist, ui: true })),
    UiTemplate: UIG.templates.map((x) => ({ id: x.id, title: x.title, sub: x.sub, ord: x.order, needs: x.needs, spec_json: JSON.stringify(x.spec), ui: true })),
  }
  const rels = {}
  const edge = (rel, sl, dl, s, d, p) => { (rels[rel + '|' + sl + '|' + dl] = rels[rel + '|' + sl + '|' + dl] || []).push({ s, d, p: p || {} }) }
  const labelId = (term) => { const l = UIG.labels.find((x) => x.term === term); return l && l.id }
  const queryIds = new Set(UIG.queries.map((q) => q.id)), stateIds = new Set(UIG.states.map((s) => s.id))
  UIG.templates.forEach((x) => {
    componentTypes(x.spec).forEach((c) => { if (UISPEC[c]) edge('USES', 'UiTemplate', 'UiComponent', x.id, 'ui:' + c) })
    collectBindings(x.spec).forEach((b) => {
      if (b.kind === 'query' && queryIds.has(b.target)) edge('BINDS', 'UiTemplate', 'UiQuery', x.id, b.target, { path: b.path, as: b.as })
      else if (b.kind === 'state' && stateIds.has(b.target)) edge('READS', 'UiTemplate', 'UiState', x.id, b.target, { path: b.path })
      else if (b.kind === 'label' && labelId(b.target)) edge('LABELED', 'UiTemplate', 'UiLabel', x.id, labelId(b.target), { path: b.path })
    })
  })
  UIG.queries.forEach((q) => queryKinds(q.cypher).forEach((k) => { const id = 'label:kind:' + k; if (UIG.labels.some((l) => l.id === id)) edge('READS_KIND', 'UiQuery', 'UiLabel', q.id, id) }))
  UIG.states.forEach((s) => { if (s.label && UIG.labels.some((l) => l.id === s.label)) edge('LABELS', 'UiState', 'UiLabel', s.id, s.label); if (s.default && s.default.$q && queryIds.has(s.default.$q)) edge('DEFAULTS_FROM', 'UiState', 'UiQuery', s.id, s.default.$q) })
  Object.keys(nodes).forEach((lab) => {
    run('CREATE INDEX FOR (n:' + lab + ') ON (n.id)')
    for (let i = 0; i < nodes[lab].length; i += 200) run('UNWIND $rows AS r CREATE (n:' + lab + ') SET n = r', { rows: nodes[lab].slice(i, i + 200) })
  })
  Object.keys(rels).forEach((key) => { const [rel, sl, dl] = key.split('|'); run('UNWIND $rows AS r MATCH (a:' + sl + ' {id: r.s}) MATCH (b:' + dl + ' {id: r.d}) CREATE (a)-[e:' + rel + ']->(b) SET e = r.p', { rows: rels[key] }) })
  return { nodes: Object.values(nodes).reduce((a, l) => a + l.length, 0), edges: Object.values(rels).reduce((a, l) => a + l.length, 0) }
}

const SOV = {}
function installWorkspace() {
  // Keep what the bundle (explorer/app.js) already put on window.SOV: ws, icon, ICONS.
  const prev = window.SOV || {}
  Object.keys(prev).forEach((k) => { if (!(k in SOV)) SOV[k] = prev[k] })
  window.SOV = SOV
  const RKEY = 'sovctx-receipts-v1'
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const store = {
    all() { try { return JSON.parse(localStorage.getItem(RKEY) || '[]') } catch (e) { return [] } },
    put(r) { const l = store.all().filter((x) => x.id !== r.id); l.unshift(r); try { localStorage.setItem(RKEY, JSON.stringify(l.slice(0, 500))); return true } catch (e) { return false } },
    byNode(id) { return store.all().filter((r) => r.node === id) },
    // The canvas reads its marks from the shared workspace (Yjs `reviews`), so the receipt is written there too.
    mirror(r) { if (!SOV.ws || !SOV.ws.open) return; (window.__sovWs || (window.__sovWs = SOV.ws.open('canvas'))).then((w) => w.review(r.node, { verdict: r.verdict, reason: r.reason, author: 'you', evidence: [r.id] })).catch(() => { /* storage blocked: the receipt still exists */ }) },
  }


  /* ---- labels, state, queries and templates, all read back from the graph ---- */
  let LABELS = null
  const labelTable = () => {
    if (LABELS) return LABELS
    LABELS = new Map()
    try { Q('MATCH (l:UiLabel) RETURN l.term AS term, l.grp AS g, l.text AS text, l.plural AS plural, l.hint AS hint LIMIT 500').forEach((r) => { LABELS.set(r.g + ':' + r.term, r); if (!LABELS.has(r.term)) LABELS.set(r.term, r) }) } catch (e) { LABELS = new Map() }
    return LABELS
  }
  /** Display text for a term from the graph; `full` returns {text, plural, hint}. Falls back to the term, never throws. */
  // Receipt checks for files opened from elsewhere (a JSON workspace's decisions are verified before they are kept).
  SOV.verifyReceipt = verifyReceipt
  SOV.labelFor = (term, plural, group, full) => {
    const r = labelTable().get((group ? group + ':' : '') + term) || (group ? null : labelTable().get(term))
    if (full) return r ? { text: r.text, plural: r.plural, hint: r.hint } : null
    return r ? (plural ? r.plural : r.text) : null
  }
  const SKEY = 'sovctx-state-v1', stateSubs = new Set(), values = {}
  try { Object.assign(values, JSON.parse(localStorage.getItem(SKEY) || '{}')) } catch (e) { /* blocked storage: state lives for this page only */ }
  const noState = (n) => { throw new Error('state ' + n + ' needs itself to default') }
  SOV.state = {
    get(name) {
      if (values[name] !== undefined) return values[name]
      let d = null
      try { d = JSON.parse(Q('MATCH (s:UiState {name: $n}) RETURN s.default_json AS d LIMIT 1', { n: name })[0].d) } catch (e) { return null }
      const v = isBinding(d) ? resolveValue(d, { q: queryRows, state: noState, ref: () => null, label: (t, p) => SOV.labelFor(t, p) || t }) : d
      values[name] = v == null ? v : (isNaN(Number(v)) ? v : Number(v)); return values[name]
    },
    set(name, v) { values[name] = v; try { localStorage.setItem(SKEY, JSON.stringify(values)) } catch (e) { /* not persisted */ } stateSubs.forEach((f) => f(name, v)) },
    subscribe(f) { stateSubs.add(f); return () => stateSubs.delete(f) },
  }
  const QCACHE = new Map()
  function queryRows(id, params) {
    let c = QCACHE.get(id)
    if (c === undefined) { const r = Q('MATCH (q:UiQuery {id: $id}) RETURN q.cypher AS c LIMIT 1', { id }); if (!r.length) throw new Error('No query ' + id + ' in the graph'); c = r[0].c; QCACHE.set(id, c) }
    return Q(c, params)
  }
  SOV.canvasSelection = () => null
  const makeEnv = () => {
    const cache = new Map()
    return {
      q: (id, params) => { const k = id + JSON.stringify(params || {}); if (!cache.has(k)) cache.set(k, queryRows(id, params)); return cache.get(k) },
      state: (n) => SOV.state.get(n),
      ref: (n) => (n === 'selection' ? SOV.canvasSelection() || SOV.sel.id || null : null),
      label: (t, p) => SOV.labelFor(t, p) || t,
    }
  }
  SOV.env = makeEnv
  SOV.resolve = (spec) => resolveSpec(spec, makeEnv())
  SOV.pin = (spec) => pinRefs(spec, makeEnv())
  SOV.templates = () => { try { return Q('MATCH (t:UiTemplate) RETURN t.id AS id, t.title AS title, t.sub AS sub, t.needs AS needs, t.ord AS ord ORDER BY t.ord LIMIT 50') } catch (e) { return [] } }
  SOV.template = (id) => { try { const r = Q('MATCH (t:UiTemplate {id: $id}) RETURN t.spec_json AS s, t.needs AS needs, t.title AS title LIMIT 1', { id })[0]; return r ? { spec: JSON.parse(r.s), needs: r.needs, title: r.title } : null } catch (e) { return null } }

  /* ---- selection: one id, who set it, and a way back ---- */
  const subs = new Set(), trail = []
  SOV.sel = { id: null, source: null }
  SOV.select = (id, source) => {
    if (!id) return
    SOV.sel = { id, source: source || 'ui' }
    if (trail[trail.length - 1] !== id) trail.push(id)
    subs.forEach((f) => f(SOV.sel))
  }
  SOV.back = () => { trail.pop(); const id = trail[trail.length - 1]; if (id) { SOV.sel = { id, source: 'back' }; subs.forEach((f) => f(SOV.sel)) } }
  SOV.subscribe = (f) => { subs.add(f); return () => subs.delete(f) }

  /* ---- the evidence for one node: live, bounded, parameterized ---- */
  const QUERIES = {
    node: 'MATCH (n {id: $id}) RETURN labels(n)[0] AS label, coalesce(n.text, n.name, n.id) AS text, n.domain AS domain, n.decided AS decided LIMIT 1',
    supports: 'MATCH (n {id: $id})-[r:RESTS_ON]->(s) RETURN s.id AS id, labels(s)[0] AS label, coalesce(s.text, s.id) AS text, r.stale AS stale, r.stale_reason AS why ORDER BY r.stale DESC, text LIMIT 13',
    dependents: 'MATCH (d)-[r:RESTS_ON]->(n {id: $id}) RETURN count(d) AS n, sum(CASE WHEN r.stale THEN 1 ELSE 0 END) AS stale',
    topDependents: 'MATCH (d)-[r:RESTS_ON]->(n {id: $id}) RETURN d.id AS id, labels(d)[0] AS label, coalesce(d.text, d.id) AS text, r.stale AS stale ORDER BY r.stale DESC, text LIMIT 8',
    amends: 'MATCH (e:Event)-[:AMENDS]->(n {id: $id}) RETURN e.id AS id, e.at AS at, e.kind AS kind, e.source AS src ORDER BY e.at LIMIT 24',
    outdates: 'MATCH (e:Event)-[x:OUTDATES]->(n {id: $id}) RETURN e.id AS id, e.at AS at, e.kind AS kind, e.source AS src, x.lag_days AS lag ORDER BY e.at LIMIT 24',
  }
  SOV.QUERIES = QUERIES
  SOV.loadEvidence = (id) => {
    const run = (k) => Q(QUERIES[k], { id })
    const node = run('node')[0]
    if (!node) return null
    const supports = run('supports')
    const dep = run('dependents')[0] || { n: 0, stale: 0 }
    const events = [...run('amends'), ...run('outdates')].sort((a, b) => String(a.at).localeCompare(String(b.at)))
    return { id, node, supports: supports.slice(0, 12), moreSupports: supports.length > 12, dependents: { n: dep.n || 0, stale: dep.stale || 0, top: dep.n ? run('topDependents') : [] }, events }
  }

  /* A compact record of what a receipt was made on: ids and counts, never more than the screen showed. */
  const evidenceSnapshot = (ev) => ({
    label: ev.node.label, text: String(ev.node.text).slice(0, 160), asof: ASOF,
    supports: ev.supports.map((s) => ({ id: s.id, stale: !!s.stale })),
    dependents: { n: ev.dependents.n, stale: ev.dependents.stale },
    events: ev.events.map((e) => ({ id: e.id, at: e.at, kind: e.kind, src: e.src })),
    queries: Object.keys(QUERIES).map((k) => ({ name: k, cypher: QUERIES[k], params: { id: ev.id } })),
  })

  function timelineSvg(model) {
    if (model.empty) return ''
    const W = 320, H = 54, pad = 10, X = (x) => pad + x * (W - 2 * pad)
    const marks = model.marks.map((m) => `<circle cx="${X(m.x).toFixed(1)}" cy="26" r="${model.seen(m.year) ? 5 : 3.5}" class="tl-m${m.after ? ' after' : ''}${model.seen(m.year) ? '' : ' future'}"><title>${esc(m.kind || 'change')} ${esc(m.year)}</title></circle>`).join('')
    const dec = model.decided ? `<line x1="${X(model.decided.x).toFixed(1)}" x2="${X(model.decided.x).toFixed(1)}" y1="10" y2="42" class="tl-d"/><text x="${X(model.decided.x).toFixed(1)}" y="52" class="tl-t" text-anchor="${model.decided.x < 0.25 ? 'start' : model.decided.x > 0.75 ? 'end' : 'middle'}">decided ${esc(model.decided.year)}</text>` : ''
    const asof = (model.asOf - model.lo) / (model.hi - model.lo)
    return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Dated changes from ${esc(model.lo)} to ${esc(model.hi)}"><line x1="${pad}" x2="${W - pad}" y1="26" y2="26" class="tl-a"/><line x1="${X(asof).toFixed(1)}" x2="${X(asof).toFixed(1)}" y1="6" y2="46" class="tl-n"/>${dec}${marks}<text x="${pad}" y="10" class="tl-t">${esc(model.lo)}</text><text x="${W - pad}" y="10" class="tl-t" text-anchor="end">${esc(model.hi)}</text></svg>`
  }

  const kindLink = (row, cls) => { const a = el('a', 'node ' + (cls || ''), String(row.text).slice(0, 90)); a.href = '#'; a.dataset.id = row.id; a.onclick = (e) => { e.preventDefault(); SOV.select(row.id, 'evidence') }; return a }

  /** Render the evidence for `id` into `host`. Loading, empty and error states are part of the contract. */
  SOV.mountEvidence = (host, id, opts) => {
    opts = opts || {}
    host.textContent = ''
    host.setAttribute('aria-busy', 'true')
    host.append(el('p', 'stat', 'Reading the graph…'))
    const draw = () => {
      let ev
      try { ev = SOV.loadEvidence(id) } catch (e) {
        host.textContent = ''; host.setAttribute('aria-busy', 'false')
        const box = el('div', 'err'); box.setAttribute('role', 'alert'); box.append(el('p', null, 'The graph could not answer: ' + (e.message || e)))
        const retry = el('button', 'chip', 'Try again'); retry.type = 'button'; retry.onclick = () => SOV.mountEvidence(host, id, opts); box.append(retry); host.append(box); return
      }
      host.textContent = ''; host.setAttribute('aria-busy', 'false')
      if (!ev) { host.append(el('p', 'stat', 'No node with the id ' + id + ' is in this store.')); return }
      const n = ev.node
      if (!opts.compact) {
        host.append(el('p', 'sov-kicker', (kindName ? kindName(n.label) : n.label) + (n.domain ? ' · ' + n.domain : '')))
        host.append(el('h2', 'sov-h', String(n.text).slice(0, 160)))
      }
      const bar = el('div', 'sov-actions')
      const act = (t, fn, cls) => { const b = el('button', 'chip' + (cls ? ' ' + cls : ''), t); b.type = 'button'; b.onclick = fn; bar.append(b); return b }
      act('Pin to canvas', () => { window.__cvAdd = id; go('canvas') })
      act('Open in explorer', () => go('graph', id))
      host.append(bar)

      const sec = (title, count) => { const s = el('section', 'sov-sec'); const h = el('h3', null, title); if (count != null) h.append(el('span', 'sov-n', String(count))); s.append(h); host.append(s); return s }
      const list = (s, rows, cls) => { const ul = el('ul', 'sov-list'); rows.forEach((r) => { const li = el('li'); if (r.stale) li.append(el('span', 'tag red', 'stale')); li.append(kindLink(r, cls)); if (r.why) li.append(el('span', 'stat', ' ' + String(r.why).slice(0, 90))); ul.append(li) }); s.append(ul) }

      const s1 = sec('Rests on', ev.supports.length + (ev.moreSupports ? '+' : ''))
      if (ev.supports.length) list(s1, ev.supports); else s1.append(el('p', 'stat', 'Nothing. This node does not rest on anything else.'))
      const s2 = sec('Rested on by', ev.dependents.n)
      if (ev.dependents.n) { s2.append(el('p', 'stat', ev.dependents.stale + ' of ' + ev.dependents.n + ' rest on it through a link marked stale.')); list(s2, ev.dependents.top); if (ev.dependents.n > ev.dependents.top.length) s2.append(el('p', 'stat', 'Showing ' + ev.dependents.top.length + ' of ' + ev.dependents.n + '. Open it in the explorer for the rest.')) } else s2.append(el('p', 'stat', 'Nothing rests on it.'))

      const s3 = sec('Dated changes', ev.events.length)
      if (!ev.events.length) s3.append(el('p', 'stat', 'No amendment or retraction is recorded against this node.'))
      else {
        const decided = n.label === 'Opinion' ? yearOf(n.decided) : null
        const ys = ev.events.map((e) => yearOf(e.at)).filter((y) => y != null).concat(decided == null ? [] : [decided])
        const lo = Math.min(...ys), hi = Math.max(...ys, lo + 1)
        let asOf = hi
        const fig = el('div', 'sov-tl'), out = el('p', 'stat'); out.setAttribute('aria-live', 'polite')
        const slider = el('input'); slider.type = 'range'; slider.min = lo; slider.max = hi; slider.value = hi; slider.setAttribute('aria-label', 'As-of year')
        const paint = () => { const m = timelineModel(ev.events, decided, asOf); fig.innerHTML = timelineSvg(m); const seen = ev.events.filter((e) => yearOf(e.at) != null && yearOf(e.at) <= asOf).length; out.textContent = 'As of ' + asOf + ': ' + seen + ' of ' + ev.events.length + ' changes had happened.' + (decided != null ? (asOf < decided ? ' The decision had not been made yet.' : ' ' + ev.events.filter((e) => yearOf(e.at) > decided && yearOf(e.at) <= asOf).length + ' came after the decision.') : '') }
        slider.oninput = () => { asOf = +slider.value; paint() }
        s3.append(fig, slider, out); paint()
        const ul = el('ul', 'sov-list'); ev.events.slice(0, 8).forEach((e) => { const li = el('li'); li.append(el('b', null, String(e.at)), document.createTextNode(' ' + (e.kind || 'change') + (e.lag != null ? ', ' + e.lag + ' days after the decision' : '') + (e.src ? ' · ' + e.src : ''))); ul.append(li) }); s3.append(ul)
      }
      SOV.mountDisposition(host, id, ev, opts)
    }
    // One frame so the "reading" state paints before a slow query blocks it.
    requestAnimationFrame(() => setTimeout(draw, 0))
  }

  /** The decision form and what has already been decided for this node. */
  SOV.mountDisposition = (host, id, ev, opts) => {
    const s = el('section', 'sov-sec'); s.append(el('h3', null, 'Your decision'))
    const prior = store.byNode(id)
    if (prior.length) {
      const ul = el('ul', 'sov-list')
      prior.slice(0, 3).forEach((r) => { const li = el('li'); li.append(el('span', 'tag ' + (r.verdict === 'confirmed' ? 'amber' : 'teal'), r.verdict), document.createTextNode(' ' + r.reason.slice(0, 80) + ' · ' + r.at.slice(0, 10) + ' · ')); const c = el('code', null, r.id); li.append(c); ul.append(li) })
      s.append(ul)
    }
    const form = el('div', 'sov-form')
    const reason = el('textarea'); reason.rows = 2; reason.placeholder = 'Reason, in your words (required)'; reason.setAttribute('aria-label', 'Reason')
    const msg = el('p', 'stat'); msg.setAttribute('role', 'status')
    const row = el('div', 'sov-actions')
    const save = (verdict, label) => { const b = el('button', 'chip', label); b.type = 'button'; b.onclick = async () => {
      try {
        const r = await makeReceipt({ node: id, verdict, reason: reason.value, evidence: evidenceSnapshot(ev), asof: ASOF })
        store.mirror(r)
        const ok = store.put(r)
        if (opts && opts.onSaved) opts.onSaved(r)
        msg.textContent = (ok ? 'Saved ' : 'Made, but this browser would not store ') + r.id + ' (' + verdict + ').'
        reason.value = ''
        SOV.refreshReceipts && SOV.refreshReceipts()
      } catch (e) { msg.textContent = e.message || String(e); reason.focus() }
    }; row.append(b) }
    ['confirmed', 'dismissed', 'needs-info'].forEach((v) => { const l = SOV.labelFor(v, false, 'verdict', true); save(v, l ? l.text : v) })
    form.append(reason, row, msg)
    s.append(form, el('p', 'stat', 'Saved in this browser with the evidence above and a hash. The store is not changed.'))
    host.append(s)
  }

  /** Every receipt, with a check that each still matches its hash, and ways to take them elsewhere. */
  SOV.mountReceipts = (host) => {
    host.textContent = ''
    // Decisions in the shared workspace that this form did not make: from the canvas, a file or an agent (sovctx ws).
    const elsewhere = async (list) => {
      if (!SOV.ws || !SOV.ws.open) return []
      try {
        const w = await (window.__sovWs || (window.__sovWs = SOV.ws.open('canvas')))
        const mine = new Set(list.map((r) => r.id))
        const rv = w.reviews()
        return Object.keys(rv).filter((id) => !(rv[id].evidence || []).some((e) => mine.has(e))).map((id) => ({ node: id, ...rv[id] })).sort((a, b) => (a.at < b.at ? 1 : -1))
      } catch (e) { return [] }
    }
    const draw = async () => {
      const list = store.all()
      const other = await elsewhere(list)
      host.textContent = ''
      const head = el('div', 'sov-actions'); head.append(el('h3', null, 'Recorded decisions'), el('span', 'sov-n', String(list.length + other.length)))
      host.append(head)
      const drawOther = async () => {
        if (!other.length) return
        host.append(el('p', 'stat', 'From the canvas, a workspace file or an agent. Save the workspace file from the canvas to share these.'))
        const ul = el('ul', 'sov-list')
        for (const r of other.slice(0, 50)) {
          const ok = await SOV.ws.verifyReview(r.node, r)
          const l = SOV.labelFor(r.verdict, false, 'verdict', true)
          const who = r.author && r.author !== 'you' ? ' · by ' + r.author : ''
          const li = el('li'); li.append(el('span', 'tag ' + (r.verdict === 'confirmed' ? 'amber' : 'teal'), l ? l.text : r.verdict), document.createTextNode(' '), kindLink({ id: r.node, text: (() => { try { const n = Q('MATCH (n {id: $id}) RETURN coalesce(n.text, n.name, n.id) AS t LIMIT 1', { id: r.node })[0]; return n ? n.t : r.node } catch (e) { return r.node } })() }), document.createTextNode(' · ' + String(r.at).slice(0, 10) + who + ' · '), el('span', ok ? 'tag teal' : 'tag red', ok ? ' hash matches' : ' hash does not match'))
          if (r.reason) li.append(el('div', 'stat', r.reason))
          ul.append(li)
        }
        host.append(ul)
      }
      if (!list.length) { if (other.length) return drawOther(); host.append(el('p', 'stat', 'None yet. Open a flag and record a decision; it will be kept here with its evidence.')); return }
      const bar = el('div', 'sov-actions')
      const dl = (name, text, type) => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click() }
      const b1 = el('button', 'chip', 'Export JSON'); b1.type = 'button'; b1.onclick = () => dl('sovctx-decisions.json', JSON.stringify({ format: 'sovctx-receipts/1', asof: ASOF, receipts: list }, null, 1), 'application/json')
      const b2 = el('button', 'chip', 'Export CSV'); b2.type = 'button'; b2.onclick = () => dl('sovctx-decisions.csv', receiptsCsv(list), 'text/csv')
      const b3 = el('button', 'chip', 'Copy for an agent'); b3.type = 'button'; b3.onclick = async () => { try { await navigator.clipboard.writeText(JSON.stringify({ context: 'sovctx decisions already made; do not re-flag these without new evidence', receipts: list.map((r) => ({ node: r.node, verdict: r.verdict, reason: r.reason, at: r.at, hash: r.hash })) }, null, 1)); b3.textContent = 'Copied' } catch (e) { b3.textContent = 'Copy blocked' } }
      bar.append(b1, b2, b3); host.append(bar)
      const ul = el('ul', 'sov-list')
      for (const r of list.slice(0, 50)) {
        const ok = await verifyReceipt(r)
        const li = el('li'); li.append(el('span', 'tag ' + (r.verdict === 'confirmed' ? 'amber' : 'teal'), r.verdict), document.createTextNode(' '), kindLink({ id: r.node, text: r.evidence && r.evidence.text ? r.evidence.text : r.node }), document.createTextNode(' · ' + r.at.slice(0, 10) + ' · '), el('code', null, r.id), el('span', ok ? 'tag teal' : 'tag red', ok ? ' hash matches' : ' hash does not match'))
        li.append(el('div', 'stat', r.reason)); ul.append(li)
      }
      host.append(ul)
      await drawOther()
    }
    SOV.refreshReceipts = draw
    draw()
  }

  /* ---- docked inspector for Ask and Explore (Canvas and Review show the same evidence in place) ---- */
  const dock = el('aside'); dock.id = 'sov-insp'; dock.setAttribute('aria-label', 'Inspector'); dock.hidden = true
  const dockHead = el('div', 'sov-dh'); dockHead.append(el('strong', null, 'Inspector'))
  const dockBack = el('button', 'chip', 'Back'); dockBack.type = 'button'; dockBack.onclick = () => SOV.back()
  const dockClose = el('button', 'chip', 'Close'); dockClose.type = 'button'; dockClose.setAttribute('aria-label', 'Close inspector')
  dockHead.append(dockBack, dockClose)
  const dockBody = el('div', 'sov-db'); dock.append(dockHead, dockBody)
  const scrim = el('div'); scrim.id = 'sov-scrim'; scrim.hidden = true
  document.body.append(dock, scrim)
  let dismissed = null, opener = null
  const hostsOwnEvidence = () => cur === 'canvas' || cur === 'why'
  const paintDock = () => {
    const id = SOV.sel.id
    const show = !!id && !hostsOwnEvidence() && dismissed !== id
    dock.hidden = !show; scrim.hidden = !show
    document.body.classList.toggle('sov-open', show)
    if (show) { dockBack.disabled = trail.length < 2; SOV.mountEvidence(dockBody, id) }
  }
  dockClose.onclick = () => { dismissed = SOV.sel.id; paintDock(); if (opener && opener.focus) opener.focus() }
  scrim.onclick = () => dockClose.click()
  subs.add(() => { dismissed = null; opener = document.activeElement; paintDock(); if (!dock.hidden) setTimeout(() => dockClose.focus({ preventScroll: true }), 0) })
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && !dock.hidden && !palette.open) { e.preventDefault(); dockClose.click() } })
  SOV.repaint = paintDock

  /* ---- command palette ---- */
  const palette = { open: false }
  const pal = el('div'); pal.id = 'sov-pal'; pal.hidden = true; pal.setAttribute('role', 'dialog'); pal.setAttribute('aria-modal', 'true'); pal.setAttribute('aria-label', 'Search and jump')
  const palIn = el('input'); palIn.type = 'text'; palIn.setAttribute('role', 'combobox'); palIn.setAttribute('aria-expanded', 'true'); palIn.setAttribute('aria-controls', 'sov-pal-l'); palIn.setAttribute('aria-autocomplete', 'list'); palIn.placeholder = 'Jump to a view, or find a statute, decision or rule'; palIn.autocomplete = 'off'
  const palList = el('ul'); palList.id = 'sov-pal-l'; palList.setAttribute('role', 'listbox')
  const palNote = el('p', 'stat'); palNote.setAttribute('role', 'status')
  pal.append(palIn, palList, palNote)
  document.body.append(pal)
  let items = [], at = 0, nodeHits = [], timer = 0, returnTo = null
  const commands = () => {
    const out = []
    const view = (k, label, hint) => out.push({ id: 'go:' + k, label, hint: hint || '', group: 'Go to', run: () => go(k) })
    view('answer', 'Ask a question', 'ask question answer evidence'); view('canvas', 'Canvas', 'build analysis cards'); view('why', 'Review', 'flags decisions root cause disposition')
    ;[['templates', 'Query templates'], ['lab', 'Query editor'], ['trace', 'Trace a run'], ['overview', 'Overview'], ['graph', 'Explorer (graph)'], ['paths', 'Paths'], ['timeline', 'Timeline'], ['spacetime', 'Space and time'], ['map', 'Map'], ['align', 'Alignment'], ['schema', 'Model (schema)'], ['replay', 'Agent replay'], ['guides', 'Guides']].forEach(([k, l]) => { if (APPS[k]) view(k, l, 'view') })
    if (SOV.sel.id) {
      out.push({ id: 'a:pin', label: 'Pin the selection to the canvas', hint: 'canvas add', group: 'Selection', run: () => { window.__cvAdd = SOV.sel.id; go('canvas') } })
      out.push({ id: 'a:open', label: 'Open the selection in the explorer', hint: 'graph', group: 'Selection', run: () => go('graph', SOV.sel.id) })
      out.push({ id: 'a:insp', label: 'Show the inspector', hint: 'evidence', group: 'Selection', run: () => { dismissed = null; paintDock() } })
    }
    out.push({ id: 'a:rcpt', label: 'Recorded decisions', hint: 'receipts export review', group: 'Review', run: () => { go('why'); setTimeout(() => { const t = document.getElementById('sov-rcpt'); t && t.scrollIntoView({ block: 'center' }) }, 60) } })
    return out
  }
  const paintPal = () => {
    items = rankCommands(commands(), palIn.value).concat(nodeHits)
    at = Math.min(at, Math.max(0, items.length - 1))
    palList.textContent = ''
    let lastGroup = ''
    items.slice(0, 40).forEach((it, i) => {
      if (it.group !== lastGroup) { lastGroup = it.group; const g = el('li', 'sov-pg', it.group); g.setAttribute('role', 'presentation'); palList.append(g) }
      const li = el('li', null); li.id = 'sov-o' + i; li.setAttribute('role', 'option'); li.setAttribute('aria-selected', String(i === at))
      li.append(el('span', null, it.label)); if (it.sub) li.append(el('small', null, it.sub))
      li.onmousedown = (e) => { e.preventDefault(); choose(i) }
      palList.append(li)
    })
    palIn.setAttribute('aria-activedescendant', items.length ? 'sov-o' + at : '')
    palNote.textContent = items.length ? '' : (palIn.value.trim().length >= 2 ? 'Nothing matches. Try a citation, a case name or a rule.' : '')
    const cur_ = palList.querySelector('[aria-selected=true]'); cur_ && cur_.scrollIntoView({ block: 'nearest' })
  }
  const choose = (i) => { const it = items[i]; if (!it) return; closePal(true); it.run() }
  const findNodes = () => {
    const q = palIn.value.trim().toLowerCase()
    clearTimeout(timer)
    if (q.length < 2) { nodeHits = []; paintPal(); return }
    timer = setTimeout(() => {
      try {
        nodeHits = Q('MATCH (n) WHERE n.id IS NOT NULL AND toLower(coalesce(n.text, n.name, n.id)) CONTAINS $q RETURN n.id AS id, labels(n)[0] AS label, coalesce(n.text, n.name, n.id) AS text LIMIT 8', { q }).map((r) => ({ id: 'n:' + r.id, label: String(r.text).slice(0, 80), sub: (kindName ? kindName(r.label) : r.label), group: 'Graph', run: () => SOV.select(r.id, 'palette') }))
      } catch (e) { nodeHits = []; palNote.textContent = 'Search failed: ' + (e.message || e) }
      paintPal()
    }, 140)
  }
  function openPal() { if (palette.open) return; palette.open = true; returnTo = document.activeElement; pal.hidden = false; palIn.value = ''; nodeHits = []; at = 0; paintPal(); palIn.focus() }
  function closePal(skipFocus) { if (!palette.open) return; palette.open = false; pal.hidden = true; if (!skipFocus && returnTo && returnTo.focus) returnTo.focus() }
  palIn.oninput = () => { at = 0; paintPal(); findNodes() }
  palIn.onkeydown = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); at = Math.min(items.length - 1, at + 1); paintPal() }
    else if (e.key === 'ArrowUp') { e.preventDefault(); at = Math.max(0, at - 1); paintPal() }
    else if (e.key === 'Enter') { e.preventDefault(); choose(at) }
    else if (e.key === 'Escape') { e.preventDefault(); closePal() }
    else if (e.key === 'Tab') { e.preventDefault() }
  }
  addEventListener('keydown', (e) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); palette.open ? closePal() : openPal() } })
  document.addEventListener('mousedown', (e) => { if (palette.open && !pal.contains(e.target)) closePal(true) })
  SOV.openPalette = openPal

  /* ---- header: a visible way into the palette, so it is not keyboard-only ---- */
  const hdr = document.querySelector('body>header')
  if (hdr) {
    const b = el('button', 'sov-find'); b.type = 'button'; b.setAttribute('aria-label', 'Search and jump (Ctrl or Command K)')
    b.append(el('span', null, 'Search or jump'), el('kbd', null, /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K'))
    b.onclick = openPal; hdr.append(b)
  }
  SOV.ready = true
}
