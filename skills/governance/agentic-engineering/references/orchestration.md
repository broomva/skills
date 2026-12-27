# Bounded execution and optional Maestro flows

Version 0.3. The default is a single portable SQLite journal. Two opt-in
experiments test whether a native flow kernel earns a wider role. No Maestro
install, background worker, network access or policy change is required for
normal operation. Start with [the composition decision](composition.md) when
the problem is evidence quality rather than scheduling.

## What is fixed and what the agent owns

Measure verified outcomes retained per unit of supervision under unchanged
risk limits. Starts, tool calls, accepted transitions and merges are intermediate
events. A faster route that loses a working case, hides a skip or weakens an
approval boundary can hurt the objective.

| Decision | Owner | Durable evidence | Invalidated by |
|---|---|---|---|
| Which problem is worth solving | Maintainer and consumer | Current need, alternative explanation, path, risk and stop condition | Changed intent or applicability |
| What can be changed | Trusted host | Immutable manifest, target, base, policy, scope, grants, resources, limits and undo | Any expansion, expired authority or unaccounted writer |
| How to investigate or implement | Worker | Observations, distinguishing predictions, proposed candidate and costs | Failed prediction, budget or changed premise |
| What actually progressed | One chosen execution backend | Ordered journal events or kernel receipts for a unique run | Unresolved identity, stale lease, missing predecessor or incompatible version |
| Whether claims hold | Independent verifier | Pinned replay inputs and receipt for candidate, claims, actor, operation and scope | Candidate change, affected dependency, weak controls, expiry or shared authorship |
| Publication and recovery | Authorized host and destination | Operation identity, current reviewed head, integrated tree, destination state and undo | Unconfirmed or partial publication |
| Whether value persisted | Independent observer | Exposure, denominators, counterfactual, follow-up, regressions and missingness | Incomplete window, drift or contamination |

Freeze outcome, evidence rules, effect classes and resource limits before the
first write. Let the worker choose tools within its grant, hypotheses, order of
independent reads, implementation and whether to abstain. A repeated failure
calls for one changed premise and an observation that could falsify it. Preserve
the incumbent. Compare a challenger in isolation before adoption. Record
external evidence and cost, never private reasoning. A cheaper solution can
skip any optional helper. It cannot skip the original tests or mandatory review.

A future dynamic subflow must first declare children, reads, writes, resources,
dependencies, maximum attempts and spend. Reject cycles, conflicting writers,
unbounded recursion, broader permissions and any verifier controlled by a child.
Recheck on expansion, claim and commit. The current implementation accepts
bounded exploration **inside** a work node. It does not authorize generated
subflows, recursive skill calls or model-written commands. Change the template
between runs after a paired evaluation. Keep the old definition for replay.

## Backend selection

| Mode | Input and state | Allowed use | Missing capability |
|---|---|---|---|
| Portable | Validated manifest, one host-owned journal for all tasks | Full [protocol](runtime.md), including recovery, live gates and observation | Stop if the authoritative writer cannot be reached |
| Shadow | Assessment, no run or claim | Inspect a native definition via the kernel compiler | Keep the assessment and report compilation unavailable |
| Kernel trial | One immutable sandbox run, protected files and one native instance | Six verified milestones and one disposable edit allocation | Stop that trial, reconcile it on its original backend |

Choose **before** admission. The host binds the task and resource set to one
backend and one run. The host must enforce uniqueness across machines, aliases
and stores. No database here can fence an unrelated process or two independent
hosts. Do not start a trial against a real writer, reuse an allocation in another
trial, import a partially completed journal or fall back after a lost response.
Use separate task identities and separate disposable copies for paired tests.
The native path is deliberately narrower until recovery and benefit are proven.

[Transitions](../scripts/transitions.py) owns pass rules, new candidate checks,
operation reservation and proof subjects. [The journal](../scripts/runtime.py)
owns transaction boundaries, retries, leases, recovery and event deduplication.
[The adapter](../scripts/flow.py) emits native definitions and verifies immutable
milestones against consumed predecessor outputs. Kernel receipts order that
run. The host evidence directory is a set of inputs, never a second cursor.
A proposed command, passing compiler, claim or generated driver cannot certify
a product outcome.

## Inspect a whole plan without starting it

