---
name: p9
tier: D
primitive: P9
category: orchestration
description: |
  Something is running and you are stuck waiting on it — CI checks on a PR you
  just pushed, a deploy going out, a container image build, a slow migration or
  a long reindex. This skill puts a watcher on the wait and spends the wait on
  the next piece of work, instead of watching a spinner or calling `sleep`. Also
  use it for a wait already in flight: "is the watcher running?", "did it
  notify?", "if I close my laptop does the wait just evaporate?", "I want my
  phone to buzz when it finishes or when it dies".
  Invoke it on the wait alone. You do NOT need the PR number, the URL, the
  branch, or the polling command first — locating the target is the skill's own
  first step, not a precondition for loading it. Asking the user which PR /
  which command / which watcher instead of invoking is the known failure mode
  here, and it is never the right move.
  Not for a wait nobody is waiting on any more — checks already landed, run
  already finished, PR already merged, a red result handed to you cold to
  debug. A failure your own watcher reported is NOT that; it is still this
  skill. And not for general advice about waiting — answer that directly.
when_to_use: |
  Triggers on "watch the checks", "watch the deploy", "waiting on CI", "while
  that runs", "let me know when it finishes", "notify me when", "buzz my
  phone", "is the watcher running", "did it notify", "don't make me watch a
  spinner", "productive wait", "p9" — and automatically after any `git push`
  that opens or updates a PR.
license: MIT
metadata:
  author: "Broomva <carlosdavidescobar@gmail.com>"
  homepage: "https://github.com/broomva/skills/tree/main/skills/orchestration/p9"
  repository: "https://github.com/broomva/skills"
---

# P9 — Productive Wait (Wait-Optimizer Skill)

## Cardinal rule

> **Never `sleep` on a blocking wait.** Whether you're waiting on PR CI,
> a push-triggered deploy, a long build, or an index sync — convert the
> wait into productive work on the next priority. For PR CI, `p9 watch <pr>`
> spawns the observer in the background and the agent pulls work from the
> wait-queue. For non-PR waits, `p9 wait-for <name> --cmd '<predicate>'`
> gives the wait the same lifecycle (state row, heartbeat, termination
> report, re-arm). Sleep is a footgun — it burns clock time the agent could
> be using to validate definitions, refresh the knowledge graph, or draft
> the next slice.

## Formal model of the P20 verdict gate

`formal/P9Lifecycle.tla` model-checks the rule that binds a P20 verdict to a head
(`_p20_verdict`): safe as implemented, safe with a CI-verified exemption for
generated files, and unsafe in three broken variants that must each produce a
counterexample. Run `bash formal/check.sh`; see `formal/README.md`. When
`_p20_verdict` changes, the check fails until the model is re-confirmed.

## When to invoke

