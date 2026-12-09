.DEFAULT_GOAL := help
export PYTHONPATH := src
.PHONY: help setup first agenda test lint bench demo

help:     ## list targets
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*##/\t/'
setup:    ## venv + install (adds the `sovctx` command)
	python3 -m venv .venv && . .venv/bin/activate && pip install -q -e ".[dev]"
first:    ## one answer with its proof (the committed store, no setup beyond setup)
	python3 -m sovctx.cli why opinion:cap:9488519
agenda:   ## what to review first
	python3 -m sovctx.cli --mode table --limit 10 agenda --domain law
test:     ## about 8 min; add ARGS='-k "not build"'
	python3 -m pytest -q $(ARGS) tests
lint:     ## ruff check and format check
	ruff check src tests tools && ruff format --check src tests tools
bench:    ## collision benchmark, about 3 min
	python3 bench/coord_bench.py --seeds 20
demo:
	bash demo/run_demo.sh
packs:   ## all data packs on a fresh scratch build, about 1 min
	python3 tools/load_all_packs.py --out /tmp/sovctx-union.rl
