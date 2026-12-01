---
name: warm-scout
category: publishing
description: |
  Human-paced multi-platform account warming, style scouting, comment-mining, and
  /checkit compounding loop driven through Interceptor in an isolated background
  window. Replaces prose-only warming rules with a tested deterministic gate
  (`scripts/warm_scout.py`, exit 0 allow / 1 refuse / 2 error) that enforces an
  atomic mutex lock, verified account identity, graduated daily caps, passive-watch
  floor, anti-slop/anti-promo/humanizer comment linting with mandatory observed
  evidence, unsearched `feed_purity` telemetry, 24-72h comment visibility canaries,
  and PII-stripped demand-signal handoffs into `content-flow` and the knowledge
  graph (`kg`). USE WHEN: warming a creator account on YouTube/Instagram/TikTok,
  running a scheduled warming + style-scouting tick, checking feed niche purity or
  comment canaries, extracting anonymized comment-mined episode ideas, or running
  the weekly compounding synthesis across skills, Maestro flows, and KG entities.
  NOT FOR: publishing/uploading videos or DMs (use `reel-loop` / `content-flow`
  `cf-release` with byte-bound owner approval), neutral outlier scraping for
  `reels.tsv` (use `cf-scout.sense` in a non-publishing session), or Moltbook/X
  loops (use `social-intelligence`).
license: MIT
primitive: null
required: false
introduced_in: "0.52.0"
---

# warm-scout

Turn daily creator-account presence into a **measured, fail-closed compounding loop**
across four outputs: account trust & niche radar, visual/hook craft references,
PII-stripped audience demand signals, and `/checkit` KG entities.

Every hard rule is enforced by `scripts/warm_scout.py` (stdlib Python; exit `0` pass,
`1` refuse, `2` error) — never rely on prose memory for caps, locks, comment quality,
or privacy boundaries.

## State Directory Contract

Per-account runtime state lives **outside git** (default `~/.local/share/content-flow/warming/`):
- `policy.json` — owner-approved policy (`owner_approved_at`, `account`, `platforms`, `niche_topics`, `daily_caps_per_platform`, `min_passive_before_react`).
- `state.json` — `session_count`, `rotation_index`, `phase_started_date`, `references_captured`, `checkit_filed`.
- `ledger.jsonl` — append-only structured receipts for every probe, watch, reaction, canary, and session close.
- `interceptor.lock` — PID-checked mutex preventing races with publishing or parallel ticks.
- `demand_signals.jsonl` — PII-stripped comment-mined demand themes ready for `cf-scout.ideate`.

## Session Workflow (6 Deterministic Steps)

### 1. Plan & Jitter
```bash
SCRIPT=~/.agents/skills/warm-scout/scripts/warm_scout.py
python3 "$SCRIPT" plan-session          # omit --no-jitter on scheduled runs!
```
Sleep `jitter_seconds` (`120–480 s`) on scheduled ticks so platform telemetry never sees a fixed clock signature. Note `recommended_platforms`, `today_remaining`, and any `due_canaries`.

### 2. Acquire Mutex & Open Isolated Background Window
```bash
python3 "$SCRIPT" lock acquire --pid "$PPID" --session "session-<N>"
```
If exit `1` (`LOCK_HELD`), log `deferred_lock` via `record` and stop cleanly.

Open an isolated background Interceptor window (NEVER focus Chrome or touch user tabs):
```bash
interceptor window new --group cf-warm "https://www.youtube.com"
```

### 3. Verify Account + Measure `feed_purity` Before Searching
For each target platform (`youtube`, `instagram`, `tiktok`):
1. Confirm the active signed-in handle matches `policy.account` (`@broomva.science`) with no login wall, CAPTCHA, or action block.
2. Record the receipt before any interaction:
   ```bash
   python3 "$SCRIPT" record --platform youtube --action account_verified --status ok
   ```
   If mismatched or walled, record `--action account_skipped --status <reason>` and skip that platform.
3. **Probe unsearched feed purity** (top 6–10 items on Home / Shorts / Reels / For You):
   ```bash
   python3 "$SCRIPT" record-probe --platform youtube --surface home \
     --items-json '[...]' --niche-tsv accounts/<handle>/niche.tsv
   ```
   This proves over time whether warming is actually steering the feed from cold-start noise into a niche radar.
4. Check any `due_canaries` (comments 20–168h old) and log `canary_check` (`--status visible` or `hidden_or_missing`) as an early shadowban/filter canary.

### 4. Human-Paced Consumption + Fail-Closed Reaction Gate
- Spend **70%+** of the 10–15 min session passively watching real video playback (`8–45 s` variable dwell, `video.paused === false`), running 1–2 genuine niche searches or visiting `niche.tsv` creators, and skipping 60–70% of clips without reacting.
- Record every passive watch (`record --action watch_passive --dwell-s <N> ...`).
- **Before EVERY `like`, `follow`, `save`, or `comment`**, run the fail-closed gate:
  ```bash
  python3 "$SCRIPT" check-action --platform youtube --action comment \
    --url "<url>" --creator "@handle" \
    --text "<humanized 1-2 sentence technical observation>" \
    --evidence "<exact frame timestamp / physical mechanism observed>"
  ```
  Only execute the Interceptor action if `check-action` exits `0`, then immediately log it via `record`.
- **Never** upload/post videos, send DMs, or alter bio/profile (`check-action` refuses these unconditionally).

### 5. Scout Craft, Mine Anonymized Demand & Run `/checkit`
- **Visual/Hook Teardowns:** For standout clips, run `python3 ~/broomva/scripts/video_ingest.py <url> --outdir <tmp> --mode slides --slide-interval <N>` and inspect `contact_sheet.jpg` via `read_file`. Append a 4-line craft teardown (*what works / what to avoid / how it elevates the account / Scope Test: structure vs per-item treatment dimension*) to `accounts/<handle>/references/inbox.md`.
- **Comment-Mined Demand (PII-Free):** When peer comments reveal recurring questions, confusion, or hook backlash, emit an anonymized demand signal (fails closed on `@handles`, emails, or verbatim quotes):
  ```bash
  python3 "$SCRIPT" emit-demand \
    --out ~/.local/share/content-flow/warming/demand_signals.jsonl \
    --platform youtube --source-url "<url>" --kind backlash \
    --theme "<anonymized pattern>" --angle "<concrete episode promise>" \
    --evidence-count 3
  ```
- **`/checkit` Compounder (max 1–2 high-bar ingests/session):** Deduplicate first with `kg.py load`, read primary sources verbatim, file a cited entity with confidence tags (`HIGH`/`MED`/`LOW`) and a **Compounding Leverage Map** (skills, `content-flow` / `cf-studio`, active projects) into `~/broomva/research/entities/`. Never auto-edit production code or file tickets unasked.

### 6. Mandatory Cleanup & Weekly Synthesis
Always run in cleanup (even on error):
```bash
python3 "$SCRIPT" record --platform all --action session_complete --warmed-platforms "youtube,instagram"
interceptor group close cf-warm && interceptor group list
python3 "$SCRIPT" lock release
```
On the weekly synthesis tick, run:
```bash
python3 "$SCRIPT" report --days 7
```
Synthesize `feed_purity` deltas, passive ratios, canary visibility, top `demand_signals`, captured references, and `/checkit` entities into ranked upgrade proposals for `cf-scout`, `cf-studio`, `hooks.md` (via `cf-learn` -> `cf-adopt` only after `>= 2/3` trial wins), and `bstack` skills.

See [references/strategy-evidence.md](references/strategy-evidence.md) for the epistemic evidence table and the 3-layer compounding boundary contract.
