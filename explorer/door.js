/* Front door: a plain question is routed to an intent in the graph, and the answer view is composed from parts
   (ui-catalog components + query templates) instead of jumping to a fixed tab. Reads INTENTS (ontology/intents.json). */
const ROUTER = makeIntentRouter(INTENTS);
const DOOR_STATES = { texas: 'US-TX', colorado: 'US-CO', california: 'US-CA' };
const DOOR_MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
let doorLastQuestion = '';

function doorCiteKey(citation) {
  return normCite(citation).replace(/^colorado revised statutes /, 'c r s ').replace(/^colo rev stat /, 'c r s ')
    .replace(/^texas /, 'tex ').replace(/^california /, 'cal ');
}

function doorFindStatute(num, code) {
  const key = doorCiteKey(code + ' § ' + num);
  const ids = new Set();
  for (const n of G.nodes.Statute || []) {
    if ([n.id.replace(/^statute:/, ''), ...(n.aliases || [])].some((a) => doorCiteKey(a) === key)) ids.add(n.id);
  }
  return ids.size === 1 ? [...ids][0] : null;
}

function doorExtract(text) {
  const s = {};
  let m = text.match(/\b((?:statute|opinion):[^\s,?]+(?: [^\s,?]+){0,5})/i);
  if (m) {
    const w = m[1].replace(/[?.,;]+$/, '').split(' ');
    for (let n = w.length; n > 0; n--) {
      const id = w.slice(0, n).join(' ');
      if (Q('MATCH (n {id: $i}) RETURN n.id AS id LIMIT 1', { i: id }).length) {
        s[id.startsWith('opinion:') ? 'opinion' : 'statute'] = id;
        break;
      }
    }
  }
  if (!s.statute) {
    m = text.match(/(C\.?R\.?S\.?|Colorado Revised Statutes|Colo\. Rev\. Stat\.|Tex(?:as|\.)?\s+[A-Za-z&.' ]*?Code|Cal(?:ifornia|\.)?\s+[A-Za-z&.' ]*?Code)\s*(?:§+|sec(?:tion|\.)?)?\s*(\d[\w.\-]*\d)/i);
    if (m) s.statute = doorFindStatute(m[2], m[1]);
  }
  if (!s.opinion) {
    const rep = text.match(/(\d{1,4}\s+(?:S\.W\.(?:2d|3d)?|P\.(?:2d|3d)?|Cal\.(?: ?App\.)?(?: ?\dth)?|F\.(?: ?\dd)?|U\.S\.)\s+\d{1,5})/);
    const cs = text.match(/([A-Z][\w.'&-]*)\s+v\.\s+([A-Z][\w.'&-]*)/);
    const r = rep ? Q('MATCH (o:Opinion) WHERE o.text CONTAINS $t RETURN o.id AS id ORDER BY id LIMIT 3', { t: rep[1] })
      : cs ? Q('MATCH (o:Opinion) WHERE o.text CONTAINS $t AND o.text CONTAINS $opponent RETURN o.id AS id ORDER BY id LIMIT 3', { t: cs[1] + ' v.', opponent: cs[2] }) : [];
    if (r.length === 1) s.opinion = r[0].id;
    else if (r.length > 1) s.candidates = r.length;
  }
  const ld = text.match(new RegExp('\\b(' + DOOR_MONTHS.join('|') + ')\\s+(\\d{1,2}),?\\s+((?:19|20)\\d{2})\\b', 'i'));
  const iso = text.match(/\b(\d{4}-\d{2}-\d{2})\b/);
  const yr = text.match(/\b(?:as of|in|by|on|back in)\s+((?:19|20)\d{2})\b/i);
  if (ld) s.date = ld[3] + '-' + String(DOOR_MONTHS.indexOf(ld[1].toLowerCase()) + 1).padStart(2, '0') + '-' + ld[2].padStart(2, '0');
  else if (iso) s.date = iso[1];
  else if (yr) s.date = yr[1] + '-12-31';
  const low = text.toLowerCase();
  for (const [name, usps] of Object.entries(DOOR_STATES)) {
    if (new RegExp('\\b' + name + '\\b').test(low) || new RegExp('\\b' + usps.slice(3) + '\\b').test(text)) { s.state = usps; break; }
  }
  const dm = low.match(/\b(health|medical|finance|financial|tax|law|legal)\b/);
  s.domain = dm ? ({ health: 'health', medical: 'health', finance: 'finance', financial: 'finance', tax: 'finance' }[dm[1]] || 'law') : 'law';
  return s;
}

