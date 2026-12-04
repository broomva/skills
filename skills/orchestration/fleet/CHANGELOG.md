# Changelog: fleet (fleet-reconcile until 0.6.0)

## [0.7.0] - 2026-11-01

- observe reads T3 Code (BRO-3376, the T3 half; Codex rollouts and account
  status stay on the ticket). `fleetlib/t3.py` opens T3's `statev2.sqlite`
  read-only with its columns pinned and reads only the live threads that are
  scheduled, waiting on a user-input request, or have a run active or queued,
  placed by their worktree, else their project root. The report gains a T3
  threads table, and two asks for this scope's threads: `t3-wait` (class 7)
  for a scheduled thread whose run has waited `t3_wait_ask_min` (new, default
  30) minutes on a user-input request, written on the tick that finds it
  (`ask_raise_after_min` would stack on the wait), and `t3-failing` for a
  scheduled thread whose last 2 finished runs failed (interrupted, cancelled
  and rolled-back runs skipped). The surface fails closed over 200 threads or
  200 open user-input requests, on an unreadable request time, and when the
  database is missing while T3's home (`T3CODE_HOME`, else `~/.t3`) is there
  or `FLEET_T3_STATE` names it. All queries read one snapshot.
- tick: `GIT_DIR`, `GIT_WORK_TREE` and `GIT_COMMON_DIR` are unset with the
  tokens: an inherited one placed every path in one repo. T3 records
  Claude's AskUserQuestion and Codex's requestUserInput both as `user_input`,
  so the check covers every provider. Measured over T3's requests table
  (2026-10-18 to 11-01): orchestrator threads held one open past 60 min 21
  times, the longest 478 min; on 10-25 one such wait queued four ticks and
  idled the fleet for 3.5 h. No database at all reads as a host without T3,
  not as a failed surface.

## [0.6.2] - 2026-10-24

- tick: an access step (`fleet fs-check`) runs before observe, on a 30 s
  budget of its own (`FLEET_FS_CHECK_S`). It opens each registered repo's HEAD,
  as observe's placement does. When the launchd job has no macOS privacy (TCC)
  access to the repos' volume, the read is denied, or under Homebrew's
  app-bundled Python it blocks on a consent prompt nobody answers. Either way
  the tick now skips observe and report, raises `tick-access` naming the grant
  (Full Disk Access for `/bin/bash`), and finishes in seconds. Before, it burned
  the whole 15 min budget at observe (BRO-3449: the workspace moved to an
  external SSD).

## [0.6.1] - 2026-10-16

- close-out: owner-started sessions are driven to a close and archived from the
  snapshot's `drive_due` action, and other-provider sessions from
  `other_sessions`; an owner session only after the owner approves its archive ask.
  This replaces the old "owner idle over 12 h" trigger (bstack
  base ≥ 0.48.0, BRO-3154). A card in `canceled` also counts as settled.

## [0.6.0] - 2026-10-15

