# Yaadein — Design

*Draft 2 · 2026-11-25 · Status: for review · Requirements: [REQUIREMENTS.md](REQUIREMENTS.md) ·
Research: [harness papers](research/harness-papers.md)*

Draft 2 records the decisions made while building the intake and concept stages. **Built** marks what exists in
code today; **planned** marks what doesn't yet.

---

## 1. Overview

```
 Sender (phone)                                                     Recipient (phone)
   │ HTTP actions                ▲ SSE events                               ▲ gift link
   ▼                             │                                          │
 ┌──────────────────────────────────────────────┐                 ┌─────────┴────────────┐
 │ API process (FastAPI)                         │                 │ Gift Player          │
 │  • intake state machine      (built)          │                 │ runs in the browser: │
 │  • concept state machine     (built)          │                 │ React + R3F + kit    │
 │  • recipient API: lock, content, edits (planned)                │ + scene description  │
 └──────────┬───────────────────────────────────┘                 └─────────▲────────────┘
            │  same transaction: state change + job                         │ files + manifest
            ▼                                                               │ (after unlock)
 ┌──────────────────────────────────────────────┐   ┌──────────────────────┴──────────────┐
 │ Postgres: data · per-gift events · job queue │──▶│ Workers (separate, scaled on load)   │
 │ (LISTEN/NOTIFY wakes SSE streams and workers)│◀──│  • concept worker  (built)            │
 └──────────────────────────────────────────────┘   │  • build worker    (planned, M3)      │
                                                    │  • deploy worker   (planned, M0)      │
                                                    └───────────────────────────────────────┘
```

**The main ideas**
1. **Cheap until accepted.** Interview, concepts and refinement work on data. The expensive build happens once.
2. **Code decides, the model writes.** Every stage is a harness: code owns the control flow, the rules and the
   checks; the model fills small, checkable pieces. This is why modest (free) models work.
3. **Harnesses heal and improve.** Every run repairs itself (validators → corrections); every run also leaves
   signals that make the harness better over time, through a gated change protocol (§8).
4. **Reuse the parts, keep the experience fresh.** Components come from a growing scene kit; the composition,
   story flow, camera, style and signature moment are new for every gift.
5. **Content is separate from code.** Personal content lives only in the manifest and media, never in code or the
   kit. Edits are instant; privacy is enforceable.
6. **The agent decides, fixed tools carry out risky actions.** Building happens in a sandbox; publishing is a
   deterministic job.
7. **Verify everything, then show the sender.**

**Scope for now: English only.** Indian-language work (Manglish/Hinglish/Tamil interviews and concept text, and
Indian-script rendering) is **deferred, not dropped**, until models that handle these languages are available to
us. The language plumbing stays (a language field, texts per language), but isn't extended.

---

## 2. Technology