function doorRunTemplate(t, vals) {
  let cy = t.cypher;
  const prm = {};
  for (const sl of t.slots) {
    let v = vals[sl.name];
    if (v == null || v === '') v = sl.default != null ? sl.default : null;
    if (cy.includes('{{' + sl.name + '}}')) {
      cy = cy.replace('{{' + sl.name + '}}', sl.type === 'enum' ? (sl.values.includes(v) ? v : sl.values[0]) : String(Math.round(+v || sl.default || 0)));
    } else prm[sl.name] = (sl.type === 'int' || sl.type === 'float') && v != null ? +v : v;
  }
  const t0 = performance.now();
  try { const rows = Q(cy, prm); return { cy, prm, rows, ms: performance.now() - t0 }; }
  catch (error) { error.executedQuery = { cy, params: prm, ms: performance.now() - t0 }; throw error; }
}

function doorPart(part, slots, trace) {
  const wrap = document.createElement('section');
  wrap.className = 'door-part';
  if (part.ui === 'Callout') { wrap.appendChild(uiRender({ type: 'Callout', props: { text: part.text } })); return wrap; }
  if (part.ui === 'Button') {
    const b = document.createElement('button');
    b.className = 'lnk';
    b.type = 'button';
    b.textContent = part.label;
    b.onclick = () => go(part.open, slots.subject || slots.statute || slots.state || undefined);
    wrap.appendChild(b);
    return wrap;
  }
  const t = TPL.find((x) => x.id === part.template);
  if (!t) { wrap.appendChild(uiRender({ type: 'Callout', props: { text: 'Template ' + part.template + ' is not in this build.', tone: 'red' } })); return wrap; }
  const vals = {};
  for (const [k, v] of Object.entries(part.slots || {})) vals[k] = typeof v === 'string' && v[0] === '$' ? slots[v.slice(1)] : v;
  const h = document.createElement('h3');
  h.textContent = part.title || t.title;
  wrap.appendChild(h);
  try {
    const r = doorRunTemplate(t, vals);
    trace.queries.push({ template: t.id, title: part.title || t.title, cy: r.cy, params: r.prm, rows: r.rows, ms: r.ms });
    if (!r.rows.length) wrap.appendChild(uiRender({ type: 'Callout', props: { text: 'No rows. Check this: the graph has nothing on that yet.' } }));
    else {
      const cols = Object.keys(r.rows[0]);
      const scroller = document.createElement('div');
      scroller.className = 'tbl';
      scroller.tabIndex = 0;
      scroller.setAttribute('role', 'region');
      scroller.setAttribute('aria-label', part.title || t.title);
      scroller.appendChild(uiRender({ type: 'Table', props: { columns: cols, rows: r.rows.map((x) => cols.map((c) => (x[c] == null ? '' : typeof x[c] === 'object' ? JSON.stringify(x[c]) : x[c]))) } }));
      wrap.appendChild(scroller);
      const ids = [...new Set([...Object.values(vals), ...r.rows.flatMap((x) => Object.values(x))].filter((x) => typeof x === 'string' && x.includes(':')))].slice(0, 32);
      if (ids.length) {
        const refs = Q('MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, coalesce(n.text, n.name, n.id) AS label ORDER BY id LIMIT 8', { ids });
        if (refs.length) {
          const label = document.createElement('p');
          label.className = 'stat';
          label.textContent = 'Open a source in this graph';
          wrap.appendChild(label);
          const sources = document.createElement('div');
          sources.className = 'door-sources';
          for (const ref of refs) {
            const button = uiRender({ type: 'NodeRef', props: { id: ref.id, label: ref.label } }, { act: (_, p) => go('graph', p.id) });
            button.title = ref.id;
            sources.appendChild(button);
          }
          wrap.appendChild(sources);
        }
      }
    }
    const d = document.createElement('details');
    d.className = 'door-cy';
    d.innerHTML = '<summary>Query used (template ' + esc(t.id) + ', ' + r.ms.toFixed(1) + ' ms)</summary><pre class="cy">' + esc(r.cy) + '\n// ' + esc(JSON.stringify(r.prm)) + '</pre>';
    wrap.appendChild(d);
  } catch (e) {
    trace.queries.push({ template: t.id, title: part.title || t.title, cy: e.executedQuery?.cy || t.cypher, params: e.executedQuery?.params || vals, rows: [], ms: e.executedQuery?.ms || 0, error: e.message });
    wrap.appendChild(uiRender({ type: 'Callout', props: { text: 'Could not run: ' + e.message, tone: 'red' } }));
  }
  return wrap;
}

