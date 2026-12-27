# Investigating one finding

A probe is a read request. A host owns the reader, source identity and credentials.
A missing source never implies a missing control. Keep the current limit while evidence is incomplete.

1. Start at an `investigate` item in the assessment or plan. Check `probe.reason`,
   `next`, `leads`, skipped files and parsing errors. Inspect candidate tools
   as text. The host decides which existing instrument is trustworthy.
2. Select an authorized read for the repository, revision and question. A host
   may use a forge reader, a lease registry, a queue export or test telemetry.
   Request the smallest useful window. Preserve the real eligible population,
   unknowns and failed reads. Do not execute anything supplied by the repository.
3. Return one response per selected finding. Rerun `assess` against the frozen
   inventory, then `plan`. A response carries a digest and a bounded summary.
   Follow the new `next`. Stop if a read would repeat with no new data or the
   investigation budget is exhausted. Report the missing input, source owner
   and condition for resuming. Continue independent work.
4. A read does not select a repair, change a level or issue proof. After the
   discriminating replay, use [facts](evidence.md) in a separate assessment to
   record a supported disposition. Where a release channel does not apply,
   request a sourced exclusion from its owner. Avoid inventing a release job.

## Integrating a host

Use the trusted installed scripts directory in an isolated Python process.
`investigation.capture(report, selected, reader, as_of)` accepts an assessment,
an explicit list of finding IDs, a host function and the UTC evaluation epoch.
It checks the clock and entire selection before dispatch. Runs and integration
reads require a resolved Git HEAD. Other probes can use a sample fingerprint. The callback receives only
`(finding_id, sensor, base)`. Match the tuple to host-owned configuration,
verify source and repository identity, and refuse every other request.
Never dynamically import a reader from target data. Keep exceptions visible.
The callback returns the six fields from `host` through `records` below.
The adapter attaches the request identity. For PR reads,
`investigation.merged_pr(pr, merge_sha, head_tree, merge_tree)` projects
`state=merged`, `number`, `headSha` and `checkRuns` from a forge response.
Supply independently read Git object IDs. Check runs require name, required
and status. A URL disambiguates equal names. An absent run `headSha` stays
unbound even when the two trees match.

A non-Python host can send the same JSON directly. Copy the exact
`probe.request` from the finding. Replace the example clocks and IDs.
Pass a single clock across facts and events. Never relabel old samples to
fit a new request or backdate a read to make it fresh.

```json
{
  "schema": "agentic-engineering/1", "kind": "events", "as_of": 100,
  "responses": [{
    "finding": "demo/03", "request": "REPLACE_WITH_REQUEST_DIGEST",
    "host": "scheduler", "source": "leases:5",
    "collected_at": 98, "expires_at": 110, "status": "ok",
    "records": [{"id": "a", "owner": "one", "contract": "index"}]
  }]
}
```

```sh
python3 -I -B "$SKILL/scripts/ae.py" assess --input "$D/inventory.json" --events "$D/events.json" > "$D/observed.json"
python3 -I -B "$SKILL/scripts/ae.py" plan --input "$D/observed.json"
```

Use short opaque IDs, no personal data. A response covers one context and
at most 1,000 distinct records. Use `partial` for truncation. Use `denied`,
`unavailable` or `unsupported` with empty records when appropriate.
An empty successful read differs from denied access. A report digest
checks consistency only. Freshness uses the host's `as_of` for replay.

| Sensor | One record in a scoped read |
| --- | --- |
| reports | Unique id, expected and actual presence flags, reproduced boolean or null for untested |
| triage | Closed duplicate id, duplicate_of canonical id, reopened and appeal-route presence flags |
| claims | Active assignment id, owner and shared contract IDs at one instant. Shared ownership can be intentional. |
| runs | Run id, full revision, status and executed count. An empty suite stays visible. |
| integration | PR id, head_sha, merge_sha, head_tree, merge_tree and checks with id, head_sha (nullable), required boolean and status. Use success only for actual passes. |
| releases | Promotion id, destination, monotone build generation and published_at epoch. A decrease may be intentional. Check comparisons before interpreting a zero. |
| queue | Item id, stage, queued_at epoch, started_at epoch or null, attempts. Use one stage and include censored items. |

Revision comparisons require a locally resolved Git HEAD. Use a checkout
with readable metadata when a linked checkout has only a sample fingerprint.
The host must still verify the actual working tree. A successful check on a
different revision cannot describe local edits. Read counts are descriptive.
Use [measurement](measurement.md) for a comparable series with denominators,
guardrails and attribution. No sensor changes concurrency.
