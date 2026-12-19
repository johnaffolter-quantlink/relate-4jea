# Plugins: one core, everything else an example

sovctx has one core and a set of plugins that show other ways to use it.

**Core:** the guided check and the graph it reads, which is the job in the README: what to re-read first, why (with
proof), then keep the check. Six plugins make it up: `view.ask` and `view.door` (the question box and the three steps),
`trace` (how an answer was reached), `view.review` (which fix clears the most flags), `lens.law` (decisions and the
statutes they rest on, with rules R1 to R3 in `src/sovctx/reason.py`) and `tool.reliance` (step three: `sovctx receipt`
freezes what you relied on, `sovctx recheck` later says whether it is still true).

**Examples:** every other view, lens or tool: Canvas, Landscape, Build, Radar, Explore, Query, Overview, the finance,
health, clinical and agents lenses, and deploy. Each uses the same `RESTS_ON` graph and rules.

```bash
sovctx plugins              # core first, then examples, with the code paths that implement each
sovctx plugins --mode json  # the same, for scripts and agents
```

## The registration interface
A plugin is one JSON file, `plugins/manifests/<id>.json`, schema `sovctx-plugin/0.1`. `sovctx plugins`
(`src/sovctx/plugins.py`) and `python3 plugins/validate.py` read every file in that folder. The guide element
(`plugins/sovctx-plugin.js`) and the browser extension (`plugins/build_extension.sh`, which copies the folder) show the
plugins a pack lists: add the id to `plugins/packs/all.json` (and to a domain pack if it belongs to one).

| Field | Meaning |
|---|---|
| `id` | Same as the file name, e.g. `lens.finance`. |
| `kind` | `view`, `lens` or `tool`. |
| `tier` | `core` for the guided check and its graph, `example` for everything else. |
| `code` | Repo paths that implement it, so one plugin can be found, reviewed or removed in one place. |
| `title`, `icon`, `summary` | What the page and `sovctx plugins` show. |
| `entry` | How it opens: `element` and `hash` for a page view, `page` or `cli` for a tool. |
| `needs` | Data packs and UI components it uses; components must be in `ontology/ui-catalog.json`. |
| `domains`, `disclaimer` | Each domain (law, finance, health) needs its disclaimer. |
| `walkthrough`, `runs`, `parts` | The guide's steps, where it runs (web, extension, pwa, cli) and its named page parts. |

## Add a plugin in three steps
1. Copy a manifest close to yours (a lens: `lens.finance.json`; a tool: `tool.deploy.json`), set `tier` to
   `example`, and list its id in `plugins/packs/all.json` so the guide and the extension show it.
2. Keep its code under the paths you list in `code`. Data goes in a pack under `packs/` (see [EXTEND.md](EXTEND.md)).
3. Run `python3 plugins/validate.py`. It prints `plugins ok`, or each problem: unknown kind or tier, a missing code
   path, a domain without its disclaimer, or a UI component outside the catalog. `make test` runs the same check.

## What is not split yet
The plugins' Python code still lives in the shared `src/sovctx/` package (for example `geo.py` and `timeline.py` for
Explore, `deploy.py` for deploy), and the page inlines every view into one offline file. The manifests say which paths
belong to which plugin; moving each into its own package is the next step and does not change the interface above.