| Trigger | Action |
|---|---|
| `git push` opens or updates a PR | `p9 watch <pr> --background` immediately (on T3: `p9 watch <pr>` then `watch_pull_request`, see below) |
| `run_in_background` task notification fires for the watcher | `p9 status --pr <n>` to read terminal state |
| T3 wakes you on a watched PR | `p9 observe <pr>`, then the wakeup protocol |
| You declared any wait and the turn is about to end | `p9 wait-queue pop` until empty (the Stop hook holds the turn once if you don't) |
| `gh pr checks` returned non-zero | `p9 heal <pr> --classify` to inspect failure |
| Push triggers a deploy / long non-PR operation | `p9 wait-for <name> --cmd '<predicate>' --detach` (or `--preset railway\|vercel`) |
| Fresh session picking up after a kill/crash/reboot | `p9 report` to read state + next action; `p9 rearm` to re-arm dead watchers |
| A watcher/wait looks wedged | `p9 stuck-scan` — structured dump + notification |
| About to `sleep` | **Don't.** Pull from `p9 wait-queue pop` instead |

### T3 Code sessions: T3 owns the PR wake (BRO-3710)

`p9 host` reports `host=t3` and `pr_watch_owner=t3` when `T3CODE_THREAD_ID`
is set (`P9_PR_WATCH_OWNER=p9|t3` overrides). T3 watches PRs itself and
forbids waiting on `gh --watch`, so on T3:

- `p9 watch <pr>` starts no watcher. It writes the WATCHING row with
  `host_watch: t3` and `pid: 0`, folds at once if CI already settled, marks
  the wait, harvests the queue and prints it. It exits 0 while CI is pending.
- Then call `watch_pull_request` and do the queued work.
- On each T3 wake run `p9 observe <pr>`. It folds once from
  `gh pr checks`: `red` as soon as any check failed (T3 wakes on the first
  failure), `green` once nothing is pending (when the required checks pass
  first, T3 owes one more wake once the rest settle). A pending or
  no-checks-yet read re-stamps the row; a failed read does not, so an
  unreadable watch ages out. "No checks" folds RED, as `gh pr checks --watch`
  would, 15 minutes after the watch was armed, or at once with
  `p9 observe <pr> --no-checks` when T3's wake says no checks have reported
  (T3 sends that notice once per head and does not repeat it).
  Observe decides inside `transact_pr_state` (read latest row, decide,
  append, under one state lock), fenced three ways: the watch generation
  (`watcher_id`) read before the checks; an observation ticket taken under
  the lock before the network read (`obs_ticket`, no clock involved), so
  between non-terminal reads the newest wins whatever order writes land in;
  and host ownership. A fold is terminal for its generation: a later contrary
  read does not undo it, and a new push gets a new generation via `p9 watch`.
  The arm itself is in the transaction (it lands only over a row nobody is
  watching). `reap` and re-watch supersession only write if the latest row is
  exactly the row they judged, and `rearm`'s child acts only on the exact row
  it judged dead (`--expect-owner OWNER@TS`): it reads that row once, skips
  its own reap preflight, and fences its supersede on that same row, so a
  fold landing after the check makes it refuse. The observation-ticket counter is written atomically and,
  if damaged, recovers to the highest ticket in the state, never below it. Every write goes
  through the state-write boundary below, so an overlapping or late wake
  changes nothing, and a row watched by a p9 process is never touched. Re-running `p9 watch` on a host-owned row
  (say after pushing a fix) replaces it; another session's live host watch
  is refused unless you pass `--adopt`. `--detach` is host-owned on T3 too.
- `p9 reap` judges a host-owned row by age, not pid: it is live until
  `BROOMVA_P9_HOST_WATCH_TTL_S` (default 6 h) passes without an observe.
  `p9 rearm` never touches a host-owned row: only its own thread can restore
  it (`watch_pull_request` + `p9 watch`), and a detached child cannot. Rearm
  children always run their own watcher (`P9_PR_WATCH_OWNER=p9`), even when
  rearm runs inside T3. The classic arm is in the transaction too, so it
  refuses rather than overwrite a watch armed concurrently.
- **Measured limit:** a T3 wake (a delegated child finishing, a PR change)
  that arrives while your turn is still running is queued as your next turn,
  not delivered into the current one. A Claude background task's completion,
  by contrast, does arrive mid-turn. So keep queue items short and check
  `t3_queue list` between them. Steering the wake into the running turn needs
  a T3 change (BRO-3710).

### One state-write boundary (BRO-3710)

Every writer of `state.jsonl` declares how its decision is fenced, and
`test_every_writer_is_fenced` fails on any production call that does not:

| Form | Meaning | Used by |
|---|---|---|
| `expect_row=row` | write only if the latest row is exactly the row the decision was made on | reap, rearm's repo-less fold, re-watch supersession, cleanup, auto-merge's blocked note |
| `expect_owner` + `expect_state` | for a row only its own process writes | the classic watch fold, merge-ready |
| `takeover="reason"` | an explicit seizure meant to win; the reason is written to the row (`extra.takeover`) | (available; no production writer needs it) |
| `transact_pr_state(decide)` | read latest, decide, append under one lock | observe, both arms (each lands only over the exact row the command saw or wrote), `p9 abandon` (never over a terminal row), auto-merge's post-merge record |

`p9 auto-merge` re-reads the row immediately before `gh pr merge`: if it
moved while the gates ran (an operator `p9 abandon`, a re-watch, a cleanup),
it does not merge. After a merge succeeds, the merge is a fact, not a
decision: it is recorded as MERGED if the judged MERGE_READY row still holds,
as ABANDONED ("merged by auto-merge while the row moved") if the row moved in
the last instant, and, if that row turned terminal, as a termination report,
because a terminal row takes no further state. It is never written from the
wrong state.

### Paseo-hosted sessions: wait in foreground slices (BRO-2815)

On Paseo (`PASEO_AGENT_ID` set), a background task that finishes does
**not** wake an idle session. A session that ends its turn on "waiting for
the background watcher" stays stranded until someone nudges it.
`P9_BACKGROUND_WAKES=0|1` overrides that detection either way, so go by the
regime `p9 host` reports, not by the env var.

When `p9 host` says `wait_mode=foreground`, the rows above that say
`--background`, `--detach` or `run_in_background` change:

- Run `p9 watch <pr>` as a plain **foreground** Bash call, never
  `run_in_background`. (`--background` is only a legacy alias for the
  foreground default.) It slices itself at 540s, under the 10-minute Bash
  cap.
- **Exit 8 (`EXIT_PENDING`)** means CI was still running when the slice
  ended. The PR folded back to PUSHED. Run the same command again in the
  foreground, and keep doing so until it exits 0 (folded GREEN or RED) or
  another code.
- **Exit 5 between slices** means a pending PR still holds the
  `max_concurrent_prs` slot. Finish that PR's watch before watching another.
- Re-run within 10 minutes. After 600s, `p9 reap` folds the PR to ABANDONED
  quietly, with no notification. A later `p9 watch` reopens it, so a slow
  re-run costs nothing, but CI news waits until you look.
- `p9 wait-for` slices the same way, and its termination report's
  `next_action` gives the `--timeout` left. Re-run with that value, not the
  original, or the wait never times out.
- `wait-for --detach` and `p9 rearm` children run unsliced. Nothing reports
  back when they finish, so poll `p9 status` / `p9 report`.
- Do the next piece of work between slices, not instead of them. Never end
  the turn on a pending wait.
- Run P20 reviewers and other subagents as blocking calls, never in the
  background.
- `--slice N` sets the slice length. `--slice 0` disables it.

## Parallel agent sessions (BRO-1529, BRO-2373)

P9 state lives in one shared dir (`~/.config/broomva/p9/`). Concurrent agents
stay collision-free by **scoping every record to a session id**.

**Isolation is on by default — no export required** (BRO-2373). `p9` resolves
its scope in this order:

| # | Source | When it applies |
|---|---|---|
| 1 | `BROOMVA_P9_SESSION` | explicit override, for a harness that knows its own scope better than p9 can infer it (`bstack wave` plans, tests) |
| 2 | a **composite over every harness marker present** — `CLAUDE_CODE_MESSAGING_SOCKET`, `ORCA_WORKTREE_ID`, `AGENT_SESSION_ID`, `T3CODE_THREAD_ID` (BRO-3710: one T3 thread, one scope) — recomputed each call, **not** latched | automatic; the id is `<prefix>-<hash16>`, so `cc-…` / `orca-…` in `p9 status` names which harness answered first |
| 3 | persisted `session-default.id` | nothing derivable — one shared scope, the pre-BRO-2373 behavior |

Adding a harness is one row in `SESSION_MARKERS` (`p9.py`); a row that does not
actually isolate fails `test_every_declared_marker_isolates`.

> **Why this changed.** BRO-1529 built the scoping and required rung 1. A
> workspace-wide grep found `BROOMVA_P9_SESSION` set in *tests and nowhere
> else*, so every real agent landed on rung 3: **1364 of 3508** recorded
> events carried one shared id. The per-session ceiling was a global one, and
> two agents in one repo starved each other at `max_concurrent_prs: 1` on
> different PRs. The guarantee this section used to promise had never held.

### Why a composite, and why nothing is latched

**Composite, not first-present.** A marker *shared* by two agents would
otherwise mask a lower-priority marker that distinguishes them: two agents
under one Claude process but in different Orca worktrees both resolved to the
same `cc-*` id and starved each other. Composing is never *less*
discriminating — an identical marker set gives an identical id, and any
difference in any marker gives a different payload — hence a different id, up
to the 64-bit bound noted below.

**Identity is not latched, and that is deliberate.** A latch was built and
removed. Adopting an existing identity when the marker *set* changes is
non-transitive, so a subset latch bridges two sets that explicitly conflict:

```
A {cc:S, orca:W1}  -> latches id C
A {cc:S}           -> adopts C, records a SUBSET latch {cc:S}
B {cc:S, orca:W2}  -> rejects A's full latch (orca conflicts)
                      ...then adopts the SUBSET latch -> merges into A
```

The two requirements are irreconcilable, not merely hard: stability across a
changing marker set *requires* adopting on partial overlap, and distinctness
*requires* never adopting on partial overlap — a shared marker is exactly what
two concurrent agents have in common. Only an identifier present on **every**
invocation satisfies both, and p9 cannot mint one; the harness must issue it.
That is rung 1.

So the accepted failure mode is **fragmentation rather than merging** — barring
a 64-bit hash collision, and barring two agents whose marker sets are genuinely
identical, which no derivation can separate. An agent
whose environment is sanitized mid-session (`env -i` strips these markers)
changes identity and loses its queued work. That costs a ceiling slot and some
orphaned queue items; merging would cost isolation itself. Between an edge case
that over-isolates and one that under-isolates, only the first is safe.

**A harness that wants stability across a sanitized environment should set
`BROOMVA_P9_SESSION`** — rung 1 exists precisely for the case derivation
cannot serve.

**Upgrading across a marker change.** Adding `T3CODE_THREAD_ID` (BRO-3710)
changes the derived id of a T3 session that was already running. Its earlier
queue items stop being visible to it (`p9 wait-queue list --all` shows them),
and re-watching a PR it was watching asks for `--adopt`. Both are the
fragmentation trade-off above, not lost state.

**The git worktree is not itself a marker.** An agent that `cd`s between repos
— routine in this monorepo — would otherwise change identity mid-session.
`ORCA_WORKTREE_ID` already carries worktree identity where a harness exposes it.

**Marker values are never normalized.** Whitespace decides *presence*, never
*identity*: an earlier revision stripped values "to be forgiving" and merged
`'x'`, `' x '`, `'  x'` and `'x  '` into one scope. The composite is
length-prefixed per field, so a crafted value cannot forge a field boundary,
and values are encoded with `surrogateescape` so an undecodable POSIX byte
does not raise.

Known and **not** solved: two agents in one worktree under one process expose
an identical marker set and therefore share a scope. Derivation cannot separate
them — only rung 1 can. A recycled pid can likewise reproduce a prior session's
marker. The 64-bit id is a birthday bound, not an impossibility claim.

What the session id buys you:

| Dimension | Behavior |
|---|---|
| **Concurrency ceiling** | `max_concurrent_prs` is counted **per session**, and over the scope `ci_watch.max_concurrent_prs_scope` names (`repo`, the default, or `global`). A session's *own* second watch in the same scope still blocks. |
| **PR identity** | Keyed by `(repo, pr)` — the same PR number in two repos never collides, in the state table *and* in the ceiling count. |
| **Wait-queue** | `pop`/`list`/`clear` default to the **current session's** view (its items + legacy-unowned). `--all` crosses sessions. This is what "context-scoped" finally means in code. |
| **Watcher de-dup** | A second `p9 watch` on a PR that already has a **live** watcher is refused (`--force` to supersede). A **dead** watcher is superseded automatically once aged, or now via `--adopt`. |

### Repo identity (BRO-1988)

Every lifecycle command (`watch`, `merge-ready`, `merge-status`, `auto-merge`,
`abandon`) resolves the repo **once, before it reads state**, and uses that one
answer for both the read key and the write key. Resolution order:

1. `--repo OWNER/REPO`
2. `BROOMVA_P9_REPO` — the deterministic hook for tests and for harnesses that
   already know the target. `-` pins "no repo"; an **empty value means unset**
   (shell convention), so `export BROOMVA_P9_REPO=$(cmd_that_failed)` degrades
   to normal detection instead of silently dropping into repo-less state. A
   value that does not reduce to `OWNER/REPO` gets a stderr notice.
3. `gh repo view` → `git remote get-url origin` from cwd (memoized per process).
   The `git` fallback matters wherever `gh` is absent or unauthenticated (CI).

Any spelling normalizes to `owner/name` — `https://host/o/r.git`,
`git@host:o/r.git`, `ssh://git@host/o/r.git`, trailing slashes — and comparison
is case-insensitive, so one logical repo never splits into two keys. Host
parsing is generic, not a github.com allowlist: an allowlist made every repo on
a GHE/GitLab host collapse to a single key. The host is stripped rather than
keyed on, matching `gh --repo` (which takes a bare `OWNER/REPO` and gets its
host from `GH_HOST`).

**Ceiling scope** — `ci_watch.max_concurrent_prs_scope: repo | global`
(default `repo`). `repo` counts in-flight PRs per `(session, repo)`; `global`
is the pre-BRO-1988 cross-repo count — one bounded merge train across every
repo, which is what the design spec describes. `repo` is the default because a
global count let an in-flight PR in one repo refuse `p9 watch` in an unrelated
one, and since `watch` is the only transition into GREEN that made the whole
lifecycle unreachable there. The tradeoff is real and is why the knob exists:
at `max_concurrent_prs: 1` across N repos a session holds N watchers, and the
defer-into-wait-queue discipline stops firing cross-repo. Spec reconciliation
is tracked separately. With no resolvable repo the count falls back to global —
an ambiguous identity must not silently disable the ceiling.

**Rows with no recorded repo.** Rows written before repo stamping carry
`repo: ""`, and p9 does **not** migrate them.
It keeps that key: `""` is the row's true identity and a perfectly good one —
it collides with no real repo, so it can neither shadow one nor (under a
repo-scoped ceiling) hold its slot. `current_pr_state(pr, "")` still reaches
such a row, and `reap` / `rearm` still drain it. Nothing is discarded; p9
simply declines to invent the one thing it does not know.

Attributing them to the ambient repo was tried and reverted, because:

- it put a `gh repo view` call on every state read;
- it let `p9 rearm` re-watch the PR against the ambient repo — and omitting
  `--repo` from the child argv does **not** help, because the child calls
  `resolve_repo(None)` itself and, sharing cwd and env, resolves the same
  value. The observed chain ended in `gh pr merge` on a PR nobody targeted;
- and when the ambient repo genuinely had a PR of the same number, the guess
  *shadowed* the real row — recreating the exact defect BRO-1988 fixes.

So a row with no recorded repo is **folded and not re-armed**. There is no
correct repo to re-arm against; that is the whole content of "no repo
recorded". Folding frees the concurrency slot, and recovery is an explicit
`p9 watch <pr> --repo <owner/name> --adopt` — a human naming the repo p9
could not.

### Lifecycle / self-healing

- **`p9 reap`** — reconcile dead-watcher rows (pid gone) to `ABANDONED`,
  freeing the concurrency slot a crashed/closed session would otherwise hold
  forever. `--now` ignores the grace window; `--no-reconcile` skips the gh
  enrichment query. `watch` and `status` run a liveness-only reap as a cheap
  preflight, so the ceiling self-heals without manual `cleanup`.
- **`p9 watch <pr> --adopt`** — re-watch a PR whose prior watcher pid is gone
  (orphan recovery after a session ends mid-watch).
- **Queue TTL** — items are pruned once their PR reaches a terminal state, or
  after `BROOMVA_P9_QUEUE_TTL_DAYS` (default 14).
- **`p9 heal <pr> --apply`** — run the classified `heal_command` under
  `heal.lock` (serialized workspace-wide, so a heal in a parallel session can't
  race on shared codegen/cache). Auto-classifiable failures only; `--dry-run`
  prints the command. `--classify` stays read-only and shows the run ids and
  the exact `commands` a heal would run. With no `--log-file`, heal reads the
  failed-step logs of the PR's own failing runs, also from an agent with no TTY
  (`--log-file -` reads stdin). Each failing job of each run is classified on
  its own; the PR heals only when all of them agree on one healable type.
  `--apply` also requires the type in the policy's
  `ci_heal.classified_failure_types`. A run-scoped heal
  (`runner_admission_timeout`: the job-start hook exited 75 waiting for host
  admission, so nothing ran) is opt-in, absent from the defaults, and re-runs
  each failing run once; with `--log-file`, pass the run ids via `--run-id`.
  Re-run only when the host gate is not red.

## Wait-time work selection (priority order)

When the watcher is running, drain work from these sources in priority order
(higher = pulled first). Until BRO-3710 nothing filled the queue at all: it
had this pop order and no producer. Now `harvest` fills three of the sources,
and the agent pushes the other two (`p9 wait-queue push --source <s> --item`):

| # | Source | Filled by |
|---|---|---|
| 1 | **session** | the agent: its own follow-ups for this wait |
| 2 | **memory** | harvest: this project's memory notes only (`~/.claude/projects/<this checkout or its main checkout>/memory/*.md`, not `MEMORY.md`) changed in the last 24 h that say "needs follow-up". Other projects' notes are never read. |
| 3 | **graph** | harvest: `research/entities/**` pages that mention a file this branch changed and the branch did not update |
| 4 | **docs** | harvest: any other `.md`/`.mdx` that mentions a changed file the branch did not update. A mention is the file's path, or its bare name only when no other tracked file shares it (in a monorepo, `conftest.py` is not a mention) |
| 5 | **linear** | the agent: tickets it pulls via the Linear MCP (a script cannot reach MCP) |

Harvest runs on `p9 watch`, `p9 wait-for`, the PostToolUse hook and
`p9 wait-queue harvest [--pr N]`. Docs and graph come from the local checkout,
and only when that checkout is provably the PR's repo (a named repo against an
origin p9 cannot identify gets nothing). It never touches the network and runs
inside an 8 s budget, memory reads included (regular files only, 64 KiB
each). Caps (docs 5, graph 3, memory 3) apply per harvest after
the seen-ledger, and each finding (doc + the file it mentions) is offered once
per session for 7 days, so popping an item does not bring it back and a
different wording does not make it new. Offered findings are skipped during
the scan itself, so a long wait keeps reaching new ones. `BROOMVA_P9_HARVEST=0` turns it off.

