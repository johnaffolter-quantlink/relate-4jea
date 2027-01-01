/* sovctx runs table: every run in the call log, sortable and searchable, with the calls of one run as a tree. Read-only.
 *
 * Inlined by sovctx.export (placeholder __RUNS_JS__) after agents.js; the rows are `AGENT_BOARD.run_table` (sovctx.costs.board).
 * The first half is pure and runs under Node (tests/test_runs_js.py); the second half draws the table in the shared dialog.
 * Keyboard: the rows are one Tab stop; arrows, Home and End move between them; Enter opens a run; Back returns to its row.
 * Every word is a label (group `ru`).
 */

/* ------------------------------------------------------------------ pure core */

/** The way each column sorts first: names A to Z, numbers and times biggest or newest first; a second click turns it round. */
const RUN_FIRST = { purpose: 'asc', calls: 'desc', failed: 'desc', ms: 'desc', cost_usd: 'desc', at: 'desc' }
const RUN_PAGE = 50

/** The next sort after a click on `key`: the same column turns round, another column starts in its own first direction. */
function nextSort(cur, key) {
  if (cur.key === key) return { key, dir: cur.dir === 'asc' ? 'desc' : 'asc' }
  return { key, dir: RUN_FIRST[key] || 'asc' }
}

/** Rows kept by a search (purpose, agent or run id) and an agent filter, then sorted; ties keep the newest first. */
function selectRuns(rows, { q = '', agent = '', key = 'at', dir = 'desc' } = {}) {
  const needle = q.trim().toLowerCase()
  const kept = rows.filter((r) => (!agent || r.agent === agent) && (!needle || [r.purpose, r.agent, r.id].some((t) => String(t || '').toLowerCase().includes(needle))))
  const sign = dir === 'asc' ? 1 : -1
  const val = (r) => (key === 'purpose' ? String(r.purpose || r.id).toLowerCase() : Number.isFinite(r[key]) ? r[key] : String(r[key] || ''))
  return kept
    .map((r, i) => [r, i])
    .sort((a, b) => {
      const x = val(a[0]), y = val(b[0])
      return (x < y ? -1 : x > y ? 1 : 0) * sign || String(b[0].at).localeCompare(String(a[0].at)) || a[1] - b[1]
    })
    .map((p) => p[0])
}

/** One page of rows and the words' numbers: first and last shown (1-based), the total and the page count. */
function pageOf(rows, page, size) {
  const pages = Math.max(1, Math.ceil(rows.length / size)), at = Math.min(Math.max(0, page), pages - 1)
  const slice = rows.slice(at * size, at * size + size)
  return { slice, at, pages, from: rows.length ? at * size + 1 : 0, to: at * size + slice.length, total: rows.length }
}

/** The row to focus after an arrow key: one step, or the ends; clamped to the rows shown. */
function stepRow(i, key, n) {
  const to = key === 'ArrowDown' ? i + 1 : key === 'ArrowUp' ? i - 1 : key === 'Home' ? 0 : key === 'End' ? n - 1 : null
  return to == null ? null : Math.max(0, Math.min(n - 1, to))
}

const runWhen = (at) => (at ? String(at).slice(0, 16).replace('T', ' ') + ' UTC' : '-')

if (typeof module !== 'undefined' && module.exports) module.exports = { RUN_FIRST, RUN_PAGE, nextSort, selectRuns, pageOf, stepRow, runWhen }

