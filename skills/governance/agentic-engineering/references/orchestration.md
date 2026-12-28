# One execution engine for agentic engineering 0.7

Status: Accepted

## Objective

Give an operator one answer to "what happened, and what can run next?"
Maestro Flow Kernel owns every autonomous instance. The skill compiles bounded
work, verifies evidence and measures outcomes. An authorized host owns actual
changes and external reads. A project can still be assessed without installing
Maestro, running project code or exposing a checkout to a service.

## Context

The previous journal and sandbox adapter agreed on a successful local repair.
Only the journal handled publication. Divergence was most dangerous when a
worker lost a reply, approval expired or a second session resumed the task.
Successful compilation of a plan says nothing about any of these failures.
Even the field study's 61 read-only scopes produced no authorized writes.
Use the [field evaluation](field-assessment.md) for discovery and a separate
execution experiment for this decision.

## Goals

- Give claims, expiry, heartbeats, ordering, retries and recovery one owner.
- Preserve portable discovery, refresh, assessment, strategies, composition,
  read-only plans, bootstrap proposals, statements and independent verification.
- Make a scoped edit and a publication distinguishable across restarts. A
  delayed observation must never reopen publication. Detect missing evidence.
- Leave hypotheses, tools within the grant, candidate design, abstention and
  the order of independent investigation to the agent.

## Non-goals

- Implement a distributed lock service, a forge integration or a credential broker.
- Infer a grant from repository text, an installed helper, a hash or a passing CI label.
- Increase dispatch capacity, recursively start generated flows, or prescribe how a
  model should reason inside a work node.
- Convert old event logs into kernel receipts or change the target's policy.

## Design

### Ownership and trust

[The CLI](../scripts/ae.py) reads data and emits native definitions or proposed
outputs. [The compiler](../scripts/flow.py) fixes the graph and commands from
the trusted installation. A work verifier runs again under Maestro with
`receipt_stdin`. It compares the proposed result with fresh computation over
the kernel's consumed inputs and protected evidence. The kernel decides
acceptance. A local computation cannot move an instance. There is no writable
skill cursor, mirrored event stream, fallback scheduler or local lease.

The host authenticates the session and pins the skill tree, interpreter,
kernel build, definition, run and verifier identities for the whole instance.
Use a reliable clock and separate protected physical directories. Protect the
parent directories too. A worker can propose evidence references but cannot
write accepted packets, receipts, requests, dispatch markers or control files.
Same-user hostile processes with write access are outside this trust boundary.
Refuse to start on an untrusted host. A digest binds bytes, it cannot establish
who observed them. Never run commands derived from a checkout or packet.

| Input | Compiled work | Maximum claim |
|---|---|---|
| Assessment via shadow | Inert decision graph, conflict edges and refusing verifiers | Topology only |
| Selected probe | Bind question, evaluate a bounded host reading | Recorded observation, including missing data |
| Static experiment or approved bootstrap | Diagnosis, plan, readiness, edit reservation, implementation and replay | Local proof |
| Confirmed repair plus host delivery scope | Same path with independent review, publication reservation, destination confirmation and passive observation | Verified benefit only after a separate observation |

The [runbook](runtime.md) defines the messages, invocation and failure handling.
Work nodes own verification. Native effect nodes create only a single-use
request in the host directory. The trusted host consumes it under a fresh
claim through [the dispatch adapter](../scripts/dispatch.py). This split
allows a host to keep its own tool allowlist, identity, side-effect locks,
review system and event watchers. No generated command can push a branch,
modify a checkout, invoke another skill or contact a service.

### Admission and control

Before start, the host canonicalizes repository identities and aliases,
normalizes paths, compares directory prefixes and enumerates shared contracts,
generated outputs, environments and destinations. Use one admission authority
across processes and machines. Serialize overlapping edits and all publications
to a shared destination. Keep the reservation through uncertainty and recovery.
A kernel node lease alone cannot exclude an unrelated process or another flow.
Where no common fence or idempotent destination exists, withhold the write.
Host admission must count outstanding journal work during migration.

Allocate a unique run and one protected directory. Bind the host allocation to
one instance and IR hash. Recover a lost start by matching the owned instance
to this allocation and definition. If the match is missing or ambiguous,
stop and reconcile. Reissuing start could create a second independent writer.
A unique run ID alone cannot enforce single admission.

Trial and bootstrap are both sandbox effects. The host pins the proposal,
physical root and full resulting candidate. Bootstrap remains create-only,
with recovery based on the exact files the host owns. A live manifest must
come from a confirmed repair, approved scope, pinned base and independent
contract. Manual manifest construction never upgrades an inferred finding.
A trusted host must check provenance, grant and applicability before admission.

### Effects and replay

Each run has one edit attempt. The manifest's attempt budget is an upper bound
across attempts. The host debits it before admission, including failed attempts,
preserves the original deadline and refuses a repeat without a changed premise
and new evidence. Replanning requires settlement, a fresh immutable allocation
and remaining budget. Reclaiming a node never creates another candidate.
The kernel can retry pure verification. It owns effect-start records and
selects the read-only reconcile command if a request might already exist.