### The hooks: the queue reaches the agent

`p9 hook-install` registers three Claude Code hooks in `~/.claude/settings.json`
(`--settings` for another file, `--uninstall` to remove, `--dry-run` to
preview). It is idempotent, leaves other hooks alone, writes through a
symlinked settings file and keeps its mode, and refuses to install hooks that
would run a p9 without the `hook` command:

- **PostToolUse** on `watch_pull_request`, `delegate_task` (not
  `mode: wait`) and `t3_background_wait`: marks the wait, harvests, and
  puts the queue in front of the agent as additional context while it still
  has the turn. Quiet when the queue is empty.
- **Stop**: when this session declared a wait and unblocked items remain,
  blocks the end of the turn once and lists them. Every Stop consumes the
  mark, retries included, and a retry (`stop_hook_active`) is never blocked,
  so a wait delays one hand-back at most and never traps one. Items with the
  `blocked` tier never hold a turn.
- **UserPromptSubmit**: clears an unspent mark, so a wait from a turn that was
  interrupted before its Stop cannot hold the next, unrelated turn.

The hook commands end in `2>/dev/null || true`: Claude Code reads exit 2 from
a Stop hook as "block", so a missing or outdated p9 must not be able to exit
non-zero. The hook and the agent's Bash calls resolve the same p9 session id
(measured in a live T3 thread), so the hook fills the queue the agent pops.

