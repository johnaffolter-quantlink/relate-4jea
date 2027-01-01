/* sovctx agents board: who ran, what it cost, what failed, and what is held to local-only work. Read-only.
 *
 * Inlined by sovctx.export (placeholder __AGENTS_JS__) after forecasts.js; the data is `AGENTS` (sovctx.costs.board at export time,
 * so the page needs no Python and sends nothing anywhere). The first half is pure and runs under Node (tests/test_agents_js.py);
 * the second half draws the board in the shared dialog (SOV.panel). Every word is a label (group `ag`).
 * Hover or focus an agent and its runs stay lit while the rest fades; Enter opens the facts under the board.
 */

/* ------------------------------------------------------------------ pure core */

const usd = (v) => (v === 0 ? '$0.00' : v < 0.01 ? '<$0.01' : '$' + v.toFixed(2))
const nf = (n) => Number(n).toLocaleString('en-US')

/** Shell word: plain ids stay bare, anything else is single-quoted. */
const shq = (x) => (/^[\w:.@+\/-]+$/.test(String(x)) ? String(x) : "'" + String(x).replace(/'/g, "'\\''") + "'")
/** The commands the page shows (it never writes): `sovctx control ...`, run in the repository. */
const pauseCommand = (agent) => 'sovctx control pause ' + shq(agent)
const resumeCommand = (agent) => 'sovctx control resume ' + shq(agent) + ' --usd DOLLARS_A_MONTH'
const decideCommand = (decision, runId) => 'sovctx control ' + (decision === 'approved' ? 'approve ' : 'decline ') + shq(runId) + ' --by YOUR_NAME'

/** A sparkline as polyline points inside w x h with a pad p; a flat or single series draws a level line. */
function sparkPoints(values, w, h, p) {
  if (!values.length) return ''
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1
  const x = (i) => (values.length === 1 ? w / 2 : p + (i * (w - 2 * p)) / (values.length - 1))
  const y = (v) => (hi === lo ? h / 2 : h - p - ((v - lo) / span) * (h - 2 * p))
  const r = (v) => Math.round(v * 10) / 10
  return values.map((v, i) => r(x(i)) + ',' + r(y(v))).join(' ')
}

/** The four stat cards: label key, value, note key with slots, and the series drawn beside the number. */
function statCards(b) {
  const t = b.totals, days = b.days, local = b.agents.filter((a) => a.state === 'local').length
  const rate = t.calls ? Math.round((t.failed / t.calls) * 100) : 0
  return [
    { id: 'calls', value: nf(t.calls), note: 'note.calls', slots: { n: nf(b.days.length) }, series: days.map((d) => d.calls) },
    { id: 'spend', value: usd(t.cost_usd), note: b.cap_usd > 0 ? 'note.cap' : 'note.nocap', slots: { cap: usd(b.cap_usd) }, series: days.map((d) => d.cost_usd) },
    { id: 'failed', value: nf(t.failed), note: 'note.failed', slots: { pct: rate }, series: days.map((d) => d.failed), alert: rate >= 25 },
    { id: 'agents', value: nf(b.agents.length), note: 'note.agents', slots: { n: nf(local) }, series: [] },
  ]
}

/** The runs an agent owns: the ones that stay lit while it is traced. */
function litRuns(b, agentId) {
  return new Set(b.runs.filter((r) => r.agent === agentId).map((r) => r.id))
}

if (typeof module !== 'undefined' && module.exports) module.exports = { shq, pauseCommand, resumeCommand, decideCommand, usd, nf, sparkPoints, statCards, litRuns }

/* ------------------------------------------------------------------ the board (page only) */
function installAgents(b) {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => (v && v[k] != null ? v[k] : ''))
  const T = (k, v) => { const x = (v && String(v.n) === '1' && SOV.labelFor(k + '.one', false, 'ag')) || SOV.labelFor(k, false, 'ag'); return fill(x == null ? k : x, v) } // a count of 1 uses the key's .one label if it has one
  const NS = 'http://www.w3.org/2000/svg'
  const svg = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); return n }

  function stat(c) {
    const card = el('div', 'ag-stat'); if (c.alert) card.dataset.alert = ''
    card.append(el('span', 'ag-k', T('stat.' + c.id)), el('b', 'ag-v', c.value), el('span', 'ag-n', T(c.note, c.slots)))
    if (c.series.length > 1) {
      const s = svg('svg', { viewBox: '0 0 80 24', preserveAspectRatio: 'none', class: 'ag-spark', 'aria-hidden': 'true' })
      s.append(svg('polyline', { points: sparkPoints(c.series, 80, 24, 2) })); card.append(s)
    }
    return card
  }

  /** A command the person runs themselves: the text, and a Copy button. The page never writes. */
  SOV.cmdBlock = (text, helpKey, group) => {
    const box = el('div', 'ag-cmd'), code = el('code', null, text), b = el('button', 'ru-page', SOV.labelFor('cmd.copy', false, 'ag') || 'Copy'); b.type = 'button'
    b.onclick = async () => {
      try { await navigator.clipboard.writeText(text); b.textContent = SOV.labelFor('cmd.copied', false, 'ag') || 'Copied' } catch (e) { const r = document.createRange(); r.selectNodeContents(code); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r) }
    }
    box.append(code, b)
    const wrap = el('div'); wrap.append(box); if (helpKey) wrap.append(el('p', 'stat', SOV.labelFor(helpKey, false, group || 'ag') || helpKey))
    return wrap
  }

  function draw(body) {
    const stats = el('div', 'ag-stats'); statCards(b).forEach((c) => stats.append(stat(c))); body.append(stats)
    const board = el('div', 'ag-board'), info = el('div', 'ag-info'); info.setAttribute('aria-live', 'polite')
    const agentRow = el('div', 'ag-row'), runRow = el('div', 'ag-row')
    const cards = [], runEls = []
    let pinned = null
    const trace = (id) => {
      const on = id ? litRuns(b, id) : null
      board.dataset.tracing = id ? '' : undefined; if (!id) delete board.dataset.tracing
      cards.forEach((c) => { c.el.dataset.lit = !id || c.id === id ? '1' : '0' })
      runEls.forEach((r) => { r.el.dataset.lit = !id || on.has(r.id) ? '1' : '0' })
    }
    const facts = (pairs) => { const dl = el('dl', 'ag-facts'); pairs.forEach(([k, v]) => { const d = el('div'); d.append(el('dt', null, k), el('dd', null, v)); dl.append(d) }); return dl }
    const show = (node, title, pairs, extra) => { info.textContent = ''; if (!node) return; info.append(el('h3', null, title), facts(pairs)); if (extra) info.append(extra()) }
    const toggle = (id, node, title, pairs, extra) => {
      pinned = pinned === id ? null : id
      cards.forEach((c) => c.el.setAttribute('aria-pressed', String(pinned === c.id)))
      runEls.forEach((r) => r.el.setAttribute('aria-pressed', String(pinned === r.id)))
      show(pinned ? node : null, title, pairs, extra)
    }
    b.agents.forEach((a) => {
      const c = el('button', 'ag-card'); c.type = 'button'; c.setAttribute('aria-pressed', 'false'); c.dataset.state = a.state
      c.append(el('b', null, a.id), el('span', 'ag-sub', T('calls', { n: nf(a.calls) }) + (a.failed ? ' · ' + T('failed.n', { n: nf(a.failed) }) : '')), el('span', 'ag-state', T('state.' + a.state)))
      const pairs = [[T('f.calls'), nf(a.calls)], [T('f.failed'), nf(a.failed)], [T('f.spent'), usd(a.cost_usd)], [T('f.budget'), a.cap_usd == null ? T('f.nocap') : usd(a.cap_usd)], [T('f.state'), T('state.' + a.state)]]
      const extra = () => a.cap_usd === 0 ? SOV.cmdBlock(resumeCommand(a.id), 'resume.help') : SOV.cmdBlock(pauseCommand(a.id), 'pause.help')
      c.onclick = () => toggle(a.id, c, a.id, pairs, extra)
      c.onpointerenter = c.onfocus = () => { if (!pinned) trace(a.id) }
      c.onpointerleave = c.onblur = () => { if (!pinned) trace(null) }
      cards.push({ id: a.id, el: c }); agentRow.append(c)
    })
    b.runs.forEach((r) => {
      const c = el('button', 'ag-card ag-run'); c.type = 'button'; c.setAttribute('aria-pressed', 'false')
      c.append(el('b', null, r.purpose || r.id), el('span', 'ag-sub', r.agent + ' · ' + T('calls', { n: nf(r.calls) })))
      const pairs = [[T('f.agent'), r.agent], [T('f.calls'), nf(r.calls)], [T('f.failed'), nf(r.failed)], [T('f.time'), nf(r.ms) + ' ms'], [T('f.spent'), usd(r.cost_usd)]]
      c.onclick = () => toggle(r.id, c, r.purpose || r.id, pairs)
      runEls.push({ id: r.id, el: c, agent: r.agent }); runRow.append(c)
    })
    board.append(el('h3', 'ag-h', T('agents.h')), agentRow)
    if (b.runs.length) board.append(el('h3', 'ag-h', T('runs.h')), runRow); else board.append(el('p', 'stat', T('none')))
    body.append(board, info, el('p', 'stat', T('asof', { day: b.asof || '-' })), el('p', 'stat', T('foot')))
  }

  SOV.openAgents = () => SOV.panel(T('title'), (body) => {
    body.append(el('p', 'stat', T('sub'))); draw(body)
  }, 'agents')
  SOV.agentsBoard = () => b
}
