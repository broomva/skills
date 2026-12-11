# Harness audit — when the structure is the cost

The prose pass in [`adjudication.md`](adjudication.md) ends with "delete the
prose, keep the mechanism". That holds for a mechanism that checks something the
model cannot see for itself: a test, a validator, a permission gate. It does
not hold for all structure. In Anthropic's December 2026 guide, [*Unhobbling
agent harnesses*](https://claude.dev/blog/unhobbling-agent-harnesses/), the
costliest patterns were structural: a reviewer model on each tool call and a
delegation mandate raised cost far more than an emphasis word did, and a
budget shown to the model that was too small cut late-shift resolution.
This pass looks at that structure, in code and in prompts.

## What the guide measured

Each figure comes from Anthropic's toy support-desk benchmark, with the pattern
planted by Anthropic, which calls the results illustrative. Read them as
directions, not as thresholds to gate on.

| Pattern | What was tested | Effect in the guide |
|---|---|---|
| Per-step reviewer | a reviewer model checking every tool call | about +89% cost per ticket, no accuracy gain |
| Delegation mandate | a prompt requiring fact-finding to go to a specialist, against offering it | about +55% cost per ticket; the lead often looked the order up anyway |
| Verification ritual | "look the order up again after any refund or escalation" | about +23% cost per ticket across all 44 tickets, no gain |
| Booster | "be extra careful on every ticket" | about +11% cost per ticket |
| Undersized shown budget | a 6,000-token countdown over a 12-ticket shift, against the same countdown from 40,000; neither was enforced | late-shift tickets resolved: 37 of 90 (41%) against 90 of 90 |
| Reasoning scaffold | prompted thinking out loud, think tools | not charted; with Opus 5.5, asking Claude to write out its reasoning may cause a request to be declined |
| No sense of time | a timeout with no elapsed-time clock | not charted |

Eight planted patterns (five prompt and three harness), each audited
separately, averaged about 23% lower cost per ticket and about 0.8 points higher
accuracy. All of this is illustrative benchmark evidence; the effect on a real
harness is unknown until it is measured there.

## Where to look

Search prompts, hooks and config for the words below, then read each hit. A
hit is only a place to look: whether a line mandates delegation, or emphasises
a safety gate rather than a routine step, turns on negation, scope and
exceptions ("don't always", "unless") that a search cannot settle. Behind each
real hit, find the mechanism it describes in code or config.

- **Boosters** (search capitalised `IMPORTANT`, `MUST`, `NEVER`, `CRITICAL`,
  and "be extra careful"). Emphasis on a safety or permission rule may still
  earn its place. On a responsive target model, emphasis on routine work is an
  uncalibrated effort signal and can over-trigger (the guide's +11%).
- **Reasoning scaffolds** (search `scratchpad`, `<thinking>`, "step by step",
  "write out your reasoning", "plan before"). Where the target model thinks
  natively, dedicated think tools are unnecessary in most cases, and on Opus 5.5
  asking for written-out reasoning may get a request declined.
- **Rituals** (search "double-check", "verify your work", "again"). A named
  check for a failure the tool results would not show is context, not a ritual.
- **Per-step review** (search `review`, `approve`, `critic`, `judge` near
  `every`/`each` call or step, in prompts and in hooks). A deterministic check
  stays, and so does a reviewer whose job is safety. The pattern is a reviewer
  at or below the lead's model tier on every step, added for accuracy on work
  that fits one context. Propose moving that judgement to a completion check on
  the finished work, and measure the change before adopting it.
- **Delegation** (search `subagent`, `sub-agent`, `delegate`, `spawn`,
  `specialist`). Is delegation offered for context isolation and parallel work,
  or required for a task class the lead could do directly? A mandate in the
  lead's prompt also never reaches a sub-agent's own loop.
- **Retry and re-read loops.** Does any step re-fetch something a tool result in
  the same context already shows?
- **Limits** (search "budget", "limit", "max", "timeout", and numbers beside
  "tokens", "calls" or "turns", in prompts and config). List each one and
  decide which kind it is before judging it (next section).

## Three kinds of limit

A stated limit is not a problem by itself. Anthropic's harness audit treats
caps, timeouts, budgets and compaction thresholds as values a measurement sets,
not guards to remove, and separates three cases:

- **A task budget the model plans around.** The model needs to see it, since it
  cannot plan around a limit it cannot see. The question is whether the value
  fits the task on this model. Too small, and the model stops early, as in the
  6,000-token shift.
- **A runtime backstop** (`max_tokens`, a request timeout). The model cannot
  see `max_tokens`, and it should rarely be what ends a run; measure how often
  runs end on it. A turn or time limit the model should plan around is a task
  budget instead: show it, and for time show elapsed time against it.
- **A remaining-context countdown** shown while the harness compacts. The model
  may treat it as a hard stop. Say once that compaction is on instead.

## Worked example: two budgets for one loop

A scheduled agent's prompt said "Budget ≤12 tool calls". The controller that
sets the loop's budget had raised it to 40. Searching the prompt for
"budget" found the line; reading the controller showed the mismatch.

What the audit can claim from that alone is narrow. The model reads a figure
the harness no longer uses, so the shown budget and the real one disagree. That
does not show 40 is right, and it does not show the agent stops early: the one
run checked used 19 calls, so the prose figure did not bind there. First
establish whether the two were meant to express the same budget. If so, the
proposal is to show the model one value, taken from where it is enforced. It
records the model the figure was tuned for (here `unknown`) and the target
model, and it is settled by comparing completion rate, runs ending on the cap,
and cost on the same tasks, not by picking either number.

## What stays

Anthropic's own audit keeps these, and so does this skill:

- **Deterministic and safety checks**: tests, validators, schema checks,
  permission gates, and classifiers, monitors or reviewers whose job is safety.
  They stay where they run.
- **Completion checks** against written criteria, and a grader whose criterion
  is hidden from the worker. Send specific failures back and limit retries.
- **A named check for a failure the tool results would not show**, such as "the
  import script exits 0 on partial failure; read its log". That is context, not
  a ritual.
- **Working redundancy**, which is not cruft, and **fragile operations**, which
  keep their exact scripts.
- **Facts the model cannot supply itself**: the date, elapsed time, that
  compaction is on, a permission boundary.

Worth adding where it is missing: in an unattended harness with no way to
report problems, a tool the agent can call to report a broken task or
environment instead of working around it.

Whether a ritual still earns its place depends on the model. Anthropic's audit
drops generic rituals on Opus 5.5, while some other models' guidance keeps them
or names a specific check instead. Record which model a change was measured on.

## Verifying a change

A search hit stays a flag. It becomes a proposed change only when code,
target-model guidance or traces support it. The proposal names its location,
the model the component was tuned for and the model being audited against, and
the measurement that would justify adopting it.

Each change is a hypothesis. Make one at a time, run 20 to 30 fixed real tasks
plus the hardest ones the agent fails today, and compare cost and outcome with
the unchanged harness run a few times. A difference within the spread of the
unchanged runs is no result. A cheaper run that resolves fewer tasks is a
regression.
