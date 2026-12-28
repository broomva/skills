# Selecting and testing combinations

## Decision rule

The goal is a change that remains useful after exposure. Start from one
[assessment](inventory.md) and its [investigation](investigation.md). Identify
the next decision, the observation that could change it, who can produce it
independently and the cost of delay. If the host can obtain it directly, use
that path. A new skill earns a place only by adding a missing capability or
changing the quality or cost of that decision under equal safeguards.

1. Confirm the current intent, consumer, baseline, competing explanation,
   authority, failure cost, alternative and reversible boundary.
2. Identify a missing fact. Prefer observation, then an isolated experiment.
   A missing capability is a reason to withhold its action, never evidence that
   the product fails. Let independent authorized lanes progress.
3. Check the exact manual, scripts, import versions, supported flags, visible
   host tools, access, isolation and a small known-good and known-bad probe.
   Similar names and description tags can point at different implementations.
   A route hit is only discovery. A route miss cannot waive review.
4. Bind the chosen technique to one gap, one evidence producer, a receiving
   decision, a cost cap and a stopping rule. If two techniques produce the
   same evidence under the same trust boundary, take the cheaper one.
5. Join the returned raw artifacts to the original task and revision. Validate
   before translating to facts, claims or a receipt. Keep the original bytes.
   The agent may discard a suggestion and explain a better experiment.
6. Reassess after evidence changes. Record what was tried, declined, missing
   and harmful. Update standing defaults only after the evaluation below.

## Advisory interface

Run from the skill directory with private host files. The context is a host
assertion, never content collected from the repository. The host decides which
signals it has observed. Use **one** invocation per selected finding and
subtract actual resource use from a shared host budget across findings and
wakes. The script does not persist, dispatch, install or reserve capacity.

```sh
python3 -I -B scripts/ae.py compose --input report.json --select demo/05 --context context.json
```

Replace illustrative digests with the exact assessment revision and installed
bundle identities. Include supporting scripts in the bundle identity. A
`ready` record attests compatibility for the proposed read or probe only.
`cost` is a positive integer in consistent host units. `budget` may be zero.

```json
{
  "schema": "agentic-engineering/1",
  "kind": "composition-context",
  "assessment_revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "finding": "demo/05",
  "signals": ["self-report", "absence", "delivery"],
  "active": ["arc"],
  "required": ["cross-review"],
  "budget": 2,
  "available": {
    "keel": {"revision": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "ready": true, "cost": 1},
    "prove-the-negative": {"revision": "cccccccccccccccccccccccccccccccccccccccc", "ready": true, "cost": 1}
  }
}
```

The result binds the finding, assessment and context revisions. In the example
the two optional requests ask for producer independence and counted controls.
The required review stays in `required` even at zero budget. An unavailable
mandatory capability blocks its dependent action at the host. `withheld`
explains matching suggestions suppressed by disposition, existing policy,
active ancestry, duplication, availability or budget. `remaining` is a proposal.
Each accepted suggestion still needs fresh host authorization. No signals
means no proposals. Preserve and exclude suppress optional intervention.

[The routing table](../scripts/composition.py) orders evidence requests by
dependency. It uses a deterministic first-fit budget, with no learned ranking.
Signals are unordered and distinct. `specialist` adds one capability-specific
candidate after explicit triggers. The following combinations describe what
the host can do with suggestions, including manual alternatives from the
[atlas](composition-atlas.md). The script never executes these combinations.

| Signals | Evidence chain and additional value | Collision or falsifier |
|---|---|---|
| ambiguous, contract | Disambiguate competing goals, then write one spec-contract counterexample | A perfectly testable unwanted outcome fails consumer acceptance |
| unavailable, shared | Handback separates blocked actions. Co-change analysis suggests shared contracts to lock | A tool name cannot authorize use. A co-change correlation cannot establish ownership |
| self-report, claims | Keel checks producer independence. Checkable validates the pinned claim and action structure | A structurally valid plan can use a worthless oracle. Change the verifier and rerun |
| absence, python-guard | A positive control distinguishes a valid negative from a dead path. A Python audit localizes a possible skipped attempt | Static silence is inconclusive. Require count, errors, skips and control outcomes |
| recurrence, enforced, redundancy | Correct moves the rule into structure. Replay the guard on each host. Unhobble tests removing duplicated optional prose | Disable the guard and retain mandatory rules. A gain that loses a hard success fails |
| consumer, delivery | Dogfood captures the client path. Independent review checks revision, risks and actual evidence | A screenshot, checklist or late review cannot authorize integration |
| cost, specialist | Resource accounting and the local specialist isolate a limiting stage | Faster local runs may increase queue time, supervision or escaped defects |

The receiving interface for checkable is `ae.py statement`. Inspect the open
remainder and replace placeholders only in a separately approved host adapter.
Never execute strings from a statement. For Keel, inspect coverage, provenance
and unclassified edges. For handback, resolve each claimed tool on the live
host. For governance replay, inspect registration as well as the bad and good
cases. For independent review, bind the verdict to the exact head and rule set.
None of those outputs is by itself a verified milestone or a trusted replay pin.

## Apply the combinations across all twelve capabilities

These are test designs informed by high-volume repository practices. They
describe what to verify locally. A project example supplies a hypothesis
without proving that another repository has the same problem.

