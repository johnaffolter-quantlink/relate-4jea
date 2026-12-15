# Relate demo video storyboard (v1, 98 s, 1920x1080, silent with captions)
Pitch: "Is what you relied on still true?" Build: public main 61ff5ac, explorer/standalone.html (Relate as WASM, offline).
| t | Shot | On-screen action | Caption |
|---|---|---|---|
| 0:00 | Title card | none | Is what you relied on still true? |
| 0:04 | Canvas | disclaimer "Got it" | 220 of 654 court decisions rest on a statute amended after they were decided. A vector search cannot see that. A graph can. |
| 0:13 | Canvas | Show the decisions (answer card) | every one that rests on an amended statute |
| 0:20 | Canvas | search "5-12-102", inspector opens | Search a statute. The decisions that rest on it appear. |
| 0:30 | Canvas | none | Runs in the browser. No server. Works offline. |
| 0:35 | Explain toggle | Explain on, then off | Use it first. Turn on Explain only when you want the why. |
| 0:45 | Query lab | Open the query | 654 decisions, 1,079 statutes, 606 dated amendments. One Relate file. |
| 0:55 | Review | All flags, proof panel | Every flag comes with its proof. Only 24 of 291 law flags have amendment history. |
| 1:08 | Ask | Finance, Health (synthetic) | Same shape in tax and health: one relationship, RESTS_ON. |
| 1:20 | Terminal (real output) | ls store/sovctx.rl, why, fork, review, delta, merge, delta-cypher | Local-first. One file. Agents share tools over MCP. Private copies, one merge, Neo4j script. |
| 1:35 | End card | none | Honest about its limits. Local-first. Open source. repo URL |
Slot reserved: live per-lens examples (law first) between Ask and Terminal; re-record when the build thread ships them.
Re-record: `node pipeline/rec.js <abs path to standalone.html> <outdir>` then `pipeline/enc.sh <webm> <mp4>` (needs /opt/node-tools playwright, system Chrome, ffmpeg). Terminal text is real CLI output captured from the committed store (term.json).

## v2 (main 2bc84e8, 117 s, relate-demo-v2.mp4)
Title; hook + Show the decisions; icon rail + Take the tour; canvas search; Review proofs; Guides law guide (Run all, live results); Query lab Templates (ask box, Cypher/Tool call views, WASM vs HTTP switch, Run); terminal (store file, why, fork, merge, ls deploy plugins, real output); end card. Re-record: node pipeline/rec2.js <abs standalone.html> <outdir>; pipeline/enc.sh.
