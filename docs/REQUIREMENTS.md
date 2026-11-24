# Yaadein — Requirements

*Draft 2 · 2026-11-25 · Status: for review · Design: [DESIGN.md](DESIGN.md)*

> **For now: English only.** Indian-language requirements (§1 goal 5, FR-45 to FR-50) are **deferred, not dropped**, until models that handle these languages are available. They stay in this document for later.

Yaadein ("memories" in Hindi) turns a person's memories into a personal, interactive 3D web experience: a gift that a sender shares as a private link. An AI agent does the design and building. The sender only answers simple questions, approves a plan, and sends the link.

---

## 1. Goals

1. A **non-technical sender** can create a personal, interactive 3D gift without writing a prompt, code or design.
2. The result feels **made for one person**: built from their story, not a template.
3. The sender gets a **working, private link** to send, and can **edit the texts** after it's live.
4. Gifts work well on **phones**, including mid-range Android, opened from WhatsApp.
5. Senders can express themselves **in their own language** *(deferred: English only for now)*.

## 2. Scope

**In scope (first version):** personal gifts: birthdays, anniversaries, proposals, apologies, congratulations, "just because".

**Out of scope for now:**
- business, pricing, payments
- wedding and event invites (a likely later phase)
- a drag-and-drop editor
- native mobile apps
- automated sending through WhatsApp or Instagram (the sender shares the link themselves)

## 3. Users

| User | Description |
|---|---|
| **Sender** | Non-technical. Knows the recipient well and wants to make something meaningful. Uses a phone. May not want to share photos. |
| **Recipient** | Opens the link, usually on a phone, often from WhatsApp. Has no account and installs nothing. |
| **Operator** (us) | Reviews gifts and library additions early on, handles reports and deletions. |

---

## 4. Functional requirements

### 4.1 Collecting the sender's input

- **FR-1** The sender is guided by a **chat-like interview**: one question at a time, with tappable answers. No free-form prompt is required at any point.
- **FR-2 Basics (required):** the sender's name, the recipient's name and what the sender calls them, the relationship, and the occasion. When the gift opens (reveal time) is asked at publishing (FR-9).
- **FR-3 Media (optional):** **after the interview**, the sender may add up to 15 photos (zero is fine). Every gift must also work fully **without photos**.
- **FR-4** The sender **captions each photo** or links it to a memory they already told (the system may suggest the match). The date is read from the photo's metadata; all metadata, including location, is removed from stored copies.
- **FR-5 Memories (skippable one by one):** topics depend on the relationship and the occasion: how they met (or a childhood memory, for family), a favourite memory, a meaningful place, inside jokes, the recipient's favourite things, shared routines, and **what the sender loves about them (required unless skipped)**. Occasions add their own topics (an apology requires what the sender wants them to know).
- **FR-6** Every text answer can be given **by voice** instead. Voice is transcribed, and the details are extracted.
- **FR-7 Vibe:** chosen **at the start of the idea stage** by tapping a mood (for example dreamy, playful, elegant, nostalgic, cozy), or "you choose".
- **FR-8 Main message and sign-off:** **drafted by the system at build time** from the sender's memories and the accepted idea, and stored as editable texts the sender can change (FR-36).
- **FR-9 Reveal (at publishing):** no lock, a password, or a **personal question** only the recipient can answer; optionally a reveal time.
- **FR-10 Things to avoid:** an optional question about topics, names or photos to leave out.
- **FR-11 Adaptive length:** the number of questions adapts to the answers. Once there's enough material, the sender chooses "share more" or "see ideas"; the sender can also stop at any time.
- **FR-12** The interviewer may ask **follow-up questions** based on earlier answers.
- **FR-13** All input is stored as a structured **Gift Brief**. Every fact in it records where it came from (which answer, voice note or photo).

### 4.2 The idea (concept) stage

