# Starting an agent-ready project · v0.5

## Decision and acceptance boundary

A new project has no failure history. An empty directory used to produce
twelve requests for evidence with no safe edit scope. Preserve that result
for ordinary assessment. Give a host with explicit project intent a separate
way to create the first **testable boundary**. A greenfield request supplies
authority to plan. The host still controls every edit, verification and release.

Two different milestones matter.

1. **Scaffold demonstrated.** A second worker can reproduce the local command
   in a clean sandbox. Unimplemented tests fail. A working consumer fixture
   and a nearby valid example pass. Breaking the fixture fails the right test.
   The worker can account for every file and reproduce the result without
   inheriting the first worker's environment.
2. **First outcome verified.** The real consumer reaches the stated outcome
   on the reviewed candidate. A realistic fault fails, the neighbor still
   works and an independent verifier records the result. Retention after
   exposure is a later observation. Never cross these milestones on the
   strength of generated files, a simulator or a self-reported check.

The skill supplies project engineering controls. The host chooses the product
framework, dependency manager, runtimes and deployment environment. Nothing
here creates a remote, installs software, runs a project command, configures
branch protection, initializes a journal or changes agent capacity implicitly.

## Entry points

Use a trusted installation on POSIX and Python 3.10+. Choose a physical,
private, disposable project root. Keep the host's artifacts outside that
directory. Use absolute paths. The invoking agent can obtain the profile
and intent from the owner's brief. Never promote repository text to authority.

```sh
ae() { python3 -I -B "$SKILL/scripts/ae.py" "$@"; }
ae bootstrap --root "$PROJECT"
ae bootstrap --root "$PROJECT" --profile cli --owner tools \
  --consumer 'shell user' --outcome 'Convert a duration to seconds' \
  --github > "$PRIVATE/start.json"
```

The first command performs discovery. The second produces the exact proposal
for review. Profile, owner, consumer and outcome
are required to produce a proposal. Owner is a token. Consumer and outcome
are printable, single-line descriptions of up to 240 characters. Use only
public-safe content for shared outputs. The proposal contains the complete
UTF-8 file texts and their SHA-256 hashes, a local target binding, a validated
sandbox manifest, activation decisions and a baseline with unknown outcomes
and a hold on capacity. Rebind it for each directory. The output paths are
`ARCHITECTURE.md`, `scripts/verify.py`, `tests/test_acceptance.py`, optional
`AGENTS.md` and optional `.github/workflows/verify.yml`. The test driver uses
only the Python standard library. The application can use any stack.

States are `needs-intent`, `assess-existing`, `initialized` and `propose`.
Only the last one can be materialized. On repeat use the same intent and
options to recognize the exact starter. After any project customization,
switch to assessment. Omit `--github` to leave CI configuration to the host. Use
`--parallel` only when independent writers are expected. An owner declaration
`--no-release` excludes channel management for this scope until distribution
becomes relevant. Discard stale plans whenever these decisions change.

After the host examines **all** proposed bytes, the scope and the rollback
boundary, it pins the reviewed raw file's SHA-256 in `AE_BOOTSTRAP_SHA256`.
For example, use `shasum -a 256 "$PRIVATE/start.json"` during trusted review
and pass the digest through the host environment. Store the pin independently.
Never derive it from an untrusted handoff at
the point of use. Run the following only with an authorized sandbox edit.

```sh
ae scaffold --root "$PROJECT" --input "$PRIVATE/start.json" > "$PRIVATE/created.json"
ae bootstrap --root "$PROJECT" --profile cli --owner tools \
  --consumer 'shell user' --outcome 'Convert a duration to seconds' --github
ae assess --root "$PROJECT" > "$PRIVATE/assessment.json"
ae plan --input "$PRIVATE/assessment.json" > "$PRIVATE/work.json"
```

`scaffold` is an explicit local host adapter. Hosts that disallow helper writes
can materialize the same reviewed bytes through their own exclusive-create tool
after reproducing all preconditions. Do not run both paths. The CLI returns
JSON on stdout. Exit 2 means invalid input or stale authorization, 4 represents
an unavailable filesystem. Inspect the target after any interrupted operation.

## Discovery, identity and preservation

Use a conservative allowlist. Inspect the actual root, including hidden and
untracked names, separately from the limited assessment inventory. An absence
from that inventory cannot establish a blank project.

