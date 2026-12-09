/* Intent router: the same decision list as sovharness.intent_graph, read from ontology/intents.json.
   Pure functions, no DOM and no database, so Node can test it against the Python router. */
function makeIntentRouter(spec) {
  const cue = {};
  for (const [name, it] of Object.entries(spec.intents)) {
    if (!it.cues) continue;
    try { cue[name] = new RegExp(it.cues, 'i'); } catch (e) { /* a cue the browser cannot compile is skipped */ }
  }
  const rules = spec.rules.map((r) => ({ ...r, rx: r.need_regex ? new RegExp(r.need_regex, 'i') : null }));
  const SLOTS = ['statute', 'opinion', 'date', 'state'];

  function pick(low, present) {
    const hit = {};
    for (const n of Object.keys(cue)) hit[n] = cue[n].test(low);
    for (const r of rules) {
      if (r.need_cue && !hit[r.need_cue]) continue;
      if ((r.need_slots || []).some((x) => !present[x])) continue;
      if ((r.forbid_slots || []).some((x) => present[x])) continue;
      if ((r.forbid_cues || []).some((x) => hit[x])) continue;
      if (r.rx && !r.rx.test(low)) continue;
      return { intent: r.intent, rule: r.priority, cue: r.need_cue || null, hit: Object.keys(hit).filter((k) => hit[k]) };
    }
    return { intent: 'unclear', rule: null, cue: null, hit: Object.keys(hit).filter((k) => hit[k]) };
  }

  /* slots: {statute, opinion, date, state, domain}; returns the intent, what is missing and the question to ask back. */
  function route(text, slots) {
    const low = String(text || '').toLowerCase();
    const present = {};
    for (const k of SLOTS) present[k] = !!slots[k];
    const p = pick(low, present);
    const have = { ...slots, subject: slots.opinion || slots.statute || null };
    const need = p.intent in spec.intents ? spec.intents[p.intent].slots : [];
    const missing = p.intent === 'unclear' ? ['question type'] : need.filter((k) => !have[k]);
    const leaning = p.intent;
    const intent = missing.length ? 'unclear' : p.intent;
    return {
      intent,
      leaning: leaning !== intent ? leaning : null,
      missing,
      ask: missing.length ? spec.ask_back[missing[0]] || null : null,
      rule: p.rule,
      cue: p.cue,
      cues: p.hit,
      wiring: spec.wiring[leaning] || null,
      compose: spec.compose[intent] || [],
    };
  }
  return { pick, route };
}
if (typeof module !== 'undefined') module.exports = { makeIntentRouter };