/* Guided check: what did you rely on, the verdict with its proof path, and what else rests on the same ground.
   The proof and the dependents are read straight from the graph (same rules as src/sovctx/reason.py: R1 stale support,
   R3 review window); the measured line comes from docs/measured records at build time, never from this tab. */
const DOOR_MEASURED = __MEASURED__;
const DOOR_EXAMPLE = 'opinion:cap:11128710';
const DOOR_CHIPS = [
  ['Dept. of Revenue v. Cray', 'Is Colorado Department of Revenue v. Cray Computer Corp. still good law?', 'opinion:cap:11128710'],
  ['Williams v. Lara', 'Is Williams v. Lara still good law?', 'opinion:cap:9488519'],
  ['C.R.S. § 5-12-102', 'What depends on C.R.S. 5-12-102?', 'statute:C.R.S. § 5-12-102'],
];
const CHK_SUPPORTS = 'MATCH (a {id: $id})-[r:RESTS_ON]->(b) OPTIONAL MATCH (e:Event)-[:AMENDS]->(b) OPTIONAL MATCH (e)-[x:OUTDATES]->(a) WITH a, b, r, collect({ev: e.id, src: e.source, lag: x.lag_days, at: e.at, txt: e.evidence}) AS evs RETURN coalesce(a.text, a.id) AS text, labels(a)[0] AS label, coalesce(a.decided, a.as_of) AS decided, b.id AS support, coalesce(b.text, b.id) AS stext, r.stale AS stale, r.review AS review, r.interprets AS interprets, r.stale_reason AS why, r.review_reason AS rwhy, evs ORDER BY support';
const CHK_NODE = 'MATCH (n {id: $id}) RETURN coalesce(n.text, n.id) AS text, labels(n)[0] AS label LIMIT 1';
const CHK_AMENDS = 'MATCH (e:Event)-[:AMENDS]->(s {id: $id}) RETURN e.id AS ev, e.at AS at, e.source AS src, e.evidence AS txt ORDER BY at DESC LIMIT 200';
const CHK_GAP = 'MATCH (e:Event)-[:AMENDS]->(s {id: $id}) MATCH (e)-[x:OUTDATES]->(a) RETURN a.id AS id, coalesce(a.text, a.id) AS text, labels(a)[0] AS label, coalesce(a.decided, a.as_of) AS decided, e.at AS at, e.source AS src, x.lag_days AS lag ORDER BY lag LIMIT 1';
const CHK_DEPS = 'MATCH (x)-[r:RESTS_ON]->(b) WHERE b.id IN $ids AND x.id <> $id RETURN x.id AS id, coalesce(x.text, x.id) AS text, labels(x)[0] AS label, r.stale AS stale, r.review AS review ORDER BY id LIMIT 500';
const CHK_UP = 'MATCH (x)-[:RESTS_ON]->(a {id: $id}) RETURN x.id AS id, coalesce(x.text, x.id) AS text, labels(x)[0] AS label ORDER BY id LIMIT 200';
const CHK_USES = [
  ['why', 'Review queue', 'every open flag, grouped by the change behind it, with its proof and a place to record a verdict'],
  ['canvas', 'Canvas', 'decisions, statutes and amendments as cards you can arrange and follow'],
  ['landscape', 'Landscape', 'every node and link in the graph on one zoomable map'],
  ['lanes', 'Radar', 'amendments by jurisdiction and code book on one clock'],
  ['builder', 'Build', 'pages assembled from read-only, bounded data sources'],
  ['law', 'Law lens', 'ready-made questions over court decisions and statutes'],
  ['finance', 'Finance lens', 'tax rules and the statutes they apply'],
  ['health', 'Health lens', 'synthetic clinical recommendations and retracted studies'],
  ['assurance', 'Proofs and specs lens', 'the same questions over specs, theorems and paper claims'],
  ['lab', 'Query editor', 'edit and run the Cypher behind any answer, in this tab'],
  ['trace', 'Trace', 'the route, queries and rows of the last answer, as downloadable JSON'],
  ['replay', 'Agent replay', 'two agents sharing one graph: no duplicate findings, no lease collisions'],
];