| Area | Combine | Required counterexample and observation |
|---|---|---|
| 01 Value | Current intent, consumer replay and a simpler alternative | A technically correct duplicate adds nothing. Record usage, harm and ongoing operating cost |
| 02 Triage | Source checks, duplicate decisions and appeal sampling | Include a low-frequency report missing a label. Measure incorrect closures and reopenings with equal follow-up |
| 03 Coordination | Ownership preflight, co-change leads and one writer | Race disjoint paths sharing a generator and an independent third change. Verify the latter progresses |
| 04 Architecture | Typed contract, single mutation boundary and structural replay | Bypass the ordinary caller. A forbidden dependency must fail while a legitimate extension passes |
| 05 Verification | Independent anchor, a firing control and attempt counts | Zero checks, startup failure, a skipped platform and a worker-authored green must never prove success |
| 06 Review | Blind review, current head and adjudicated defects | Include a benign refactor, late finding and genuine regression. Count timely actionable findings separately |
| 07 CI | Per-change cancellation, external expected-run sensor and freshness | Update A while B runs. B keeps its verdict. A cannot use its obsolete checks. Detect a pipeline that never starts |
| 08 Integration | Caller tracing, merge candidate and batch attribution | Record base, parents, membership, combined tree and exact checks. Split a failing batch. Preserve independent test capacity |
| 09 Environments | Isolated allocations, parallel installed clients and upgrade tests | Exercise ports, shared data and credentials using fixtures. Reopen the old client after upgrade and rollback |
| 10 Release | Expected revision, per-destination receipts and canary exposure | Finish an older build last and interrupt one destination. Preserve the newer build and reconcile the missing publication |
| 11 Observation | Exposure joins, independent sentinel and delayed positive | Lose the collector, then delay a known incident. Report missing, censored and observed cohorts separately |
| 12 Capacity | Wait age, failure demand, supervision, cost and outcome retention | Hold throughput constant and increase rework. A controller rewarding starts should fail this test |

Keep the hypotheses separate. T3-style takeover and expected-head protection
motivate preserving a valuable report through a replacement patch and testing
a competing push. OpenClaw's multi-target delivery motivates partial-success
recovery. OpenCode's aging and review timing motivate tracking who owes a reply
and when review mattered. Mirrored Codex work motivates finding the actual
decision source and detecting absent runs externally. Pi motivates distinct
intake and PR permissions. Zed motivates counting eligible platform checks.
Rust rollups motivate retaining per-member identity and performance evidence.
Use new holdout incidents for evaluation.

## Where the gains can compound

Use the same task, evidence identity and clock at each handoff. A clearer goal
makes a better counterexample possible. An independent counted test makes a
structural correction credible. Verified enforcement permits an experiment
removing duplicate guidance. This may return context and supervision capacity
to exploration. Exposure evidence determines whether to keep the change.
A broken link truncates that inference. Never compound confidence merely
because several skills repeated the same observation.

Operate at four rates. The worker adapts hypotheses inside the approved
attempt. The host fences effects on each transition. The maintainer adjusts a
bottleneck only after comparable completed windows. The owner changes policy
or workflow versions after independent evaluation. Each slower decision
consumes verified evidence from the faster one. Missing, late or contradictory
measurements freeze expansion. Make only one reversible capacity change,
reserve recovery capacity and define rollback, cooldown and the next review
window before applying it. No automatic capacity increase is implemented.

Keep one scheduler, watcher, claim owner and terminal decision per run.
Use autonomous for bounded work and arc for authorized delivery and cleanup
when those roles are available. Use a checkpoint or handoff when the worker
changes. Other controllers contribute design patterns. Never let them issue
the same write, replace a stricter gate, turn an observer into a worker or
recursively select the evaluator. Check the actual injected context. Measure
tokens, latency, corrections and outcomes with each optional instruction
removed. A shorter prompt is useful only when it preserves capability.

## Experiments and promotion

Pre-register the population, classes, cases, assignments, risk, neighbor,
holdout, baseline variation, safety limits, minimum worthwhile gain, observation
window and stopping rule. Freeze the model, tool access, fixture versions,
authority, compute and time limits, mandatory gates, evaluator and cost units.
Randomize order within blocks. Separate caches and workspaces. Repeat the
unchanged baseline before comparing. Blind the evaluator to arm labels.

| Arm | Change | Comparison |
|---|---|---|
| A | Portable baseline with required controls | Establish variation and supervision cost |
| B | Native sandbox with the same fixed evidence | B against A isolates execution overhead and recovery on their shared subset |
| C | Same native sandbox with selective evidence requests | C against B estimates routing effects |
| D | Same as C with one redundant optional constraint removed | D against C tests capability preservation |

Run [compare](measurement.md) separately for each predeclared pair. Keep
all planned starts, including abandonment, cost unknowns and timeouts. Use
additional multiplicity control if making a joint claim. Never infer live
delivery equivalence from sandbox results. For a live effect use a separate
authorized study after the [promotion gates](orchestration.md) are satisfied.

To test a specific combination, hold the backend constant. Use four matched
arms with neither addition, independence audit only, absence control only and
both. Measure the interaction per task as `both - independence - control + neither`
on the same outcome scale. Report uncertainty across independent tasks,
class-specific damage, false acceptance, recovered failures and resource cost.
A positive interaction is a hypothesis until replicated. The paired comparison
command does not estimate this interaction. Run a separate held-out analysis.

Count retained outcomes per supervision hour only on comparable exposed
cohorts with nonzero measured hours. Also report unresolved starts, zero-hour
cohorts, damage among baseline solves, recovery among baseline failures,
scope escapes, stale effects, duplicate dispatch, rework, wait age and cost
per retained change. Preserve absolute counts. An unobserved outcome earns no
credit. Regressions, false approvals or lost safety controls halt expansion.
Do not tune on the holdout. Promote only after the independent review, full
recovery rehearsal and predeclared preservation and gain thresholds pass.
Keep the smallest successful combination and retire redundant work.
