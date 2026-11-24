# Harness self-improvement: three papers and what Yaadein takes from them

Read on 2026-11-25. Full PDFs are kept locally in `experiments/papers/` (git-ignored). This file is the part that
matters for us: what each paper does, what we adopt, what we deliberately skip, and why.

A **harness** is everything around a frozen model: prompts and context, control flow, tools, validators, repair
loops, memory, and the evals that judge changes. Yaadein has three: the **intake** and **concept** state machines
(constrained harnesses: the code decides almost everything) and the **builder** (an open-ended agent harness).

---

## 1. RRSI: Regularized Recursive Self-Improvement of Agent Harnesses
Google Research, arXiv [2609.24972](https://arxiv.org/abs/2609.24972), Sept 2026 · [code](https://github.com/google-research/rrsi)

**Problem.** When a system edits its own harness automatically, it overfits: it gets better on the tasks it
practises on and the gains disappear on new tasks; the harness also bloats and costs more tokens.

**Method (per round).**
1. Run the current harness on the practice ("evolve") set; collect failure feedback.
2. A proposer model drafts small **atomic edits**, each tagged with the component it touches (prompt, control flow,
   config, output handling, context management, tool, skill, memory, sub-agent) and its hypothesis.
3. A **leakage critic** rejects edits that encode task names, entity names, task-specific values or answers.
4. Survivors run **k times** on the full practice set (score and token cost).
5. **Acceptance gates:** (a) no worse than the incumbent minus the **noise band δ** (measured by re-running the
   unchanged harness); (b) extra cost must be justified by the gain (ΔC ≤ β₀ + β₁·ΔS); (c) gains within the noise
   band don't count on their own.
6. Log every edit with its measured gain; the history guides later rounds.
Also: an edit budget that shrinks over rounds (coordinated edits early, small attributable ones later); exploration
of never-touched components when progress stalls; a **pruner** that removes components with no positive gain.

**Results.** +1 to +6 points on practice sets; on unseen benchmarks +4 points average (unregularized evolution: ~0);
36% fewer tokens than unregularized evolution. Ablation: the **acceptance gates matter most**.

## 2. Harmony Harness
Google Cloud AI Research, Google DeepMind, CMU, arXiv [2610.15150](https://arxiv.org/abs/2610.15150), Oct 2026

**Problem.** Prior work optimizes one blended score and evolves the harness as one monolith, so it can't handle
competing goals or separate transferable design from environment-specific adaptation.

**Method.**
- **Several objectives kept separate** (functionality, security), searched with decomposition (MOEA/D): several
  "directions" each with its own incumbent. A "don't let the weakest objective get worse" acceptance rule
  (Tchebycheff) beat a weighted sum, hard constraints, and evolving objectives separately.
- **Factorised components:** each is a *tool*, *skill* or *logic* (prompts, control flow, verification,
  orchestration), with a scope: *general* (e.g. "build and run code in a container") or *environment-specific*
  (e.g. "which image, teardown policy"). One edit operator per type and scope, plus `generalize`, which moves a
  component to the right scope when it's more specialised than it needs to be.
- **Composition at run time:** a composer picks the components for each task and arranges them into a small
  workflow; it selects and never modifies components.
- The proposer diagnoses failures with respect to its direction's objective and sees its siblings' proposals so they
  don't all pull the same lever.

**Results.** Gains above 10% on two secure-coding benchmarks; ablation 63.3 → 66.7 (factorised) → 76.7 (run-time
composition); much better transfer to unseen tasks and languages. Limits: narrow trade-off fronts; variety isn't
guaranteed and is hard to measure; reward hacking needs held-out checks.

## 3. AutoHarness: the model synthesizes its own code harness
Google DeepMind, arXiv [2603.03329](https://arxiv.org/abs/2603.03329), Mar 2026

**Method.** The model writes an *action verifier* (checks each proposed move, retries with a warning if illegal),
refined over a **tree of code versions**; Thompson sampling picks which version to refine by its success rate; runs
stop at the first failure; a **critic groups up to 5 failures** by error type before the refiner sees them with the
code.

**Results.** 100% legal moves on 145 games; Gemini Flash with its harness beat Gemini Pro; a fully code-based
policy beat GPT-5.2-High at near-zero run cost. Limits: one harness per game; needs environment feedback that
exposes errors.

---

## What Yaadein adopts

These are principles, adapted to our setting. We don't follow the papers strictly: they tune on objective scores
(tests pass, moves are legal) with hundreds of evaluations and frontier proposer models; our main quality measure
(is it a beautiful, personal gift) is subjective, our budget is free-tier, and the evidence is young (recent
preprints, one group each, modest gains).

| Principle | Source | When |
|---|---|---|
| **Measure the noise band first** (repeat the unchanged harness); gains inside it don't count | RRSI | now |
| **No objective may get worse** beyond the noise band; extra tokens must be justified by the gain | RRSI, Harmony | now |
| **Atomic, tagged changes** (component + hypothesis) and an **edit history** with measured effects | RRSI | now |
| **Leakage check:** no persona or sender details (names, places, quotes) in shared prompts, rules, lessons or kit components. Doubles as a privacy rule | RRSI | now |
| **Practice vs. held-out personas:** tune on one set, confirm on the other | RRSI, Harmony | now |
| **Collect signals automatically:** rule breaks, repairs, fallbacks, judge findings, sender skips/tweaks/choices | all | now |
| **Prune** rules, lessons and prompt lines that never show a gain (shorter prompts, fewer tokens) | RRSI | soon |
| **General vs. gift-specific kit parts**, with a `generalize` step (= draft → candidate promotion) | Harmony | builder |
| **A composer (the Director) selects kit components per gift without modifying them**; the Author creates new ones | Harmony | builder |
| **A critic groups verifier errors** into one clean summary before repair | AutoHarness | builder |
| Several candidate versions in repair (a tree, not a chain) | AutoHarness | later (multiplies calls) |
| Automated propose → evaluate → accept loops without a human | RRSI, Harmony | much later; until then a human approves changes |

**Skipped:** Pareto search over many directions at once (MOEA/D) is overkill for us; "no objective gets worse"
keeps the useful part. The annealed edit-budget formula, cost-rule constants and Thompson-sampling details are tuned
to their setups.

**Our objectives** (kept separate, never averaged): faithfulness · variety (within a gift and across gifts) · feel
and quality (human ranking) · phone performance (fps, load size) · cost (tokens, time) · sender behaviour (skips,
re-dos, tweaks, which ideas get picked).