function doorHtml(value, guided) {
  if (!guided) {
    const labels = ['Changes to a law', 'What depends on it', 'Check a court decision', 'What to review first'];
    return '<form class="door" id="door-f" role="search"><label for="door-q" class="door-l">What would you like to check?</label><div class="door-r"><input id="door-q" type="text" autocomplete="off" placeholder="What changed in C.R.S. 5-12-102?" value="' + esc(value || '') + '"><button class="run" id="door-go" type="submit">Show answer</button></div><div class="door-ex" id="door-ex">' + INTENTS.examples.map((x, i) => '<button type="button" class="chip" data-ex="' + esc(x) + '">' + esc(labels[i] || x) + '</button>').join('') + '</div></form>';
  }
  return '<form class="door" id="door-f" role="search"><label for="door-q" class="door-l"><span class="chk-n" aria-hidden="true">1</span>What did you rely on?</label>' +
    '<p class="chk-hint" id="door-hint">A decision name, citation, statute or plain question.</p>' +
    '<div class="door-r"><input id="door-q" type="text" autocomplete="off" aria-describedby="door-hint" placeholder="e.g. 18 P.3d 1277 or Dept. of Revenue v. Cray" value="' + esc(value || '') + '"><button class="run" id="door-go" type="submit">Check it</button></div>' +
    '<div class="door-ex" id="door-ex"><span class="stat">Try</span>' + DOOR_CHIPS.map(([label, ask, id]) => '<button type="button" class="chip" data-ex="' + esc(ask) + '" title="' + esc(id) + '">' + esc(label) + '</button>').join('') + '</div></form>';
}

function bindDoor(root) {
  const f = root.querySelector('#door-f');
  if (!f) return;
  f.onsubmit = (e) => { e.preventDefault(); const q = root.querySelector('#door-q').value.trim(); if (q) go('answer', q); };
  root.querySelectorAll('[data-ex]').forEach((b) => (b.onclick = () => go('answer', b.dataset.ex)));
}