- **FR-14** The idea stage begins **after** the input is collected, so suggestions can use it.
- **FR-14a Device target:** the sender chooses where the gift will be opened: **phone and computer** (phone-first, works everywhere) or **computer only** (richer; phones show a message asking to open it on a computer). The difference is explained in plain words.
- **FR-15** The system proposes **3 concepts** built from the sender's own memories and vibe, **clearly different from each other** (different structures and different peak moments). The sender may ask for different ideas a limited number of times.
- **FR-16** *(later)* Instead, the sender may describe **their own idea** in text, with optional **reference images**. References are used as inspiration (style, mood, colours, elements) and never copied.
- **FR-17** Each concept is shown as **storyboard cards**: one card per scene, with a picture, one or two lines on what happens, and which of the sender's content appears there. Previews must be cheap to generate.
- **FR-18 Feasibility check:** every part of a concept is classified as 🟢 achievable with what we have, 🟡 achievable with custom work, or 🔴 not possible. It checks technical limits, phone performance, available assets, copyright, our current capability and safety.
- **FR-19** When a part isn't feasible, the system identifies its **emotional core** and proposes a feasible version that keeps it, explained in plain words.
- **FR-20 Refinement:** the sender can request changes over **multiple turns** until they accept. Each turn re-checks only what changed. Every concept version is kept, so the sender can go back. The number of turns is limited, generously.
- **FR-21** The system points out conflicting requests ("calm and elegant" plus "confetti cannons").
- **FR-22** Nothing is built until the sender **accepts** a concept.

### 4.3 Building

- **FR-23** The accepted storyboard is built **once** into a working interactive 3D web experience.
- **FR-24 Fresh experience:** the overall story flow, scene order, pacing, camera work, the style for this gift and the **signature moment** are created fresh for each gift and never reused from another gift.
- **FR-25 Every gift has at least one signature moment** built specifically from the sender's story.
- **FR-26 Base and derive:** reusable objects, environments, effects and interaction mechanics are found in the **base library**. A close match is modified; with no match, the part is created from scratch.
- **FR-27** A newly created part is saved as a new base **only if** it passes verification, contains no personal content, is likely to be reused, isn't a duplicate, and (early on) has been approved by an operator.
- **FR-28 Faithfulness:** every text and content item in a gift must trace back to the Gift Brief or the accepted storyboard. The system must not invent memories, names or facts.
- **FR-29** A build is verified before the sender sees it: it renders, every scene plays, all content is present and readable, it matches the storyboard, and it performs well on a simulated mid-range phone.
- **FR-30** If verification keeps failing, the system falls back to the closest feasible version. If that changes the experience, the sender is told and asked to approve it. **A sender never receives a broken gift.**

### 4.4 Preview, tweaks and publishing

- **FR-31** The sender previews the finished gift exactly as the recipient will see it.
- **FR-32** Before and after publishing, the sender may make **small tweaks** without a rebuild: texts, swapping or reordering photos, music or voice note, colour and speed within the theme, and reveal settings.
- **FR-33** Structural changes (adding or removing scenes, a new theme, new interactions) require going back to the concept stage.
- **FR-34** After the sender approves, the agent **publishes** the gift and returns:
  - a **gift link** for the recipient
  - a private **edit link** for the sender
- **FR-35** Publishing is done by a fixed, deterministic tool, not by free-form agent commands. It **tests the live link** before handing it over.

### 4.5 Editable after publishing

- **FR-36** The sender can edit these values after the gift is live, through the edit link:

| Value | Notes |
|---|---|
| Recipient name / nickname | short |
| Opening headline | 1–2 lines |
| Captions (per memory, photo or object) | short |
| Quiz questions and answers | short |
| Main message | long text, scrollable |
| Sign-off | short |
| Lock question and accepted answers | answers match regardless of case and spacing; alternatives allowed |
| Reveal time | optional |
| Language of each text | see 4.7 |

- **FR-37** Every edit is **checked against the layout** (length, line breaks, fit on small screens) before saving, so an edit can't break the design.
- **FR-38** Edits take effect immediately, with no rebuild or redeploy.

