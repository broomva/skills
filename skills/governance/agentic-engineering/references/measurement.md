# Measuring outcomes and preserving capability

Run from the installed skill directory with redacted, host-verified evidence.

```sh
python3 -I -B scripts/ae.py measure --input evals/measure-example.json
python3 -I -B scripts/ae.py compare --input evals/compare-example.json
```

Both examples are synthetic. The first proposes reviewing two slots. The second retains
the incumbent because a missing pair and a damaged solution undermine the evidence.
These commands compute reports. They never fetch receipts, change limits or authorize work.

Use one frozen `context` per input. Its ID binds the target, producer and consumer revisions,
environment, process and acceptance epoch, host, model, tools, workload, risk and actor.
The host must verify source identity, independence, applicable revisions, timestamps and
permissions before supplying data. Keep raw logs private. Use distinct redacted receipt IDs.
All times are Unix seconds evaluated at the supplied `as_of`. Change IDs when settings change.

## Observations

Use [the observations example](../evals/measure-example.json) as the field template.
Supply one disjoint count per eligible unit per signal in a half-open window. Deduplicate
objective IDs upstream. Count blocked, timed-out and missing cases among eligible starts.
A scoped exclusion carries `count`, `reason` and `authority`. Use `null` for an unknown
denominator and `error` for a collection failure. Window end must precede or equal
`event_at`, then `collected_at`, then `as_of`. Expiry is exclusive.

For the following fractions, `counts` must sum to `eligible - missing`. The first count
is the numerator. Keep tool, stage and risk populations separate.

| Signal | Eligible unit | Count fields |
| --- | --- | --- |
| completion | arc | independent, rescued, blocked, timed_out, failed |
| tool | attempt | unexpected, success, refused, bad_invocation, missing_input, outage |
| coordination | examined outcome | lost, distinct, disputed |
| evidence | applicable candidate past deadline | gap, verified |
| review | sampled finding | valid, invalid, disputed |
| outcome | exposed change | retained, partial, reversed, superseded |

For `interruption`, record preventable requests per 100 eligible arcs using counts
`preventable`, `clarification`, `credentials`, `approval`, `denied` and `owner_minutes`.
For `queue`, subtract useful completions (`eligible`) from arrivals and report nearest-rank
p50 and p95 from wait minutes. Preserve oldest age, censored work and reviewer effort.

A repeated identical ID counts once. Conflicts, shared origins, self-reports, zero exposure,
stale data and incomplete samples yield unknown. Replay a known fault and healthy control
through an independent source. A process upgrade needs a separately reviewed mapping.
Each optional intervention links its observation to a recommendation, authorization,
application and equal-length later observation. Omit the unfinished suffix. Mark a
decline or reversal explicitly. A follow-up alone cannot establish causation.

Without a calibrated `capacity` policy, observe only. In shadow mode, require consecutive
complete windows after cooldown with unchanged instruments, distinct receipts and stable
guards. All p95s above the overload threshold suggest one bounded reduction. All below
recovery suggest one step toward baseline only from below. A separately authorized
pilot may exceed baseline up to the declared maximum. No automatic recommendation
increases the limit beyond baseline. Gaps freeze tuning and withhold derived statistics.
A direct, fresh, independent report of an unsafe release still signals an interrupt
even when counts are incomplete. Any live pilot needs its own authority, comparable
unchanged path, retained-outcome follow-up, stopping rule and rehearsed rollback.

## Paired comparison

Freeze [the protocol and task manifest](../evals/compare-example.json) before inspecting
hidden outcomes. Change one optional intervention. Match the deadline, compute, fixtures,
tools, permissions and mandatory shields. Calibrate `baseline_variation` on repeated
unchanged runs outside the holdout. Use a separate evaluator, randomize order and isolate
caches and contexts. The independent host owns and verifies these declarations.

Assign each task to exactly one class. Number repeats from one. Use `solved`, `failed`,
`timeout` or `abandoned` and a unique receipt per arm. Mark missing arms or unknown costs
`null`. Every planned start remains in resolution. Only solved and failed count for
completed-only quality. An absent or stale arm blocks eligibility. Losses include previously
solved starts with no response. Missing baseline results cannot generate new wins.
The resolution delta is paired wins minus losses divided by all planned starts.
An incomplete panel has no reportable lower bound or promotion gain.

For each class with n independently sampled tasks, average the paired resolution changes
within tasks. Balanced repeats give each task equal weight. For G classes the simultaneous
one-sided 95% Hoeffding lower bound is `max(-1, delta - sqrt(2 log(20 G) / n))`.
Correlated tasks or tuning on holdout invalidate this interpretation. The bound concerns
resolution. Cost savings are descriptive.

Every class must meet `min_tasks`, preserve solved count, stay within `max_damage` as a
fraction of baseline solves, and clear the negative `loss_margin` strictly. The targeted
gain (resolution difference or fractional cost saving) must reach `minimum_gain` and
exceed baseline variation. A critical candidate failure or uncertain preservation keeps
the optional intervention off. Isolate an unsafe incumbent. Even a qualifying panel
only makes the intervention eligible for review.
