# Refresh evidence for unresolved findings

Run one read-only cycle on an assessment wake. A host can call the Python API
directly or exchange a pinned file with the CLI. The same validators handle
both. The skill never discovers a provider by executing a file, installs a
hook, subscribes to events, changes capacity or manages credentials.

## Division of responsibility

The operator chooses the physical checkout, reader, approved source, scope,
reviewed revision and limits. An independent host inspects the actual artifacts
and owns access, authentication, timeouts, cost, retries and a protected cache.
The host must reject edited or self-issued proof before constructing an answer.
The skill checks binding, lifetime, typed consistency and the permitted conclusion.
The strongest conclusion is a reported M2 mechanism under investigation.

Do not let a repository, worker or generated plan choose the allowlist, paths
to open, environment variables, source pins or answers. Hashes link a response
to inputs. They cannot authenticate an issuer. Keep all inputs and outputs in
a private host directory outside the target. Never feed a discovered path,
command, prompt, token or URL into a reader. Strip secrets and free text from
exports. Use one trusted reader per finding per cycle.

## Wire the host

Use trusted imports as in [the CLI](../scripts/ae.py). First collect and assess
the live roots. Review each selected unknown's `id` and `probe.request`, then
approve its binding. This example shows a single pre-approved reader. In a
service, resolve these values from host configuration. Freeze the policy
before invoking readers and check it again at return.

```python
import planning
import refresh
from contracts import envelope

def collect():
    return planning.freeze(approved_roots)

def policy():
    return envelope("sources", budget=1, bindings=[dict(
        finding="demo/05", probe=approved_probe, adapter="bstack",
        host="independent-ci", source="consumer-check", path="tests/test_consumer.py",
        context=current_context_digest(), ttl=1800)])

readers = {"demo/05": refresh.receipt_reader(response_file, trusted_pin, [proof_file])}
result = refresh.refresh(collect, policy, readers, protected_cache)
work = planning.plan(result["assessment"])
```

A live reader is a callable `reader(challenge) -> response`. Acquire the
authorized read inside that function on demand. Replace the file reader
with a provider callback to fetch fresh results. Map provider fields using
the table below. The skill has no implicit access to a provider. An absent
callback emits a challenge for the external runtime in `requests`. A reader
may raise `PermissionError`, `OSError` or `ValueError` to report denial,
unavailability or malformed evidence. Unexpected failures abort the cycle.

- `probe` is the reviewed 64-character digest from the static row. It covers
  repository, base, policy, sampled fingerprint and question. After a change,
  validate the new target and renew the grant. Never blindly copy a new pin.
- `context` is a lowercase SHA-256 digest over the host's relevant dependencies.
  Include canonical checkout identity and actual commit, dirty inputs outside
  the scanner, issuer, approved adapter version, installed tools, environment,
  protected job roster or cohort definition, and the current source generation.
  Invalidate on revocation or evidence change. Never hash credentials into it.
- `path` is the relative evidence scope in the named host. `host` and `source`
  are stable tokens. `ttl` is an integer in seconds from 1 to 86400. The
  request digest binds the complete binding and current probe.
- Allocate a host-approved `budget` of 0 to 100 total callbacks and outstanding
  requests in priority order. Charge outstanding requests once when servicing
  the batch. Only dispatch `requests`, never everything under `decisions`.
  A response import validates an already charged request without another
  provider call. Do not replenish a budget by looping the CLI.

## File exchange

Use a `refresh-input` envelope with `schema` equal to `agentic-engineering/1`,
`kind` equal to `refresh-input`, `sources` as above, and `cache` and `readings`
as objects keyed by finding ID. Start with empty objects. The trusted host
supplies `AE_REFRESH_SHA256` independently over the exact private packet bytes.
Never compute that pin from an untrusted input. Set a new pin whenever the
host issues a new packet. The CLI always recollects explicit roots.

```sh
python3 -I -B "$SKILL/scripts/ae.py" refresh --root "$REPO" --packet "$D/host.json" > "$D/cycle.json"
```

Service the bounded requests and put their responses in `readings`. Re-run
with the new packet, keeping the same grants and root set. Save `cache` from
the result in host storage. Use `assessment` with `plan`, or add
`--assessment-only` to emit a direct planner input. Prefer the full result for
audit. Invalid envelopes, changed inventory or policy, clock regression and
missing pins fail the cycle. Inspect per-finding statuses even on exit zero.

## Response contract

An example below uses abbreviated identities and illustrative clocks. Replace
all of them with the actual observed values. `request` echoes the challenge's
`request`. `evidence` holds distinct lowercase SHA-256 digests of the actual
artifacts, in order. The file reader checks these against the separately supplied
proof files on acquisition. A callback or packet issuer must do the equivalent.
The clock is UTC epoch seconds with `collected_at <= now < expires_at`. Never
extend an old result by repackaging it.

