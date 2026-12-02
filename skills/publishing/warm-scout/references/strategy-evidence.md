# Strategy Evidence Map — Account Trust, Feed Sensing, Ideation & Compounding

Every tactic in `warm-scout` is graded using `format-first`'s epistemic discipline so
the loop never drifts into creator folklore or ungrounded ritual.

## 1. Platform Mechanics (Epistemic Grades)

| Mechanism | Grade | What primary sources actually establish | How `warm-scout` operationalizes it |
|---|---|---|---|
| **Anti-CIB / anti-spam behavioral normalcy** | **Documented** | Meta Transparency Center, YouTube anti-spam policies, TikTok Newsroom: bursty Day-1 follows/likes, repetitive templates, and synchronized automation trigger spam/CIB throttling and recommendation ineligibility. | `warm_scout.py check-action` enforces Week-1 -> Week-2 graduated caps, >= 2 passive watches before any reaction, randomized `2–8 min` schedule jitter, zero duplicate targets, zero self-interaction, and anti-template comment linting. |
| **Feed-as-a-Sensor (Interest-Graph Conditioning)** | **Documented** (for viewer feeds) / **Hypothesis** (for creator seed-audience lift) | TikTok Newsroom, YouTube Help, Meta Reels Chaining docs confirm viewer watch-completion and skips rapidly steer the logged-in feed's retrieval vector. Whether viewer history boosts an account's *outbound* reach is **Unverified/Hypothesis** (YouTube explicitly states Shorts seed tests are content-first and subscriber-independent). | Measure `feed_purity` at the start of every session (`record-probe`) on the unsearched Home / Shorts / Reels / For You feed. Treat the warmed feed primarily as a **live niche discovery radar**, not a magic reach hack. |
| **Originality & Recommendation Eligibility** | **Documented** | Instagram's 30-day rolling originality test and YouTube's Oct 2026 originality priority de-recommend unedited reposts/aggregators; Instagram Account Status exposes recommendation eligibility. | Never copy wording or clips; borrow *structure* and *treatment dimensions* only (checked by `content-flow` Design Rule D), and run periodic Account Status + comment visibility canaries. |
| **Comment Visibility Canary** | **Operational / Measurable** | Silent comment hiding/filtering is an early empirical signal of trust/spam flags. | `plan-session` surfaces `due_canaries` (comments 20–168h old); verify visibility + engagement and record `canary_check` (`visible` vs `hidden_or_missing`). |
| **Peer Technical Commenting -> Profile Discovery** | **Hypothesis** (testable) | Thoughtful technical comments on breakout niche videos place the handle in front of high-intent viewers, whereas generic praise or self-promo triggers spam filters and viewer backlash. | Strict Mode-A comment gate (`40..280` chars, `<= 2` sentences, mandatory `--evidence` anchor, zero generic praise, zero URLs/self-promo, `humanizer` anti-tell lint). |
| **Comment-Mined Demand Ideation** | **Documented craft pattern** | Recurring viewer questions, confusion points, and backlash on peer outliers reveal validated curiosity gaps (e.g. viewers flagging a bait-and-redirect hook). | `emit-demand` extracts **PII-stripped** aggregated themes (`question|confusion|backlash|request`) with zero commenter handles or verbatim quotes (obeying `content-flow` R5 privacy). |
| **Unattributed multipliers ("3–5x sends", "85% muted", "60% negative hooks")** | **Unverified / Folklore** | Circulate widely on marketing blogs without primary-source attribution. | Never hardcode folklore multipliers into rules or rubrics; test concrete hypotheses through `content-flow` `cf-measure` + `cf-learn` (`>= 2/3` trial wins) before promoting via `cf-adopt`. |

## 2. Three-Layer Compounding Architecture

```
                     ┌─────────────────────────────────────────┐
                     │       warm-scout (Portable Skill)       │
                     │  warm_scout.py (caps, lock, humanizer,  │
                     │  feed_purity, canary, PII-safe demand)  │
                     └───────┬───────────────────────┬─────────┘
                             │                       │
        1) Anonymized demand │                       │ 2) Visual teardowns +
           & Scope-Test craft│                       │    /checkit discoveries
                             ▼                       ▼
        ┌────────────────────────────────┐  ┌────────────────────────────────┐
        │   content-flow (Flow Kernel)   │  │     Knowledge Graph (kg)       │
        │                                │  │  ~/broomva/research/entities/  │
        │  * Neutral cf-scout.sense      │  │  * Dedupe via kg.py load       │
        │    (separate non-pub session!) │  │  * Primary-source verified     │
        │  * cf-scout.ideate consumes    │  │  * Compounding Leverage Map    │
        │    anonymized demand_signals   │  │    -> skills / cf-studio /     │
        │  * Craft cards -> treatment    │  │       filmcraft / bstack       │
        │    dimensions (Design Rule D)  │  └────────────────────────────────┘
        │  * Real wins (>= 2/3 trials)   │
        │    -> cf-learn -> cf-adopt PR  │
        └────────────────────────────────┘
```

### Hard Boundary Invariants (Never Cross)
1. **Never contaminate `cf-scout.sense`:** `content-flow`'s outlier view-count collection requires a neutral (non-publishing) session so baselines are unskewed. `warm-scout` runs in the publishing account's session and hands off *anonymized demand signals* and *craft reference cards* — never mixing its session into `reels.tsv`.
2. **Never leak PII into git or `content-flow` entities (`R5`):** Commenter handles, emails, and verbatim third-party quotes stay out of `demand_signals.jsonl` and `references/inbox.md`. `warm_scout.py emit-demand` enforces this fail-closed.
3. **Never auto-mutate production rules or code:** Scouted techniques are hypotheses and per-item treatment dimensions (Design Rule D). They enter `rules/hooks.md`, formats, or skills only via measured wins (`cf-learn` -> `cf-adopt`) or reviewed PRs.
4. **Never publish, upload, DM, or edit profile from `warm-scout`:** `warm_scout.py check-action` refuses `upload|post|publish|dm|edit_profile` unconditionally.