### Isolation tier (per spec §5.5)

Each pop returns the inferred isolation tier:

| Work type | Tier | Where it happens |
|---|---|---|
| research, docs, knowledge-graph mutations, Linear updates | `none` | current worktree, no separate branch |
| code that's independent of the in-flight PR | `worktree` | new P5 worktree off main |
| code that depends on the in-flight PR | `stacked_branch` | branch off `feat/X+1` from `feat/X` HEAD |
| anything touching `CLAUDE.md` / `AGENTS.md` / `.control/` | `blocked` | **not** auto-handled; surface to user |

## Wakeup protocol

When the bg task notification fires (on T3: when `watch_pull_request` wakes
you, run `p9 observe <n>` first, adding `--no-checks` if the wake says no
checks have reported; that is the fold the notification would have carried):

```text
1. p9 status --pr <n> --json
2. parse `to_state`:
   - GREEN          → p9 merge-ready <n>; defer to control metalayer
   - RED_CLASSIFIED → p9 heal <n> --classify; if classified+evaluator-positive,
                      p9 heal <n> --apply (runs its `commands`; a run-scoped
                      heal such as a re-run needs no amend); loop
   - RED_UNCLASSIFIED, ESCALATED → notify user via Linear ticket; stop healing,
                                    keep watcher alive in case human pushes a fix
   - ABANDONED      → surface failure to user; remove watcher; skip cleanup
```

