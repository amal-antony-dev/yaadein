# Yaadein — Design

*Draft 1 · 2026-11-22 · Status: for review · Requirements: [REQUIREMENTS.md](REQUIREMENTS.md)*

---

## 1. Overview

```
 Sender (phone)                                        Recipient (phone)
     │                                                         ▲
     ▼                                                         │ gift link
 ┌──────────────┐   ┌─────────────────────────────────────┐   ┌──┴──────────────┐
 │ Sender app   │──▶│ Agent backend                        │   │ Gift Player     │
 │ interview,   │   │  1 Interviewer  → Gift Brief         │   │ (shared runtime)│
 │ storyboard,  │◀──│  2 Concept + Feasibility → Storyboard│   │  + gift bundle  │
 │ preview,     │   │  3 Build agent  → Gift bundle        │   │  + manifest     │
 │ edit link    │   │  4 Verifier     → report             │   │  + media        │
 └──────────────┘   │  5 Publisher    → live links         │   └──▲──────────────┘
                    └──────┬───────────────┬───────────────┘      │ unlock (server-side)
                           │               │                 ┌────┴────────────┐
                    ┌──────▼─────┐  ┌──────▼──────┐          │ Gift API        │
                    │ Library    │  │ Build       │          │ unlock, content,│
                    │ bases,     │  │ workers     │          │ edits, reveal   │
                    │ techniques,│  │ (sandbox +  │          └────┬────────────┘
                    │ docs (RAG) │  │ headless    │               │
                    └────────────┘  │ browser)    │       ┌───────▼────────┐
                                    └─────────────┘       │ DB + object    │
                                                          │ storage        │
                                                          └────────────────┘
```

**The main ideas:**
1. **Cheap until accepted.** Interview, concepts and refinement work on data and storyboard cards. The expensive build happens once.
2. **Objects are memory, experiences are fresh.** Reusable parts come from the base library and are derived into something new; the story, flow, style and signature moment are made fresh every time.
3. **Content is separate from code.** Personal content lives in the gift's manifest and media, never in its code. This makes edits instant and privacy enforceable.
4. **The agent decides, code carries out risky actions.** Building happens in a sandbox; publishing is a fixed tool.
5. **Verify everything, then show the sender.**

---

## 2. Technology

| Layer | Choice |
|---|---|
| Frontend framework (everything) | **React** + TypeScript + Vite |
| 3D | **React Three Fiber** + **drei** (on Three.js); the **only** 3D engine |
| Effects | @react-three/postprocessing |
| Physics (optional) | @react-three/rapier |
| Animation timing | GSAP |
| 2D animation | Lottie |
| Audio | Howler.js |
| UI / overlays | React + Tailwind |
| Backend API | Hono (TypeScript), deployable to Vercel or Cloudflare |
| Database | Postgres + **pgvector** (library search) |
| Object storage | Vercel Blob or Cloudflare R2 (S3-compatible interface) |
| Build workers | Containers with Node, a headless Chromium and the pinned toolchain (Vercel functions are too short-lived for builds) |
| Job queue | Postgres-backed job table to start; a managed queue later |

**Version pinning:** the Gift Player runtime pins exact versions of every library. All gifts build against the same pinned set; upgrading is a deliberate migration, tested against existing gifts.

---

## 3. Data model

### 3.1 Gift Brief (from the interview)

```ts
type GiftBrief = {
  id: string
  occasion: "birthday" | "anniversary" | "proposal" | "apology" | "congrats" | "other"
  relationship: string                    // partner, mother, friend…
  tone: string[]                          // romantic, funny, warm…
  recipient: { name: string; nickname?: string }
  languages: { primary: string; scriptPreference: "native" | "as-typed" }
  reveal: { at?: string; lock?: { kind: "none" | "password" | "question"; question?: string;
            answers?: string[] } }
  media: { id: string; kind: "photo" | "voice"; takenAt?: string; place?: string;
           story?: Fact }[]
  memories: { id: string; title: Fact; place?: Fact; detail?: Fact }[]
  insideJokes: Fact[]
  favourites: Record<string, Fact>
  vibe: { mood: string; setting?: string }
  message?: Fact
  avoid: Fact[]
}
type Fact = { value: string; lang: string; source: SourceRef }   // every fact knows its origin
type SourceRef = { kind: "answer" | "voice" | "photo" | "draft-accepted"; ref: string }
```

