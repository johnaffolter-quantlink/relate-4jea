#!/usr/bin/env bash
# Reproduces the demo on a scratch copy of the committed store (writes only touch the copy).
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=src
DB=$(mktemp -d)/demo.rl; cp store/sovctx.rl "$DB"
s() { echo; echo "\$ sovctx $*"; python3 -m sovctx.cli --db "$DB" --mode table "$@"; }
s domains
s --limit 6 at-risk --domain law
s dependents "statute:Tex. Tax Code § 151.051"
s --limit 6 at-risk --domain health
s impact decl:ProofDemo.total_split
s explain claim:proofdemo:eq3_8
s blast
s remember claim:proofdemo:thm2 "blocked on order theory; do not retry without an order library" --author demo-agent
s recall claim:proofdemo:thm2
s cypher "MATCH (n) DETACH DELETE n" || true
echo; echo '$ python3 -m sovctx.agents_demo'; python3 -m sovctx.agents_demo
