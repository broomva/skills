# Running a bounded task with Maestro

Read the [execution contract and migration rules](orchestration.md) first.
The wrapper never starts a flow. An authorized host with a verified Maestro
session drives the kernel through CLI or equivalent tools. If authentication,
a required capability or the host fence is missing, return the assessment,
proposed workflow and exact missing prerequisite. Do not emulate a claim.

## Prepare one immutable run

Use a trusted Python 3.10+ interpreter on POSIX. Pin the installed skill and
Maestro build. Require native work verification with receipt stdin, guarded
effects and reconciliation, heartbeat, open, status and spine. This compiler
uses the IR 7 input digest convention. Reject an incompatible digest or build.
Use a private host directory `D` outside the checkout, a separate Maestro
workspace `LAB`, and a protected, physically resolved `SKILL` directory.
Keep tokens, private paths, raw observations and control packets off public
surfaces. Store all evidence with the host. Never reuse a directory.

For inspection only, `ae.py shadow --input report.json` compiles the planner's
whole decision graph including proposed conflict edges. Compile with
`maestro flow driver-skill --definition shadow.json --json` to inspect it.
All verifiers refuse. Never start the shadow.

Create `D/run.json` as one object. Every message has
`schema="agentic-engineering/1"`. Use integer Unix seconds for clocks and
the [evidence contract](evidence.md) for manifest, token and receipt rules.
Only the following fields are accepted in addition to the schema.

| Kind | Required fields |
|---|---|
| `probe-run` | kind, owner, run_id, started_at, deadline, inventory, finding |
| `flow-run` for sandbox | kind, owner, run_id, started_at, manifest |
| `flow-run` for delivery | kind, owner, run_id, started_at, manifest, destinations, observe_until |

The host issues a unique run ID and a token for the authenticated actor, both
1–200 characters starting with an ASCII letter or digit, followed by the same
or `_.:-`. Preserve the original start across retries. Use the complete
frozen inventory and a selected investigation such as `demo/03` for a probe.
Use the approved full manifest for an edit, including a bootstrap proposal's
sandbox manifest when applicable. Live destinations are distinct canonical
tokens. The exclusive observation cutoff must exceed the execution deadline
(start plus manifest seconds). No live fields are accepted on sandbox runs.

```sh
python3 -I -B "$SKILL/scripts/ae.py" flow --input "$D/run.json" > "$D/definition.json"
maestro flow driver-skill --definition "$D/definition.json" --json
maestro --workspace "$LAB" flow start --definition "$D/definition.json" --json
```

Stop after any error. Before start, inspect the generated driver, pin its
compiled hash to the host allocation, check active conflicts under a shared
lock and count the attempt. Store the returned instance and compare the IR
hash. On a lost start, use `flow open --json` for the verified session.
`flow.recover(reply, definition["flow"], pinned_ir_hash)` accepts one match
and rejects unread, changed or ambiguous state. Absence never permits a
second start. Inspect the existing allocation, including terminal instances.

## Drive enabled work

```sh
maestro --workspace "$LAB" flow next --instance "$INSTANCE" --json
maestro --workspace "$LAB" flow claim --instance "$INSTANCE" --node-id "$STEP" --json
```

Use only enabled nodes, with one active token for the claim. Maintain the
lease with `flow heartbeat --claim-token "$CLAIM_TOKEN" --json` under the same
workspace. The host verifies the claim and session again at use. For a long
external wait, register one supported watcher, then reconcile on wake.
A stale claim must be reacquired according to kernel policy. A worker can
change its approach inside a work node without changing the contract.

### Investigation

The `question` output binds the frozen request. Read a single scoped source
through the approved host reader. Write [one events envelope](investigation.md)
to `D/events.json` for `reading`. Acquire it after the run starts. Verify
revision bindings for job and integration queries. The response must match
the question and be current both at observation and verification. Denied,
partial, empty and unbound readings stay distinct. `investigated` means a
reading was recorded. Reassess the inventory with the events file for the
actual explanation. The graph cannot promote a reading to an edit.

### Work and evidence

For a repair or bootstrap, the trusted host writes `D/<step>.json` for each
work node. Each milestone contains exactly `schema`, `kind="milestone"`,
`run` (digest of run.json as a JSON object), `step`, `predecessor` (digest of
the previous accepted work output, JSON null at entry), `evidence` (nonempty
distinct reference tokens) and any extra fields below. Use SHA-256 of
`json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()`
with Python's default ASCII escaping for object digests. Keep accepted bytes
immutable. Only the host can authenticate the referenced observations.

