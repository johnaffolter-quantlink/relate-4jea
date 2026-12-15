.DEFAULT_GOAL := help
export PYTHONPATH := src
.PHONY: efficiency ui-check clinical help keys setup first agenda brief test lint bench demo app app-union bench bench-coord demo-agents browse cylint

help:     ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*##/\t/'
setup:    ## venv + install (adds the `sovctx` command)
	python3 -m venv .venv && . .venv/bin/activate && pip install -q -e ".[dev]"
first:    ## one answer with its proof: a decision that interprets a statute amended 118 days later (committed store)
	python3 -m sovctx.cli why "18 P.3d 1277"
agenda:   ## what to review first: top 10 law flags, interpreting decisions first (`sovctx agenda --mode json` for JSON)
	python3 -m sovctx.cli agenda --domain law
brief:    ## check every citation in examples/brief.txt: lost footing (interprets), re-check (cites only) or still stands
	python3 -m sovctx.cli check examples/brief.txt
test:     ## about 90 seconds; add ARGS='-k "not build"'
	PYTHONPATH=src:harness/src python3 -m pytest -q $(ARGS) tests harness/tests
clinical: ## clinical lens: tests, then rebuild its explorer data (Lean optional)
	cd clinical && PYTHONPATH=. python3 -m pytest -q && PYTHONPATH=. python3 examples/build_site.py
lint:     ## ruff check and format check
	ruff check src tests tools harness && ruff format --check src tests tools harness
bench:    ## benchmarks + regression check, about 1 min, no model or keys; ARGS=--live --full --accept
	PYTHONPATH=src:harness/src python3 harness/bench/regress.py $(ARGS)
efficiency: ## rules-first routing, compact context, check vs why, cache; rewrites docs/measured/<today>-efficiency.json, about 20 s
	PYTHONPATH=src:harness/src python3 tools/measure_record.py efficiency
bench-coord: ## collision benchmark only, about 3 min
	python3 bench/coord_bench.py --seeds 20
selfmap:  ## map this repo as a graph, print the next fixes (add ARGS='--ask "who imports queries"')
	python3 -m sovctx.selfmap $(ARGS)
demo:
	bash demo/run_demo.sh
packs:   ## all 21 data packs on a fresh scratch build, about 30 s
	python3 tools/load_all_packs.py --out /tmp/sovctx-union.rl
app:     ## page + chat API on http://127.0.0.1:8765 (committed store; chat works with no model)
	python3 -m sovctx.serve --port 8765
app-union: packs   ## same, over the committed store plus every pack
	python3 -m sovctx.serve --port 8765 --db /tmp/sovctx-union.rl
cylint:   ## EXPLAIN every Cypher statement in the repo (relate-db); fails on errors, deprecations, perf notes
	python3 tools/cypher_lint.py --strict
demo-agents: ## two agents, one graph: memory vs no memory (needs pip install tiktoken)
	PYTHONPATH=src:harness/src python3 harness/bench/two_agent_demo.py
browse: ## read-only Bolt on 127.0.0.1:7687 for Neo4j Browser (needs the Relate CLI); open https://browser.neo4j.io, bolt://127.0.0.1:7687, no auth
	relate serve --database store/sovctx.rl --read-only --bolt 7687 --auth none
keys: ## show keys and fallbacks (no key needed)
	PYTHONPATH=src:harness/src python3 -m sovharness.setup
setup-test: ## test every row; passes with zero keys
	PYTHONPATH=src:harness/src python3 -m sovharness.setup test
ui-check: ## UX-law checks in a real browser (needs Playwright and Chrome)
	node tools/ui_check.js

check: ## everything a judge can rerun: lint, tests, Cypher EXPLAIN, page build, UX and design audit (needs Playwright and Chrome)
	ruff check . && ruff format --check .
	python3 tools/gen_intents.py --check
	python3 -m pytest -q tests harness/tests
	python3 tools/cypher_lint.py --strict
	python3 -m sovctx.export wasm
	node tools/ui_check.js
	node tools/ui_audit.js
	node tools/guides_check.js
	node tools/door_check.js
	node tools/landscape_check.js --browser
	node tools/builder_check.js --browser
	node tools/lanes_check.js --browser
	node tools/templates_check.js
	node tools/question_check.js
	node tools/a11y_check.js