function chkA(id, text) { return '<a class="chk-a" href="#graph" data-node="' + esc(id) + '">' + esc(text) + '</a>'; }
function chkBind(el) {
  el.querySelectorAll('a[data-node]').forEach((a) => (a.onclick = (e) => { e.preventDefault(); go('graph', a.dataset.node); }));
  el.querySelectorAll('a[data-go]').forEach((a) => (a.onclick = (e) => { e.preventDefault(); go(a.dataset.go); }));
}
function chkKind(label) { return ({ Opinion: 'Decision', Rule: 'Rule', Recommendation: 'Recommendation', Statute: 'Statute', Study: 'Study' })[label] || label || 'Item'; }
function chkSrc(src) { return src === 'corpus-history' ? 'statute history in the corpus' : src === 'decision-data' ? 'the decision record' : src || 'the graph'; }
/* Same words as `sovctx why`: interprets = the court construed the provision; cites = it only cited it. Law edges only. */
function chkReads(v) { return v === true ? ' <span class="stat">(the decision interprets it)</span>' : v === false ? ' <span class="stat">(the decision only cites it)</span>' : ''; }
function chkDays(n) { return n + (n === 1 ? ' day' : ' days'); }
/* The latest amendment after the item that repeals the whole section (same test as queries.repeal_kind), or null. */
function chkRepeal(evs) {
  const r = (evs || []).filter((e) => e.ev && e.lag != null && /entire section repealed|section (?:is |was )?repealed/i.test(e.txt || ''));
  r.sort((a, b) => b.lag - a.lag);
  return r[0] || null;
}
function chkBest(evs) {
  const after = (evs || []).filter((e) => e.ev && e.lag != null);
  after.sort((a, b) => (a.src === 'corpus-history' ? 0 : 1) - (b.src === 'corpus-history' ? 0 : 1) || a.lag - b.lag);
  return after[0] || null;
}
function chkPath(steps, rule) {
  return '<ol class="chk-path" role="list" aria-label="Proof path">' + steps.map(([k, v, hot]) => '<li' + (hot ? ' class="hot"' : '') + '><span class="chk-k">' + esc(k) + '</span><span class="chk-v">' + v + '</span></li>').join('') + '</ol>' + (rule ? '<p class="chk-rule">' + esc(rule) + '</p>' : '');
}
function chkMeasured() {
  if (!DOOR_MEASURED || !DOOR_MEASURED.line) return '';
  return '<p class="chk-m" id="chk-measured"><b>Measured</b> ' + esc(DOOR_MEASURED.line) + ' <span class="chk-src">Records: ' + esc(DOOR_MEASURED.records.join(', ')) + '</span></p>';
}
function chkQueries(list, params) {
  return '<details class="door-cy"><summary>Queries behind this proof</summary><pre class="cy">' + esc(list.join('\n\n') + '\n// ' + JSON.stringify(params)) + '</pre></details>';
}
/* reading: the same key as `sovctx why`, `check`, the receipt and MCP (lost-footing, re-check, review-window). */
function chkVerdict(tone, badge, text, reading) {
  return '<p class="chk-verdict"' + (reading ? ' data-reading="' + reading + '"' : '') + '><span class="chk-badge ' + tone + '">' + esc(badge) + '</span><span class="chk-say">' + text + '</span></p>';
}
function chkDepsList(deps, more) {
  if (!deps.length) return '';
  return '<ul class="chk-deps" role="list">' + deps.slice(0, 5).map((d) => '<li>' + chkA(d.id, d.text) + ' <span class="stat">' + esc(chkKind(d.label)) + (d.stale ? ', flagged' : d.review ? ', in review window' : '') + '</span></li>').join('') + '</ul>' +
    (deps.length > 5 ? '<p class="chk-more">' + (deps.length - 5) + ' more ' + esc(more) + '.</p>' : '');
}
function chkUniq(rows) {
  const m = new Map();
  for (const r of rows) { const o = m.get(r.id); if (o) { o.stale = o.stale || r.stale; o.review = o.review || r.review; } else m.set(r.id, { ...r }); }
  return [...m.values()].sort((a, b) => (b.stale ? 1 : 0) - (a.stale ? 1 : 0) || String(a.text).localeCompare(String(b.text)));
}
const CHK_GOTO = '<p class="chk-go"><a href="#why" data-go="why">Open the Review queue</a><a href="#canvas" data-go="canvas">Lay it out on Canvas</a></p>';