/* ------------------------------------------------------------------ the table (page only) */
function installRuns(board) {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => (v && v[k] != null ? v[k] : ''))
  const T = (k, v) => { const x = (v && String(v.n) === '1' && SOV.labelFor(k + '.one', false, 'ru')) || SOV.labelFor(k, false, 'ru'); return fill(x == null ? k : x, v) } // a count of 1 uses the key's .one label if it has one
  const all = board.run_table || []
  const COLS = [['purpose', 'col.run', ''], ['calls', 'col.calls', 'ru-num'], ['failed', 'col.failed', 'ru-num ru-opt'], ['ms', 'col.time', 'ru-num ru-opt'], ['cost_usd', 'col.cost', 'ru-num'], ['at', 'col.when', 'ru-opt']]

  function open(body) {
    let sort = { key: 'at', dir: 'desc' }, q = '', agent = '', page = 0, cursor = 0
    const main = el('div'), detail = el('div'); detail.hidden = true
    body.append(main, detail)
    const tools = el('div', 'ru-tools'), search = el('input'), sel = el('select')
    search.type = 'search'; search.placeholder = T('search'); search.setAttribute('aria-label', T('search'))
    sel.setAttribute('aria-label', T('agent.all'))
    const o0 = el('option', null, T('agent.all')); o0.value = ''; sel.append(o0)
    ;[...new Set(all.map((r) => r.agent))].sort().forEach((a) => { const o = el('option', null, a); o.value = a; sel.append(o) })
    tools.append(search, sel)
    const wrap = el('div', 'ru-wrap'), table = el('table', 'ru-table'), pager = el('nav', 'ru-pager'), msg = el('p', 'stat ru-none')
    pager.setAttribute('aria-label', T('pages')); msg.hidden = true
    wrap.append(table); main.append(el('p', 'stat', T('sub')), tools, wrap, msg, pager)

    const render = (focusRow) => {
      const rows = selectRuns(all, { q, agent, ...sort }), pg = pageOf(rows, page, RUN_PAGE)
      page = pg.at; cursor = Math.min(cursor, Math.max(0, pg.slice.length - 1))
      table.textContent = ''
      const thead = el('thead'), tr = el('tr')
      COLS.forEach(([key, lab, cls]) => {
        const th = el('th', cls); th.scope = 'col'
        if (sort.key === key) th.setAttribute('aria-sort', sort.dir === 'asc' ? 'ascending' : 'descending')
        const b = el('button', 'ru-sort', T(lab)); b.type = 'button'; if (sort.key === key) b.dataset.on = ''
        const ar = el('span', 'ru-arrow', sort.key === key ? (sort.dir === 'asc' ? '↑' : '↓') : ''); ar.setAttribute('aria-hidden', 'true'); b.append(ar)
        b.onclick = () => { sort = nextSort(sort, key); page = 0; render(); const nb = table.querySelector('th[aria-sort] button') || table.querySelectorAll('th button')[0]; nb && nb.focus() }
        th.append(b); tr.append(th)
      })
      thead.append(tr); table.append(thead)
      const tb = el('tbody'); table.append(tb)
      const rowEls = pg.slice.map((r, i) => {
        const row = el('tr', 'ru-row'); row.tabIndex = i === cursor ? 0 : -1
        const first = el('td'); first.append(el('b', null, r.purpose || r.id), el('small', null, r.agent + (r.failed ? ' · ' + T('failed.n', { n: r.failed }) : '') + (r.wait === 'waiting' ? ' · ' + T('dec.waiting') : '')))
        const cells = [first, el('td', 'ru-num', String(r.calls)), el('td', 'ru-num ru-opt', String(r.failed)), el('td', 'ru-num ru-opt', r.ms + ' ms'), el('td', 'ru-num', usd(r.cost_usd)), el('td', 'ru-opt', runWhen(r.at))]
        cells.forEach((c) => row.append(c))
        row.onclick = () => { cursor = i; show(r, row) }
        row.onfocus = () => { cursor = i }
        row.onkeydown = (e) => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); show(r, row); return }
          const to = stepRow(i, e.key, pg.slice.length)
          if (to == null) return
          e.preventDefault(); cursor = to; rowEls.forEach((x, k) => { x.tabIndex = k === to ? 0 : -1 }); rowEls[to].focus()
        }
        tb.append(row); return row
      })
      const none = !pg.slice.length
      wrap.hidden = none; msg.hidden = !none
      msg.textContent = ''
      if (none) {
        msg.append(all.length ? T('nomatch') + ' ' : T('empty'))
        if (all.length) { const c = el('button', 'ru-link', T('clear')); c.type = 'button'; c.onclick = () => { q = ''; agent = ''; search.value = ''; sel.value = ''; page = 0; render() }; msg.append(c) }
      }
      pager.hidden = none
      pager.textContent = ''
      const range = el('span', null, T('range', { a: pg.from, b: pg.to, n: pg.total })); range.setAttribute('aria-live', 'polite')
      const prev = el('button', 'ru-page', T('prev')), next = el('button', 'ru-page', T('next'))
      prev.type = next.type = 'button'; prev.disabled = pg.at === 0; next.disabled = pg.at >= pg.pages - 1
      prev.onclick = () => { page -= 1; cursor = 0; render() }; next.onclick = () => { page += 1; cursor = 0; render() }
      pager.append(range, el('span', 'ru-pos', T('pos', { a: pg.at + 1, n: pg.pages })), prev, next)
      if (focusRow != null && rowEls[focusRow]) rowEls[focusRow].focus()
    }
    search.oninput = () => { q = search.value; page = 0; render() }
    sel.onchange = () => { agent = sel.value; page = 0; render() }

    const show = (r, rowEl) => {
      main.hidden = true; detail.hidden = false; detail.textContent = ''
      const back = el('button', 'ru-link ru-back', '← ' + T('back')); back.type = 'button'
      back.onclick = () => { detail.hidden = true; main.hidden = false; render(cursor) }
      const dl = el('dl', 'ag-facts')
      ;[[T('d.agent'), r.agent], [T('d.calls'), String(r.calls)], [T('d.failed'), String(r.failed)], [T('d.time'), r.ms + ' ms'], [T('d.cost'), usd(r.cost_usd)], [T('d.when'), runWhen(r.at)]].forEach(([k, v]) => { const d = el('div'); d.append(el('dt', null, k), el('dd', null, v)); dl.append(d) })
      const ul = el('ul', 'ru-calls')
      r.list.forEach((c) => {
        const li = el('li'); li.style.paddingInlineStart = c.depth * 16 + 'px'
        li.append(el('b', null, c.what), el('small', null, [c.model, c.ms + ' ms', usd(c.cost_usd), c.ok ? T('ok') : T('bad')].join(' · ')))
        if (!c.ok) li.dataset.bad = ''
        ul.append(li)
      })
      if (r.wait) { const d = el('div'); d.append(el('dt', null, T('d.decision')), el('dd', null, T('dec.' + r.wait))); dl.append(d) }
      detail.append(back, el('h3', 'ru-h', r.purpose || r.id), dl)
      if (r.wait === 'waiting') detail.append(el('h4', 'ag-h', T('dec.h')), SOV.cmdBlock(decideCommand('approved', r.id)), SOV.cmdBlock(decideCommand('declined', r.id), 'dec.help', 'ru'))
      detail.append(el('h4', 'ag-h', T('calls.h')), ul)
      if (r.more) detail.append(el('p', 'stat', T('more', { n: r.more })))
      back.focus()
    }
    render()
  }

  SOV.openRuns = () => SOV.panel(T('title'), (body) => open(body), 'runs')
}