Use the private directory and interpreter from [the entrypoint](../SKILL.md).
The Maestro CLI must support native flow definitions, `driver-skill` and, for
trials, verified sessions, work-node verification and `receipt_stdin`.

```sh
python3 -I -B "$SKILL/scripts/ae.py" shadow --input "$D/report.json" > "$D/shadow.json"
maestro flow driver-skill --definition "$D/shadow.json" --json > "$D/compiled.json"
```

Stop if either command fails. The adapter rebuilds the default plan, including
investigations, exclusions and preserves. Each node is the decision plus an
underscore and the first 16 hex digits of the canonical JSON digest of the
finding ID. Dependencies mirror the planner's proposed path conflicts. Check
the node count, names, edges, plan digest and compiled identity. An investigation
without a manifest stays an investigation. Every verifier is `/usr/bin/false`.
Never start the shadow or use the generated driver as authority.

This uses native work definitions directly. An execution graph compiler can
synthesize executable effects, defaults or reconciliation commands. A graph
hash alone cannot prove enforcement of a parallelism hint, budget or separate
stage gate. Compare effective commands and observed enforcement. Keep shared
contracts, release locks and spending limits in the trusted host. A shadow
is useful for inspecting topology, with no claim about execution equivalence.

## Run one isolated kernel experiment

Use a real authenticated session and a disposable Maestro workspace (`LAB`)
separate from the target and the host evidence directory (`D`). Pin an immutable
trusted interpreter and skill tree, including imports, for the lifetime of the
run. The host exclusively owns the directory, its parents, the definition and
the evidence files. No target-controlled checkout, environment, symlink or
worker can supply them. Use a reliable clock. Exclude secrets and raw private
payloads. Reject an ambiguous host or any change to the trusted environment.

1. Obtain and validate a sandbox manifest. Author `run.json` with exactly
   `schema` = `agentic-engineering/1`, `kind` = `flow-run`, `manifest` (the full
   object), `owner` (authenticated worker token), `run_id` (fresh unique host
   token) and `started_at` (integer Unix seconds). Associate that owner with
   the authorized session and enforce it before each action. The kernel
   verifies the session. The verifier cannot infer identity from a string.
2. Generate, inspect, compile and start once. Keep the returned instance and
   IR hash. Reconcile an interrupted start against the host allocation and
   owned instances before taking another step. If uniqueness is uncertain,
   stop. Never launch a second instance to recover a lost response.

```sh
python3 -I -B "$SKILL/scripts/ae.py" flow --input "$D/run.json" > "$D/trial.json"
maestro flow driver-skill --definition "$D/trial.json" --json
maestro --workspace "$LAB" flow start --definition "$D/trial.json" --json
maestro --workspace "$LAB" flow next --instance "$INSTANCE" --json
maestro --workspace "$LAB" flow claim --instance "$INSTANCE" --node-id "$STEP" --json
```

3. Follow the enabled node. The host checks the claim, owner, budget, current
   policy, scope and actual evidence. It writes `<step>.json` atomically once
   as a protected milestone. Each has `schema` as above, `kind` = `milestone`,
   `run` = digest of the run object, `step` = node name, `predecessor` = digest
   of the full previous accepted output (digest of JSON null at entry) and
   `evidence` = nonempty list of distinct reference tokens. Keep the bytes
   behind each reference. The host verifies their meaning. Additional fields
   are legal only in the two rows below.

| Node | Host obligation before accepting | Extra fields | Success |
|---|---|---|---|
| discovered | Reproduce the gap and distinguish a healthy neighbor | None | diagnosed |
| diagnosed | Approve a scoped strategy, frozen independent oracle and undo | None | planned |
| planned | Confirm prerequisites, actual permissions, identity and isolation | None | ready |
| ready | Bind the one disposable allocation to this run under the host lock | None | implementing |
| implementing | Reconcile the allocation and independently identify its changed contents | `new_candidate` | verifying |
| verifying | Verify the pinned replay and all claims | `proof` and `receipt_sha256` | local_complete |

