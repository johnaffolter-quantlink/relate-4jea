/* sovctx review board: the flags `sovctx agenda` ranks, in four columns (New, Looking, Claimed, Settled). Read-only.
 *
 * Inlined by sovctx.export (placeholder __REVIEW_JS__); the data is `REVIEW_BOARD` (sovctx.reason.queue).
 * The first half is pure and runs under Node (tests/test_review_js.py). The second draws the board in the shared dialog:
 * the dialog is 520px wide, so the four columns are tabs (with counts), not side by side. Claim and Settle are not here yet
 * (step 4 of the plan): moves are writes through sovctx_review / sovctx_claim only, never an edit of the store.
 * Every word is a label (group `rq`).
 */

/* ------------------------------------------------------------------ pure core */

const RQ_PAGE = 50

/** Cards of one column kept by a search (text, id, basis, holder) and a domain; order is kept (the agenda's rank). */
function filterCards(cards, { q = '', domain = '' } = {}) {
  const needle = q.trim().toLowerCase()
  return cards.filter((c) => (!domain || c.domain === domain) && (!needle || [c.text, c.id, c.basis, c.who, c.note].some((t) => String(t || '').toLowerCase().includes(needle))))
}

/** Domains present across all columns, sorted, for the filter. */
function domainsOf(columns) {
  return [...new Set(columns.flatMap((c) => c.cards.map((k) => k.domain)).filter(Boolean))].sort()
}

/** The label key and slots for a card's age line: days after the source changed, or no dated change. */
function ageKey(c) {
  return c.lag_days == null ? { key: 'age.none', v: {} } : { key: 'age.days', v: { n: c.lag_days } }
}

/** The tab to focus after a key on the tab row: Left and Right wrap, Home and End jump. */
function stepTab(i, key, n) {
  const to = key === 'ArrowRight' ? (i + 1) % n : key === 'ArrowLeft' ? (i + n - 1) % n : key === 'Home' ? 0 : key === 'End' ? n - 1 : null
  return to
}

if (typeof module !== 'undefined' && module.exports) module.exports = { RQ_PAGE, filterCards, domainsOf, ageKey, stepTab }

/* ------------------------------------------------------------------ the board (page only) */
function installReview(board) {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n }
  const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => (v && v[k] != null ? v[k] : ''))
  const T = (k, v) => { const x = (v && String(v.n) === '1' && SOV.labelFor(k + '.one', false, 'rq')) || SOV.labelFor(k, false, 'rq'); return fill(x == null ? k : x, v) } // a count of 1 uses the key's .one label if it has one
  const cols = board.columns || []

  function open(body) {
    let tab = 0, q = '', domain = ''
    const main = el('div'), detail = el('div'); detail.hidden = true
    body.append(main, detail)
    const tools = el('div', 'ru-tools'), search = el('input'), sel = el('select')
    search.type = 'search'; search.placeholder = T('search'); search.setAttribute('aria-label', T('search'))
    sel.setAttribute('aria-label', T('domain.all'))
    const o0 = el('option', null, T('domain.all')); o0.value = ''; sel.append(o0)
    domainsOf(cols).forEach((d) => { const o = el('option', null, d); o.value = d; sel.append(o) })
    tools.append(search, sel)
    const tabs = el('div', 'rq-tabs'), list = el('ul', 'rq-list'), msg = el('p', 'stat'), foot = el('p', 'stat', T('foot'))
    tabs.setAttribute('role', 'tablist'); tabs.setAttribute('aria-label', T('title'))
    list.id = 'rq-panel'; list.setAttribute('role', 'tabpanel')
    main.append(el('p', 'stat', T('sub')), tools, tabs, list, msg, foot)

    const render = (focusCard) => {
      tabs.textContent = ''; list.textContent = ''
      const tabEls = cols.map((c, i) => {
        const shown = filterCards(c.cards, { q, domain }).length
        const b = el('button', 'rq-tab'); b.type = 'button'; b.id = 'rq-tab-' + c.id
        b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', String(i === tab)); b.setAttribute('aria-controls', 'rq-panel'); b.tabIndex = i === tab ? 0 : -1
        b.append(el('span', null, T('col.' + c.id)), el('b', null, String(q || domain ? shown : c.count)))
        b.onclick = () => { tab = i; render() }
        b.onkeydown = (e) => { const to = stepTab(i, e.key, cols.length); if (to == null) return; e.preventDefault(); tab = to; render(); tabs.children[to].focus() }
        tabs.append(b); return b
      })
      list.setAttribute('aria-labelledby', 'rq-tab-' + (cols[tab] || {}).id)
      const c = cols[tab]
      if (!c) return
      const cards = filterCards(c.cards, { q, domain })
      msg.textContent = ''
      if (!cards.length) {
        msg.append((c.count ? T('nomatch') + ' ' : T('empty.' + c.id)))
        if (c.count) { const x = el('button', 'ru-link', T('clear')); x.type = 'button'; x.onclick = () => { q = ''; domain = ''; search.value = ''; sel.value = ''; render() }; msg.append(x) }
      } else if (c.more) msg.textContent = T('more', { n: c.more })
      const els = cards.map((k) => {
        const li = el('li'), b = el('button', 'rq-card'); b.type = 'button'
        const a = ageKey(k)
        b.append(el('b', null, k.text), el('small', null, [k.word ? T('w.' + k.word) : '', k.state ? T('s.' + k.state) : '', k.basis, k.who].filter(Boolean).join(' · ')), el('small', null, k.lag_days == null && !k.word ? (k.note || '') : T(a.key, a.v)))
        if (k.word) b.dataset.word = k.word
        b.onclick = () => show(k, b)
        li.append(b); list.append(li); return b
      })
      if (focusCard != null && els[focusCard]) els[focusCard].focus()
    }
    search.oninput = () => { q = search.value; render() }
    sel.onchange = () => { domain = sel.value; render() }

    const show = (k, from) => {
      const at = [...list.querySelectorAll('.rq-card')].indexOf(from)
      main.hidden = true; detail.hidden = false; detail.textContent = ''
      const back = el('button', 'ru-link ru-back', '← ' + T('back')); back.type = 'button'
      back.onclick = () => { detail.hidden = true; main.hidden = false; render(at) }
      const a = ageKey(k), dl = el('dl', 'ag-facts')
      ;[[T('f.strength'), k.word ? T('w.' + k.word) + ' (' + k.strength.toFixed(2) + ')' : ''], [T('f.basis'), k.basis], [T('f.changed'), k.word ? T(a.key, a.v) : ''], [T('f.support'), String(k.support || '').replace(/^[a-z]+:/, '')], [T('f.rule'), k.rule], [T('f.domain'), k.domain], [T('f.who'), k.who], [T('f.state'), k.state ? T('s.' + k.state) : ''], [T('f.note'), k.note]]
        .filter(([, v]) => v).forEach(([lab, v]) => { const d = el('div'); d.append(el('dt', null, lab), el('dd', null, v)); dl.append(d) })
      detail.append(back, el('h3', 'ru-h', k.text), dl, el('p', 'stat', T('foot')))
      back.focus()
    }
    render()
  }

  SOV.openReview = () => SOV.panel(T('title'), (body) => open(body), 'review')
}
