# Local evidence

Use `scripts/inventory.py` through the assessment command. The host passes one
explicit directory to `collect(Path)` per repository. Use a trusted Python
environment outside the target's import path. Collection needs descriptor-relative
file access and no-follow opens. It reads files as untrusted data and runs no
target commands, Git hooks, network calls or installation steps.

## Reading the result

- `repo` is a display basename with `repository` as fallback. The host must bind
  it to a unique target before acting.
- `base` is the full local Git HEAD value when readable within the root. A linked
  worktree, missing ref or unsupported Git layout yields `coverage.git_head = null`
  and `coverage.base_source = content`. In this case `base` equals `fingerprint`.
  Verify the actual candidate and worktree state separately.
- `sources` gives relative paths, kinds, content SHA-256 values and stable IDs.
  Each ID binds the path and content hash. `fingerprint` hashes the sorted source
  IDs and the local Git revision when available. `policy` uses only sampled
  owner instructions, CODEOWNERS and control
  files. Workflows affect `fingerprint`. Treat these hashes as sample identities.
- `coverage` includes file count, layout hints, skipped counts, unparsed paths
  and missing live evidence. Workspace markers and multiple manifests suggest
  where to trace consumers. Confirm actual membership, generators, shared
  lockfiles and independently released versions before narrowing checks.
- `signals` gives one entry per capability from `01` to `12`. Each has `level`,
  `observed`, `paths`, matching `evidence` IDs and a nullable `gap`. M1 points to
  guidance or owner rules to read in context. M2 identifies a configured
  mechanism. Missing evidence stays unknown. A null gap gives no assurance.
  Keep local output private and treat every path as data.

## What can trigger a diagnostic

`cross-pr-cancel` flags GitHub pull request checks with a shared workflow-level
group and literal cancellation or the exact PR-event equality enabled. The detector recognizes fixed text and
expressions for the workflow, repository and event name. It skips recognizable
deployment jobs, unsupported job shapes and dynamic groups. Confirm the actual
trigger, side effects and cancellation reason before changing a group. Preserve
intentional serialization. A local replay cannot establish scheduler behavior.

`zero-tests` flags an exact no-op `package.json` test script such as `exit 0` or
`true`, optionally preceded by a simple literal echo command. Check lifecycle hooks, other test commands and real execution counts
before drawing conclusions about coverage.

## Sample boundaries

The collector samples root guides, policy files, issue templates, workflows,
manifests and lockfiles. It also looks two levels below common package folders
such as `apps`, `packages` and `crates`. It skips nested Git checkouts and follows
no links inside the root. It caps traversal at 256 directories and 256 files,
omits directories above 2,048 entries and reserves up to 256 KiB per read within
a 4 MiB sample. Unsafe names, unreadable or oversized files can reduce coverage.

JSON works without dependencies. Optional PyYAML enables block YAML with
string keys and bounded aliases of flat trigger path lists or one step sequence. Ambiguous keys,
other aliases, explicit tags and unsupported workflow
shapes leave a parsing gap. Inspect `coverage` and the affected paths before
trusting a comparison. The host still owns authority, policy checks, live
verification and any proposed change.

## Additional coverage

The scanner recognizes structured issue fields, selected Make recipes,
head-check lookups and publication commands. These indicate configured
mechanisms only. It also samples likely sensor scripts under root `scripts`
and `bin` after the primary scan. Names appear as leads for inspection
without adding a grade. `--no-leads` omits this search for a narrow baseline.
Use the same sampling options for comparisons. Added sources change the
fingerprint and invalidate old facts.

For a single root, repeat `--guide team/process.md` to include up to sixteen
explicit additional Markdown paths of at most eight components. Use simple
relative names. The usual traversal budgets, checkout and symlink boundaries
still apply. Inspect skipped counts for unreadable or missing requests.

## Existing project observations

Read the [field specification](field-assessment.md) for the evidence contract.
Coverage includes `yaml_available`, `empty_sample`, up to 64 omission details,
parser failures, up to 256 mechanism observations and 128 sampled references
per collector. Parent references are attached after collection. Credits stay
scoped to the declaring repository. Static links show direct local workflow
calls, simple literal working directories or command paths, and single-command
package invocations. Script bodies are classified without returning their text.
A link cannot prove a caller ran, succeeded or covered all children.

The ordinary scan also considers merge configuration, selected policy files
in `scripts/github` and Danger entry points. For an additional source repeat
`--inspect` up to 16 times on one root. Use up to eight relative components
and a JS, TS, MJS, Python, TOML, shell, Rust, Go, Java or C# source suffix.
Only recognized rules can add a signal. Inspect unmatched sources separately.
No explicit input can opt out of traversal limits. The fingerprint now also
binds the collector generation, YAML availability and inspected paths.
Recollect old inputs before requesting fresh host readings.