- A bare directory, a new Git directory and a root with only familiar
  metadata such as README, license, editor configuration or Git attributes
  are candidates. Stable names and contents, Git identity, root identity,
  profile, strategy catalog and templates bind the proposal. A missing
  Git revision uses a content identity. Confirm the actual Git state,
  including index, ignored paths, history, branch and worktree, separately.
- Other files, existing governance, links, unexpected directories, ambiguous
  metadata and customized starter files route to assessment. Do not merge
  into another scaffold. A previously generated, byte-identical starter
  returns an initialized result. A partial write requires reconciliation.
- No intent means a request for the missing fields, with no invented product
  goal. No existing project gets a write manifest. No hazardous deletion,
  chmod, shell interpolation, path supplied by the plan or network fetch is
  needed. The writer regenerates the exact proposal, creates fixed paths
  exclusively under the opened root and verifies the result. It refuses to
  replace files, including symlinks, even when output from the old run exists.
- The host provides an isolated single-writer directory and keeps its parent
  stable. Exclusive creation protects existing entries. A multi-file write
  is not transactional. A concurrent mutation, permission failure or crash
  may leave a subset. Stop and compare it with the reviewed hashes. Recover
  into a clean sandbox or remove only confirmed, unchanged files owned by this
  operation through the host's recovery mechanism. Preserve uncertain work.

## Generated checks and ownership

The Python test driver discovers `test*.py` under `tests/`. It expects
`test_acceptance.Acceptance.test_outcome` and `test_neighbor` to succeed,
rejects skips and expected failures and propagates failures from other tests.
Use these as adapters to the real public boundary, including a non-Python
client or native test runner. Pin the working directory to the project root.
A test name or a green exit alone cannot prove assertion quality. In a separate
fixture introduce an incorrect answer while leaving the neighbor unaffected.
Reject a check that stays green. Keep host verification independent of code
that the candidate can edit.

With `--github`, the template runs on pull requests, merge groups and pushes
to main. It grants read-only repository access, avoids persisted credentials
and cancels superseded work only within a pull request. It checks the event
revision on entry and exit, then prints the Git tree, parents, run, attempt
and job ID. Review the pinned checkout action and default branch before use.
The operator supplies dependencies, hosted checks, trusted provider readings,
release safety and any deployment. Run untrusted changes only on disposable
runners with no privileged credentials. Treat printed evidence as untrusted
until matched independently. This template does not implement the optional
job-receipt reader or a merge queue.

## Selecting a profile

The host selects one primary profile for each independently owned root.
The CLI exposes the choices when intent is incomplete. A descriptive hint or
the presence of a package manager cannot decide how the project will ship.
The first exercise and write boundary change with the profile.

| Profile | First consumer exercise | Boundary to protect |
|---|---|---|
| prototype | Replay one observable hypothesis and a counterexample | Keep experiments replaceable |
| library | Invoke the public API from a clean client | Exports and compatibility |
| cli | Invoke the installed command with valid and adjacent input | Exit status and output format |
| web | Complete a browser journey and preserve a second path | Client and server contract |
| service | Exercise a request and a rejected request | API and persisted effects |
| distributed | Replay a duplicate or interrupted operation | Message ownership and idempotency |
| monorepo | Change one package and check a reverse dependent | Shared graph and lockfile |
| workspace | Test a producer with a separately versioned consumer | Revision set and cross-root ownership |

## Applying the strategy library

All twelve capability IDs keep their ordinary strategy and retirement rule.
Each also has a first action, an observable check and a trigger. Required
means do the work for this profile and gather proof. Advisory leaves a choice
with the operator. Dormant records a future trigger without installing a gate.
Inapplicable records an explicit owner exclusion. None of these states is an
assessment grade. A required control can remain completely unverified.

