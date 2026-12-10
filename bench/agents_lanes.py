"""Draw an agents_live.py run as swim lanes: one lane per agent process, one panel per mode.

Marks: landed (filled dot), wasted model call (red cross: the note was thrown away because another agent landed first),
refused claim (hollow ring: no model call spent), killed (black bar, the lane ends; its replacement gets a new lane).

Run:  python3 bench/agents_lanes.py bench/runs/agents-live-nemotron.json -o /tmp/lanes.html
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

W, LANE, LEFT, TOP = 920, 34, 70, 34
MARK = {
    "landed": '<circle cx="{x}" cy="{y}" r="5" fill="#0f766e"><title>{tip}</title></circle>',
    "duplicate": '<path d="M{a},{b}L{c},{d}M{a},{d}L{c},{b}" stroke="#c0362c" stroke-width="2.2"><title>{tip}</title></path>',
    "refused": '<circle cx="{x}" cy="{y}" r="4.5" fill="none" stroke="#8a6d1f" stroke-width="1.6"><title>{tip}</title></circle>',
    "lease": '<line x1="{x}" y1="{t}" x2="{x}" y2="{u}" stroke="#b9c2d3"><title>{tip}</title></line>',
    "killed": '<rect x="{k}" y="{t}" width="3" height="18" fill="#111"><title>{tip}</title></rect>',
}
WORD = {
    "landed": "landed",
    "duplicate": "wasted call",
    "refused": "claim refused",
    "lease": "lease",
    "killed": "killed",
}


def panel(name: str, run: dict, t_max: float) -> str:
    ev = run["events"]
    agents = []
    for e in ev:
        if e["agent"] not in agents:
            agents.append(e["agent"])
    h = TOP + LANE * len(agents) + 26
    sx = lambda t: LEFT + (W - LEFT - 16) * t / t_max  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {h}" width="100%" role="img" aria-label="{html.escape(name)} lanes">']
    out.append(f'<text x="0" y="16" class="h">{html.escape(name)}</text>')
    for i, a in enumerate(agents):
        y = TOP + LANE * i + LANE / 2
        mine = [e for e in ev if e["agent"] == a]
        x0, x1 = sx(0 if a in ("a1", "a2", "a3") else mine[0]["t"]), sx(mine[-1]["t"])
        out.append(f'<text x="0" y="{y + 4}" class="a">{html.escape(a)}</text>')
        out.append(
            f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="#e3e7ee" stroke-width="10" stroke-linecap="round"/>'
        )
        for e in mine:
            x = sx(e["t"])
            tip = html.escape(f"{e['t']}s {a} {WORD[e['kind']]} {e.get('target', '')}")
            out.append(
                MARK[e["kind"]].format(
                    x=x, y=y, a=x - 4, b=y - 4, c=x + 4, d=y + 4, t=y - 9, u=y + 9, k=x - 1.5, tip=tip
                )
            )
    for s in range(0, int(t_max) + 1, 5 if t_max > 20 else 2):
        out.append(f'<text x="{sx(s)}" y="{h - 6}" class="t">{s}s</text>')
    out.append("</svg>")
    return "".join(out)


def render(res: dict) -> str:
    modes = [m for m in ("blind", "leases") if m in res]
    t_max = max(e["t"] for m in modes for e in res[m]["events"]) + 0.5
    rows = "".join(
        f"<tr><th>{m}</th><td>{res[m]['model_calls']}</td><td>{res[m]['wasted_calls']}</td><td>{res[m].get('tokens', 0):,}</td>"
        f"<td>{res[m].get('wasted_tokens', 0):,}</td><td>{res[m]['refused_claims']}</td><td>{res[m]['killed']}</td><td>{res[m]['wall_s']}</td>"
        f"<td>{res[m]['notes_after_reopen']} / {res[m]['expected_notes']}</td><td>{res[m]['duplicate_notes']}</td></tr>"
        for m in modes
    )
    return f"""<!doctype html><meta charset="utf-8"><title>Agents on one store: {html.escape(res.get("model", ""))}</title>
<style>body{{font:14px/1.5 Inter,system-ui,sans-serif;color:#1b1f27;max-width:960px;margin:32px auto;padding:0 16px}}
table{{border-collapse:collapse;margin:12px 0 24px}}td,th{{padding:4px 12px;border-bottom:1px solid #e3e7ee;text-align:right}}th{{text-align:left}}
svg text{{font-size:12px;fill:#4a5263}}svg text.h{{font-weight:600;fill:#1b1f27;font-size:13px}}svg text.t{{fill:#8a93a3;font-size:11px}}
.k span{{margin-right:16px;color:#4a5263}}</style>
<h1 style="font-size:20px">{res["agents"]} agents, {res["notes_per_agent"]} notes each, one store</h1>
<p>Model: {html.escape(res.get("model", ""))}. Each lane is one agent process. A killed agent's lane ends at the black bar; its
replacement starts a new lane (a1r1, a2r3, …) and takes the remaining work.</p>
<table><tr><th></th><th>model calls</th><th>wasted</th><th>tokens</th><th>wasted tokens</th><th>refused claims</th><th>killed</th><th>seconds</th><th>notes after reopen</th><th>duplicates</th></tr>{rows}</table>
<p class="k"><span>● landed</span><span style="color:#c0362c">✕ wasted model call</span><span style="color:#8a6d1f">○ claim refused (no call)</span><span>│ lease</span><span>▮ killed</span></p>
{"".join(panel(m, res[m], t_max) for m in modes)}"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("run")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    Path(a.out).write_text(render(json.loads(Path(a.run).read_text())))
    print(a.out)


if __name__ == "__main__":
    main()
