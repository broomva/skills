# Harness audit — when the mechanism is the cost

The prose pass in [`adjudication.md`](adjudication.md) ends with "delete the
prose, keep the mechanism". That holds for a mechanism that checks something the
model cannot see for itself: a test, a validator, a permission gate. It does
not hold for every mechanism. Anthropic's December 2026 guide, [*Unhobbling
agent harnesses*](https://claude.dev/blog/unhobbling-agent-harnesses/), found
its largest measured costs in harness code, not in prompt text. This pass
audits that code.

## What the guide measured

The figures come from a toy support desk with 44 tickets, where Anthropic
planted each pattern itself and calls the result illustrative. Read them as
directions, not as thresholds to gate on.

| Pattern | What it looks like | Effect in the guide |
|---|---|---|
| Per-step reviewer | a second model approves every tool call before it runs | +89% cost, no accuracy gain |
| Mandatory delegation | "always send fact-finding to specialist X" | +55% cost; the lead re-queried anyway |
| Verification ritual | "look the order up again after any refund" when the tool result already shows it | +23% cost, no accuracy gain |
| Booster | `IMPORTANT`, `MUST`, "be extra careful on every ticket" | +11% cost from over-triggered lookups |
| Undersized or hidden budget | a 6,000-token countdown shown to the model where 40,000 was available | late-shift resolution 41% against 100% |
| Reasoning scaffold | `<scratchpad>` tags, "think step by step", a forced plan before acting | not charted; the guide adds that asking Opus 5.5 to write out its reasoning may cause a request to be declined |
| No sense of time | a long run with no elapsed-time signal when latency matters | not charted |

Planting eight of these and removing them one at a time cut average cost 23%
with accuracy unchanged or slightly up. That is the whole evidence base; the
real effect on any given harness is unknown until it is measured there.

## Where to look

The script's `markers` block points at the phrase shapes: `booster`,
`scaffold`, `ritual`, `per_step_review`, `forced_delegation` and
`stated_limit`. Most harness patterns live in code and config the script never
reads, so walk these by hand:

- **Hooks and middleware** that run on every tool call. Is each one a
  deterministic check, or a model reviewing a model?
- **Dispatch rules.** Is delegation offered for context isolation and parallel
  work, or required for a task class the lead could do in one call?
- **Budgets and clocks.** List every limit the model is told and every limit the
  harness enforces. Each figure should appear once, in the place that enforces
  it, and the model should see the enforced value.
- **Retry and re-read loops.** Does any step re-fetch something a tool result in
  the same context already shows?

## Worked example: two budgets for one loop

A scheduled agent's prompt said "Budget ≤12 tool calls". The controller that
sets that loop's budget had raised it to 40. `stated_limit` flags the prompt
line, and comparing it with the controller's setting shows the mismatch.

What the audit can claim from that alone is narrow. The two values disagree,
and the model reads the smaller one. Whether the agent actually stopped early is
a separate question. The one tick checked used 19 calls, so the prose cap was
not binding there. Remove the duplicate by rendering the enforced value into the
prompt, or by dropping the figure from the prompt so the harness alone carries
it. Then measure the change rather than assert it.

## What stays

Anthropic's own audit keeps these, and so does this skill:

- **Deterministic and safety checks**: tests, validators, schema checks,
  permission gates, and classifiers or reviewers whose job is safety. They stay
  where they run, not moved to the end of the run.
- **Completion checks** against written criteria, and a grader whose criterion
  is hidden from the worker. Move evaluation to the finished work rather than
  every step, send specific failures back, and cap retries.
- **A named check for a failure the tool results would not show**, such as "the
  import script exits 0 on partial failure; read its log". That is context, not
  a ritual.
- **Working redundancy**, which is not cruft; and **fragile operations**, which
  keep their exact scripts.
- **A way to report friction**: a tool the agent can use to file a broken task
  or environment instead of working around it.

Whether a ritual still earns its place depends on the model. Anthropic's audit
drops verification prompts on Opus 5.5 but keeps them on Fable 5.1, so record
which model a cut was measured on.

## Verifying a cut

Each removal is a hypothesis. Change one thing, run it on 20 to 30 real tasks,
and compare cost and outcome against the unchanged harness. A cheaper run that
resolves fewer tasks is a regression, the same rule the Verify step of the prose
pass applies to deleted prose.
