---
title: Put the explorer online
description: "Put the explorer online"
type: how-to
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/SERVE.md
related:
  - docs/OPERATE.md
  - docs/UX.md
---
# Put the explorer online

What goes online: one static page (`explorer/standalone.html`). The store and the Relate 1.6.0 engine run inside the visitor's browser. Read-only. No server, no keys, no database.

| Host | One click | Terminal | Config |
|---|---|---|---|
| Vercel | [Deploy with Vercel](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Fjohnaffolter-quantlink%2Frelate-4jea&project-name=sovctx-explorer) | `npx vercel login && npx vercel deploy --prod` | `vercel.json` |
| Cloudflare | [Deploy to Cloudflare](https://deploy.workers.cloudflare.com/?url=https%3A%2F%2Fgithub.com%2Fjohnaffolter-quantlink%2Frelate-4jea) | `npx wrangler login && npx wrangler deploy` | `wrangler.toml` |
| AWS | none (CloudFormation needs an S3 template link) | `deploy/aws/deploy.sh` | `deploy/aws/template.yaml` |

Use your own account on each host. Do not use a company account unless it is yours.

Check first, change nothing: `sovctx deploy --target vercel|cloudflare|aws [--build]`.
Wizard page: `/deploy/` on the deployed site, or open `deploy/wizard.html`.
Plugin: `plugins/manifests/tool.deploy.json` (pack `deploy`).

## Checked here
Static build; served `dist/` over HTTP (page loads with no errors, `/deploy/` loads, `/api/ping` is 404 so the page stays read-only); wizard links per target and a rejected bad URL; CloudFormation template passes `cfn-lint`; `wrangler.toml` parses; 8 tests.
## Not checked
Real deploys on any host (no account used). Vercel and Workers Builds need `python3` on their build image. Platform one-click links follow each host's documented format. The AWS gzip upload path is untested.

## Server mode (not templated)
`relate serve` has no TLS and binds loopback, and our page server checks Host headers. It needs a container host plus a TLS proxy. See `docs/SERVE.md` and `docs/OPERATE.md`. Skipped on purpose: the static page already answers every judge step.

See also: [OPERATE](OPERATE.md), [UX](UX.md). Terms: [GLOSSARY](GLOSSARY.md).