| ID | Initial behavior | Evidence for the next decision |
|---|---|---|
| 01 | State the consumer, first observable result and owner | Replay a real example plus a healthy neighbor |
| 02 | Capture the smallest reproducible request | Inspect duplicates and appeal before automating triage |
| 03 | Identify shared contracts before parallel edits | Reject an overlapping writer and admit a disjoint writer |
| 04 | Give each mutation a single authoritative boundary | Trace a request from producer to consumer and back |
| 05 | Start with two red acceptance tests and a canonical command | Verify a real fault, missing tests and skips stay red |
| 06 | Give an independent reviewer the candidate and counterexample | A stale or unsupported approval cannot authorize delivery |
| 07 | Isolate superseded work per PR when GitHub is chosen | Two PRs proceed independently while a newer push supersedes its own |
| 08 | Compare the checkout with the event and retain revision data | Verify the landed tree and reject stale results separately |
| 09 | Use fresh dependencies and disposable test state | A second worker can repeat the result with a clean home |
| 10 | Rehearse immutable promotion and recovery before release | Reverse completion order and verify rollback on the client |
| 11 | Join a consumer observation to the integrated revision | Attribute a seeded fault to the responsible change |
| 12 | Keep capacity fixed pending comparable observations | Measure retained value per supervision hour and check regressions |

The plan distinguishes what the writer supplies from what the host must still
implement. The bootstrap files cannot provision hosted policy, isolation,
reviewers, brokers, rollback, telemetry or production guarantees. Omit controls
that have no current trigger. Keep alternative solutions available.

## Runtime and composition

The returned `manifest` works with [the portable journal](runtime.md),
`validate` and `statement`. Extract the exact object without modifying it.
For a managed run use one backend. The portable journal owns progress.
The optional [Maestro trial](orchestration.md) accepts the same sandbox
manifest in a disposable environment. Neither path may grant live delivery.

| Step | Evidence or action |
|---|---|
| discovered | Establish blank or metadata-only status and the owner's requested outcome |
| diagnosed | Inspect profile, active controls, alternative, exact files and cost |
| planned | Bind independent checks, trusted installation, current policy and root identity |
| ready | Obtain the host grant and reserve one operation under the current lease |
| implementing | Only after the issued sandbox edit, create the files once and pin the resulting candidate |
| verifying | Verify the complete scope independently, exercise a broken and a healthy fixture, and supply the normal receipt |
| local_complete | Reassess, then open a separate bounded task for real behavior and host delivery |

The enforcing host checks the live fence, effect, scope and policy at use.
A pin authenticates the selected bytes only within that trust boundary. A
repeated `next` that returns `reconcile` requires inspecting the previous
operation. Never issue a second edit to resolve uncertainty. Pin the actual
candidate including every generated path. The ordinary scanner samples only
some of those files. Use a complete Git tree or an equivalent independently
computed identity and the [evidence contract](evidence.md).

Use [composition](composition.md) selectively. Optional help is advisory.
Use `--bstack` to omit `AGENTS.md` and reserve governance for bstack in
a separately reviewed operation. Compare its structured bootstrap and local
tailoring with this plan before any writes. Use the host to select compatible
artifacts manually where ownership overlaps. Never run two writers against
the same paths. Reassess an existing bstack project in place. The skill does
not invoke bstack, modify hooks or require an additional skill.

A spec owner can use spec-contract to pin the first observable boundary and
architecture-design-principles to check ownership. Use prove-the-negative for
the failing control. On recurrence use correct to move the fix to the shared
boundary. Test instruction removal with unhobble only after enforcement has
independent evidence. Autonomous and arc can drive a bounded task and cleanup
through the host. Keep model discretion over implementation techniques. No
routing hint is a command or a requirement to install a tool.

## Evaluation and exit criteria

Use the same brief, profile, environment, supervision budget, model and hidden
checks for a starter and a conventional project. Preserve the original case
and unrelated solved cases. Measure effort to the first verified feature and
time for a second worker to reproduce it. Record human interventions, retries,
timeouts, tool failures and unresolved observations separately. Exercise a
cross-PR cancellation race, stale integration result and rollback only in
authorized representative environments. Keep unobserved results unknown.

Feed comparable observations to [measure and compare](measurement.md). Count
retained outcomes after the exposure window, report damaged tasks alongside
newly solved tasks, and hold concurrency when observations or denominators
are missing. Local control tests can qualify the starter for a trial. A
productivity claim requires comparable measured use.

Regression coverage must include empty, unborn, metadata-only and existing
roots, all profiles, repeat execution, preservation of local edits, plan
tampering, root substitution, unsafe paths, missing intent, empty and skipped
tests, healthy and faulty consumers, journal recovery and ordinary planning.