Canonical digest means SHA-256 of Python
`json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()`,
including default ASCII escaping. The edit allocation ID is the canonical
digest of `["sandbox-edit", run_digest]`. The host reserves and deduplicates
it **before** permitting a sandbox edit. A second claim for the same allocation
reads the prior result or stops on ambiguity. A new claim cannot justify a
second edit. The kernel never edits a checkout. The trial has one candidate,
even if the manifest allows more attempts. Failed implementation, expiry,
lost evidence or requested replan ends eligibility for that trial. Stop and
retire through the host's supported procedure. Reconcile the disposable
allocation before discarding it or requesting a new one with remaining budget.

For `verifying` the [independent adapter](evidence.md) issues `receipt.json`
in the protected directory. Use the SHA-256 of those **exact bytes** for
`receipt_sha256`. The proof has only `receipt` (the trusted receipt ID) and
`operation_id`. The worker cannot choose the pin or write the packet.
A digest binds bytes, it cannot authenticate a producer.

4. Compute prospective outputs. Omit `--previous` only for `discovered`.
   Use the predecessor that the kernel accepted, never an unconfirmed
   proposal. Store proposals privately by step. Keep claim tokens private.

```sh
python3 -I -B "$SKILL/scripts/ae.py" milestone --input "$D/run.json" \
  --step "$STEP" --previous "$PREVIOUS" > "$D/$STEP.output.json"
maestro --workspace "$LAB" flow complete --claim-token "$CLAIM_TOKEN" \
  --outputs "$(cat "$D/$STEP.output.json")" --json
maestro --workspace "$LAB" flow status --instance "$INSTANCE" --json
maestro --workspace "$LAB" flow spine --instance "$INSTANCE" --json
```

The four output fields are `state`, `candidate`, `operation_id` and `packet`
(the milestone digest). The kernel independently re-runs the verifier with its
own consumed inputs on stdin. A rejected output cannot advance. After a lost
reply inspect the same instance, IR, accepted step and receipt. If missing
or inconsistent, withhold the next action. A retry of a pure verification
can use the same protected bytes and a valid claim. Do not replay effects.
The host checks the clock and authority again at any actual effect. Verification
checks time at evaluation, so delayed persistence alone cannot authorize
another action. The terminal result proves only the sandbox claims.

## Publication and durable observation

The portable journal verifies local proof and independent review, reserves a
different publication operation, and issues it once. Never confirm on a sent
request, check summary or partial destination list. A trusted delivery receipt
must account for every intended destination on the integrated candidate. Hold
the lock through uncertainty, including a timeout. Require a separate recovery
record for unresolved edits or publication. One host lock must span the effect.

A verified destination now atomically marks the task `observation_only` and
releases its write scope. Retain the candidate, edit and publication IDs and
all earlier proofs. The observer may wait, resume, verify benefit or stop.
Neither a new owner nor a failed observation can reopen the publication.
The execution deadline stops applying to passive follow-up. The host owns a
separate finite exposure window and wake condition. Close missing attribution
as unknown, record harm separately and admit a fresh remediation task if
needed. Delivery alone never counts as benefit.

Drain old writers before upgrading. Existing journal entries without the
marker retain their prior lock and deadline behavior. Finish or safely settle
them under their pinned version. Never reconstruct a confirmation from a state
name. For rollback, disable new trials and drain outstanding tasks with their
original code, including observers. Older writers do not understand the marker.
Use a fresh store only after all conflicting work is settled.

## Acceptance and promotion

Run the normal suite with PyYAML and, on a verified host, run
`AE_TEST_MAESTRO=1 python3 -I -B -m unittest discover -s tests -v`. The opt-in
test creates a disposable workspace, executes the real kernel, exercises a
rejected output and checks state across independent processes. A skipped
native test leaves kernel compatibility unknown. Replay the same CI collision
through both paths. Compare candidate content, ordered phase outcomes, proof
subjects, negative controls and terminal scope. Different run and operation
IDs are expected. Probe expired clocks, replay, stale owners, lock conflicts,
lost effects and deferred observation separately on the journal.

Only consider expanding kernel ownership after [matched experiments](composition.md)
demonstrate retained value and rehearsed recovery, including a lost start,
worker death during an edit, lease transfer, simultaneous writers, stale
integrated head, partial delivery and rollback. Require destination-level
idempotence, independent approval, a common resource fence and pinned versions
before designing a live adapter. This release contains no such adapter.