/* Steps 2 and 3 for one subject id. Returns {proof, rest} as HTML strings; never touches the router trace. */
function chkSubject(id) {
  const node = Q(CHK_NODE, { id })[0];
  if (!node) return null;
  const rows = node.label === 'Statute' ? [] : Q(CHK_SUPPORTS, { id });
  if (rows.length) {
    const kind = chkKind(node.label), dated = rows[0].decided ? ', decided ' + esc(rows[0].decided) : '';
    const stale = rows.filter((r) => r.stale).map((r) => ({ ...r, best: chkBest(r.evs) }));
    stale.sort((a, b) => (b.interprets ? 1 : 0) - (a.interprets ? 1 : 0) || (a.best ? (a.best.src === 'corpus-history' ? 0 : 1) : 2) - (b.best ? (b.best.src === 'corpus-history' ? 0 : 1) : 2) || (a.best ? a.best.lag : 1e9) - (b.best ? b.best.lag : 1e9));
    const review = rows.filter((r) => r.review);
    let proof;
    if (stale.length) {
      const p = stale[0], b = p.best;
      const changed = b ? 'Amended ' + esc(b.at) + ', <b>' + chkDays(b.lag) + '</b> after the ' + (node.label === 'Opinion' ? 'decision' : 'item') + ' (' + esc(chkSrc(b.src)) + ')' : esc(p.why || 'Changed after it') + ' (recorded on the link)';
      const others = rows.length - 1, alsoStale = stale.length - 1, rp = chkRepeal(p.evs);
      // a decision that only cites the amended statute is a re-check, not lost footing (same rule and strength; display only)
      proof = (!(p.interprets === false && node.label === 'Opinion')
        ? chkVerdict('bad', 'Lost its footing', esc(node.text) + ' rests on a source that changed after it. Check it before relying on it.', 'lost-footing')
        : chkVerdict('warn', 'Re-check', esc(node.text) + ' only cites a statute that was amended after it; it does not interpret it. Re-check that the part it relies on did not change.', 're-check')) +
        chkPath([[kind, chkA(id, node.text) + dated], ['Rests on', chkA(p.support, p.stext) + chkReads(p.interprets)], ['Changed', changed, true]]
          .concat(rp ? [['Repealed', 'Entire section repealed ' + esc(rp.at) + ', <b>' + chkDays(rp.lag) + '</b> after the ' + (node.label === 'Opinion' ? 'decision' : 'item') + '. This graph does not show whether it was re-enacted elsewhere.', true]] : []),
          'Rule R1, stale support. ' + (b && b.src !== 'corpus-history' ? 'Weaker evidence: the change date comes from ' + chkSrc(b.src) + ', not statute history. ' : '') + (alsoStale ? alsoStale + ' more of its ' + rows.length + ' sources also changed after it.' : others ? 'Its other ' + others + (others === 1 ? ' source shows' : ' sources show') + ' no change after it in this graph.' : ''));
    } else if (review.length) {
      const p = review[0];
      proof = chkVerdict('warn', 'In a review window', esc(node.text) + ' rests on a source with a change close to its date. Read the change before relying on it.', 'review-window') +
        chkPath([[kind, chkA(id, node.text) + dated], ['Rests on', chkA(p.support, p.stext)], ['Window', esc(p.rwhy || 'An amendment falls near the decision date'), true]], 'Rule R3, review window.');
    } else {
      proof = chkVerdict('ok', 'Still stands', esc(node.text) + ' rests on ' + rows.length + (rows.length === 1 ? ' source' : ' sources') + ' and none changed after it in this graph.') +
        chkPath([[kind, chkA(id, node.text) + dated], ['Rests on', rows.slice(0, 3).map((r) => chkA(r.support, r.stext)).join(', ') + (rows.length > 3 ? ' and ' + (rows.length - 3) + ' more' : '')], ['Changed', 'No change after it in this graph']], 'Rules R1 and R3 found nothing. Absence here is not proof the law is unchanged.');
    }
    proof += chkQueries([CHK_SUPPORTS], { id });
    const ground = (stale.length ? stale : rows).map((r) => r.support);
    const deps = chkUniq(Q(CHK_DEPS, { ids: ground, id }));
    const up = Q(CHK_UP, { id });
    const where = stale.length ? (stale.length === 1 ? chkA(stale[0].support, stale[0].stext) : 'the ' + stale.length + ' changed sources') : 'the same sources';
    let rest = deps.length
      ? '<p class="chk-say2"><b>' + deps.length + '</b> other ' + (deps.length === 1 ? 'item rests' : 'items rest') + ' on ' + where + ', <b>' + deps.filter((d) => d.stale).length + '</b> of them flagged.</p>' + chkDepsList(deps, 'in the Review queue')
      : '<p class="chk-say2">Nothing else in this graph rests on ' + where + '.</p>';
    const hit = stale.length > 0 || review.length > 0;
    rest += up.length ? '<p class="chk-say2"><b>' + up.length + '</b> ' + (up.length === 1 ? 'item rests' : 'items rest') + ' on ' + esc(node.text) + ' itself' + (hit ? ' and ' + (up.length === 1 ? 'inherits' : 'inherit') + ' its flag (rule R2).' : '. They would inherit a flag through rule R2.') + '</p>' + chkDepsList(up.map((u) => ({ ...u, stale: stale.length > 0, review: !stale.length && review.length > 0 })), 'downstream') : '<p class="chk-say2">Nothing in this graph rests on ' + esc(node.text) + ' itself' + (hit ? ', so the flag does not spread.' : '.') + '</p>';
    return { proof, rest: rest + CHK_GOTO };
  }
  if (node.label === 'Statute') {
    const amends = Q(CHK_AMENDS, { id }), gap = Q(CHK_GAP, { id })[0];
    const deps = chkUniq(Q(CHK_DEPS, { ids: [id], id }));
    const flagged = deps.filter((d) => d.stale).length;
    const latest = amends.length ? amends[0].at : null;
    // same test as `sovctx check` and `sovctx why` on a statute: repealed when its latest change repeals the section
    const repealed = amends.length && /entire section repealed|section (?:is |was )?repealed/i.test(amends[0].txt || '');
    const say = esc(node.text) + (repealed ? ' was repealed in full on ' + esc(latest) + ' (' + amends.length + ' amendments in this graph). This graph does not show whether it was re-enacted elsewhere. '
      : amends.length ? ' has ' + amends.length + (amends.length === 1 ? ' amendment' : ' amendments') + ' in this graph, latest ' + esc(latest) + '. ' : ' has no amendment in this graph. ') +
      '<b>' + flagged + '</b> of <b>' + deps.length + '</b> items resting on it predate a later amendment.';
    let proof = chkVerdict(repealed || flagged ? 'bad' : 'ok', repealed ? 'Repealed' : flagged ? 'Dependents flagged' : 'No dependent flagged', say);
    proof += gap ? chkPath([[chkKind(gap.label), chkA(gap.id, gap.text) + (gap.decided ? ', decided ' + esc(gap.decided) : '')], ['Rests on', chkA(id, node.text)], ['Changed', 'Amended ' + esc(gap.at) + ', <b>' + chkDays(gap.lag) + '</b> later (' + esc(chkSrc(gap.src)) + ')', true]], 'Shortest gap between a dependent and a later amendment. Rule R1, stale support.' + (gap.src !== 'corpus-history' ? ' Weaker evidence: the change date comes from ' + chkSrc(gap.src) + ', not statute history.' : '')) : '';
    proof += chkQueries([CHK_AMENDS, CHK_GAP, CHK_DEPS], { id, ids: [id] });
    const rest = (deps.length ? '<p class="chk-say2"><b>' + deps.length + '</b> ' + (deps.length === 1 ? 'item rests' : 'items rest') + ' on ' + esc(node.text) + ', <b>' + flagged + '</b> flagged.</p>' + chkDepsList(deps, 'in the Review queue') : '<p class="chk-say2">Nothing in this graph rests on ' + esc(node.text) + '.</p>') + CHK_GOTO;
    return { proof, rest };
  }
  return null;
}

