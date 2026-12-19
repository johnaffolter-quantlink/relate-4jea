# Optional models and keys

Nothing in the README needs a model or a key. The order is deterministic first (rules in `src/sovctx/reason.py`, the chat router in `src/sovctx/agent.py`), then a local OpenAI-compatible server, then Anthropic only when you pass `--allow-remote`.

Nothing above needs a key or a model: chat answers with rules that pick a read-only graph tool, and every answer shows its Cypher. A model is optional, and you supply your own:
- **Local, open-weight (default):** an OpenAI-compatible server on your machine, such as Ollama or llama-server. Chat finds one on `127.0.0.1:11434` or `:8080` by itself; `sovctx decide` uses `SOVCTX_LLM_URL` (default `http://localhost:11434/v1`). The model is `SOVCTX_LLM_MODEL` (default `llama3.2`); `SOVCTX_LLM_KEY` is sent as a bearer token if set. Remote endpoints need `SOVCTX_ALLOW_REMOTE=1` (chat) or `--allow-remote` (`decide`).
- **Anthropic (hosted, opt-in):** only for the model that proposes a verdict on a flag: set `ANTHROPIC_API_KEY`, then `sovctx decide <id> --stages rules,anthropic --allow-remote --dry-run`. Stages run cheapest first, so the model is asked only when the rules stage is below the confidence bar (`--stages anthropic` asks it directly). The model is `SOVCTX_ANTHROPIC_MODEL` (default `claude-haiku-5-5`). A proposal never settles a flag; `--dry-run` stores nothing.
- **Where keys go:** environment variables. `sovctx setup` lists every provider with its steps, and `sovctx setup set anthropic` saves a key to `~/.config/sovctx/keys.env` (mode 600, outside the project). `sovctx decide` and chat read only the environment, so export a saved key first (`set -a; . ~/.config/sovctx/keys.env; set +a`). No key is committed here.

## Why local matters for legal work
Local models plus an embedded graph mean client material is never sent to a third party, which supports a lawyer's confidentiality duty (ABA Model Rule 1.6; [ABA Formal Opinion 512](https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-october/aba-ethics-opinion-generative-ai-offers-useful-framework/)). Local compute does not create privilege, and lawyers must still check every output. This is not legal advice.
