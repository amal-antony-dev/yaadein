# M4 proposal: the kit as data, retrieval, the curator, the asset sourcer

Status: **agreed 2026-12-03 (order, local models, human-approved promotion, brief merging in the Matcher);
slice 1 built (recall@6 26/26 on the seed kit: `evals/runners/retrieval.py`).** Once built, the accepted parts move into DESIGN.md §4.3.1 and this file is deleted.

## Why now
- The Matcher shows the model **every** kit card. That stops working long before the kit is large (cost, and the
  model picks worse among many look-alikes). The kit is about to grow: the Author made ~25 passing components on
  the fictional briefs (`author_attempts`), and every gift adds more.
- Good gift components have no way into the kit yet, so each gift re-builds what an earlier one already made.

## Slices (each a commit, tests green)

### 1. The kit as data + retrieval
- **`kit_components` table** (migration): one row per component version: ref, kind, status (draft / candidate /
  stable / deprecated), card text, metadata (the `component.json`), file location (repo or storage), source (seed
  kit, or the build + Author attempt it came from), stats (uses, verified gifts, average judge score).
  **Postgres is the source of truth.** The seed kit (`library/kit`) is synced into it by a command, idempotently.
- **The card**: one short text per component, made by code: kind, description, what it shows (environments),
  params and their values, animations, footprint, styles. No personal content (the curator checks it for gift
  components).
- **Qdrant in memory, per process** (built: Qdrant's folder mode allows one process at a time and we run several
  workers): per card a **dense** vector (meaning) and a **sparse BM25** vector (keywords), with payload filters
  kind / status / style. The vectors are stored in Postgres, so building the index embeds nothing. A Qdrant server
  can replace it later.
- **Retrieval for each designed element:** filters (kind, usable status, style) → dense + sparse search → fused →
  **local reranker** → the top K cards (K = 6). `find_kit_candidates` keeps its interface: the Matcher prompt shows
  the retrieved cards **per element** instead of the whole kit. The fit check (fits / almost / no) is unchanged.
- **Recall eval** (`evals/runners/retrieval.py`): element descriptions from the Director's designs, labelled with
  the component that fits (from the Matcher's past verdicts and our own); measure "is the right one in the top K".
  Unit tests with a tiny fake embedder (no downloads in tests).
- **Brief merging** (found by the Anoop eval: one scooter became 4 briefs): parts of one object in one scene merge
  into one brief, by code (shared head noun / "part of" in the description) and a Matcher prompt rule.

### 2. The curator (after a gift is verified)
- Candidates: gift components (`gift:…@draftN`) that passed the judge at 4+, were used in a verified gift, contain
  no personal content (code check of names, places, quotes from the brief), and aren't near-duplicates of a kit
  component (retrieval similarity above a threshold → propose as a *version* of it instead).
- The curator writes the card and a thumbnail (the studio render) and **proposes**; **you approve** each one
  (`python -m yaadein.curator review`: shows card + thumbnail, approve / reject / rename). Approved → copied into
  the kit as `kit:<kind>/<name>@1` with status candidate → stable after N verified uses. Gifts keep pinning the
  exact version they shipped with.

### 3. The asset sourcer
- The Poly Pizza code (M0, `core/polypizza.py`: CC0 only, triangle and size limits, meshopt, attribution) becomes a
  **tool for the Author**: given a brief, search, preview, and use a model through `<KitModel>` when one fits;
  credits recorded in the component's `assets.json`.

## Models (local, CPU, through `fastembed`; nothing sent anywhere)
| Role | Model | Size (download, once) |
|---|---|---|
| dense embedding | `BAAI/bge-small-en-v1.5` (ONNX) | ~67 MB |
| sparse | `Qdrant/bm25` | < 1 MB |
| reranker | `Xenova/ms-marco-MiniLM-L-6-v2` (ONNX) | ~80 MB |

A larger reranker (`BAAI/bge-reranker-base`, ~1 GB) only if the recall eval shows the small one isn't enough.

## Evals and quotas
Free tiers only for now (no paid key): evals run on one or two fictional briefs at a time; the recall eval needs no
remote model at all.