function chkSteps(page, slots, example) {
  const proofEl = page.querySelector('#chk-proof'), restEl = page.querySelector('#chk-rest');
  const id = example ? DOOR_EXAMPLE : slots.opinion || slots.statute || null;
  let r = null;
  try { r = id ? chkSubject(id) : null; } catch (e) { r = { proof: '<p class="chk-say2">Could not read the proof: ' + esc(e.message) + '</p>', rest: CHK_GOTO }; }
  if (r) {
    proofEl.innerHTML = (example ? '<p class="chk-ex">Example until you ask. Your answer replaces it.</p>' : '') + r.proof + chkMeasured();
    restEl.innerHTML = r.rest;
  } else {
    const why = slots && slots.candidates ? slots.candidates + ' decisions match those names. Add the citation, for example 18 P.3d 1277.' : (FLOW.question && !example ? 'Nothing matched "' + FLOW.question + '". Check this: use a statute or decision name, or words like amended or rests on. ' : '') + 'Name a decision, citation or statute in step 1 to get a verdict with its proof path. The evidence for your question is below.';
    proofEl.innerHTML = '<p class="chk-say2">' + esc(why) + '</p>' + chkMeasured();
    restEl.innerHTML = '<p class="chk-say2">Other decisions, rules and recommendations on the same ground appear here once step 1 names one.</p>' + CHK_GOTO;
  }
  chkBind(proofEl); chkBind(restEl);
}

