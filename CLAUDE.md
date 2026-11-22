# Yaadein: context for Claude

Yaadein ("memories" in Hindi) is an AI agent that turns a person's memories into a private, interactive 3D web gift. The sender gets a link to share and can edit the texts after it's live. Read `docs/REQUIREMENTS.md` and `docs/DESIGN.md` before making changes. Both are draft 1, under review by the user.

## Where the idea came from
The user hand-made an interactive 3D website for an important person's birthday, behind a private password. She loved it and asked where it was made, assuming some platform does this.

## Decisions already made (don't reopen without the user)
- **Scope:** personal gifts first (birthdays, anniversaries…). Wedding invites maybe later. **No business or pricing work for now.**
- **Senders are fully non-technical and never write prompts.** Flow: collect basics → optional photos → memories → vibe → *then* ideas (suggested from the input, or the sender's own idea with text and reference images) → feasibility check (keep the emotional core) → multi-turn refinement on cheap storyboard cards → accept → **build once** → small tweaks only.
- **Build approach: "base and derive".** Reusable objects, environments, effects and interactions come from a base library (it starts empty and is seeded before launch). The match is modified, or the part is created from scratch and saved if generic. **The experience itself (story flow, camera, style, signature moment) is always fresh**, so gifts don't converge to one look.
- **One frontend framework: React**, with React Three Fiber + drei as the only 3D engine, plus GSAP, Lottie, Howler and Tailwind. Versions pinned.
- **Content is separate from code:** personal content lives only in the manifest and media, never in the bundle code.
- **Hosting:** one platform deployment; each gift is published as files plus a DB record, not a deployment per gift. The **lock is checked on the server.** Vercel Hobby is non-commercial only and keeps few deployments, so it can't hold a deployment per gift.
- **Multilingual is core:** Indian languages, including Latin-script typing (Manglish, Hinglish). Indian-script text should be laid out by the browser, since WebGL text libraries may not shape it correctly. Verify this early.

## Next step
Milestone **M0**: the Gift Player runtime, one hand-made gift, publishing, the server-side lock, reveal time, an edit link for texts, and a test of Indian-script rendering. **No AI yet.** The user wants to discuss before building, so don't rush into code.

## Working with this user
- Discuss and get a yes before large builds. They like being asked first.
- Commit locally only. Never push, create remote repos or deploy without being asked.
- Be honest about trade-offs and results, including bad news.
- The user's Codex account is on a free plan with a small monthly allowance; avoid using it.