### The watcher exit code is necessary-not-sufficient (BRO-1489)

`GREEN` only means `gh pr checks --watch` exited 0 — which it does on a *subset*
of checks (required-only) and *before* async bot reviews (CodeRabbit) settle.
Observed three times on bstack PR #78: exit 0 while the PR was `UNSTABLE` / had a
pending review.

`p9 merge-ready` therefore **verifies the real merge predicate** before marking
`MERGE_READY`: it queries `gh pr view --json mergeable,mergeStateStatus,reviewDecision`
plus a best-effort `gh api graphql` unresolved-thread count, and is ready iff
`mergeStateStatus ∈ {CLEAN, UNSTABLE}` with no `CHANGES_REQUESTED` and zero
unresolved review threads. `BLOCKED`/`DIRTY`/`BEHIND`/`DRAFT`/`UNKNOWN`, an open
thread, or any gh error → refused (fail-safe). Pass `--no-verify` to skip
(test/offline only).

Query it directly without transitioning state:

```text
p9 merge-status <n> [--json]   # exit 0 iff merge-ready; prints the verdict + reason
```

### Gated auto-merge: the gates decide, not the branch name (BRO-2591)

`p9 auto-merge <n>` merges a `MERGE_READY` PR under `.control/policy.yaml`
`auto_merge`. With a `gates:` block, **any branch** merges iff every gate passes.
Without one, the legacy prefix rules apply. Every gate is re-read from GitHub at
merge time, because the `MERGE_READY` row is history and `merge-ready
--no-verify` can write it. In legacy mode the merge predicate is re-read too.

**What the gates read.** The file listing is the paginated REST one. It
includes pre-rename paths: renaming `AGENTS.md` away keeps the PR governance-class.
Its row count must equal `changedFiles`, or the command refuses rather than judge
part of a diff. The listing, the gates and the merge must all describe one head,
or the run blocks. The merge is pinned with `--match-head-commit` to that head.
The base is pinned to one commit: the policy is read AT that commit, the
`up_to_date` gate compares against it, and it is re-read just before merging. A
moved base blocks, and so does a PR retargeted to another base in between.

| Gate | Passes iff | Unknown |
|---|---|---|
| `classifiable` | head/base read; file list not truncated | FAIL |
| `open` | `OPEN` and not draft | FAIL |
| `mergeable` | `MERGEABLE`, `mergeStateStatus ∈ {CLEAN, UNSTABLE, HAS_HOOKS}` | FAIL |
| `required_checks` | every required check `pass` (every run with that name), and at least one that is not a review bot. Under a borrowed policy, in a repo that requires no check: every check that is not a review bot's passed or was skipped, at least one that is not an aggregate ran and passed, and a P20 pass covers the PR at any size | FAIL |
| `up_to_date` | 0 commits behind base, at a recorded base tip | FAIL |
| `no_changes_requested` | no reviewer's latest *opinionated* review is `CHANGES_REQUESTED`. A later COMMENTED review does not withdraw it; a later APPROVED or DISMISSED one does. (gh preloads every page of reviews and comments.) | FAIL |
| `threads_resolved` | 0 unresolved review threads (more than 100 threads block) | FAIL |
| `p20` | if over the P20 threshold, the latest verdict is a PASS ≥ `pass_score`, bound to the reviewed commit. Under the threshold no verdict is required, but once one is recorded it binds: the gate judges it as over the threshold, so a non-pass blocks and a PASS must cover the head. The threshold: >200 LOC, >1 file, an always-review path, a binary change (any row with 0 changed lines, including a rename: a pure rename cannot be told from a renamed binary without fetching both blobs), or governance-class. | FAIL |
| `independent_check` | a check that is neither a bot nor an aggregate (`Merge Gate`, which passes vacuously when nothing else ran) ran and passed, **or** a P20 pass covers the PR | FAIL |
| `governance_strata` | governance-class: the verdict lists strata A, B and C | FAIL |
| `governance_checks` | governance-class: every run of each required check (default `stability-check`) passed; skipped or absent fails | FAIL |

