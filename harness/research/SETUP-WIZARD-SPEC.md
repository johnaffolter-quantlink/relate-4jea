# Keys and providers setup: design spec (design first; build thread owns the page)

One registry (`sovharness/setup.py`) drives three surfaces with the same rows, words and order:
CLI `python3 -m sovharness.setup` (wire as `sovctx setup`), MCP tool `sovctx_setup` + resource `sovctx://setup`, and a
page panel "Keys and providers". No key is ever needed to see the demo work.

## The one path (CTA)
Top of panel and first line of CLI output: **"Everything works now with no keys. Add a key only to go live on a source."**
Primary button: `Run the demo` (zero-config). Secondary: `Test my setup`. Everything else is collapsed under each row.

## Rows (grouped, fixed order)
Models: Local model file (GGUF) · Local server (llama-server / Ollama / LM Studio) · In-browser (WebGPU, page only) ·
Anthropic (opt-in) · OpenRouter (opt-in) · Recorded run (always on)
Data: SEC EDGAR (no key, needs a contact User-Agent) · CourtListener (token) · Open States (key) · FRED (key) ·
USPTO ODP (key) · Cached packs in the store (always on)

Each row, collapsed: name · status chip · "what it adds" (one line) · active fallback.
Status chips (icon + text, never colour alone): `Ready` · `Using fallback: <name>` · `Key missing` · `Opt-in off` ·
`Test failed: <reason>` · `Rate limited, retrying`.

Expanded row:
1. Steps to get a key: numbered, 2-4 steps, with the official link (opens new tab). Never a form that asks for a password.
2. "Show me where" (optional): runs a Playwright walkthrough that opens the official page and outlines the key button.
   It never types, never submits, never reads the page's fields.
3. Paste key: masked input, `Save locally` (writes `~/.config/sovctx/keys.env`, mode 600, outside the repo) or
   `Use env var <NAME>` (shows the export line to copy). Keys never shown again; only "set, ends …4f2a" is.
4. `Test connection`: one cheap request, shows HTTP status, latency, the rate limit in use, and one sample line of real data.
5. Rate limit line: "Polite limit: 8 req/s (SEC asks for at most 10)".
6. Privacy line for remote models: "Sends prompts to <host>. Off until you allow remote models." + toggle.

## Fallback ladder (shown as a 4-step rail at the top; the active step is highlighted)
Model: local file → local server → recorded run. Data: live API → keyless public API → cached pack → recorded sample.
Every result in the app carries a small label of which step produced it (`live`, `public, no key`, `cached pack`, `recorded`).
A failed or missing key moves one step down; it never shows an error page.

## Test examples (no key)
`Test my setup` with zero keys still shows green: recorded run replay (2 agents, finance), cached-pack queries per data
row with real counts from the store (e.g. "CourtListener not set → 654 opinions from the cached pack"), and the
grounding check on a sample finding. With a key, the same button makes one live call per row.

## Accessibility and tone
Keyboard reachable, visible focus, chips with text, no red unless something the user did failed. Plain words: "key",
"local", "sends prompts to". No vendor logos.
