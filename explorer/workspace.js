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
/** What the canvas inspector's own accept/reject store calls each verdict; needs-info has no canvas mark. */
const CANVAS_MARK = { confirmed: 'accepted', dismissed: 'rejected' }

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

if (typeof module !== 'undefined' && module.exports) {
  module.exports = { canonicalJson, sovDigest, makeReceipt, verifyReceipt, rankCommands, yearOf, timelineModel, receiptsCsv, VERDICTS, CANVAS_MARK }
}

/* ------------------------------------------------------------------ the page */

const SOV = {}
function installWorkspace() {
  window.SOV = SOV
  const RKEY = 'sovctx-receipts-v1', CANVAS_KEY = 'sovctx-review-v1'
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const store = {
    all() { try { return JSON.parse(localStorage.getItem(RKEY) || '[]') } catch (e) { return [] } },
    put(r) { const l = store.all().filter((x) => x.id !== r.id); l.unshift(r); try { localStorage.setItem(RKEY, JSON.stringify(l.slice(0, 500))); return true } catch (e) { return false } },
    byNode(id) { return store.all().filter((r) => r.node === id) },
    mirror(r) { const m = CANVAS_MARK[r.verdict]; try { const o = JSON.parse(localStorage.getItem(CANVAS_KEY) || '{}'); if (m) o[r.node] = m; else delete o[r.node]; localStorage.setItem(CANVAS_KEY, JSON.stringify(o)) } catch (e) { /* storage blocked: the receipt still exists */ } },
  }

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
    save('confirmed', 'Confirm the flag'); save('dismissed', 'Dismiss'); save('needs-info', 'Needs information')
    form.append(reason, row, msg)
    s.append(form, el('p', 'stat', 'Saved in this browser with the evidence above and a hash. The store is not changed.'))
    host.append(s)
  }

  /** Every receipt, with a check that each still matches its hash, and ways to take them elsewhere. */
  SOV.mountReceipts = (host) => {
    host.textContent = ''
    const draw = async () => {
      const list = store.all()
      host.textContent = ''
      const head = el('div', 'sov-actions'); head.append(el('h3', null, 'Recorded decisions'), el('span', 'sov-n', String(list.length)))
      host.append(head)
      if (!list.length) { host.append(el('p', 'stat', 'None yet. Open a flag and record a decision; it will be kept here with its evidence.')); return }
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