### 3.2 Concept and storyboard

```ts
type Concept = {
  id: string; version: number; parentVersion?: number
  title: string; summary: string
  emotionalCore: string                  // e.g. "a journey of discovery through our memories"
  style: StyleSpec
  scenes: SceneCard[]
  feasibility: { part: string; status: "green" | "yellow" | "red"; note: string;
                 alternative?: string }[]
  estimate: { buildMinutes: number; customParts: number }
}
type SceneCard = {
  id: string; title: string; whatHappens: string
  uses: { contentRefs: string[]; baseCandidates: string[] }   // brief facts + library hits
  preview: { image: string }               // composited from base thumbnails; generated only if custom
  signatureMoment?: boolean
}
type StyleSpec = { artStyle: string; palette: string[]; lighting: string; fonts: string[];
                   motion: string; fx: string; seed: number }
```

### 3.3 Gift bundle and manifest (what the build produces)

```
gift/<giftId>/
  bundle/            compiled scene code (ES modules); imports the shared runtime; NO personal content
  manifest.json      structure + editable content + reveal settings  (private until unlocked)
  media/             photos, voice (private until unlocked)
  public.json        what the link may show before unlocking: preview image, title, lock question
  report.json        verification results
```

```ts
type Manifest = {
  giftId: string; runtimeVersion: string; bundleEntry: string
  theme: StyleSpec
  scenes: { id: string; module: string; props: Record<string, unknown> }[]
  editables: Editable[]                    // what the sender may change after publishing
  media: { id: string; url: string; slot: string }[]
  audio?: { music?: string; voiceNote?: string }
}
type Editable = {
  id: string                               // e.g. "scene2.shell1.caption"
  kind: "short-text" | "long-text" | "lock" | "datetime" | "photo-slot"
  value: string; lang: string
  constraints: { maxChars?: number; maxLines?: number; box?: { w: number; h: number } }
  source: SourceRef                        // faithfulness: where the original value came from
}
```

Scene code reads content **only** through the runtime: `useEditable("scene2.shell1.caption")`, `useMedia("slot-3")`. The verifier rejects a bundle whose code contains personal strings from the brief.

### 3.4 Library entries

```ts
type LibraryEntry = {
  id: string; kind: "object" | "environment" | "effect" | "interaction" | "technique"
  name: string; description: string; tags: string[]
  code: string                             // path to working source
  params: JsonSchema                       // settings it already supports
  screenshots: string[]                    // several angles / states
  perf: { triangles: number; drawCalls: number; fpsMidPhone: number; kb: number }
  styleCompat: string[]                    // art styles it supports
  parentId?: string                        // variant of another base
  embeddings: { text: number[]; image: number[] }
  stats: { uses: number; firstTryPass: number; lastUsed: string }
  status: "seed" | "approved" | "candidate" | "retired"
}
```

Library entries **never** contain personal content. A new part is stripped of personal content and reviewed before it can become `approved`.

---

## 4. The stages

### 4.1 Interviewer → Gift Brief

- A conversational agent with a fixed question plan (quick or deep path), plus **follow-ups** generated from earlier answers.
- Tappable answers where possible, free text or voice otherwise.
- **Voice:** speech-to-text that supports Indian languages, then extraction into `Fact`s.
- **Photos:** EXIF (date, place) and a vision pass (who appears often, setting, mood, quality) to pick the best photos and suggest which ones to ask about.
- **Output:** a schema-validated `GiftBrief`. Every fact carries its `source`.
- **Model:** a fast, cheap model; vision for photos.

### 4.2 Concepts, feasibility and refinement → accepted storyboard

1. **Retrieve:** search the library with the brief's main ideas (memories, places, objects, mood) and any reference images (image embeddings).
2. **Propose:** 2–3 concepts, each with an emotional core, a style spec and scene cards. Or, if the sender brings an idea, turn it into a concept.
3. **Feasibility:** classify each part against the **capability catalogue** (the library plus known limits): 🟢 / 🟡 / 🔴. For 🔴, propose an alternative that keeps the emotional core. Checks cover technical, phone performance, assets, copyright, capability and safety.
4. **Previews:** compose scene card images from base thumbnails plus the sender's own items (photos, names in the chosen script). Generate an image only for 🟡 parts.
5. **Refine:** each sender message produces a new concept version (diff applied, only changed parts re-checked). Conflicts are pointed out. Turns are capped.
6. **Accept:** the concept version is frozen, and the build is queued.

