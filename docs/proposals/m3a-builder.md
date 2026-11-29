# M3a proposal: the first builder (for review)

Status: **proposal, 2026-11-28.** Nothing is built yet. Once agreed, the accepted parts move into DESIGN.md §4.3
and this file is deleted.

## What M3a does
An accepted concept becomes a playable gift without us writing the scene description by hand:
the **Director** (a model) designs the gift and writes the scene description and texts; **code** validates every
piece, sends precise corrections, plays the result headless and packages it; the sender previews and approves; the
publisher (built in M0) publishes it.

**Not in M3a:** the Author (models writing new components: M3b), Qdrant matching, the curator, the visual
inspector, photos. When the kit lacks something the design needs, M3a **flags it for us to build by hand** and the
build waits.

## 1. How a build runs: steps and checkpoints
A build is a state machine owned by code (like intake and concepts), run by a separate **build worker** from the
existing `build` job that accepting a concept already queues. Every step's result is saved before the next one
starts, so a crashed worker's job is picked up by another worker and **resumes at the first unfinished step**.

| # | Step | Who | Output (saved) | Checked by code |
|---|---|---|---|---|
| 1 | **Design** (kit hidden) | Director | per scene: setting, objects, effects, camera, the interaction, the beat; pacing; theme; the signature moment | same scenes as the concept, one signature moment, every scene has an interaction, every line on screen comes from the concept |
| 2 | **Match** | a small model + code | per design element: `fits` (component + parameters), `almost` (what's missing), or `no` | the component exists, its parameters pass its schema |
| 2b | **Build components** (in parallel) | Authors in M3b; **us, by hand, in M3a** | each missing or changed component, from its component brief | the kit consistency tests, a render of its test scene |
| 3 | **Script**, one scene at a time | Director | that scene's part of the scene description | the existing validator (anchors, cues, kinds, parameters), per scene |
| 4 | **Texts** | code + Director | the manifest: the concept's on-screen lines copied word for word by code; the letter and sign-off drafted by the model | length limits, safety check, faithfulness to the brief |
| 5 | **Verify** | code | report: plays start to finish headless, every tap and hold works, no console errors, texts fit a 360 px phone, screenshots | (this is the check) |
| 6 | **Package** | code | `scene.json`, `manifest.json`, `report.json`, screenshots | publish-ready (M0 format) |
| 7 | **Preview → approve → publish** | sender, then the publisher | the sender watches a private preview, chooses the lock, approves; publishing becomes a queued job | the publisher's own checks and live smoke test (M0) |

New tables (plain SQL, one migration): `builds` (gift, concept, status, current step, budgets used) and
`build_steps` (step, scene, output, issues, model, tokens, seconds, attempt). Payloads hold ids only; the outputs
hold the gift's content and are deleted with the gift.

### The build state (one per build, owned by the orchestrator)
One state object, saved after every change (JSON in the `builds` row; each step's raw output in `build_steps`).
Shared fields plus a sub-state per agent role:

```python
class ComponentState(BaseModel):          # one per component an Author builds (M3b; by hand in M3a)
    brief: ComponentBrief                 # what to build: element, params, anchors, style; NO personal content
    status: Literal["waiting", "building", "testing", "done", "failed", "by_hand"]
    ref: str | None = None                # gift:prop/kolam@draft1 once it exists
    attempts: int = 0
    findings: list[Finding] = []

class SceneState(BaseModel):              # one per scene the Director scripts
    design: SceneDesign
    matches: list[Match] = []             # each element: fits / almost / no
    script: dict | None = None
    repairs: int = 0
    issues: list[Issue] = []

class BuildState(BaseModel):
    gift_id: UUID
    concept_id: int
    step: Literal["design", "match", "build_components", "script", "texts", "verify",
                  "package", "preview", "done", "needs_component", "failed"]
    design: GiftDesign | None = None      # theme, pacing, signature moment
    budget: Budget                        # calls, tokens, minutes used vs. allowed
    messages: list[AgentMessage] = []     # clarify / review / blocker, routed by the orchestrator
    scenes: list[SceneState] = []                     # Director
    components: dict[str, ComponentState] = {}        # Authors, keyed by element id
    texts: TextsState | None = None                   # Director + safety check
    report: VerifyReport | None = None                # Verifier
```

Rules:
- **Agents get a view, never the state.** The orchestrator builds each agent's input from the state (the Director
  gets the brief and concept; an Author gets only its component brief, so it never sees personal content), checks
  what comes back, and writes it in. Nothing else changes the state.
- **One runner per build, without holding a connection.** The worker claims the build with a conditional update
  (`locked_by`, `locked_until`); a heartbeat renews the claim and the job's lease every minute. A dead worker stops
  renewing, so its build is free again within 3 minutes and its job is retried. Every save checks the claim, so a
  worker that lost it can't overwrite the new owner; the heartbeat also stops such a run mid-step.
- **Nothing invalid is saved.** The state is validated after every step and before every save; `apply()` changes
  a copy and swaps it in only if valid (all or nothing). An invalid state fails the build cleanly and keeps the last
  good state in the database, so it stays resumable.
- **Agents never talk directly.** Typed messages (`clarify`, `propose_alternative`, `review`, `request`,
  `blocker`) go through the orchestrator, which records them in `messages` and limits the rounds.

### Components build in parallel
After Match, every `almost` and `no` becomes a component brief, and the components build **in parallel**:
- **Deduplicated first:** the same new thing needed in several scenes, or several changes to one kit component,
  becomes one brief that covers every use.
- **No dependencies by contract:** a new prop on a new environment needs only the anchor's size, which the brief
  states; both build at once.
- **Results are applied one at a time** under the build's lock, in whatever order they finish.
- **Capped at 3 at once** (configurable): parallel Authors share the free-tier limits, which the rate limiter
  queues anyway.
- **One failure doesn't stop the rest:** it retries or becomes `by_hand`; scripting starts when every component is
  `done`.
- In M3a there is no Author: the build pauses at `needs_component` with the component briefs, we build them by
  hand from those briefs, and resume. M3b replaces us with Authors, against the same briefs.

**Why per-scene steps instead of one big Director call:** each call stays small and checkable ("code decides, the
model writes small pieces"), a failure is repaired for one scene, not the whole gift, and a resumed build loses at
most one scene's work.

## 2. When something fails
Within a build, in this order, never looping forever:
1. **Repair:** the validator's issues go back to the Director as precise corrections. At most **2 repairs** per step.
2. **Simplify:** drop the failing element if the concept marked it optional, or use the concept's own
   **alternative** (concepts already carry one for every yellow/red part).
3. **Flag a missing component:** an element the kit can't do (`no` from Match) stops the build at
   `needs_component`, with a plain list for us ("a kolam drawn on the floor, scene 2"). We build it by hand, then
   resume the build. In M3b the Author does this.
4. **Budgets:** per build, a cap on model calls, tokens and minutes. Over budget → the build stops as `failed`,
   and the sender gets a gentle message plus the option to go back to the ideas.

Crash or restart: the job's lease expires, another worker claims it and resumes from the saved steps. Every repair,
simplification, flag and failure is a harness event (no personal content), so the health report can see which
rules break most.

## 3. Which models
A one-call Director needs about **9–10K tokens** (brief ~2K, concept ~1.5K, kit cards ~2K, instructions ~2K,
output ~2K). Groq's free tier allows **8K tokens a minute per model**, so a single call wouldn't fit at all.

**Recommendation:** run the Director on **Gemini** (3.6 flash, with flash-lite as the fallback), and the small
calls (match fit check, safety, faithfulness) on Groq **gpt-oss-20b**. Before locking it, run both Gemini models on
the 4 fictional briefs and compare. Real senders still need paid tiers.

## 4. What the sender sees
- Progress over the existing live stream, in plain words: "Designing your scenes…", "Building scene 2 of 4…",
  "Checking that everything plays…". A build takes a few minutes (free-tier limits make it slower).
- When it's ready: a **private preview** that plays the gift exactly as the recipient will see it.
- Then the M0 decisions apply: the lock (question or password) is chosen at publishing, and after the build only
  texts can be changed.
- If the build waits for a component (`needs_component`), the sender sees "We're putting the finishing touches on
  your gift" while we build it.

## 5. How we know it works
- **Golden test:** the Rohan & Kavu brief's accepted concept → the Director's gift, compared with our hand-built
  "Chennai Mail Promise": does it validate, does it play, what got flagged.
- **All 4 fictional briefs:** valid on the first try, repairs per scene, elements flagged, tokens, time, and
  screenshots for us to judge.
- Unit tests run with a fake model (no external calls); the real-model runs are evals, never the normal test suite.

## 6. Build order (each slice a commit, tests green)
1. `builds` / `build_steps` tables, the build state machine and the worker, with a fake model.
2. Design and Match.
3. Script with per-scene repair.
4. Texts, safety and faithfulness.
5. Verify (the headless play-through as a module) and Package.
6. Sender preview, approve, publish as a queued job.
7. Evals on the 4 briefs, then a write-up of the results.

## 6b. Later: fine-tuning the Author (agreed 2026-11-29)
The Author's step decides the final quality most. Plan, in this order:
1. **M3b Author with a strong model and a render loop:** build, render headless, screenshot, a vision model judges,
   best of several attempts. This is what lifts visual quality; fine-tuning on code alone mostly teaches the
   contract, not the look.
2. **From M3b's first day, record every attempt training-ready:** the component brief (no personal content by
   design), the code, its screenshots, its scores, pass/fail and why. Failed attempts are kept too.
3. **Fine-tune when there are ~300+ verified components and a measured reason** (contract breaks on first try,
   cost or latency per gift, kit house style). Distil from an open-weight teacher (licence-safe), filtered by our
   verifier. LoRA on a ~7–14B coder (up to ~32B) fits the Kaggle TPU (128 GB, JAX or PyTorch/XLA). Serving it
   needs its own GPU hosting, to compare against a paid API.

## 7. Decisions for you
1. **Per-scene steps** (above) rather than one big Director call. *Recommended.*
2. **Missing components pause the build** with component briefs, and we build them by hand until the Author
   exists (M3b), against the same briefs (keeps "quality is never traded for reuse"). The alternative is a
   "closest stand-in" fallback, which ships faster but weaker gifts. *Recommended: pause with briefs.* Honest
   expectation: the Director designs freely, so **most early builds will pause here**; those briefs are the
   Author's future input and show which components to build first.
3. **Director on Gemini** (3.6 flash, flash-lite fallback), small checks on Groq gpt-oss-20b, confirmed by the
   evals. *Recommended.*
4. **Repair limit 2 per step**, then simplify, then fail with budgets. *Recommended; tune from the evals.*
5. **The sender preview** uses the same player with the sender's session (no lock), before publishing.
   *Recommended.*