**Always-review paths.** These always need a P20 pass, whatever the change's
size: `.github/workflows/**`, `.githooks/**`, `.claude/**` (settings, local
settings, agents, commands, hooks), `.mcp.json` and `.control/preauth.yaml`. A `pull_request` run executes the PR's own workflow
files, so a one-line edit to the aggregate check would otherwise pass itself. A
policy's `p20.public_api_paths` adds to this list and cannot remove from it.

**Review bots never vouch.** A rate-limited CodeRabbit reports SUCCESS without
reviewing anything. A check or review from a `review_bots` login (or any
`*[bot]`) never counts as a required check and cannot record a verdict.
Configured bots, like configured aggregates, *extend* the built-in list.

**The P20 marker.** Record it with the helper, passing the commit the reviewers
**read**, not the head at record time. A nit fix pushed after the review is
unreviewed code:

```text
p9 p20-record <n> --sha <reviewed commit> --score 8 --strata B,C \
    [--verdict PASS|FAIL|STOP] [--note "..."]
# comment line 1 (v2.1 live default):
#   P20-VERDICT: APPROVE score=15/15 strata=A,B,C sha=<reviewed commit> v=2.1 policy=majority packet=sha256:<64-hex>
# comment line 1 (legacy v1, still accepted):
#   P20-VERDICT: PASS score=8 strata=B,C sha=<reviewed commit>
```

Rules for reading markers:

- **First line only.** Only the first line of a comment is a marker, and `--note`
  may not contain `P20-VERDICT`, so a quoted ledger can never be read as the
  verdict.
- **Trusted authors only.** Only comments from `OWNER`/`MEMBER`/`COLLABORATOR`
  accounts that are not bots count.
- **The latest verdict wins.** A later FAIL cancels an earlier PASS. A trusted
  comment that names `P20-VERDICT` but whose first line does not parse (bold, a
  typo, prose) is a MALFORMED verdict and blocks. It does not leave the earlier
  PASS standing.
- **Carry-forward.** A verdict on an older commit still covers the head only
  when that commit is an ancestor of head and nothing since has touched a
  reviewed file or a current PR file. That is the case after updating the branch
  from base.
- **A recorded verdict binds at every size.** Under the P20 threshold no
  verdict is required, but once a PR carries a trusted, non-bot marker the gate
  judges it exactly as over the threshold. A latest FAIL, STOP, MALFORMED, or
  PASS below `pass_score` blocks, and later commits never clear it (a merge
  from base brings in files the PR never changed, so the file list cannot prove
  the reviewed code changed). A PASS clears it only if it covers the head, at
  head or by the carry-forward rule above, so a PASS recorded for another
  commit does not clear a FAIL on this one, and a stale PASS stops vouching once
  its reviewed code changes. Remedies: record a PASS ≥ `pass_score` for the
  head (`p9 p20-record`); a STOP goes to a person; a comment that only mentions
  `P20-VERDICT` (and so reads as MALFORMED) can be edited. Limit: markers are
  per PR, so a replacement PR from the same branch starts with none. Without
  this, a small PR whose review failed was one `gate-check` away from merging.

**Governance-class paths get a stricter gate, not a human click.** The
governance paths are `CLAUDE.md`, `AGENTS.md`, `METALAYER.md`,
`.control/policy.yaml` and `.control/rcs-parameters.toml`, repo-root and
case-folded. They carry L3, the level with the narrowest stability margin, so
the tier requires all three strata including a cross-vendor review and a
`stability-check` that actually ran. There is no merge-rate budget: the old
one-governance-landing-per-day `l3_rate` gate was removed by owner decision
(2026-11-18); a policy that still sets `l3_max_per_window` or
`l3_window_seconds` loads and the keys are ignored. A governance change that cannot get a cross-vendor verdict (Codex
down) waits for one.

**The base branch's policy judges the PR.** p9 reads `.control/policy.yaml`
from the PR's base ref (URL-encoded), not from the checkout. Reading the
checkout let a PR be judged by its own policy edit. The fallbacks:

- **No policy file on base:** the local one applies, borrowed, unless the PR is
  the one introducing it. A borrowed policy's governance tier applies whole where
  the base carries `.github/workflows/l3-stability.yml`, which runs
  `stability-check` (bstack installs it under that name), or where that check ran on
  the PR. Elsewhere `governance_strata` and `governance_checks` could never pass
  and are skipped; the paths stay governance-class, so they still need a P20 pass
  at any size and a current branch (BRO-4391). A repo with no policy and no CI does
  not auto-merge.
- **Base ref missing** (`No commit found for the ref`) or **an unreadable
  policy:** blocks.

The checkout's own `auto_merge.enabled` is a fail-closed pre-check. A checkout
that disables auto-merge, or cannot parse, refuses before the base is read, so
it can stop a merge but never enable one.

**No YAML can weaken a gate.** The parser rejects:

- an unknown key in the `auto_merge`, `gates`, `p20` or `governance` blocks, since a
  typo would otherwise run on the default;
- a flag that is not a real boolean, here and in `ci_watch`/`ci_heal`
  (`enabled: "false"` would otherwise read as true). A quoted value is a string
  in both YAML loaders, so both reject it. Unquoted spellings differ (PyYAML
  reads `yes`/`on` as true, the minimal loader reads `tRUE` as true), but each
  loader rejects what it does not read as a boolean, so neither weakens a gate.
  CI runs the minimal one;
- `pass_score < 7`, `max_loc > 200` or `max_files > 1`;
- governance `paths` or `required_checks` that drop an L3 path or
  `stability-check`;
- `required_strata` other than A, B and C;
- `default_action: auto` alongside `gates`, because a p9 that predates gates
  reads only `default_action` and would merge everything ungated;
- `action: auto` rules alongside `gates`, where rules may only block. A path rule
  is a SUBSTRING match, not a glob (a `*` in it matches only a literal `*`);
  blocking path rules match case-folded, `auto` ones exactly.

`gates:` with no value means gated with the defaults, under both YAML loaders.

These rejections bind only the paths that act on `auto_merge`: `auto-merge`,
`gate-check`, the base-branch read and `doctor`. `watch` and the escalation
notify never act on it. There, a block p9 rejects (another repo's own keys, or
a malformed value) prints a warning and loads as disabled, so a repo whose
policy carries keys for its own tooling can still be watched (BRO-2957).

**What the gates do not do (named, not hidden).**

- **The marker is self-attested.** It records that a review passed and cannot
  prove the review ran. Replacing a human click with recorded reviews and a real
  stability check was a deliberate decision (BRO-2591; the L3 budget it also
  named was removed 2026-11-18). The
  gate still fails on a PR with no pass, a low pass, or a pass on different code.
- **p9 binds the autonomous flow, not an adversarial caller.** Whoever controls
  the environment can set `BROOMVA_P9_POLICY` (an operator/test pin, honored
  as-is) or run `gh pr merge` directly. The server-side ruleset is the boundary
  against that. Pinning its aggregate check to the GitHub Actions app is the
  repo-side hardening for check-name spoofing.
- **A repo with no policy on base** (e.g. broomva/skills) is judged by the
  local walk-up policy, meaning the operator's workspace checkout, borrowed as
  described above. Where that repo also requires no check, the gate sees only the
  checks registered so far: one that registers after the gate read does not hold
  the merge. Requiring the check in a ruleset is the repo-side fix.
- **Merge skew.** Between the base re-check and GitHub's merge there is a
  sub-second window. A base that moves inside it merges an untested
  combination, the same as a human click on a ruleset without "require up to
  date".
- **Check identity is by name**, as in GitHub's own required-check model. A
  different app posting a check under a real check's name counts as that
  check. Pinning required checks to an app in the ruleset is the repo-side fix.

```text
p9 gate-check <n> [--json]   # read-only: every gate PASS/FAIL + reason; exit 0 iff the decision is
                             # auto now (all gates pass AND no blocking rule matches);
                             # auto-merge also needs the PR in MERGE_READY
```

## Termination conditions

The agent exits the heal loop when **any** of:

- `to_state ∈ {MERGED, ESCALATED, ABANDONED}` (terminal)
- `attempt ≥ ci_heal.max_attempts` (default 5)
- evaluator returned `stalled=true` for two consecutive cycles
- user interrupt (Ctrl-C in terminal, or chat message)
- session ends (the `Stop` hook leaves watchers running for next session pickup)

## Examples

### Example 1 — Green on first try (happy path)

```bash
$ git push origin feat/my-change
$ gh pr create ... ; PR=42
$ p9 watch $PR --background
watcher_id=ab12cd34ef56 pid=78901 pr=42 repo=broomva/workspace

# Run watcher in foreground/background; meanwhile drain queue
$ p9 wait-queue pop
{"id": "...", "source": "graph", "item": "verify entities adjacent to ...", "isolation_tier": "none"}

# ... agent does the work ...

# bg task notification fires; check terminal state
$ p9 status --pr 42 --json
{"open_prs": [{"pr": 42, "to_state": "GREEN", ...}]}

$ p9 merge-ready 42
PR #42 marked MERGE_READY (control metalayer authorizes merge)

# the policy's gates authorize; p9 re-verifies them and merges
$ p9 auto-merge 42
```

### Example 2 — Lint-failure self-heal

```bash
$ p9 status --pr 42 --json
{"open_prs": [{"pr": 42, "to_state": "RED_CLASSIFIED", "attempt": 0}]}

$ p9 heal 42 --classify
{"failure_type": "lint", "classified": true, "confidence": 0.8, "heal_command": "bun run lint:fix", "rationale": "matched lint at confidence 0.80"}

# agent runs heal_command, scoped to PR diff files
$ bun run lint:fix
$ git commit -am "fix(lint): heal CI"
$ git push --force-with-lease   # only if existing P6 policy permits
$ p9 watch 42 --background       # new WATCHING cycle; attempt=1
```

### Example 3 — Unclassified-failure escalation

```bash
$ p9 heal 42 --classify
{"failure_type": "unclassified", "classified": false, "confidence": 0.0, "heal_command": null, "rationale": "no rubric pattern matched"}

# Agent does NOT attempt to heal. Creates a Linear ticket via MCP:
#   title: "[P9 ESCALATION] PR #42: feat/my-change"
#   body:  failure signature + log excerpt
#   label: ci-heal-escalation
# Watcher stays running — if a human pushes a fix, watcher resumes and
# the next green check transitions to MERGE_READY.
```

## Background-work visibility (BRO-1701)