**Model:** a strong reasoning model for concepts and feasibility; cheap for previews and diffs.

### 4.3 Build agent → gift bundle

Runs on a **build worker**, in a **sandbox** with the pinned runtime, a project template and these tools:

| Tool | Purpose |
|---|---|
| `search_bases(query, image?)` | Find objects, environments, effects, interactions |
| `get_base(id)` | Fetch a base's code, params and screenshots |
| `search_techniques(query)` | Proven patterns: shaders, particles, camera rigs, text effects, interactions, performance tricks |
| `search_docs(query)` | Docs, type definitions and examples for the **pinned** library versions |
| `read_file` / `write_file` / `edit_file` | Only inside the gift workspace |
| `typecheck_and_build()` | TypeScript and Vite build; errors returned |
| `render(scene?, device?)` | Headless browser: screenshots, console errors, fps, timings |
| `check_scene(sceneId)` | Vision comparison against the storyboard card, plus content checks |

**Loop:**
```
plan:    accepted storyboard → build plan
         (per part: reuse-as-is | derive-from-base | create-new; plus the fresh experience code)
for each part:
   reuse/derive → adapt params → code edits → new sub-parts (from techniques)
   create-new   → from techniques + docs
write the experience layer: scene flow, transitions, camera choreography, signature moment,
                            style application, reading all content via useEditable / useMedia
verify loop (max N rounds):
   typecheck_and_build → render on phone + desktop profiles → check every scene
   → fix the failures
pass → package bundle + manifest + editables → preview for the sender
fail → simplify the failing part (keep its core) or swap in the nearest base
       → if the experience changes, ask the sender to approve the fallback
```

**Model:** the strongest coding model for writing and fixing; a vision model for checks. Limits on rounds, tokens and cost per gift.

### 4.4 Verifier (also used after edits)

| Check | How |
|---|---|
| Builds and loads | Typecheck, build, no console errors |
| Every scene plays in order | Scripted run through scenes and interactions |
| Content present and readable | All editables rendered, not cut off, correct script shaping |
| Faithfulness | Every content value traces to the brief or storyboard; **no personal strings in the code** |
| Storyboard match | Vision model compares each scene screenshot with its card |
| Phone performance | fps and load time on a mid-range phone profile (CPU and GPU throttling, 4G) |
| Quality | Vision model scores polish and fit with the vibe (advisory; operator review early on) |
| Variety | Image-embedding similarity with recent gifts; above a threshold, flag it |

### 4.5 Library growth

After a successful build, each **created** or **derived** part is a candidate:
1. Strip personal content; generalise names and params.
2. Check it's reusable and not a duplicate (embedding similarity with existing entries).
3. Re-verify it alone, in several art styles if it claims to support them.
4. Operator approval (early on) → `approved`; otherwise `candidate`, then discarded.
5. Derived entries keep `parentId`. Usage and pass-rate stats drive pruning.

**Cold start:** before launch, seed about 30–50 bases by hand and by running the build agent on synthetic briefs. Keep only the approved results.

### 4.6 Publisher → live links

A fixed, deterministic tool, called only after the sender approves:
```
upload bundle + manifest + media to object storage (private paths)
register the gift: id, edit-key hash, lock settings, reveal time, public.json
generate the link preview image
smoke-test the LIVE link: loads, unlock works, phone layout OK
pass → return gift link + private edit link
fail → retry; on repeated failure roll back and alert; the sender never gets a broken link
```

---

## 5. Hosting and the Gift API

**One platform deployment** (the sender app, the Gift Player runtime and the Gift API) is deployed rarely. **Each gift is published as files plus a database record**, with no per-gift platform deployment. This avoids deployment limits and retention rules, and makes edits instant.

| Endpoint | Purpose |
|---|---|
| `GET /g/:id` | The gift page: the runtime, plus `public.json` only (preview, lock screen) |
| `POST /api/g/:id/unlock` | Checks the answer (normalised, alternatives allowed), **rate-limited**. Returns a short-lived token. |
| `GET /api/g/:id/content` | With a valid token, and after the reveal time: the manifest and **signed media URLs** |
| `GET /edit/:id?key=…` | Sender edit page (key checked against its hash) |
| `PATCH /api/g/:id/editables` | Validated edits: constraints, safety and language checks; saved immediately; async re-verification |
| `DELETE /api/g/:id` | The sender deletes the gift and all its media |