```json
{
  "request": "CHALLENGE_DIGEST",
  "status": "ok",
  "collected_at": 100,
  "expires_at": 130,
  "evidence": ["PROOF_DIGEST"],
  "data": {
    "executed": 2,
    "failed": 0,
    "controls": {
      "negative": "broken-consumer", "rejected": true,
      "neighbor": "healthy-consumer", "accepted": true
    }
  }
}
```

Use `partial`, `denied`, `unavailable` or `unsupported` with the same envelope,
an empty evidence list and empty data object for failed reads. These never
produce facts. Preserve the missing denominator even when a narrower claim
succeeds. Each successful `data` object uses exactly the fields below.
`controls` always refers to two distinct externally exercised cases as above.
A test-count summary, a policy document or a self-authored assertion alone is
insufficient. [Executable examples](../tests/test_refresh.py) cover all profiles.

| Adapter and capability | Required normalized data and scope |
|---|---|
| `maestro` 03 | `claims` with id, owner and contract for simultaneous assignments. `history` with unique id, owner and event (claimed, submitted, cancelled, expired or recovered). `controls` for overlapping and disjoint work. Reconcile conflicting claims first. A broker replay does not measure writer adoption. |
| `bstack` 01, 02, 04–07, 09–11 | `executed` and `failed` counts plus `controls` for the selected consumer. Check the exact source revision and selected inputs. A green empty harness proves nothing. |
| `environment` 09 | `platform`, distinct installed `versions` tokens, `isolated`, `adjusted` and `controls`. Keep modified fixtures separate from unchanged failures. |
| `github` 06 | `head` and `reviewed` matching the scanned revision plus `controls` for stale and current review. |
| `github` 07–08 | `base`, `head`, `candidate`, ordered `parents`, `landed`, `tested_tree` and `landed_tree` from independent commit reads. Use the protected `required` names and one entry per job in `jobs` with name, status and tested candidate or null. Use null for truncated provenance. At least one job must bind, all required jobs must succeed and none can contradict the candidate. Report the exact fraction. Full enforcement remains open. |
| `github` 10 | `releases` with id, destination, generation and published_at. Include `controls` for ordering and fallback. Compare multiple events within one destination. Investigate intentional rollback separately. |
| `outcomes` 12 | `cutoff`, `eligible` and disjoint counts `retained`, `reverted`, `regressed`, `unknown`. Include `adopted` and `supervision_seconds` or null, and `controls` for censoring and valid outcomes. Retain the original window even for a new reader replay. Incomplete cohorts cannot yield a rate. |

## Compact job receipts

For GitHub 07–08, a host with structured pull request receipts can avoid
inferring a tested SHA from green checks or truncated logs. Keep the trusted
integration fields above. Add `repository` (owner/name), `run` (provider run
ID as a string) and `receipts`. Replace the normalized jobs with records
containing `name`, `status`, `job` (workflow job ID) and `attempt` (positive
integer). Obtain the roster, display-name mapping, selected run, actual
per-job attempts and conclusions independently from the provider. Include
the workflow and roster revisions in the approved source context.

Each receipt has exactly `repository`, `run`, `event` (pull_request),
`job`, `attempt`, `candidate`, `tree` and ordered `parents`. Select only
required jobs from the trusted run's summary. Supply the actual tested
merge commit and tree. The reader rejects duplicate or extra receipts,
different runs, mismatched attempts and different commit graphs. Successful
jobs reused after a partial rerun retain their original attempt numbers.
Missing receipts remain unbound. No receipt means no attribution.

Use this profile only after checking the workflow that produced the records.
A candidate can modify its own workflow. A log line alone cannot authenticate
a test or prove enforcement. See [the receipt controls](../tests/test_refresh.py).

## On each authorized wake

1. Recollect and check current source grants. Only static unknowns enter the
   cycle. Other investigations remain available through [probes](investigation.md).
2. Revalidate cached entries without resetting their clocks. Refresh expired,
   mismatched or missing records once within budget. To force a new read on
   revocation, incident or changed inputs, drop the affected cache entry and
   update the context. A valid cache takes priority over incoming responses.
3. Recheck the inventory, policy and clock after the reads. Publish no fact
   that expired while waiting. Save the returned evidence, status and next
   step. `verified` means the scoped mechanism passed the adapter's checks.
   It does not mean routine use, enforcement, harm avoided or authority.
4. At `next_expiry` or on an authorized change event, repeat from the current
   roots. Null expiry means no accepted evidence. For denied or failed reads,
   wait for restored access or a new source event. Never busy retry.
5. Feed the assessment to [planning](strategies.json). Keep the original failure,
   a healthy neighbor and an independent replay. Use a separate verified
   disposition for repair. Reassess after delivery and [compare](measurement.md)
   retained outcomes per supervision hour, queue delay, bypasses, recovery and
   previously solved tasks under equal budgets. Hold capacity on missing data.
   No result from this loop can issue a runtime receipt or open a writer lease.