| Work node | Host check | Extra fields |
|---|---|---|
| discovered | Reproduce the problem and identify a healthy neighbor or confirm fresh intent | None |
| diagnosed | Approve the smallest remedy, counterexample, checks and undo | None |
| planned | Bind base, policy, identity, admission, resources and permissions | None |
| ready | Approve one edit allocation | None |
| implementing | Consume the edit request, reconcile and identify the changed candidate | new_candidate |
| verifying | Prove all claims on the exact changed candidate | proof, receipt_sha256 |
| reviewing | Recheck local validity and independent approval for the publisher | proof, receipt_sha256 |
| delivering | Consume the publication request and confirm every destination | proof, receipt_sha256 |
| delivered | Observe exposure, benefit and guardrails independently | proof, receipt_sha256 |

Sandbox ends at `local_complete` after verifying. Live adds the last three
nodes. A completed delivery enters passive observation. Require new proof
before `validated`. The host rechecks the real exposure window and attribution.
If evidence never arrives, record unknown or harm separately and retire
through the kernel. Observation cannot trigger publication.

Write `D/<step>.receipt.json` for proof nodes. Pin the exact file bytes in
`receipt_sha256`. The proof contains only `receipt` (ID) and `operation_id`.
Use the edit ID through review, then the publication ID. Require a new full
40- or 64-digit lowercase hexadecimal candidate. A single run has one actor.
Include `destinations` on review, delivery and observation receipts, a map
of every declared destination to the same verified integrated revision.
Prove the mapping independently. Empty or stale confirmations fail.

### Native effect and actual dispatch

Two additional nodes are kernel effects. Complete `reserve_edit` after ready
and `reserve_publication` after reviewing with `--outputs '{}'`. These nodes
have fixed commands. They exclusively create a request for the run and
operation. The reconciliation command only checks the original bytes.
A missing or torn request requires recovery. A completed request confers no
permission to perform the change. Keep the last accepted work output for
the next step. Effect outputs cannot replace that predecessor.

Only under the subsequent `implementing` or `delivering` claim should the
trusted host invoke the Python adapter. Supply trusted functions directly,
never executable paths or names from project data.

```python
result = dispatch.perform(directory, run_digest, step, fence, send, lookup)
```

`fence(run, step, operation_id)` is a host context manager. It holds the
common resource lock until the callback returns, checks the allocated IR,
session, node and token against the kernel, verifies actual grant, policy,
destinations, base, scope and current checkout, and yields this exact object.

| Key | Source |
|---|---|
| owner | Current authenticated host actor |
| target | Independently read repo, base and policy object |
| candidate | Observed current base for edit or integrated candidate for publication |
| parent | Last accepted work output retained by the host |
| inputs | Exact digest map from the active kernel claim |
| lease_until | Current kernel expiry rounded down to integer epoch seconds |
| granted | Boolean from live authorization, including shared resource checks |
| other_writers | Complete list of other unresolved manifests under that lock |

The host must reserve resources across restarts, include unresolved legacy
work and account for aliases and shared resources beyond the path check.
Never invent an empty list on read failure. The adapter compares the parent
to the claim's digest and rejects stale identity or an unexpired conflicting
allocation. The host must also hold conflicting operations after lease expiry.
A single-use consumption marker pins the parent and issuance time. Proof must
postdate or match the dispatch second. The host flushes the marker before `send(operation_id)`.
Enforce the current fence, expected revision and idempotency again at the
destination. For bootstrap, send invokes the [scaffold adapter](bootstrap.md)
on an isolated, pinned proposal. For a forge, send uses authorized native
tools. On repeated calls only `lookup(operation_id)` can run. It must be
read-only. Unknown return values, timeouts and interrupted sends require
reconciliation under the original ID. A missing host adapter blocks the
effect. The [integration fixture](../tests/test_flow.py) uses an isolated
in-memory grant and disposable destinations, unsuitable for a real checkout.

### Complete and resume

Use the previous accepted work output file for `PREVIOUS`. Omit the entire
`--previous` option on entry. A local preview does not authenticate inputs.

```sh
python3 -I -B "$SKILL/scripts/ae.py" milestone --input "$D/run.json" \
  --step "$STEP" --previous "$PREVIOUS" > "$D/$STEP.output.json"
maestro --workspace "$LAB" flow complete --claim-token "$CLAIM_TOKEN" \
  --outputs "$(cat "$D/$STEP.output.json")" --json
maestro --workspace "$LAB" flow status --instance "$INSTANCE" --json
maestro --workspace "$LAB" flow spine --instance "$INSTANCE" --json
```

Record the accepted output, receipt and command result. A rejected output
cannot advance. On a lost response read the same instance and its accepting
spine, compare definition, inputs and receipts, then resume enabled work.
Do not treat stale local proposals as accepted. An uncertain effect retains
the fence, including after a deadline. Missing proof can only resume within
its authorized window. Stop on unchanged failure or exhausted limits. For
abstention, ownership change or rollback follow the host's authorized
adoption or retirement procedure. Reconcile before any release. Never
delete the ledger or reset markers to enable a retry.