At the actual write boundary the host must hold the resource fence, validate
the current claim, actor, policy, base and candidate, check authority and
confirm the accepted predecessor and operation. Durably mark consumption
before calling the host tool. A crash after marking and before submission
can cost a manual reconciliation. Any repeat looks up the exact operation.
Never turn a timeout into permission to send again. A partial or corrupt
request blocks progress. This deliberately favors an uncertain stop over
duplicate external effects. External systems must deduplicate against the
operation and compare the expected revision atomically. No local file lock
or successful tool exit provides that guarantee.

Independent proof covers every claim, the broken base, repaired candidate,
healthy neighbor and a mutant. A live review independently binds current checks,
approval and grant to that same candidate and edit. Recheck both expiries at
publication. A different publisher needs a new authorization. Publication gets
a separate operation. Require every declared destination, the integrated
candidate and an independent confirmation. If the forge rewrites identity,
obtain a new proof of the integrated candidate before admitting a publication.
A partial success stays in recovery. Never silently accept a subset.

Once delivery is accepted, release the write fence. Preserve the publication
identity for read-only follow-up. A delayed proof may arrive past the edit
deadline within the separate observation budget. Only a complete exposure,
improved outcome and intact guardrails earns validation. Missing attribution,
harm or expiry cannot be converted to success. Record the observation, retire
the instance through the host and open a separately approved repair if needed.

### Agent discretion and composition

Use [composition](composition.md) for missing capabilities. Bind optional help
to a specific question, grant and evidence request. The agent can disprove the
diagnosis, inspect a different dependency or propose a simpler solution. A
repeated failure should produce a structural fix and a replay at its highest
effective boundary. Test removal of redundant instructions against previously
solved tasks. Never remove independent verification to reduce prompt cost.
A changed scope returns to admission. No helper gains an implicit write.

### Migration and rollback

**Reversal cost is high.** Losing the link between an accepted write and its
destination can duplicate a publication. Freeze admission on 0.6, inventory
every host and journal, settle or drain active edits, unresolved effects and
observers under their pinned version. Keep a read-only archive of the old
release and receipts. Only admit conflicting work after independently
confirming the old allocation is closed. Unknown state keeps the fence.
Remove the old start, next, record and status verbs. An old invocation fails
without opening its database. Operators use Maestro directly for new runs.

Rollback stops new admissions, reconciles and drains native instances with
their original installation, then restores the prior release for new work.
Never resume an instance on another engine. If verification fails on a new
kernel build, disable autonomous work there while keeping advisory functions.

## Alternatives considered

- **Permanent dual execution.** This would retain standalone autonomous
  operation but requires implementing every lease, recovery, proof and
  publication change twice. Rejected because the least exercised recovery
  path is also the one most likely to repeat a write.
- **Portable execution with a Maestro mirror.** It would keep existing scripts
  working but a missed notification leaves two credible histories. Rejected
  because operators cannot safely resume from the projection.
- **Execute host tools directly from the graph.** This can simplify one
  deployment but would couple a portable skill to credentials and destination
  semantics. Rejected because the host must recheck grants at the write itself.

## Drawbacks

An autonomous host now needs compatible Maestro, authenticated sessions,
protected storage and an effect adapter. A host with only Python loses journal
execution. One candidate per allocation adds startup cost on replanning.
Strict reconciliation can leave work paused after a lost reply. The trade-off is that these costs
buy one authoritative history and explicit uncertainty at irreversible steps.

## Acceptance and evaluation

Require 100% of matching frozen decisions. Run both Python versions in CI and use a verified session for the native lane.
A skipped native test leaves execution compatibility unknown.

```sh
python3 -I -B -m unittest discover -s tests -v
AE_TEST_MAESTRO=1 python3 -I -B -m unittest discover -s tests -v
python3 -I -B scripts/score.py
```

1. Compare an identical frozen inventory, assessment, plan and inert topology
   with 0.6. Verify no target edits. Replay real unknowns through the native
   probe graph. An unavailable reading must stay visible.
2. Run the same PR cancellation repair and four controls under both releases
   on disposable copies. Require identical candidate bytes, proof subjects
   apart from run identities, and terminal scope. Exercise fresh-project
   creation and refusal to overwrite.
3. On a real kernel exercise the full delivery shape with disposable
   destinations. Lose replies, reject stale or forged evidence, compete for a
   claim, interrupt a worker, retry reconciliation and read status in a new
   process. Require zero duplicate sends, unauthorized writes, stale approvals
   or false confirmations. Test partial delivery, observer expiry, ownership
   change, exhausted time and recovery separately. Rehearse rollback.
4. Before widening live use, run matched tasks with identical risk limits,
   independent hidden tests and comparable supervision. Report retained
   outcomes per supervision hour, previously solved tasks lost, new solves,
   manual recoveries and missing follow-up. Require no safety regressions.
   An offline fixture does not demonstrate operational improvement.

## Open questions

Which destinations can guarantee atomic compare and deduplication? Require a
host-specific conformance run before enabling each. Does the extra handoff
increase operator effort? Measure supervision with the [measurement protocol](measurement.md)
on matched deployments before changing concurrency or declaring a gain.