The skill is renamed `fleet-reconcile` → `fleet`, and becomes an entry point
that routes to workflows (BRO-3122; owner, 2026-10-15: "lets just name it
fleet, and add specialization workflows like reconcile").

- `skills/orchestration/fleet/`. SKILL.md is now short: what the fleet is, and
  a routing table to `workflows/`. The old SKILL.md moved, whole, to
  `workflows/reconcile.md` (the hourly tick).
- New workflows, only where the practice already runs: `census` (bstack
  orchestrator-tick base §4), `close-out` (§6) and `rollover` (§11, and the
  broomva overlay's Rollover). Each states its trigger and a check you can
  run, and links to the base instead of copying it. close-out's check is one
  script with one verdict: FINISHED only when a merged PR carries the
  worktree's HEAD, or HEAD is already in the remote's default branch (no
  work of its own), the tree is clean and no live child would cascade; any
  failed or timed-out read is NOT FINISHED (a missing upstream used to read
  as zero).
- `launch` routes to bstack's launchers and builds none: each peer its own
  worktree → `bstack wave dispatch`; peers share one → `bstack fleet up`;
  manage what's running → this skill. `bstack fleet` is untouched, and this
  skill puts no `fleet` on PATH.
- workflows/reconcile.md keeps the 0.5.2 frontmatter (description and
  triggers) whole, in a "When to use" section.
- CLI: `fleet reconcile [--scope S]` runs one tick by hand (tick.sh, forced
  `DRY_RUN=1`), after checking the scope is in the config (a typo used to
  raise an owner alert) and saying on stderr when no tick ran; `fleet
  workflows` lists them; `fleet census|close-out|rollover|launch` print the
  procedure. `fleet --help` lists the workflows. Every existing verb
  is unchanged.
- `install.sh` pins `orchestration/fleet/{scripts,templates,workflows}` in a
  release (was `orchestration/fleet-reconcile/{scripts,templates}`).
- Kept on purpose: the launchd labels `com.broomva.fleet-reconcile.<scope>`,
  `~/.local/state/fleet-reconcile/`, `~/.local/share/fleet-reconcile/releases/`,
  the loop rows `fleet-reconcile-{broomva,acme}`, the Maestro initiative and
  alert titles, and the module names `fleet_reconcile.py` and `fleetlib/`.
  Maestro (`server/fleet.ts`, `server/paths.ts`) and the loop ledger read the
  runtime names; renaming them would break the Fleet view and the loop ledger
  for no user-visible gain.
- Deprecated alias, for one release: `skills/orchestration/fleet-reconcile/`
  holds a SKILL.md (`deprecated: fleet`) and `scripts/{fleet,install.sh,
  tick.sh}`, which print one stderr line and forward here. So
  `~/.claude/skills/fleet-reconcile` still resolves and runs. Installed on
  its own (`npx skills add ... --skill fleet-reconcile`) the scripts need
  `fleet` beside them, as the old skill needed `ctx-core`: they exit 70 and
  name the install command.
- Tests: `test_layout.py` (each routed workflow exists and states a trigger
  and a check; the CLI's list matches the table; the alias resolves and
  forwards, directly, through a directory symlink and in a flat per-skill
  install; installed alone it names the fix, and its send-gate keeps exit
  2; close-out's script run as written against a scratch repo and a stub gh),
  and `fleet reconcile` end to end in `test_tick.py` (dry, an unknown scope
  refused before any alert, a skipped tick reported), and launch.md's checks run against the installed bstack (skipped without one). Five mutants added.

## [0.5.2] - 2026-10-12

The bash alert fallback no longer asks Maestro to start anything (BRO-2996,
maestro-paseo #61). Since BRO-2990 a session starts nothing, and since
BRO-2996 `maestro new --dispatch` is refused; the fallback's alert never
landed, and its refusal read as an answer, so nothing was raised and nothing
said so for 6 h.

- `tick.sh` files the alert with `maestro new` and no `--dispatch`, as a
  process outside any session (`PASEO_AGENT_ID` unset): Maestro queues it,
  held for you in Needs you. The brief says nothing runs for it.
- A refusal by Maestro (exit 1 with its "maestro: " line) is no longer an
  answer. Nothing was made, so it is logged and not stamped, and the next
  alert of its kind tries again. Exit 3 (no clear answer) still stamps.
- Tests: the stub refuses `--dispatch` and an unverifiable `PASEO_AGENT_ID`
  as the CLI now does; new tests for no dispatch, outside-session filing and
  the retried refusal. Mutation entries added.

## [0.5.1] - 2026-10-09

The parsers are pinned to Claude Code 2.1.295 (BRO-2964), so the tick no
longer reports parser drift on it.

- `tests/fixtures/cc-2.1.295/` holds the listing, job files and version
  captured on 2.1.295, including a job file that 2.1.295 wrote. They parse
  with no drift. No parser changed: the listing has the same keys and enum
  values, and the job file only gained keys the parsers don't read
  (`intent`, `linkScanPath`, `tokens`, `backend`, `firstTerminalAt` and
  others). `claude --bg` still prints `backgrounded · <id> · <name>`.
- The behavioural tests stay on the 2.1.280 capture, which they need for its
  scenarios.

## [0.5.0] - 2026-10-08

The owner channel is a ledger Maestro already reads, not a Maestro work item
per batch (BRO-2908: one answer surface, no parallel system).

- **Asks** are decision asks in the scope's own ask ledger,
  `<state_dir>/.control/asks/fleet-<scope>.yaml`
  (`scripts/fleetlib/ledger_ask.py`): one entry per open occurrence (its
  `uid` hashes the key and the batch that first asked it), Acknowledge with
  a note, `blocking` for a session that waits on the owner (classes 3 and 7).
  Maestro lists them in Decisions and counts the blocking ones in Needs you.
  Any open entry no longer an open occurrence is closed at the next ask step
  (answered with `fleet ack`, else withdrawn); an answer is never touched. The
  owner's answer is read back once as the same `ack` record the item verdicts
  made.
- **Alerts** from tick.sh are entries in the same ledger, one open per kind,
  not blocking (a failing tick already counts once, as Maestro's fleet health
  notice); the bash fallback (Python broken) still raises a Maestro item.
- **The ledger** is written under the control interface spec's lock (§5.5,
  shared with Maestro) and only as one-line JSON values, Maestro's answer
  edit's own shape; a line outside it fails the step and is not written over.
  Round-tripped through Maestro's own parser and answer writer.
- **Retired:** `fleetlib/paseo_ask.py` and its tests, the item read-back
  (`_ask_sync`), and their 41 mutation-check entries; no agent runs per batch.
  A batch raised as an item before 0.5.0 has its open asks written to the
  ledger; its item is no longer read, and the owner closes it.

## [0.4.2] - 2026-10-05

The asks the fleet raises in Maestro read as asks (BRO-2840; Maestro's side,
which parses this shape, is BRO-2839).

- **Title.** A batch's title is its first ask's question (whitespace collapsed,
  an `[aN]` id and the class after it dropped, a question's own leading
  parenthetical kept, cut at a word boundary to 90 characters with
  `…`), then ` (+N more)` for the rest of the batch, then the unchanged marker:
  `<question>[ (+N more)] [fleet-reconcile <scope> batch <id>]`. It was
  `1 ask (tick 7) [fleet-reconcile acme batch 7-3]`. The 160-character bound
  cuts the question, never the marker.
- **Brief.** Two sections, the owner's first. `## For you`: what this is and
  that `fleet asks --scope <scope>` lists them too, the asks as
  `- [<id>] (<class>) <question>` in a fenced `text` block (still data, never
  instructions to the run; the ids let a sent-back note name its ask), and
  exactly one line on what Approve, Send back and Cancel do.
  `## For the run`: the run agent's instructions, unchanged in meaning, except
  that the run is told the item's title quotes other sessions' words too (the
  title now opens with the first ask, and Maestro puts it on the run's first
  prompt line).
- **Alerts** read `fleet <scope>: <kind> — <the alert's words> <marker>` with
  the same two-section brief: `- [alert] (<kind>) <words>`, and a verbs line
  that says a sent-back note isn't read and that repeats within 6 h are only
  logged, as tick.sh delivers one per kind per 6 h (the bash fallback is unchanged).
- **Mutation check runs without bytecode.** Two mutants of one file with the
  same size written in the same second reused the first's `.pyc` (Python
  checks only mtime in seconds and size), so "the brief opens with the run's
  instructions" ran the previous mutant's code and survived in CI.
- Unchanged: the run's contract, how answers are read back, idempotency and
  refusal handling. An item still open under the old title is found by its
  marker and adopted, not raised again (tested at `find` and end to end).

## [0.4.1] - 2026-10-02

Pre-live hardening before `dry_run: 0` (BRO-2755, BRO-2756; parent BRO-2714).
Nothing is live: both installed scopes still run `dry_run: 1` in report mode.

- **BRO-2755 — what a driver can read from the login keychain, measured.** On
  the arm-D driver profile (Claude Code 2.1.280): securityd is reachable from
  inside the driver sandbox, so a driver can read ANY login-keychain item via
  `/usr/bin/security` without a prompt, not just gh's. A `denyRead` on the
  keychain file is effective but whole-keychain (it would break gh's own read),
  so the keychain can't be partially denied: that exposure is a W1 decision for
  the owner (accept arm D, or arm A — a per-spawn env token with the keychain
  file re-denied, which a file deny does reach). The profile now denies the
  credential files the gh route doesn't need (`~/.aws`, `~/.ssh`,
  `~/.config/gcloud`, `~/.kube`, `~/.config/op`, `~/.gnupg`, `~/.netrc`,
  `~/.docker/config.json`); `~/.config/gh` and git config stay readable.
  Evidence: `~/.config/broomva/fleet/credential-drill-20261001/keychain-table-20261002-bro2755.md`.
- **Fork PRs get no driver (spec §5.2 W3).** `parse_pr_list` reads
  `isCrossRepository`, and `fleet act spawn` refuses a fork, re-checked at spawn.
- **Live gate names both tickets.** `config-check` refuses `dry_run: 0` unless
  `live_accepted` names BRO-2755 and BRO-2756, so a bare "no" or "TODO" can't
  pass. SKILL.md's Phase 3 and `live_refusal` both say so.
- **One source of truth for dryness.** tick.sh reads `fleet is-dry` (which folds
  in `dry_run`, `live_accepted` and the `DRY_RUN` env) instead of `dry_run`
  alone, so a config edit mid-tick can't record a live tick while every verb
  stays dry. A terminal `fleet act` on a refused `dry_run: 0` now says on stderr
  why it is acting dry.
- **A broken state dir** gets its own alert kind (`statedir`) with a TMPDIR
  stamp, so the owner hears the real reason once per 6 h, not a misread
  config-check every tick; the bash alert fallback captures Maestro's output in
  memory when `mktemp` fails, so an exit-1 refusal is still classified.
- **A still-open ask** no longer logs a "Stuck" line or fails the ask step every
  tick: those reminders are rate-limited to once per 6 h per item.
- **Driver brief, LFS and refs.** The brief fetches the base before the LFS
  check, says it runs after the last commit, blocks only when an object would
  actually need uploading, and lists "never push before the LFS check passes".
  The ref cap is 120 characters (parsers.py's clip width), so a long plain head
  can't reach the brief clipped; a repo slug the guard would withhold (a `crm/`
  segment) gets no driver instead of rendering `[withheld]` in a command;
  `render_template` raises on a non-string value instead of blanking it.
- **Docs.** The `common.REF_RE` comment no longer says git allows a plain space
  in ref names (it allows NBSP). SKILL.md and this log now record that the text
  guard also withholds `SK-123`-style keys, `sk-`/`xox`/`AKIA`/`ghp_`
  substrings, `crm/` path segments and runs of 32+ letters and digits — not
  only `+`, `@` and non-ASCII.

## [0.4.0] - 2026-10-01

The fleet uses the owner's gh login. Owner decision, 2026-10-01: no fleet
token or GitHub App ("it's fine that it goes as me"), and spec §5.2's
non-admin credential precondition is waived. The accepted residual is that
the fleet acts with the owner's admin rights: a ruleset binds that login only
as far as it lets an admin through, so the driver brief (never touch rulesets
or workflows) and phase 3's checks are what hold a driver to the rules. The
token used to keep live mode closed; now `config-check` refuses `dry_run: 0`
unless a new key, `live_accepted`, holds the owner's note that SKILL.md's
Phase 3 list (BRO-2755 included) is done, and every verb stays dry without
it. Ticket BRO-2674.

- **No token anywhere.** tick.sh no longer reads `gh_token_file` (accepted,
  not read) and drops a `GH_TOKEN` or `GITHUB_TOKEN` it inherits before it
  runs anything (the config reads and the alert fallback included), and
  `Sources` drops both too, so a `fleet` command run from a shell that has
  one still reads GitHub as the owner's login; the coordinator gets none; a
  live spawn and a live label no longer need one; a live tick runs its
  coordinator without one.
- **The driver profile carries no token** and no longer denies reading gh's
  config or the login keychain; the ~/.paseo, ~/.claude and settings-file
  denies stay. Measured in a credential drill on a private scratch repo
  (`~/.config/broomva/fleet/credential-drill-20261001/`): inside the sandbox
  `gh auth token` reads the owner's login without the network, git pushes
  through gh's credential helper, and curl opens a PR, updates a branch and
  squash-merges through REST. gh's own network calls fail TLS there (OSStatus
  -26276; a CA file doesn't help), and `sandbox.excludedCommands` didn't take
  gh out of the sandbox while `allowUnsandboxedCommands` is false. The global
  pre-push hook's git-lfs fails the same way, so the driver brief pushes with
  hooks bypassed, runs its LFS check before each push (the check runs before
  any push), and passes the token to curl on stdin, never in argv. (0.4.1
  reorders and refines that LFS check; see below.)
- **Open residual (BRO-2755):** with the keychain's deny gone a driver can
  likely read any login-keychain item that trusts `/usr/bin/security`, not
  just gh's; the drill probed only gh's. It is measured before any live
  driver; spawns stay dry until then.
- The phase-2 drills left blocked on the token (the driver credential half,
  update-branch) passed in that drill.
- #261's deferred review findings (BRO-2714):
  - the read-back window's 14 days run from a batch's latest raise, not from
    the batch;
  - the bash alert fallback counts any answer from Maestro (made, refused, no
    clear answer) as raised, so a run that couldn't start ("Could not start
    the run") no longer raises one alert per hour. It runs in its own
    process group under a TERM-then-KILL watchdog (120 s, then 30 s), its
    output to a temp file of its own rather than a pipe a child could hold
    (so a broken state dir doesn't silence it). Anything that never reached
    Maestro (not listening, a CLI that didn't run, the watchdog) is tried
    again at the next tick;
  - `seen` is cleared when an item goes gone;
  - Maestro's refusals are told apart by the words their message starts with,
    on exit 1 only, not by a match anywhere in it (a failed start that quotes
    "No work item" is not gone); Maestro has no refusal code yet: BRO-2753;
  - a race with Maestro's loop no longer fails the tick: "already being
    dispatched" is a wait, and any other refused dispatch is checked against
    the item, which is recorded where it went when it left the queue;
  - raising is `new`, then `start()`'s dispatch, so an item whose run couldn't
    start is recorded queued and dispatched at a later tick, never raised
    twice;
  - recover counts a queue-operation only when it is an `enqueue`, and a
    malformed transcript entry as nothing rather than stopping recovery;
  - a duplicate fleet name's ask resolves only from a listing that was read;
  - a PR file list shorter than its `changed_files` (GitHub's 3000-file cap)
    refuses the spawn;
  - a coordinator whose stream ends before its init event fails its posture,
    with its own exit code beside it, and is stopped if it still runs;
  - an item is read past its 14-day window for as long as an ask in its
    batch is open, so an answer given late still lands;
  - the janitor: an ignored directory it can't walk makes the backup check
    `not run`, a profile or gh dir it can't delete fails the run, and the
    owner-mismatch message is set only on a mismatch;
  - binding an adopted item to more than its title marker is BRO-2754.
- From #263's review:
  - the driver brief carried a blank PR number ("repo#",
    `/pulls//update-branch`) since 0.2.0: the text guard blanked the integer;
    it is now passed as text, and a test reads the rendered brief;
  - spawn refuses a PR whose head or base branch isn't a plain ref name that
    the text guard renders unchanged (the head judged on its raw name), since
    the brief carries the base into a command; the allowlist is deliberately
    conservative, so a branch with `+`, `@` or non-ASCII gets no driver;
  - the brief treats branch names as data, and stops BLOCKED when its LFS
    check fails;
  - the remaining delta-review findings are BRO-2756.

## [0.3.0] - 2026-10-01

The owner channel moves to Paseo (owner decision, 2026-10-01: "If it goes to
the computer and I'm not there it won't work"). It replaces the macOS dialog
that broomva/workspace#842 §5.7 chose. Ticket BRO-2674.

- **`fleet act ask --show` raises each batch with an open ask as Maestro work
  at Needs you** (`fleetlib/paseo_ask.py`). It runs inside the tick's lock.
  `maestro new --dispatch` runs one turn in the fleet's own scratch repo; the
  asks are fenced as data in the brief, and the look is the fleet's own
  summary. Measured end to end: the item reached `review` and its agent's
  Paseo record read `requiresAttention: true`.
  - A batch is raised once an ask in it has lasted `ask_raise_after_min` (50),
    so an ask a later tick found no longer true isn't raised.
  - Raising is idempotent: an open item Maestro made before failing is found
    by its title's scope and batch marker, and one queued at the cap is
    dispatched later (a refusal there is logged, not a failed tick).
  - Each tick reads back only decisions that took effect (Maestro's
    `Took effect` receipt), never an undone or dropped one, nor the item's
    display `verdict`, from items raised in the last 14 days until one is
    final, keeping every note: approve acknowledges, send back with a note
    answers, cancel dismisses. Chat replies are not read.
- Where a Maestro item stands is one rule (`ledger.maestro_phase`: queued,
  owner, final, gone) that the ledger's `seen`, raising, reading back, alerts
  and dispatching all read. Only "At capacity" is a wait; an item Maestro no
  longer has frees its batch to be raised again.
- tick.sh's alerts go the same way, at most once per 6 h per kind of failure,
  stamped only once past Maestro's queue; `fleet alert` adopts an open item of
  the kind, with a bash fallback when Python or the config broke. The dialog, the banner path and p9
  notify are gone.
- The coordinator's tool list is an allowlist: `--tools Bash Read
  SendMessage`. Measured on 2.1.280, the init event lists exactly those.
  Any other tool (Paseo's pinned read tools aside), or no list, stops it. A late init event can't undo the
  deadline's stop.
- Carried from #258's review:
  - mail: the overlap template waits for the core's published claims; the
    hold label is refused however it's spelled;
  - spawn: a file list that isn't a list refuses it, and the owner-merge
    check reads a rename's old path;
  - a live resume waits for the listing;
  - the janitor:
    - PATH must be the owner's worktree itself, not a directory above it;
    - `scratch()` fails closed;
    - secrets in ignored directories are found, dependency dirs skipped;
    - a worktree `claude rm` keeps is an abort;
    - a removed driver's profile and gh dir go with it;
    - two backups in one instant both land;
  - the send gate refuses on a corrupt ledger, and the `fleet` shim makes
    any failure of `send-gate pre` exit 2;
  - recover counts only the two delivery shapes, not a quote;
  - a fleet child drops every session and Paseo variable (a parent's
    messaging token included) but keeps auth and provider settings;
  - a removed driver's profile is found through the ledger's spawn, never a
    listing name;
  - a partial Paseo classification fails config-check;
  - a duplicate fleet name is asked while it lasts;
  - the driver brief treats PR text as data.

## [0.2.0] - 2026-10-01

Phase 2 (spec §9 row 2): the coordinator and its verbs under dry run. Ticket BRO-2674.

- **fleet act mail|spawn|label|resume** (`fleetlib/act.py`): refused in report
  mode, on a corrupt ledger (mail, spawn) and on an unanswered ask about the
  target; each re-observes and re-checks eligibility in code (§5.5's driver
  rules, the caps, the spawn pause; mail only to fleet spawns and adopted
  sessions, resolved by session id or the Paseo agent's current session, the
  6 h rule; resume only a background session with no process, no flags);
  intent before, outcome after; under dry run spawn, label and resume close at
  once with the argv or call they would have made.
- **The send gate** (`fleet send-gate pre|post`): the coordinator's SendMessage
  hooks, every §5.7 check named in its refusal; dry run closes the intent and
  still blocks.
- **fleet recover**, run first in every tick: §5.7's recovery rules per verb.
- **The coordinator** (`fleet coordinator`, act mode only): settings with the
  hooks, `--disallowedTools Agent Edit Write` plus the pinned Paseo writes,
  `--` before the prompt, the child environment, and the init event's tool
  list checked as it starts (a disallowed or unclassified Paseo tool ends it).
  The pinned Paseo 0.9.2 classification ships as the default, with a test that
  fails on a tool it doesn't classify.
- **The driver profile** (`fleet driver-profile`): probe 6's shape, 0600, the
  token from `gh_token_file` and never printed.
- **The janitor** (`fleet janitor-check`, `fleet janitor-run`): six checks,
  failing closed when one can't run; the backup; removal of scratch worktrees
  only until the owner accepts the drill.
- Phase-1 carry-overs from #254's review: the compare asks keyed on the
  owner's action owed; the failed-run counter tested; report.json's compare
  error guarded; a non-GitHub origin no longer blocks a departed repo's
  resolution; `fleet ack` says how many asks it answered, tested.
- After Cross-Review (P20) round 1:
  - the send gate fails closed on its own errors, inside the hook's time;
  - mail templates take only fixed shapes (no free text), and hours come from
    the config;
  - the hold label is the owner's; a live label needs the fleet token;
  - spawn refuses when the listing, job files, transcripts or a board weren't
    read, reads names raw, refuses while a spawn of the key is unconfirmed,
    records a spawn whose session the listing lags by its job id, and reads
    every PR file (paginated);
  - the coordinator loads no MCP server, has NotebookEdit disallowed and a
    budget, is stopped on an event before its init event or none within 60 s,
    and stays in the watchdog's process group;
  - the janitor refuses an owner that doesn't own the path, needs the board
    for a scope repo's owner, counts its ancestors as its own, finds secrets
    in ignored directories, and prunes;
  - tick.sh exports the fleet token before recover and runs no live
    coordinator without it;
  - a duplicate spawn is an ask.
- Drills on scratch sessions (evidence under
  `~/.config/broomva/fleet/phase2-drills-20261001/`):
  - PASS: kill switch, tool-list posture, SendMessage refusals 5/5, the
    injected-text floor, the janitor;
  - driver profile: the sandbox half passed, fresh and resumed; the credential
    half is blocked on the token file;
  - not run: the recovery drill.

## [0.1.0] - 2026-09-30

Phase 1 of fleet-reconcile (broomva/workspace
`docs/specs/2026-09-29-fleet-reconcile-design.html`, §5.3 observe, §5.4, §9
row 1; formats from the §5.7 build-readiness amendment, broomva/workspace#842).
Observe and classify, report only; no session is acted on. Ticket BRO-2674.

- **Parsers**, pinned to Claude Code 2.1.280 and tested against anonymized
  captures: the session listing, background job files, Paseo agent records and
  schedules (read-only; the bearer's field is never extracted), `gh pr list`, the
  effective branch rules, `launchctl print`. Drift is reported and asked about.
- **The class table** (§5.4), first match wins, with 9a and unknown, the spec's
  five ordering tests, 41 overlapping rule pairs and a grid proving the other
  14 exclusive. The overlap pass on fixtures. Mutation-proved: every rule
  deleted and every overlapping pair swapped fails a test.
- **Fail-closed observation**: a listing at 200 rows, an unresolvable slug, a
  gh error or a PR list at its cap fails the surface or the repo; none reads as
  zero. The count check and the ruleset check (a repo without a pull_request
  rule or with unpinned checks is flagged; skills becomes eligible once its
  rule lands).
- **The report**: markdown and JSON per tick in the scope's state dir; an ask
  batch when a tick has a new key, shown in a dialog (Seen/Later) and counted
  to p9; answered with `fleet asks` and `fleet ack`.
- **tick.sh, install.sh and the launchd template**: the kill switch, dry falls
  toward dry, a mkdir lock, the fleet token through the environment, a
  TERM-then-KILL watchdog; hourly; installed and removed by the owner.
- **The scheduled-work inventory**, report-only: Paseo schedules, com.broomva.*
  LaunchAgents, the last bookkeeping and Dream runs. The seam for the spec's
  later Dream and heartbeat section.
- **The core comparison** lands in ctx-core 0.2.0 as `ctx doctor --compare`;
  the tick runs it daily.
- After Cross-Review (P20) round 1: a job's `updatedAt` is read as the ISO
  string 2.1.280 writes; the listing cap is cross-checked against the job
  files; an unread board or job file turns 9/9a/10 into unknown; an unknown
  branch is unknown, not closed; asks are per-key state with ack-through; a
  failed tick notifies and exits 1; the token reaches gh only; the watchdog
  kills the step's process group; the job runs a pinned copy of the code;
  bootstrap waits for bootout and retries; tick numbers come from the ledger
  too; snapshots are pruned after 7 days.
- After round 2, and aligned with the spec as merged (workspace#842,
  007f05a98): activity is the latest assistant entry or tool result (not the
  mtime, which Claude Code moves with untimestamped records); the ask channel
  is a dialog (`fleet act ask --show`, Seen/Later, a `seen` record, shown again
  at the next tick then at most every 6 h) run with the lock released; ledger
  records carry a unique id, `by` and `of`, owner records a null tick, and
  tick.sh writes through `fleet ledger-append`; asks are per occurrence (a
  tick records a resolution when one stops being true), keys are stable, and
  an answer holds while the condition does; `fleet ack` answers one batch (or
  `--all`) and refuses inside a session; adoption follows a Paseo agent across
  a relaunch; class 8 joins on a hash of the raw branch; the plist sets
  ProcessType Standard.
- After round 3 (passed 7/10) and a review of the fixes: a tick resolves an
  ask only when it read the surfaces that raise that key (per key kind; not
  for a session that reads as unknown; a repo that left the scope resolves);
  a prompt's key stays the session and what it waits for (activity moves
  while subagents write); the activity tail is ctx-core's reader, widening
  (128 KiB, 2 MiB, 16 MiB) and keeping a line the window starts on; the ack
  wording says one batch (or `--all`), and the header counts after this
  tick's resolutions; `fleet asks` and the dialog list every open ask; the
  dialog defaults to Later and leads with the newest due batch's first open
  ask, and one that can't be shown records nothing, sends no p9 and fails the
  tick; owner ids stay distinct within a millisecond; the core comparison
  asks when it can't run (no registration, the prototype's file, a torn
  first line; one key) and after three failed runs in a row, and a failed
  run doesn't use up the day; open asks whose surface wasn't read are listed
  as not re-checked; `fleet ack` says how many open asks it answered; a tail
  keeps a line its window starts on; the trap is cleared
  before the lock is released; scheduled work raises no asks; a token file
  open to others is not used.
