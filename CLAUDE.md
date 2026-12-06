# Yaadein: context for Claude

Yaadein ("memories" in Hindi) is an AI agent that turns a person's memories into a private, interactive 3D web gift. The sender gets a link to share and can edit the texts after it's live. Read `docs/DESIGN.md` (draft 2, the current state: what's built and what's planned) and `docs/REQUIREMENTS.md` before making changes. Both are under review by the user. Research notes live in `docs/research/`.

## Where the idea came from
The user hand-made an interactive 3D website for an important person's birthday, behind a private password. She loved it and asked where it was made, assuming some platform does this.

## Decisions already made (don't reopen without the user)
- **Scope:** personal gifts first (birthdays, anniversaries…). Wedding invites maybe later. **No business or pricing work for now.**
- **English only for now.** Indian languages (Manglish, Hinglish, Tamil) and Indian-script rendering are **deferred, not dropped**, until models can handle them. Keep the language plumbing; don't extend it.
- **Senders are fully non-technical and never write prompts.** Flow: basics → adaptive interview (topics per relationship and occasion, checkpoint) → optional photos with captions → anything to leave out → device target → vibe → 3 concepts → multi-turn refinement → accept → **build once** → small text tweaks only.
- **Every stage is a harness: code decides, the model writes.** State machines own the control flow and rules; the model fills small, checkable pieces. Harnesses self-heal within a run and improve across runs through a gated change protocol (DESIGN.md §8, from `docs/research/harness-papers.md`).
- **Architecture:** Python 3.12, FastAPI, asyncpg, **no agent frameworks**. **Plain SQL** everywhere: numbered forward-only migrations plus a generated `schema.sql`. Postgres is the job queue (SKIP LOCKED + LISTEN/NOTIFY). Intake and concepts run as state machines in the API (HTTP actions + SSE); concept, build and deploy work runs in separate, independently scaled workers.
- **Concepts use the "plan" strategy:** a planner gives each of 3 structures its own peak and lead memories, then the concepts generate in parallel.
- **Models (free tiers, for development only):** interviewer Gemini flash-lite; concepts on Groq (generator gpt-oss-120b, judge gpt-oss-20b, planner qwen), each role on its own model's limits. Real senders require paid tiers (free tiers may train on prompts).
- **Build approach: hybrid, spec-first.** A Director writes a scene description composing scene-kit components; an Author writes new components where the kit lacks them; the kit grows through careful promotion (draft → candidate → stable, immutable versions, gifts pin versions). The experience itself (story flow, camera, style, signature moment) is always fresh.
- **One frontend framework: React**, with React Three Fiber + drei as the only 3D engine, plus GSAP and Howler. Versions pinned. Rendering happens entirely in the recipient's browser; each gift ships a frozen player build.
- **Content is separate from code:** personal content lives only in the manifest and media, never in code, the kit, prompts or lessons.
- **Hosting:** one platform deployment; each gift is published as files plus a DB record, not a deployment per gift. The **lock is checked on the server.**

## Next step
M0–M4 and the sender app are built. **M5 is in progress** (agreed 2026-12-05), in four slices with a pause after
each to show the user: (1) photos in gifts — **built**, DESIGN.md §4.3.3; (2) photo-aware interview (vision
suggestions for captions and memories) + HEIC — **built** (HEIC needs `uv add pillow-heif`, not yet installed); (3) styles — **built**, §4.3.4; (4) variety and polish (the user said 2026-12-06: do 3, 4 and the two kit fixes without pausing; no evals). Then the final evals (paused
until the end of the build; method in the report's §7). Part 5 (platform) only if the user plans a release.

## Working with this user
- Discuss and get a yes before large builds. They like being asked first.
- Commit locally only. Never push, create remote repos or deploy without being asked. (Their global rules also limit when commits may be made.)
- Only fictional people and memories in anything sent to external model APIs.
- The static sender page is a test harness only; don't polish its UX.
- Be honest about trade-offs and results, including bad news.
- The user's Codex account is on a free plan with a small monthly allowance; avoid using it.