### Termination invariant (hard rule)

> **On watcher termination — success, failure, OR kill — P9 always reports
> state + next action.** Killed watchers must not die silently.

Every exit path of `p9 watch` and `p9 wait-for` (green, red, timeout,
SIGTERM/SIGINT/SIGHUP, unexpected exception) folds a state event, prints a
`P9-TERMINATION-REPORT {json}` line to **stderr** (stdout stays
machine-parseable), and pushes through the notify channels. The report
carries `state`, `cause`, and a concrete `next_action` (e.g. ABANDONED →
"re-arm: p9 watch <pr> --adopt"). SIGKILL and machine death can't be
trapped — that path is covered by `p9 reap` (emits the same report shape
when it reconciles a dead row) and `p9 rearm`.

Read-side: `p9 report [--pr <n>] [--json]` renders the latest report for
every tracked watcher/wait — this is what a fresh session (or the Tier-1 #1
post-notification reconcile rule) consumes to learn what happened and what
to do next. Report fields are additive-only.

`gh pr checks --watch` output now lands in `$P9_HOME/logs/watch-<id>.log`
(not the void): the log's mtime is a progress signal for `stuck-scan` and
its tail rides along in reports — full details to understand *why*, not
just *that*, something died.

### Notify channels (push-to-phone)

`p9 notify <title> [--body ...]` and every termination/stuck event fan out
to channels in `$P9_HOME/notify.json`:

```json
{"channels": [
  {"type": "ntfy",    "topic": "broomva-p9", "url": "https://ntfy.sh"},
  {"type": "webhook", "url": "https://example.com/hook"},
  {"type": "command", "cmd": "scripts/p9-escalate-notify.sh"}
]}
```

- **ntfy** — reaches a phone with zero infra (install the ntfy app,
  subscribe to the topic). Quick-config without a file:
  `export BROOMVA_P9_NTFY_TOPIC=<topic>`.
- **webhook** — generic JSON POST (`{title, body, payload}`).
- **command** — JSON on stdin to any hook script; this is the seam for
  Omnara, Telegram, Discord, or claude-remote-sessions relays.
- Escalation-class events (`termination:escalated`, `stuck`, and any kind
  containing `escalat`) additionally fire the policy's
  `ci_heal.escalation_channel.notify_hook` (previously dead config — now
  invoked).

Delivery is best-effort and per-channel isolated: a failing channel is
recorded and skipped, never raised — a notification must never take down
the watcher it reports on. Every attempt (even with zero channels) appends
an audit row to `$P9_HOME/notify.jsonl`; that audit floor is what makes the
termination invariant verifiable after the fact.

**In-session protocol (PushNotification/Omnara):** when an agent session
receives a termination report or stuck dump while the user is off-terminal,
it MUST surface it through the harness `PushNotification` tool (or the
Omnara session surface) — the file-level channels cover the no-session
case; the harness tool covers the live-session case.

### Non-PR waits — `p9 wait-for`

```bash
p9 wait-for railway-deploy --preset railway --interval 30 --timeout 1800 --detach
p9 wait-for vercel-deploy  --preset vercel --target <deployment-url> --detach
p9 wait-for extraction     --cmd 'test -f /tmp/extract.done' --interval 60 --timeout 7200 --detach
```

Polls the predicate command until exit 0 (`SUCCEEDED`), deadline
(`TIMED_OUT`), first-poll exit 126/127 (`FAILED` fast), or signal
(`KILLED`) — each terminal state folds + reports + notifies exactly like a
PR watch. State lives in `$P9_HOME/waits.jsonl` (its own stream — PR-state
consumers never see wait states); every poll touches a heartbeat file that
`stuck-scan` reads. Presets are convenience templates over `--cmd` —
deploy-CLI output shapes drift, so verify against your installed CLI and
fall back to an explicit `--cmd` when they do.

### Re-arm after kill — `p9 rearm`

`p9 rearm [--dry-run] [--now]` scans for dead-but-unfinished work: PR rows
whose watcher pid is gone re-enter via a detached `p9 watch --adopt`; dead
waits are folded ABANDONED and re-spawned from their recorded argv (with
`rearmed_from` lineage). This closes the loop the July-1 leverage audit
flagged: watchers killed before their notification fires now leave a
report AND come back.

### Stuck-detector — `p9 stuck-scan`

`p9 stuck-scan [--threshold-min N] [--json]` flags **live** watchers/waits
with no progress (state event / watch-log mtime / heartbeat) inside the
threshold (default 45 min, env `BROOMVA_P9_STUCK_MIN`): structured failure
dump (pid, ages, log tail, next action) + notification, deduped to one per
stall episode (`--renotify` overrides; a new episode starts when progress
moves). Dead pids are reap/rearm territory, not stuck. Exit code 1 when
anything is stuck — wire it into cron/governor loops as a cheap probe.

## Cardinal invariant (hard rule)

> **P9 never silently drops state.** Every failure produces (a) a
> `state.jsonl` event, (b) a Linear ticket, or (c) both. If P9 cannot
> write to `state.jsonl` AND cannot reach Linear, it crashes loudly
> (exit 99) — degraded silent operation is forbidden.

## See also

- Spec: `docs/superpowers/specs/2026-05-04-p9-ci-watcher-design.md`
- Rubric: `references/scoring-rubric.md`
- CLI: `scripts/p9.py` (run `python3 scripts/p9.py --help`)
- Related primitives: P1 (Conversation Bridge), P2 (Control Gate),
  P3 (Linear Tickets), P4 (PR Pipeline), P5 (Parallel Agents),
  P6 (Knowledge Bookkeeping), P8 (Branch + Worktree Janitor),
  P10 (Worktree Hygiene Discipline), P11 (Empirical Feedback Loop).