### 4.6 The recipient's experience

- **FR-39** The recipient opens the link with no account and no install.
- **FR-40** If locked, the recipient must answer the question or enter the password. **Personal content is not sent to the browser until it's unlocked.** Guesses are rate-limited.
- **FR-41** If a reveal time is set, the gift shows a countdown or "come back at…" until then.
- **FR-42** The link shows a rich preview (an image and title) when shared on WhatsApp and other apps.
- **FR-43** The gift plays well on phones in portrait mode, and also on desktop.
- **FR-44** (Later) The recipient can send something back: a message or a voice note.

### 4.7 Languages

*Deferred: English only for now. These requirements return when capable models are available.*

- **FR-45** The sender can write or speak in **English and Indian languages**. The first set to target: **Malayalam, Hindi, Tamil, Telugu, Kannada, Bengali, Marathi**; more later.
- **FR-46** Typing in **Latin script** for an Indian language (for example "Manglish" or "Hinglish") must be understood, and the sender can choose whether gift texts appear in the native script or as typed.
- **FR-47** The gift's texts can be in **one language or mixed** (for example a Malayalam message with an English headline).
- **FR-48** "Help me write it" can draft the message **in the sender's chosen language**, in a natural, native style, not a literal translation.
- **FR-49** Indian scripts must render **correctly** (with proper joined letters and vowel signs) everywhere: in the 3D scene, overlays, previews and link previews.
- **FR-50** The interview interface itself is available in the same languages (can follow the gift languages).

---

## 5. Non-functional requirements

| ID | Requirement |
|---|---|
| **NFR-1 Phone performance** | 30+ fps on a mid-range Android phone; the first scene visible within about 3 seconds on 4G; lighter fallbacks for weak devices |
| **NFR-2 Reliability** | A published link must keep working. Unlock and reveal times must work at the exact moment (birthdays at midnight). |
| **NFR-3 Privacy** | Personal media and texts are private to the gift; encrypted in storage; never reused across gifts; deletable by the sender at any time; compliant with India's DPDP Act |
| **NFR-4 Safety** | No explicit, harassing, impersonating or hateful gifts; a way to report a gift; extra care if a minor is involved |
| **NFR-5 Copyright** | No copyrighted music, characters or artwork; licence-free assets only |
| **NFR-6 Build time** | Concept stage replies in seconds; a build mostly from bases in about 5 minutes; custom-heavy builds clearly flagged with a longer estimate |
| **NFR-7 Cost control** | A per-gift spending limit and a cap on fix attempts; cost is measured for every gift |
| **NFR-8 Accessibility** | Readable text sizes, a reduced-motion option, works without sound |
| **NFR-9 Portability** | Hosting isn't tied to one provider (Vercel, Cloudflare or others) |
| **NFR-10 Observability** | Every agent step, tool call, cost and failure is traced and reviewable |

---

## 6. Success measures (evals)

| Measure | What it tells us |
|---|---|
| First-try build pass rate | How reliable the build agent is |
| Average fix attempts and failure types | Where the agent struggles |
| Faithfulness: gifts with zero invented content | Trust |
| Storyboard match (vision check, then human check) | Does the build deliver what was approved |
| Phone fps and load time | Recipient experience |
| Similarity between gifts | Whether gifts are converging to one look |
| Library share vs. from-scratch share per gift | The library's value over time |
| Cost and minutes per gift | Efficiency |
| Sender acceptance after preview; tweaks per gift | Did we get it right |
| Indian-language rendering and wording quality (human-rated) | Multilingual quality |

---

## 7. Open questions

1. Link format: `/g/<code>`, a personal subdomain, or both
2. How long gifts stay online: forever, or a set period (the sender can always delete)
3. Hosting provider: Vercel (Pro needed for a product) or Cloudflare
4. Whether photos can be swapped after publishing (currently yes, within existing slots)
5. The first set of languages to support well
6. The first art styles and bases to seed the library with
