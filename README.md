# Yaadein

Personal, interactive 3D gifts built from your memories, by an AI agent.

- [Requirements](docs/REQUIREMENTS.md)
- [Design](docs/DESIGN.md)

## Running it locally

Python 3.12 with [uv](https://docs.astral.sh/uv/), Postgres, Node (for the player). Keys go in `.env` (never
committed): `GEMINI_API_KEY`, `GROQ_API_KEY`, `DATABASE_URL`.

```sh
uv sync && (cd player && npm ci)
uv run python -m yaadein.core.db.migrate              # apply migrations, refresh schema.sql
uv run python -m yaadein.retrieval sync               # load the kit into Postgres for retrieval (after kit changes)
uv run uvicorn yaadein.api.main:app --port 8000       # sender API, sender page (/static/index.html), recipient pages
uv run python -m yaadein.concepts.worker              # concept rounds and refinements
uv run python -m yaadein.builder.worker               # builds: design → match → Authors → script → texts → verify → package
uv run python -m yaadein.deployer.worker              # publishing approved gifts
uv run pytest                                         # tests (browser tests need the player's npm packages + Playwright)
```

The kit: `uv run python -m yaadein.curator propose|list|show <id>|approve <id> [--name N] [--version-of REF]|reject <id>`
(Author components we approve into `library/kit`), `curator stable` / `promote <ref>` (candidates with enough
verified uses).

Builds that wait for a component we build by hand: `uv run python -m yaadein.builder.cli status <gift_id>`, then
`cli done <build_id> <name> <ref>` and `cli resume <build_id>`. Evals (real models, fictional data only) are in
`evals/runners/`; their results go to `evals/results/` (git-ignored).
