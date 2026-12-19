# Yaadein

Personal, interactive 3D gifts built from your memories, by an AI agent. ("Yaadein" means "memories" in Hindi.)

A sender answers a short, adaptive interview about a person and the memories they share, and can add photos. They pick
one of three concepts, refine it in plain words and accept it. The agent then builds the gift once: a small
interactive 3D story that plays in the recipient's browser, behind a private password. The sender gets a link to
share and can still edit the texts after the gift is live. Senders never write prompts.

**Status: in progress.** Built: the interview with photos, concepts with refinement, the builder, the verifier,
publishing, the sender app, five visual looks and gifts with photos (milestones M0–M5). Next: the final evals.
Runs locally; not deployed. English only for now.

- [Requirements](docs/REQUIREMENTS.md)
- [Design](docs/DESIGN.md): what's built and what's planned

## How it works

- **Code decides, the model writes.** Every stage is a harness: a state machine in plain Python owns the flow and
  the rules, and the model fills small pieces that code checks. A broken rule goes back to the model as a precise
  correction, then a targeted repair, then a fallback that keeps the core. No agent frameworks.
- **The stages:** interview → concepts (a planner gives three structures their own peak memories; they generate in
  parallel; a judge checks they're faithful) → build → verify → publish.
- **The build:** a Director designs each scene in its own words; retrieval and a Matcher find kit components that
  already realise each element; an Author writes new components only where nothing fits, tested by render checks
  and a vision judge; then the script and texts.
- **Verified before anyone sees it:** a headless browser plays every gift through (it starts, every touch works,
  the camera settles, the look is applied, the texts are there). A gift that fails can't be published.
- **The scene kit:** reusable React Three Fiber components, versioned and immutable (draft → candidate → stable).
  Each gift pins the versions it uses, so a fix never breaks a gift already sent. Author components enter the kit
  only through the curator, with our approval.
- **Retrieval:** filters, then dense and BM25 search, fused by reciprocal rank and reranked by a cross-encoder.
  Local models (fastembed on the CPU) and an in-memory Qdrant index rebuilt from Postgres.
- **Content is separate from code:** personal content lives only in each gift's manifest and media, never in code,
  the kit, prompts or lessons.

## Tech

- **Backend:** Python 3.12, FastAPI, asyncpg; plain SQL with numbered forward-only migrations
  (`migrations/`, plus a generated `schema.sql`).
- **Job queue:** Postgres (SKIP LOCKED, LISTEN/NOTIFY), with separate concept, build and deploy workers that can
  each run several copies.
- **The player:** React, React Three Fiber and drei, GSAP, Howler. Each gift ships a frozen player build, rendered
  entirely in the recipient's browser.
- **Models:** Gemini and Groq on free tiers, for development only; real senders need paid tiers. See
  `uv run python -m yaadein.core.models` for which model does what.

## Running it locally

Python 3.12 with [uv](https://docs.astral.sh/uv/), Postgres, Node (for the player).

Keys go in `.env`, which is never committed:
- `GEMINI_API_KEY`, `GROQ_API_KEY`, `DATABASE_URL`;
- optionally `POLYPIZZA_KEY`, for sourcing CC0 models while building kit components.

```sh
uv sync && (cd player && npm ci)
uv run python -m yaadein.core.db.migrate              # apply migrations, refresh schema.sql
uv run python -m yaadein.retrieval sync               # load the kit into Postgres for retrieval (after kit changes)
uv run uvicorn yaadein.api.main:app --port 8000       # API; senders start at /make; recipients at /g/<code>/
uv run python -m yaadein.concepts.worker              # concept rounds and refinements
uv run python -m yaadein.builder.worker               # builds: design → match → Authors → script → texts → verify → package
uv run python -m yaadein.deployer.worker              # publishing approved gifts
uv run pytest                                         # tests (browser tests need the player's npm packages + Playwright)
```

### The kit

`uv run python -m yaadein.curator`, with one of these commands:
- `propose`, `list`, `show <id>`: Author components waiting for review;
- `approve <id> [--name N] [--version-of REF]` or `reject <id>`: approved ones go into `library/kit`;
- `stable`, `promote <ref>`: candidates with enough verified uses;
- `prune`, `deprecate <ref>`: retire components. Gifts that use them keep working.

### Builds and evals

**A build that waits for a component we build by hand:**
1. `uv run python -m yaadein.builder.cli status <gift_id>`
2. `cli done <build_id> <name> <ref>`
3. `cli resume <build_id>`

**Evals** use real models and fictional data only. The runners are in `evals/runners/`:
- `full_build`, `concept_diversity`, `director_design`, `matcher`, `author`, `retrieval`, `harness_health`;
- results go to `evals/results/`, which is git-ignored.