function doorFocus(when = true) {
  setTimeout(() => { const i = document.getElementById('door-q'); if (when && i && !matchMedia('(pointer:coarse)').matches) i.focus({ preventScroll: true }); }, 0);
}
function renderAnswer(root, q) {
  if (q == null && FLOW.answerNode) { root.appendChild(FLOW.answerNode); doorFocus(); return; }
  q = q == null ? doorLastQuestion : String(q).trim();
  doorLastQuestion = q;
  doorFocus(!q);
  const page = document.createElement('div'); page.className = 'question-page'; root.appendChild(page); root = page;
  FLOW.answerNode = page; FLOW.question = q;
  root.innerHTML = '<div class="apphead"><h2>Check what you relied on</h2><p>Name a decision or statute. See whether it still stands, the dated proof path behind that, and what else rests on the same ground.</p></div>' +
    '<ol class="chk" role="list"><li class="chk-step">' + doorHtml(q, true) + '</li>' +
    '<li class="chk-step"><h3 id="chk-h2"><span class="chk-n" aria-hidden="true">2</span>The answer and its proof</h3><div id="chk-proof"></div></li>' +
    '<li class="chk-step"><h3 id="chk-h3"><span class="chk-n" aria-hidden="true">3</span>What else rests on it</h3><div id="chk-rest"></div></li></ol>' +
    '<section class="chk-ev" aria-label="Evidence and queries"><div id="door-out"></div></section>' +
    '<section class="chk-uses" id="chk-uses" aria-labelledby="chk-uh"><h3 id="chk-uh">Examples of usage</h3><ul role="list">' + CHK_USES.map(([k, name, what]) => '<li><a href="#' + k + '" data-go="' + k + '">' + esc(name) + '</a> <span class="stat">' + esc(what) + '</span></li>').join('') + '</ul></section>';
  bindDoor(root);
  chkBind(root.querySelector('#chk-uses'));
  const out = root.querySelector('#door-out');
  if (!q) { chkSteps(root, {}, true); out.innerHTML = '<p class="stat">The query results behind each answer appear here, with Trace answer and Edit query.</p>'; return; }
  const t0 = performance.now();
  const slots = doorExtract(q);
  slots.subject = slots.opinion || slots.statute || null;
  const r = ROUTER.route(q, slots);
  const trace = flowRun(q, 'question', r); FLOW.answerRun = trace; FLOW.run = trace; FLOW.full = null;
  out.dataset.intent = r.intent;
  const tRoute = performance.now() - t0;
  chkSteps(root, slots, false);
  const w = r.wiring;
  const head = document.createElement('div');
  head.className = 'door-head';
  head.innerHTML = '<h3>' + esc(r.intent === 'unclear' ? (w ? w.title : 'Say a bit more') : w.title) + '</h3><p class="stat">' + esc(r.intent === 'unclear' ? (r.ask || 'Name a law, a decision or a state, and what you want to know.') : w.body) + '</p>';
  out.appendChild(head);
  if (r.intent === 'unclear' && r.leaning) {
    const p = document.createElement('p');
    p.className = 'stat';
    p.textContent = 'Check this: this looks like "' + (INTENTS.wiring[r.leaning] || {}).title + '". Add what is missing and ask again.';
    out.appendChild(p);
  }
  const t1 = performance.now();
  for (const part of r.compose) out.appendChild(doorPart(part, slots, trace));
  const actions = document.createElement('div'); actions.className = 'answer-actions';
  const traceButton = document.createElement('button'); traceButton.type = 'button'; traceButton.id = 'door-trace'; traceButton.className = 'chip'; traceButton.textContent = 'Trace answer'; traceButton.onclick = () => flowTrace(trace); actions.appendChild(traceButton);
  if (trace.queries.length) { const edit = document.createElement('button'); edit.type = 'button'; edit.id = 'door-edit'; edit.className = 'chip'; edit.textContent = 'Edit query'; edit.onclick = () => flowOpenQuery(trace); actions.appendChild(edit); }
  head.appendChild(actions);
  if (r.intent !== 'out_of_scope' && r.intent !== 'unclear') out.insertAdjacentHTML('beforeend', discHtml(['law', slots.domain]));
  const why = document.createElement('details');
  why.className = 'door-why';
  why.id = 'door-why';
  const found = ['statute', 'opinion', 'date', 'state'].filter((k) => slots[k]).map((k) => k + ' = ' + slots[k]);
  why.innerHTML = '<summary>Why this view</summary><ul><li>Question type: ' + esc(r.leaning || r.intent) + (r.cues.length ? ' (words matched: ' + esc(r.cues.join(', ')) + ')' : '') + (r.rule != null ? ', rule ' + r.rule : '') + '.</li><li>Found in your question: ' + (found.length ? esc(found.join('; ')) : 'nothing the graph knows') + '.</li><li>Answer parts: ' + (r.compose.length ? esc(r.compose.map((p) => p.ui + (p.template ? ' from ' + p.template : p.open ? ' to ' + p.open : '')).join(', ')) : 'none') + '.</li><li>Routed in ' + tRoute.toFixed(1) + ' ms (including the graph lookups), answered in ' + (performance.now() - t1).toFixed(1) + ' ms.</li></ul>';
  out.appendChild(why);
  bindDisc(out);
  history.replaceState(null, '', '#answer');
}