| Layer | Choice |
|---|---|
| Backend | **Python 3.12**, FastAPI, asyncpg. **No agent frameworks**: the agents are plain Python (built) |
| Database | Postgres; **plain SQL** everywhere: numbered forward-only migrations (`migrations/`), a generated `schema.sql` snapshot, named queries in `core/db/queries/*.sql` (built) |
| Job queue | Postgres table: `FOR UPDATE SKIP LOCKED` claims, leases, retries with backoff, `LISTEN/NOTIFY` wake-up + a 10s safety poll (built) |
| Sender ↔ server | HTTP actions + **SSE** for everything the server pushes (built) |
| Sender app | static HTML served by FastAPI, **for testing only** (built) |
| Models | behind one adapter (`core/llm`); per-model rate limiter counting requests **and tokens** per minute (built). See §2.1 |
| Gift Player | React + TypeScript + Vite; **React Three Fiber + drei** (the only 3D engine), GSAP, Howler; pinned versions (planned, M0) |
| Build sandbox | Docker containers with Node, the pinned toolchain and headless Chromium (Playwright) (planned, M3) |
| Kit search | **Qdrant** (vector database) with local embedding, sparse and reranker models; Postgres stays the source of truth (planned, M4) |
| Object storage | local directory in development; S3-compatible (e.g. R2) later (built for local) |
| Hosting | container hosting for the API and workers (WebSockets aren't used, but long-running workers and SSE rule out serverless); gift files on object storage + CDN (open question) |

### 2.1 Models (free tiers for now)

| Role | Model | Why |
|---|---|---|
| Interviewer | Gemini `gemini-3.1-flash-lite` | locked 2026-11-22: warm questions, good follow-ups, ~2s; free tier 15/min, 500/day |
| Concept generator, refiner | Groq `openai/gpt-oss-120b` | strongest free option for English; 30/min, 8K tokens/min, 200K tokens/day |
| Faithfulness judge | Groq `openai/gpt-oss-20b` | a different model from the generator (no self-grading); own limits |
| Concept planner | Groq `qwen/qwen3.8-27b` | own limits |
| Director (builder) | Gemini `gemini-3.6-flash`, fallback `gemini-3.1-flash-lite` | ~10K-token calls don't fit Groq's 8K/min. 3.6 flash was often overloaded in Nov–Dec 2026; evals ran on the flash-lite models |
| Matcher, letter reviewer | Groq `openai/gpt-oss-120b` | 20b was too inconsistent for matching |
| Author | by availability: Groq `gpt-oss-120b`, `qwen3.8-27b`, then Gemini `3.5-flash-lite`, `3.1-flash-lite` | a busy model is skipped, not waited for |
| Component judge (vision) | Gemini `3.5-flash-lite`, `3.1-flash-lite`, `3.7-flash` | Groq offers no vision model on our account |

**One table:** `core/models.py` gives each role its ordered models (`python -m yaadein.core.models` prints it); the
per-role settings are the defaults and `MODELS` in `.env` overrides any role, so switching to paid models is one
setting. Each role uses a different model so each gets its own free-tier budget (about 15–20 concept rounds a day).
Switching to paid models is a settings change. **Free tiers aren't for real senders:** several train on prompts and
their limits don't fit a product; a paid tier is required before any real user.

---

## 3. Data model

### 3.1 Intake (built)
- `gifts`: one row per gift: session hash, stage (`intake → concepts → building → published`), basics (sender,
  recipient, nickname, relationship, occasion, language), each stage's state-machine state (JSONB), a busy lease.
- `answers`: every question and answer **word for word**, in order, with `tapped` / `skipped` flags.
- `facts`: short labels pointing at an answer or a photo (`specific`, `emotional` flags). The raw answer is the
  source of truth; facts are an index.
- `uploads`: photos (metadata, including GPS, removed from stored copies), caption, linked memory, date taken.
- `events`: the per-gift stream the SSE endpoint replays and follows; `idempotency_keys`: applied actions.

### 3.2 Concepts (built)
- `concepts`: every version of every concept: round, slot, version, parent, structure, the concept JSON, check
  results, the sender's request that produced it, status (`proposed / chosen / superseded / accepted`).
- `jobs`: the queue (`queued / running / done / failed`, attempts, lease, last error). Payloads carry ids only.
- A **concept** (`concepts/schemas.py`): title, structure (journey / explore / grows), emotional core, logline, art
  style, palette, music mood, 3–6 scenes. Each scene: what happens, the recipient's interaction, the answers and
  photos it uses, the exact on-screen lines, whether it's the signature moment, and its **parts**, each with a
  catalogue capability and a 🟢 / 🟡 / 🔴 rating (🔴 always with an alternative that keeps the emotional core).

### 3.3 Gift package (built, M0)
```
published/<code>/     (storage; the record is a row in published_gifts: code, lock, edit-key hash, reveal time)
  player/          a frozen build of the Gift Player (self-contained per gift: a later player change can't break a
                   published gift; source maps are not published)
  scene.json       the scene description (§4.3): kit components, composition, camera, interactions, theme;
                   references texts and media by id. Private until unlocked too: scene titles and prop
                   parameters can carry personal details (e.g. "Varkala", a snack's label)
  manifest.json    editables (texts with limits and sources), media slots (private until unlocked; recipients
                   never get the sources)
  media/           photos, audio (private until unlocked; signed URLs)
  public.json      what the link shows before unlocking: title, lock question and hint, reveal time
  preview.png      the link preview: the gift's colours and its public title only
  report.json      verifier results (from M3)
```
```
Editable = { id, kind: short-text | long-text | lock | datetime | photo-slot, value,
             constraints: { maxChars, maxLines, box }, source: answer | concept | drafted }
```
Scenes read content only through the runtime: `useEditable("train.line1")`, `useMedia("photo-1")`. The sign-off
and main message are **drafted by the model** at build time and stored as editables the sender can change.

### 3.4 Scene kit entries (planned)
```
KitEntry = { id, version (immutable), kind: environment | prop | effect | text_style | camera | interaction
             | transition, scope: general | gift-specific, params (JSON Schema), description, thumbnail,
             test scene, perf { fpsMidPhone, kb, drawCalls }, licence, provenance { createdBy, fromGift },
             stats { uses, passRate }, status: draft | candidate | stable | deprecated }
```
Kit entries never contain personal content. Published gifts pin the kit versions they used.

---

## 4. The stages

### 4.1 Intake (built)
State machine: `basics → interview ⟲ → checkpoint → photos + captions → avoid → done`.
- **Basics:** a fixed card, no model.
- **Interview:** a flat list of topics; each topic is an opening question (2–4 tap options) plus at most 2 open
  follow-ups (never options). A tapped answer is only a category, so it always gets a follow-up. Topic sets
  depend on the relationship (how you met vs. childhood) and the occasion (an apology requires "what you want them
  to know"). "What you love about them" is required unless skipped.
- **Coverage:** rich details (specific or emotional, never from a tap) in 2 topics, 3 topics touched, required
  topics done. Then the **checkpoint**: "share more" (2 more topics) or "see ideas", offered only at a topic
  boundary.
- **Photos** come after the interview: up to 15 (zero is fine), each captioned or linked to a told memory. JPEG,
  PNG, WebP, and HEIC (iPhone) when `pillow-heif` is installed (otherwise a HEIC file gets a clear message).
- **The photo reader** (M5 slice 2, `intake/vision.py`, role `photo_reader`): after each upload, in the background,
  a vision model looks at the 512 px thumbnail and suggests a caption, the told memory it belongs to, and what it
  shows. Code checks the reply (lengths, plain text, no names, a real memory number; one repair), and a failure
  just means no suggestion. The sender sees the caption and memory as chips and taps to use them: nothing is used
  until they do. The description goes into the brief marked "seen by a model, not the sender's words", and the
  idea models are told it is not a memory. Switch: `photo_suggestions`.
- **Code-enforced rules:** allowed moves, no "we/us" words, one question, no near-duplicate questions; a broken
  rule is regenerated with a correction (up to 3 attempts), then a safe move is forced.
- **Concurrency:** an action locks the gift without waiting; a model call never holds a database connection (a
  busy lease covers it); answers name the prompt they answer; idempotency keys make retries safe.
- Planned: voice answers.

### 4.2 Concepts and feasibility (built)
State machine: `target → vibe → generating → presenting ⟲ → refining ⟲ → accepted`.
- **Target:** phone + computer (phone-first) or computer only (richer; phones see a "open on a computer" page).
  The sender sees the difference before choosing.
- **Vibe:** tap one mood, or "you choose".
- **Generating** (in the concept worker): the **plan strategy** (locked 2026-11-23): a planner gives each of the 3
  structures its own signature memory, lead memories and angle (code validates the plan; a code fallback exists);
  then the 3 concepts generate **in parallel** and each card is pushed to the sender as soon as it's ready.
- **Checks per concept:** code checks (answer and photo references exist, 3–6 scenes, one signature moment,
  ratings no greener than the catalogue, every 🔴 has an alternative, the signature follows the plan) and a
  **faithfulness judge** that knows the difference between staging (lanterns, props, a glowing path: allowed) and
  invented facts (a trip that didn't happen, a quote never given: not allowed). Problems go back once as a repair;
  replies that don't match the schema go back once with their validation errors; a judge that fails keeps the
  concept, marked unchecked.
- **Presenting:** choose one, or "show me different ideas" (3 rounds in total).
- **Refining:** tap tweaks or free text; each creates a new version (the sender can go back to any version). A
  conflicting request is explained instead of applied. What the sender says while refining counts as their own
  words (new memories in it are facts). Up to 10 refinements.
- **Accepted:** the version is frozen, the stage becomes `building`, and a `build` job is queued in the same
  transaction.

### 4.3 Builder (built: M3a and the first M3b, 2026-12-02): creativity first, then components
The builder is a separate worker, scaled on its own. It turns an accepted concept into a gift package. *Design
locked 2026-11-25; the state flow, checkpointing and failure handling were agreed in the M3a proposal and are
described as built in §4.3.2. Matching still shows the whole kit (Qdrant comes with M4).*

**Inputs** (the job carries only `gift_id` and `concept_id`): the accepted concept, the target and vibe, the brief
(answers word for word, facts, what to leave out), photos and captions (§4.3.3),
the refinement history, and on our side the player and its contract, the manifest schema and the kit.

**The rule: design first, reuse only where it fits exactly.** The kit never shapes the idea; it only realises it
faster. Quality is never traded for reuse. Early gifts cost more (most parts get built); the kit grows from real
designs, and every gift adds components with their design brief, code, results and usage history, which is what
lowers cost and raises quality over time.

**Flow**
```
1. Imagine   (kit hidden)   Director designs the gift freely: scenes, settings, objects, effects, camera,
                            pacing, interactions, theme, the signature moment; drafts the sign-off and main message
2. Match                    per designed element: retrieve (Qdrant) → rerank → strict fit check
                              fits     → reuse the component with these parameters
                              almost   → build a new version (e.g. add a missing parameter or anchor)
                              no       → build a new component
3. Build                    Author writes the missing components / versions in the sandbox
4. Script                   Director writes the scene description (§3.3), composing reused and new components
5. Verify → Editor → repair targeted repair of only what failed; fallback ladder; budgets; else back to concepts
6. Package → sender preview → approval → publish (§4.5)
7. Curate (after approval)  drafts → candidates → stable, indexed in Qdrant
```

**The crew**
| Role | Kind | Job |
|---|---|---|
| **Director** | agent with tools | designs (kit hidden), writes the script, theme, timing, interactions, each component's parameters; drafts the sign-off and main message. Tools: read the brief and concept, write and validate the script, preview-render a scene, read findings, message the Author |
| **Matcher** | retrieval + a model | retrieve, rerank, strict fit check (§4.3.1). Later: render a candidate with its parameters to check the fit visually |
| **Author** | agent with tools | builds new components and versions against the component template. Tools: write and edit files in its component folder, compile, render the test scene, screenshot, measure render cost, search assets, start helpers |
| **Verifier** | code + an inspector agent (later) | checks the whole gift and each new component (§4.4). The inspector takes extra screenshots to pin a problem down |
| **Editor** | a model (light tools) | turns findings into one clear repair summary, by objective, using past lessons |
| **Safety check** | a model + rules | checks every drafted text and the gift for harmful content and faithfulness |
| **Asset sourcer** | agent with tools | finds free models, textures, music, fonts; checks licences; converts and compresses; previews |
| **Curator** | agent with tools | after approval: removes personal content, parameterises, checks near-duplicates, promotes, writes cards and thumbnails, updates Qdrant |
| **Orchestrator** | code (state machine) | runs the build: step order, routing messages, budgets, fallbacks, escalation. *Later option:* make it an LLM supervisor with tools that picks from the moves the code allows (repair, ask, swap in the fallback, accept, send back), the same "code allows, model chooses" pattern as the interviewer |
| **Build worker, publisher** | code | assemble the sandbox, copy components, generate the registry, compile, test, package; publish |

**Agents talk through the orchestrator**, in typed messages: `clarify`, `propose_alternative`, `review`,
`request`, `blocker`. The orchestrator routes them, records answers in a **shared build state** (design, script,
component status, findings, open questions), and limits them: a few rounds per issue, a token budget per
conversation and per gift; an unsettled issue escalates to the Director, then to the sender in plain words. Agents
may start sub-agents within their own budget. **Least privilege:** each agent has only its own tools; the Author
writes only in its component folder in the sandbox; the matcher and editor are read-only. Every message and tool
call is a harness signal.

**Rules for components and scripts**
- **The app shell is ours.** The player (`main.tsx`, `App.tsx`, the runtime: scene director, anchors, camera,
  interactions, text layer, transitions, audio, quality, lock) is written by us and versioned; the builder never
  edits it. It adds components, the script and the manifest; a generated registry maps component ids to code
  (lazy imports, so each scene's code loads when needed). A need the runtime can't meet (a new interaction type)
  is a player change by us, recorded as a capability-gap signal.
- **A component** is an immutable folder per version: `index.tsx` (props from its parameters, reads the theme,
  registers its anchors, approved imports only), `params.schema.json`, `anchors.json`, assets, a test scene, a
  thumbnail, a card, its report.
- **Placement is by named anchors**, not coordinates; anchors carry a kind (surface, viewpoint, point), size,
  capacity and orientation, so the validator can prove placements before rendering. A small, capped offset is
  allowed for fine positioning; a missing spot means a new component version.
- **Framing anchors:** a component may declare a viewpoint anchor named `<spot>.view`; a camera move to `<spot>`
  then ends there, so whoever builds a component also decides how its spots are framed (no seat back in the way).
  Without one, the end position is computed from the direction of travel.
- **Effect cues:** an `effect` cue targets an anchor or a prop; the runtime renders the effect there and reports
  `effect_done` after the cue's `seconds` (default 2.5), so timing never depends on the effect's own code.
- **Kit models:** a component may ship small GLB files (`models/`, meshopt-compressed, never Draco, so nothing loads
  from a CDN) and draw them with `<KitModel>`, which fits them to a height and repaints them in the gift's style.
  Models come from Poly Pizza (CC0 only) through `core/polypizza.py`, which records each in `assets.json`.
- **Credits:** every asset a gift uses (fonts, models, music) is credited on the ending screen from the components'
  `assets.json`; Poly Pizza models are named as provided by Poly Pizza, with a link.
- **Music:** a music component ships its audio file and plays it through the runtime's `<MusicTrack>`; sound starts
  at the first tap (browser rule), fades in, loops, has a mute button and goes quiet while the tab is hidden.
- **Everything is deterministic at run time:** seeded randomness for particles, time-based animation. The player
  is an interpreter with no AI in it.
- **Colours and theme** come from the Director's theme, which components read through the runtime. **Physics**
  lives inside components (the Director only sets parameters); the seed kit has none, and adding an engine is a
  player change.

#### 4.3.1 The kit as data, matching, curation, sourcing (built, M4: 2026-12-03)
- **Postgres is the source of truth** for components (`kit_components`: card text, metadata, version, status,
  location, source, stats, and the card's dense and sparse vectors). `python -m yaadein.retrieval sync` loads
  `library/kit` into it (re-embedding only changed cards).
- **The search index is Qdrant, in memory, built per process** from Postgres (no re-embedding): Qdrant's folder
  mode allows one process at a time and we run several workers. A Qdrant server can replace it without other
  changes. Filters: kind, status (stable, candidate), style.
- **Local models** on the CPU through fastembed (files in `var/models`, nothing sent anywhere, no quota):
  `bge-small-en-v1.5` (dense), `Qdrant/bm25` (sparse), `ms-marco-MiniLM-L-6-v2` (reranker).
- **Pipeline:** per designed element: filter → dense and sparse search (20 each) → fused (reciprocal rank) →
  reranked → the top 6 cards → **fit check** (the Matcher reads the cards shown for the scene's elements and decides
  strictly: fits with these parameters / almost, missing this / no). Reranking orders; the fit check decides, and
  "no" is a valid answer that triggers building. Without an index the Matcher sees the whole kit.
- **One object, one brief:** the Matcher's check flags three or more briefs in a scene that name the same thing
  first (a scooter split into seat, handlebars, front).
- **The curator** (`python -m yaadein.curator`): proposes the best Author attempt per component (judge 4+), with
  findings for the reviewer (the gift's people named in it, long texts, a close kit component, look-alikes among
  the proposals, not yet verified); **we approve or reject each one**. Approved: written into `library/kit` as a
  *candidate* (or a new version of a kit component), synced, offered by retrieval. **Verified uses** are recorded
  when a build is packaged (`kit_uses`); a candidate with 3+ can be promoted to *stable*, again by us.
- **The asset sourcer** (`builder/sourcer.py`): before a prop's first attempt, code searches Poly Pizza with the
  brief, the reranker picks the best-fitting titles, and up to 3 CC0 models are downloaded under the agreed rules
  (triangle and size limits, meshopt, credits in `assets.json`); the Author may build around one with `<KitModel>`.
  Optional: no key, no network or no fit means geometry as before.
- **Learning** (`retrieval/learning.py`): every element's search is logged (shown, chosen) with its outcome
  (verified when packaged; contradicted when the final play-through finds a problem with that element), deleted
  with the gift; counters per component and per (kind, short generic phrase, component) outlive it, with no
  personal content. With `retrieval_learning` (off until the final evals): a smoothed track record breaks close
  calls, a component contradicted for a kind of use is pushed down for that use, one slot goes to a plausible
  rarely-shown component, and verified phrases become a card's aliases.
- **The visual fit check** (`visual_fit_check`, off until the evals): a prop the Matcher says fits is rendered in
  the test studio and the vision judge compares it with the element; "not it" makes it "almost" (a new version).
- **Pruning:** `curator prune` proposes components to retire (shown often but never chosen, contradicted more than
  verified, superseded); `curator deprecate` retires one, with our decision. Gifts that use it keep working.
- With a small kit (tens of components), retrieval can simply return every card that passes the filters; the
  interface (`find_kit_candidates(element)`) stays the same as the kit grows.

**Phases**
| Phase | Adds |
|---|---|
| M3a | **built**: Director, orchestrator, code verifier (headless play-through), letter reviewer (safety + faithfulness), a simple matcher, package, preview, publish job. No Editor role yet: repairs feed the validator's issues straight back |
| M3b | **built**: the Author for props, effects and environments (fair, calibrated tests; questions to the Director), the Editor, the inspector's checks |
| M4 | **built** (§4.3.1): the kit as data, local retrieval + reranker, the curator with our approval, verified uses and promotion, pruning, the asset sourcer; retrieval learning and the visual fit check behind switches until the evals |
| later | the orchestrator as an LLM supervisor, if the signals show fixed rules making bad calls |

#### 4.3.2 As built (M3a + first M3b)
**One build state, one runner.** A build is a row in `builds` with one `BuildState` (shared fields plus a sub-state
per role: scenes for the Director, components for the Authors, texts, the verify report, the package), saved after
every change and validated before every save; `apply()` changes a copy and swaps it in only if valid. Each model
attempt is a row in `build_steps`. A worker claims the build (`locked_by`, `locked_until`); a heartbeat renews the
claim and the job's lease every minute, so a dead worker's build is free again within 3 minutes and resumes at its
first unfinished step; every save checks the claim. Agents get views of the state, never the state.

**Steps** (`builder/steps`, run in order by `orchestrator._run`):
| Step | Who | What, and how code checks it |
|---|---|---|
| design | Director | the concept made concrete, kit hidden (`design.py`): scenes, elements, camera, the one interaction, lines word for word, theme, what the letter should carry |
| match | Matcher | per element: fits / part of the setting / almost / no, with component briefs (no personal content), merged across scenes (`match.py`) |
| build_components | Authors | missing props and effects built in parallel (`author.py`, below); what still can't be built is **left out if it isn't essential** (simplify), and the setting or the touched object waits for us (the build pauses) |
| script | Director | each scene's scene description, one scene at a time, checked by the validator and against the design (`script.py`) |
| texts | Director + reviewer | the letter and sign-off; code checks the form, a reviewer model checks faithfulness, things to leave out and safety, quoting the draft; up to 2 revisions, then the build fails rather than ship an unfaithful letter (`letter.py`) |
| verify | code | the gift played headless on a 360 px phone and a laptop: every tap and hold, texts on screen and within limits, the touched object framed (on screen, not hidden, not tiny), no errors, nothing loaded from elsewhere; flagged scenes go back to the Director (2 rounds); blocking findings fail the build (`verify.py`, `verifier/playthrough.py`) |
| package | code | `builds/<id>/package/`: scene, manifest, report, the verified player build, the gift's own components |
| preview → publish | sender, then the deploy worker | the sender previews at `/gifts/<id>/preview/`, approves with a title and lock (answers hashed at once; the edit link shown once, never stored); a `publish` job ships exactly the verified package (`deployer/service.py`, `deployer/worker.py`) |

**Failing well, in order:** repair (the exact issues back to the model, at most 2 per piece) → another model (the
next in its list) → simplify (leave out what isn't essential) → wait for us (an essential component) → fail with a
clear reason. Budgets cap calls, tokens and minutes per build.

**The Author** (`author.py`): from a component brief (plus the base component's code for "almost"), a model writes
`index.tsx` and its metadata (params, footprint, animations) against the kit contract, with a kit component of
the same kind as a worked example. Code checks it (allowed imports only, nothing loaded from anywhere, no
forbidden APIs, the brief's params and animations); it is compiled into an **isolated player build** (about a
second) and rendered in the **test studio** (`kit:env/studio`, a draft no gift can use): drawn, sized to its
footprint, its animation or effect visibly changing the picture, no errors; a **vision model** then judges the
screenshots against the brief. Failures go back with exactly what went wrong; a pass with the judge's notes gets
the remaining attempts to improve; the best-scoring pass becomes `gift:<kind>/<name>@draftN`, the build's own
component (4 attempts, stopping at a 4/5 pass). **Every attempt is recorded in `author_attempts`**: brief, code,
checks, screenshots, verdict, pass/fail and why, failures included: the training data for a fine-tuned Author
later (§9).
- **Props:** drawn, sized to their footprint, the animation visibly changing the prop (played on a timer before
  the tap hint, so the hint's highlight never counts as motion), tappable.
- **Effects:** a baseline and the same view with the effect (scene-wide and cue-played), in a bright and a dark
  studio: it must change the frame and not wash it out; how subtle is the judge's call.
- **Environments:** every declared anchor registered; one scene per surface with a small known prop placed there,
  which must be visible when the camera moves to the spot.
- **Ready-made models:** the asset sourcer offers up to 3 CC0 Poly Pizza models per prop (§4.3.1).
- **Questions:** an Author may once ask the Director about its brief; the answer is name-checked and recorded in
  the build state's messages.
All thresholds are calibrated on the hand-built kit (recorded next to each constant).

**The Editor** (`editor.py`, code): the play-through's findings become one repair summary for the Director: merged
across phone and laptop, grouped by objective (what breaks the gift, framing, texts), with a lesson per rule from
`prompts/lessons.yaml` (written by us from real failures; changed only through loop 3 from then on).

**A gift's own components** are seen by every step of its build (the kit catalogue includes them), bundled into
its player build, packaged with it and published with it; promoting them into the shared kit is the curator's job
(M4).

#### 4.3.3 Photos in gifts (built, M5 slice 1: 2026-12-05)
The sender's photos appear in the gift; personal media is only ever drawn by reviewed kit code, never by code a
model wrote.
- **Kit:** three hand-built photo props, each taking a `photo` parameter: `photo_frame` (standing frame; can start
  covered and be revealed; a glow), `polaroid` (an instant print with the caption handwritten on it; develops from
  white; lifts towards the viewer), `floating_photo` (a glowing card that rises, grows and turns to the viewer: a
  signature reveal). They turn to face the camera (anchors have no direction). The runtime gives components
  `usePhoto` / `usePrint`; the player fetches a published gift's photos once after the lock (signed links expire).
- **Design:** an object may carry `"photo": "P1"`. Code checks: only the sender's photos, only on objects, once per
  scene, and every photo the concept's scene promised appears there. Without photos the prompt says so.
- **Match:** an object with a photo must FIT a kit photo component (never "almost"/"no": the Author doesn't make
  photo components, and the visual fit check skips them); code sets the parameter (`set_photos`), and the script
  step pins it again (`pin_photos`), so a model can't drop or swap a photo.
- **Manifest:** `photos: {p1: {file: media/p1.jpg, width, height, caption}}`; a caption becomes an editable
  (`photos.p1`, source `caption`) the sender can change like any text. Only photos the scenes show ship
  (`unused_photo`); files are web copies (1280 px long side, no metadata), in the package's `media/`.
- **Checks:** the validator (`unknown_photo`, `unused_photo`, `never_revealed` for a photo hidden until a reveal
  that never comes, `two_animations_at_once`, `anchor_crowded`); the play-through, after each interaction, that
  every photo is clearly seen (`photo_not_seen`) and loaded (`photo_not_loaded`), both blocking.
- **Found while building it** (and fixed in the player, for every gift): props sharing a surface stood in one spot;
  they are now spread side by side across the camera's line of sight. A prop asked to play two animations at once
  showed only the last (now a validator rule).
- Slice 2 (the photo reader in the interview, HEIC) is in §4.1. No real photo has gone through a real model yet.

#### 4.3.4 Styles (built, M5 slice 3: 2026-12-06)
Five looks, one per gift, defined once in the player (`runtime/styles.ts`) and named on the Python side
(`core/styles.py`; a test keeps the two equal). A style changes how every component is drawn without the component
knowing: its materials (through `StyledMaterial` / `KitModel`), outlines, the strength of the light, and a texture
laid over the picture (CSS, under the texts).

| Style | Materials | Lines | Over the picture | Fonts that go with it |
|---|---|---|---|---|
| `low_poly` | flat-shaded facets | none | none | sans_clean, serif_soft, rounded |
| `toon` | three hard shading steps | ink outline | none | rounded, handwritten, sans_clean |
| `pastel` | soft, pale, matte | none | a light haze | serif_soft, handwritten, rounded |
| `watercolour` | soft paint with pigment pools; part of the colour glows so hues stay clear | soft shade line | paper and a wash, darker edges | handwritten, serif_soft |
| `paper_cut` | two tones of card with a fibre | pale cut edge | paper grain | rounded, handwritten, sans_clean |

- **Outlines** are an inverted hull: each solid object drawn again from the back, pushed out by a fixed number of
  pixels. Large meshes (walls, floors) and flat or see-through ones are left alone; a fading object hides its line.
- **Components never need a new version for a style.** The two later styles build on an earlier one's materials
  (`family`): a component made for `pastel` works in `watercolour`, one made for `toon` in `paper_cut`
  (validator, retrieval filter).
- **The Director** is shown every look with what it suits, must pick one (no default), and a font that goes with it
  (code rule `font_style`). An unknown style name is refused by the scene schema.
- **Checks:** the player reports the look it applied; the play-through blocks a gift that plays in another look
  (`style_not_applied`) and warns when an outlined look drew no outlines. A browser test plays the photo gift in all
  five looks (screenshots in `var/screens/styles/`).
- Texts follow a little: paper-cut captions sit on a paper label; the letter's paper changes with the look.
- **Fonts are bundled** (2026-12-06), so a gift looks the same on every device: Lora (`serif_soft`), Nunito
  (`rounded`), Inter (`sans_clean`) in `player/src/runtime/fonts/` (Latin, regular and italic, ~20 KB each, from
  Fontsource 5.3.1, SIL OFL 1.1, licences beside them), and Caveat (`handwritten`, kit:text/handwritten). A file
  downloads only when a gift uses that font; the ending's credits name it.
- **Limits:** watercolour is a painted impression (no paint bleeding).

#### 4.3.5 Variety and polish (built, M5 slice 4: 2026-12-06)
- **Variety across gifts** (`builder/variety.py`): the Director's design prompt shows how the last 6 finished gifts
  looked (style, light, font, background colour: theme settings only, never anyone's content) and asks for a
  different look unless the memories call for one of them. Code rule `look_repeated`: the same style AND light as
  two or more of them, or as one with nearly the same background. It is asked **once**; a second design with the same
  look stands (a build never fails for variety); both outcomes are harness signals (`look_repeated`: asked, kept,
  changed). After packaging, the advisory checks: kit components nearly the same set as a recent gift
  (`similar_gift`, from M3) and every scene (3+) moving the camera the same way (`same_camera`).
- **Transitions:** a transition now covers the old scene, the scene changes behind it, and it uncovers once the new
  scene is ready (its anchors registered). Before, the cover peaked halfway and the old scene came back before a
  hard cut. Continue is hidden while a transition runs.
- **Loading:** three soft dots in the gift's colours while the first scene loads, and while a published gift's
  photos are fetched after the lock (was an empty screen).
- **Ending:** "Watch again" under the letter starts from the first scene.
- **Kit versions:** a newer *stable* version supersedes the old one for new gifts (search index, the matcher's
  fallback list, the script's text and transition lists: `kit.current`); gifts that pinned the old one keep it. A
  newer candidate supersedes nothing. The curator's pruning proposes deprecating superseded versions;
  `train_interior@1` and `petals@1` were deprecated on 2026-12-06 (gifts that pinned them keep them).
- **Kit fixes:** `env/train_interior@2` (the window glass is a point, for a text or rain; a prop placed on it was never
  visible) and `fx/petals@2` (on a phone, @1 left about ten tiny petals in a wide box, mostly outside the narrow
  upright view; @2 fits the box to the view and keeps a floor of slightly larger petals, still one draw call). The
  hand-built gift uses both.

### 4.4 Verifier (built: the play-through, M3a; the inspector, M3b)
| Check | How |
|---|---|
| Loads, plays in order | **built**: headless run through every scene and interaction; no console errors |
| Texts fit | **built**: every editable rendered on screen and within its line limit on a 360px-wide phone |
| Framing | **built**: when the camera settles, the object to touch is on screen, not hidden, not tiny |
| Faithfulness | **built for the letter** (the reviewer, §4.3.2); on-screen lines are copied from the concept by code. No personal strings in code or kit |
| Cramped framing | **built**: share of the view blocked by something much nearer than the touched object (>25% is a framing finding) |
| Storyboard match | **built, advisory**: each scene's phone screenshot vs. its design (vision model) |
| Phone performance | **load size built** (budget 5 MB; the hand-built gift loads 3.0 MB). Frame rate is not measured: a software-rendered headless browser can't measure it honestly; it needs a real phone (the probe) |
| Variety | **built, advisory**: 80%+ of the kit components in common with a recent verified gift is a warning |

### 4.5 Publisher (built, M0: `deployer/publish.py`)
A deterministic job, run only after the sender approves:
```
validate the scene description and texts against the kit
build the player once and freeze it into the gift (version = package version + content hash)
copy the player build, scene description, manifest and media to storage (private paths)
register the gift: link code, edit-key hash, lock settings (scrypt-hashed answers), reveal time, public.json
generate the link preview image
smoke-test the LIVE link: page loads, player code loads, content refused without unlocking, a wrong answer
  refused, the right answer unlocks, the content matches
pass → gift link + private edit link · fail → roll back files and record (never a broken link)
```
In M0 it runs as a CLI for hand-built gifts (`python -m yaadein.deployer.publish <folder> …`). The queue job in the
deploy worker, retries and alerts come with M3, when builds produce gifts to publish. The phone-layout check
belongs to the verifier (§4.4).

---

### 4.6 The sender app (built, 2026-12-05)
Plain HTML, CSS and JavaScript in `api/static/` (no framework, no build step; React stays only in the player),
mobile-first, system fonts only, served under the sender's cookie path. Two halves:
- **Making** (`/make`, then `/gifts/<id>/make`): basics (names, relationship and occasion as chips), the interview
  as a chat (reply chips, skip, "that's enough", the checkpoint), photos with captions and their memory, device and
  vibe as big choices, the ideas as swipe cards, refining (tweak chips or own words, versions to go back to), then
  "make this gift".
- **Finishing** (`/gifts/<id>/finish`): building progress, the preview in a phone frame, every text with its limit
  (saved through the limits and the safety check), the lock, approve, the gift link and the edit link shown once.
The old page at `/` stays a test harness for development.

## 5. Runtime: how a gift runs
Building happens on our servers once; rendering happens entirely in the recipient's browser. The server never
renders 3D: it serves files and guards personal content.

1. `GET /g/<code>`: a small page with `public.json` only (title, preview image, lock question). Link previews in
   chat apps read this.
2. The lock screen appears quickly (or a countdown before the reveal time); the player's code downloads with it.
3. `POST /api/g/<code>/unlock`: the server checks the answer (normalised: case, accents, punctuation and spacing
   forgiven for questions; passwords exact; alternatives allowed) and the reveal time; **rate-limited** (5 failures
   per visitor and 60 per gift in 15 minutes); returns a token signed by the server, valid two hours (kept for
   the tab, so a reload doesn't ask again). The unlock tap also unlocks audio playback on phones.
4. `GET /api/g/<code>/content` with the token: the scene description, the texts and **signed media URLs**
   (ten minutes).
5. The player renders: React mounts, R3F creates the canvas, three.js draws on the device's GPU. A quality level
   is picked from the device and adjusted by an fps watchdog (≥ 30 fps on a mid-range phone). Devices without
   WebGL get a simple 2D story version.

Budgets: lock screen visible < 2s on 4G; whole gift ~3–5 MB, streamed; ≥ 30 fps mid-range phone, 60 desktop.
The sender's preview and the edit page use the same player (with the sender's token).

| Endpoint (built, M0) | Purpose |
|---|---|
| `GET /g/:code/` | the gift page: player + `public.json` only (link-preview tags, noindex) |
| `POST /api/g/:code/unlock` | checks the answer, rate-limited; returns a short-lived token |
| `GET /api/g/:code/content` | with a valid token, after the reveal time: scene, texts, signed media URLs |
| `GET /edit/:code#key=…` | the sender's edit page; the key stays in the URL fragment (never sent to a server, never in logs or referrers) and goes in an `X-Edit-Key` header, checked against its hash |
| `GET/PATCH /api/g/:code/editables` | the texts with their limits; validated edits (limits, no links, no control characters), live immediately. A content-safety check on edits is still to come |
| `DELETE /api/g/:code` | the sender deletes the gift: files removed, the record kept as a tombstone with nothing personal (the code is never reused) |

---

## 6. Languages (deferred)
English only for now (§1). When languages come back, the rules from draft 1 still apply: Latin-script typing
(Manglish, Hinglish) must be understood; drafts are written natively, not translated; **Indian-script text is laid
out by the browser** (HTML overlays or canvas textures), never by WebGL text libraries until verified; fonts are
subset per gift; native speakers review samples.

---

## 7. Privacy, safety and copyright
- Personal content never enters code, the kit, prompts, lessons or another gift (enforced by the leakage check,
  §8).
- Photos: all metadata (including GPS) removed from stored copies. Media private, served by signed URLs after
  unlock.
- Sender deletion removes the package, manifest, media and records.
- **Free-tier models may train on prompts:** only fictional data is sent while we're on free tiers; real senders
  require paid tiers.
- Safety checks at the interview, the concept and the build; a report link on every gift.
- Copyright: licence-free music and assets only; a copyrighted song becomes its name plus a "play it" link, or a
  similar original track.
- Compliance with India's DPDP Act (consent, purpose limits, deletion).

---

## 8. Harnesses that heal and improve
All three stages are harnesses: intake and concepts are **constrained** (the code decides almost everything);
the builder is **open-ended** (tools, sandbox, long loops). All follow the same three loops, adapted from the
research in [harness-papers.md](research/harness-papers.md):

1. **Within a run (self-healing)** (built for intake and concepts): validators → precise corrections → targeted
   repair → fallbacks that keep the core.
2. **Across runs (signals)** (planned): every rule break, repair, fallback, judge finding and sender signal (skips,
   re-dos, tweaks, which ideas get picked) is recorded in `harness_events` and summarised in a harness-health
   report (which rules break most, which repairs fail, which rules or lines never help).
3. **Across harness versions (the change protocol)** (planned):
   - every change is **atomic and tagged** (component: prompt line, validator rule, topic set, kit component,
     lesson; plus its hypothesis), recorded in an edit history with its measured effect
   - a **leakage check** rejects changes containing persona or sender details
   - evals run on **practice personas** with repeats; the **noise band** is measured first by repeating the
     unchanged harness, and gains inside it don't count
   - **acceptance gates:** no objective gets worse beyond the noise band; extra tokens must be justified by the gain
   - confirmed on **held-out personas**, then **approved by a human** (until the gates are trusted)
   - a **pruner** periodically removes rules, lessons and prompt lines that never showed a gain

**Objectives, kept separate and never averaged:** faithfulness · variety (within and across gifts) · feel and
quality (human ranking) · phone performance · cost (tokens, time) · sender behaviour.

**Evals today:** fictional personas (`evals/personas/`) and briefs (`evals/briefs/`); the concept-diversity runner
(`evals/runners/concept_diversity.py`: memory overlap, distinct peaks, inventions, issues, timing, calls, blind
sets for human ranking). Planned: an intake runner, more personas split into practice and held-out sets, build
golden gifts.

---

## 9. Milestones

| # | Milestone | Status |
|---|---|---|
| **Intake** | state machine, topic sets, photos + captions, concurrency safety, tests | **built**; photo reader and HEIC in M5 (voice planned) |
| **Concepts** | target, vibe, plan strategy, feasibility checks, judge, refinement, accept → build job | **built** (own-idea input, cross-gift variety planned) |
| **Harness loops 2–3** | `harness_events`, health report, intake eval runner, practice/held-out personas, noise baseline, change protocol | **built**; the final evals wait for the end of the build |
| **M0** | Gift Player + seed scene kit + **one hand-built gift** ("The Chennai Mail Promise", photo-free) from a hand-written scene description; recipient API (server-side lock, reveal time, content gating); publish job; edit link for texts; capability probes on a real phone and laptop | **built**, except the phone probe run (laptop: 57–60 fps everywhere; `docs/research/probes.md`) |
| **M3** | Builder: M3a (Director, orchestrator, verifier, safety), then M3b (Author, sandbox component tests, Editor, inspector); §4.3 | **built** (M3a; M3b: the Author for props, effects and environments). Results: `docs/reports/2026-12-02-builder.md` |
| **M4** | Kit growth and search: Qdrant matching, curator, asset sourcer, promotion, pinning, pruning | **built** (§4.3.1); retrieval learning and the visual fit check behind switches. 10 Author-made components approved into the kit |
| **M5** | (1) photos in gifts, (2) photo-aware interview + HEIC, (3) styles, (4) variety and polish; languages when models allow | **built** (2026-12-06): photos (§4.3.3), the photo reader (§4.1), styles (§4.3.4), variety and polish (§4.3.5). Languages and voice wait |
| **M6** | Private beta (paid models): real senders, operator review of every gift | later |

**Later: fine-tuning the Author (agreed 2026-11-29).** The Author's step decides the final quality most. In order:
(1) the Author with a strong model and the render loop (built, M3b); (2) every attempt recorded training-ready from
its first day (built: `author_attempts`); (3) fine-tune when there are ~300+ verified components and a measured
reason (contract breaks on the first try, cost or latency per gift, kit house style): distil from an open-weight
teacher (licence-safe), filtered by our verifier; LoRA on a ~7–14B coder (up to ~32B) fits the Kaggle TPU (128 GB);
serving it needs its own GPU hosting, compared against a paid API.

---

## 10. Decisions for M0 (2026-11-25)
- **Story flow:** tap to continue.
- **Seed kit style:** a mix of styles (e.g. low-poly, toon, dreamy pastel), each component following the gift's theme.
- **Music:** free-licence tracks to start.
- **Lock:** both a personal question (with accepted answers) and a password are supported; the sender chooses
  **after the build**, at publishing (human in the loop).
- **Devices:** tune for the laptop first, then the phone.

## 11. Open questions
1. Link format: a code path, a personal subdomain, or both
2. Gift lifetime: forever or a set period
3. Hosting for the API and workers (container platform) and for gift files (object storage + CDN)
4. The builder's state flow, checkpointing and failure handling (resume after a crash, partial results)
5. How much operator review is required before a gift is sent, in the beta
6. When to move to paid models (required before real senders)
7. Whether the orchestrator becomes an LLM supervisor with tools (later, based on signals)
