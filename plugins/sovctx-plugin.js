// sovctx plugin host: <sovctx-plugin id src [app]> and <sovctx-guide src [app]>.
// One ESM file, no dependencies, no network except the pack and app URLs you give it.
const DISC = {
  law: ["Legal information, not legal advice.", "No attorney-client relationship is formed. Data may be incomplete or out of date. Check official sources and talk to a licensed attorney before relying on anything here."],
  finance: ["Not investment, tax or accounting advice.", "This is a reliance and risk signal only. Data comes from public filings and may be incomplete or out of date."],
  health: ["Not medical advice, diagnosis or treatment.", "The health lens is synthetic or educational and not for clinical decisions. Talk to a clinician."],
};
const CSS = `:host{display:block;font:14px/1.45 system-ui,sans-serif;color:#1a1a1a}
.c{background:#fff;border:1px solid #ddd;border-radius:6px;padding:12px}
h2{font-size:16px;margin:0 0 4px}p{margin:4px 0}.m{color:#666;font-size:12px}
ol{padding-left:20px;margin:8px 0}li{padding:3px 0}
button,a.b{font:inherit;border:1px solid #1a1a1a;background:#1a1a1a;color:#fff;border-radius:4px;padding:5px 10px;cursor:pointer;text-decoration:none;display:inline-block}
button.s{background:#fff;color:#1a1a1a;border-color:#ddd}
.d{border-left:3px solid #b7791f;background:#fff8e6;border-radius:4px;padding:8px;font-size:12px;margin-top:10px}
.err{border-left:3px solid #b42318;background:#fdecea;border-radius:4px;padding:8px}
iframe{width:100%;height:70vh;border:1px solid #ddd;border-radius:6px;margin-top:10px}
.g{display:grid;grid-template-columns:200px 1fr;gap:12px}ul{list-style:none;margin:0;padding:0}
ul.pl li{padding:3px 0;font-size:13px}details{margin:8px 0}summary{cursor:pointer}ul button{width:100%;text-align:left;border:0;background:none;color:inherit;padding:6px 8px;border-radius:4px}
ul button[aria-current=true]{background:#eef2ff;color:#1f4fd8}
@media(max-width:560px){.g{grid-template-columns:1fr}}`;
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const cache = new Map();
async function jget(u) { if (!cache.has(u)) cache.set(u, fetch(u).then(r => { if (!r.ok) throw new Error(u + " " + r.status); return r.json(); })); return cache.get(u); }
export async function loadPack(src) {
  const pack = await jget(new URL(src, location.href));
  const base = new URL("../manifests/", new URL(src, location.href));
  const plugins = await Promise.all(pack.plugins.map(id => jget(new URL(id + ".json", base))));
  const glob = await jget(new URL("../parts.json", new URL(src, location.href))).then(j => j.global).catch(() => []);
  return { pack, plugins, glob, app: pack.app ? new URL(pack.app, new URL(src, location.href)).href : null };
}
export function disclaimerHtml(m) {
  const ds = (m.disclaimer || []).filter(d => DISC[d]);
  return ds.length ? `<aside class="d" role="note" aria-label="Disclaimer">${ds.map(d => `<p><b>${esc(DISC[d][0])}</b> ${esc(DISC[d][1])}</p>`).join("")}</aside>` : "";
}
export function check(m) { // host refuses a plugin that covers a domain but has no disclaimer
  const need = (m.domains || []).filter(d => DISC[d]);
  return need.filter(d => !(m.disclaimer || []).includes(d));
}
const TYPES = { button: "Buttons", input: "Inputs", select: "Menus", slider: "Sliders", toggle: "Toggles", setting: "Settings", slot: "Slots", component: "Components", layer: "Layers" };
export function partsHtml(m, glob) {
  const rows = [...(m.parts || []), ...(glob || [])];
  if (!rows.length) return "";
  const by = {}; rows.forEach(p => (by[p.type] = by[p.type] || []).push(p));
  return `<details><summary>Every part on this page (${rows.length})</summary>${Object.keys(TYPES).filter(t => by[t]).map(t => `<p class="m"><b>${TYPES[t]}</b></p><ul class="pl">${by[t].map(p => `<li><b>${esc(p.label)}</b> <span class="m">#${esc(p.id)}</span><br>${esc(p.what)}</li>`).join("")}</ul>`).join("")}</details>`;
}
function card(m, app, embed, glob) {
  const miss = check(m);
  if (miss.length) return `<div class="err">Missing required disclaimer for: ${esc(miss.join(", "))}</div>`;
  const url = app ? app + "#" + m.entry.hash : "";
  return `<div class="c"><h2>${esc(m.title)}</h2><p>${esc(m.summary)}</p>
<ol>${m.walkthrough.map(s => `<li>${esc(s.say)} <span class="m">${esc(s.why || "")}</span></li>`).join("")}</ol>
${url ? (embed ? "" : `<button data-show>Show me on the page</button>`) : ""}${partsHtml(m, glob)}${disclaimerHtml(m)}${url && embed ? `<iframe title="${esc(m.title)}" src="${esc(url)}"></iframe>` : ""}</div>`;
}
class Plugin extends HTMLElement {
  async connectedCallback() {
    const r = this.attachShadow({ mode: "open" }); r.innerHTML = `<style>${CSS}</style><div id="o"></div>`;
    const o = r.getElementById("o");
    try {
      const { plugins, app, glob } = await loadPack(this.getAttribute("src") || "pack.json");
      const m = plugins.find(p => p.id === this.getAttribute("id"));
      if (!m) throw new Error("No plugin " + this.getAttribute("id") + " in this pack");
      const a = this.getAttribute("app") || app;
      const embed = this.hasAttribute("embed");
      o.innerHTML = card(m, a, embed, glob);
      const b = o.querySelector("[data-show]"); if (b) b.onclick = () => { o.innerHTML = card(m, a, true, glob); };
    } catch (e) { o.innerHTML = `<div class="err">${esc(e.message)}</div>`; }
  }
}
class Guide extends HTMLElement {
  async connectedCallback() {
    const r = this.attachShadow({ mode: "open" }); r.innerHTML = `<style>${CSS}</style><div id="o"></div>`;
    const o = r.getElementById("o");
    try {
      const { plugins, app, glob } = await loadPack(this.getAttribute("src") || "pack.json");
      const a = this.getAttribute("app") || app;
      const list = plugins.filter(p => p.id !== "guide");
      let cur = list[0], embed = false;
      const draw = () => {
        const grp = k => list.filter(p => p.kind === k).map(p => `<li><button data-id="${esc(p.id)}" aria-current="${p === cur}">${esc(p.title)}</button></li>`).join("");
        o.innerHTML = `<div class="g"><nav aria-label="Pages"><p class="m">Views</p><ul>${grp("view")}</ul><p class="m">Lenses</p><ul>${grp("lens")}</ul></nav><div>${card(cur, a, embed, glob)}</div></div>`;
        o.querySelectorAll("[data-id]").forEach(b => b.onclick = () => { cur = list.find(p => p.id === b.dataset.id); embed = false; draw(); });
        const s = o.querySelector("[data-show]"); if (s) s.onclick = () => { embed = true; draw(); };
      };
      draw();
    } catch (e) { o.innerHTML = `<div class="err">${esc(e.message)}</div>`; }
  }
}
if (!customElements.get("sovctx-plugin")) customElements.define("sovctx-plugin", Plugin);
if (!customElements.get("sovctx-guide")) customElements.define("sovctx-guide", Guide);
