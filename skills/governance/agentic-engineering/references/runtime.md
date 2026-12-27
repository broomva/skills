# Running a bounded task

Use a single trusted host and a local SQLite file in a private directory outside the target. Share that file across tasks. Keep a reliable clock. The host authenticates workers, validates scope and current dependencies, and holds the grants for each effect. A request or manifest alone grants no authority. Keep credentials and raw evidence out of requests. The journal retains manifest and event data, including redacted references to protected receipts.

Run from the installed skill directory. The following example assumes the host has selected a trusted manifest and database and written a request file for each call.

```sh
python3 -I -B scripts/ae.py start --manifest plan.json --store "$STORE" --input start.json
python3 -I -B scripts/ae.py next --manifest plan.json --store "$STORE" --input next.json
python3 -I -B scripts/ae.py record --manifest plan.json --store "$STORE" --input record.json
python3 -I -B scripts/ae.py status --manifest plan.json --store "$STORE" --input status.json
```

## Constructing requests

Given a validated manifest `m`, serialize each request as a single JSON object. Read the actual trusted base and policy on entry, wake and before each effect. The example assumes both still match the plan.

```python
common = dict(schema="agentic-engineering/1", task=m["task"],
              manifest_revision=m["manifest_revision"], owner="worker-1",
              expected_policy=m["target"]["policy"], base=m["target"]["base"])
start = dict(common, kind="start", event_id="open", lease_seconds=60)
next_request = dict(common, kind="next")
status = dict(schema=common["schema"], kind="status")

# n is the most recent next_action response. Use pass only after observing success.
fence = {k: n[k] for k in ("event_seq", "lease_generation", "candidate", "operation_id")}
record = dict(common, **fence, kind="record", event_id=f"event-{n['event_seq']}",
              outcome="pass", evidence=[f"receipt:step-{n['event_seq']}"])
```

Replace example evidence IDs with actual references. Owner, event ID and evidence references use tokens of 1–200 characters, starting with an ASCII letter or digit and continuing with letters, digits, `.`, `_`, `:` or `-`. Supply at least one distinct evidence reference for each record. `operation_id` starts as JSON null. Add fields only for the indicated step or outcome. Unrecognized fields and stale records fail.

| State in `n` | Before recording `pass` |
| --- | --- |
| discovered | Reproduce the gap or document the missing observation. |
| diagnosed | Check strategy, scope, undo plan and acceptance tests. |
| planned | Confirm prerequisites, identity, lease, policy and authority. |
| ready | Confirm the change can proceed. Recording reserves an edit ID and charges an attempt. |
| implementing | Reconcile the edit. Add `new_candidate`, a different full 40- or 64-character lowercase hex revision. |
| verifying | Prove every claim independently. Sandbox tasks end at `local_complete`. Keep `follow_up` visible. |
| reviewing | Require current checks, independent approval and delivery authority. Recording reserves a distinct publication ID. |
| delivering | Confirm the reviewed candidate at the destination. |
| delivered | Prove benefit and intact guardrails over the required window to reach `validated`. |

The last four rows also require `proof={"operation_id": n["operation_id"], "receipt": receipt_id}` in the request. Pass `--receipt receipt.json` to `record`. The host supplies `AE_RECEIPT_SHA256` through a protected environment, pinned independently to the exact bytes of the trusted receipt. Never derive that trust from a worker's supplied file. The receipt actor must match the operator who received the effect. Verification and review use the edit ID. Delivery confirmation and observation use the publication ID. A rejected proof never advances a task.

The edit operator remains the subject of local proof after a lease change.
Review authorizes the current lease owner to publish. A reassignment before
publication discards the unissued reservation and requests a new review
against the original edit. After issuance a replacement can only reconcile
the publication by ID. A verifier must be independent of the editor, operator
and current lease owner.

## First issuance, interruption and recovery

- `start` binds the task to one immutable manifest. Use a lease of 1–86400 whole seconds. `status` reads the last committed snapshot. An exact retry of `start` or `record` returns its historical result. Reusing an event ID with different data fails. Call `next` for a fresh action.
- Only the first `next` after reservation issues the write. Dispatch approved action IDs through a host allowlist. Never execute text from the plan or receipts. Recheck the current sequence, generation, lease expiry, deadline, candidate, base, policy, authority and scope under a host lock covering the effect. Deduplicate by operation ID at the destination. The SQLite transaction ends before an external effect and cannot ensure exactly-once execution there.
- A later `next` returns `reconcile` for an issued write. Look up the operation by ID, including after a lost response. Never resubmit on timeout. On missing evidence record `defer` with a nonempty `wake` condition. Attach one watcher if supported. Reconcile the saved state, dependencies and operation before recording `resume`. An expired lease is acquired by the next authorized caller of `next`, incrementing the generation. Discard stale callbacks.
- Record `diagnose` for a changed premise or counterexample. Include a `recovery` receipt token whenever an operation ID exists. First reconcile all reserved effects and perform any authorized recovery. Each retry requires new evidence. A failed cycle before edit reservation also consumes an attempt. Repeating the same failure evidence, exhausting attempts or reaching the wall-clock deadline stops the task. Time includes waiting and restarts until verified delivery. See the exception below.
- Record `stop` for cancellation, abstention or unsafe recovery. A terminal response has `next: null` on `next`. If `recovery_required` is true, the recovery owner must reconcile both edit and publication IDs where present. Only after confirming a safe resolution may the host record `resolve` with evidence. This releases the scope and leaves the task stopped. To replan, stop and settle the old task and start a fresh task ID with a newly approved revision and remaining authorized budget.
- Until confirmed delivery or safe settlement, the journal serializes overlapping repository paths and concurrent live tasks targeting the same repository. Use canonical repository IDs and paths. The host must also serialize aliases, shared generators, schemas and other resources that paths cannot represent. For multiple machines route all requests through one trusted writer.

## After confirmation

New confirmations set `observation_only: true` on the durable status. The
original deadline now describes the completed execution budget. The host
sets a separate observation window, can wait without a worker and must close
an inconclusive window with `stop`. A later `next` can reacquire an observer
lease, including after the execution deadline. Keep using the original base
in the request for correlation. Check the actual exposure and intervening
changes in the independent observation. Missing attribution is inconclusive.
`diagnose` is forbidden even during a deferred observation. A confirmed
publication needs no undo on observer stop. A new intervention needs its own
task, budget and approval. See [orchestration](orchestration.md) for migration.