- **Server-side lock:** nothing personal reaches the browser before unlocking.
- **Reveal time:** enforced by the server, not only by the page.
- **Links:** an unguessable code (`/g/x7k2p9q4`); a personal subdomain is an open question.
- **The edit page** renders a live preview and measures text fit in the browser before saving; the server also validates length and line limits.

---

## 6. Languages and text rendering

- **Input:** speech-to-text and text understanding for English and Indian languages, including **Latin-script typing** (Manglish, Hinglish). Transliteration to the native script is offered, never forced.
- **Writing help:** "help me write it" drafts directly in the chosen language and register, not translated from English.
- **Rendering (important):** Indian scripts need proper shaping (joined letters, vowel signs). Many WebGL text libraries draw glyphs without full complex-script shaping, which can break Malayalam or Hindi. **Design rule: Indian-script text is laid out by the browser**, as HTML/CSS overlays positioned in the scene (drei `<Html>`), or drawn to a canvas texture by the browser and placed in 3D. SDF 3D text is used only for scripts confirmed to render correctly. *(To verify early in M0, with each target script.)*
- **Fonts:** Noto families for each script, **subset per gift** to the characters actually used, to keep downloads small.
- **Verifier:** screenshots of each script are checked for broken shaping; in early phases a native speaker reviews samples.
- **Editables** carry a `lang`, so edits keep the right font and checks.

---

## 7. Privacy, safety and copyright

- Media stored encrypted at rest, private paths, served only through signed URLs after unlock.
- **No cross-gift reuse:** personal content never enters code, the library or another gift.
- Sender deletion removes the bundle, manifest, media and records.
- **Safety checks** at the interview, the concept and the build: no explicit, harassing, impersonating or hateful content; extra care around minors; a report link on every gift.
- **Copyright:** licence-free music and assets only; requests for copyrighted songs or characters get an alternative (for example, the sender records themselves singing).
- Compliance with India's DPDP Act (consent, purpose limits, deletion).

---

## 8. Observability and evals

- **Tracing:** every agent step, tool call, model, tokens, cost and duration, per gift.
- **Eval suites:**
  - **Interview extraction:** synthetic interviews (including mixed-language and voice) → expected briefs.
  - **Feasibility:** a set of sender ideas with expected classifications and core-preserving alternatives.
  - **Build:** a fixed set of synthetic briefs and storyboards, rebuilt on every agent or library change, measuring first-try pass rate, fix rounds, faithfulness, storyboard match, fps, cost and time.
  - **Variety:** pairwise similarity across the build suite.
  - **Ablations:** with and without the base library, techniques RAG and the vision check.
- **Human review:** an operator sees every gift in the private beta.

---

## 9. Milestones

| # | Milestone | Proves |
|---|---|---|
| **M0** | Gift Player runtime, **one hand-made gift**, publishing, server-side lock, reveal time, **edit link for texts**, Indian-script rendering test | The foundation: a working link the sender can edit |
| **M1** | Interview (quick and deep path, voice, photos, languages) → Gift Brief | Non-technical input becomes structured, faithful data |
| **M2** | Concepts, feasibility, storyboard cards, refinement → accepted concept | The cheap stage works and keeps the sender's intent |
| **M3** | Build agent v1 (creating from scratch with techniques and docs RAG) and the verifier | The agent can build verified gifts |
| **M4** | Base library: seeding, search, derive, growth rules | Reuse improves pass rate, cost and time (measured) |
| **M5** | Variety measures, styles, polish, multilingual quality | Gifts stay distinct and native-language gifts feel natural |
| **M6** | Private beta: friends and family, operator review of every gift | Real senders, real recipients |

---

## 10. Open questions

1. Link format: a code path, a personal subdomain, or both
2. Gift lifetime: forever or a set period
3. Hosting: Vercel (Pro for a product) or Cloudflare
4. Speech-to-text and language providers that do Indian languages well (to evaluate)
5. Which agent framework runs the build loop (for example the Claude Agent SDK, or our own loop)
6. Where build workers run (a container platform or our own server)
7. The first art styles and seed bases
8. How much operator review is required before a gift is sent, in the beta
