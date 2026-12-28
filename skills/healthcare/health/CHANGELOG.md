# Changelog

All notable changes to the `health` skill are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Versioning is per-skill within the `broomva/skills` monorepo; releases are tagged
`health-vX.Y.Z`.

## [Unreleased]

### Added

- **`health activities`: wired workout query & summary command** (replaces the v1 stub).
  Queries `TraceRepository.query_workouts` over `--from`/`--to`, filters by `--source` and
  case-insensitive `--type` substring, and returns totals (`total_duration_min`,
  `total_distance_km`, `total_kcal`, `max_hr`), per-type `by_type` rollups, and chronological
  workout rows (or summary-only via `--summary`).
- **`health checkin` estimated flag & `--live-only` filter:** `parse_value` now accepts
  boolean `"estimated"` (`true`/`false`) so imputed catch-up days stay cleanly separable from
  live check-ins, and `health checkin show --live-only` excludes estimated entries.
- **`Workflows/CheckIn.md` & `Workflows/MealLog.md` anti-dredge & photo-first guidance:**
  documents rotating context-aware reflection prompts, non-blocking sync when sleep is already
  present, watch-vs-felt divergence checks, and zero-weighing photo-first meal logging.
- **`Workflows/CheckIn.md`: a holistic daily check-in covering physical, mental and spiritual
  health** (spiritual in the non-religious sense: meaning, connection, presence). The trace
  store measures the body. The check-in records what it can't see (mood, stress, meaning,
  connection, anything else the user tracks) as one `journal.jsonl` object per date in the
  data directory (0700, outside every repo; the file is 0600). Writes take a lock, merge
  and replace atomically. It then reflects in a few lines against the user's own baseline,
  repeats back an intention the user chose (no prescriptions; the v1 boundary holds), and
  says the safety lines first, with emergency and crisis routes. This fills the "subjective state" gap that
  `Coaching.md` names. Routed from `SKILL.md`; new trigger keywords.
- `health checkin record` takes JSON on stdin and emits a receipt without answer text.
  Replacing an answer clears its prior score when a replacement score is absent.
- **Apple Health import (`apple_health` source).** Reads the iPhone's "Export All Health Data"
  archive (`export.zip` or an extracted XML) from `exports/apple_health/` or
  `[apple_health] export_path`, stream-parsing it in place with flat memory. Maps 19 quantity types
  and sleep stages to canonical units (kJ, lb, fraction-percent and mmol/L converted), keeps each
  sample's device and writing app, and finds the localised XML name inside the zip by content. The
  source registers only when an export exists, so all-source runs never fail without one.
- `hr_variability_sdnn` metric: Apple Watch HRV is SDNN and stays separate from RMSSD.
- Samples carry `producer` (the app behind an Apple Health record) and `record_key`, their identity
  beyond (source, metric, start). Migration `004_producer_record_key` keys every sample table on
  `record_key`. For Apple Health it is a digest of the normalised record (type, producer, device,
  UTC start, end and creation time, value, unit, and metadata other than `HKMetadataKeySyncVersion`),
  so records that differ only by device or `HKMetadataKeySyncIdentifier` both stay, and a re-export
  maps to the same row. Garmin (empty key) still updates a day in place. Existing rows keep empty values.
- A configured Apple Health path that is missing or not a HealthData export stays unregistered, so an
  all-source backfill skips it. `health backfill --source apple_health` names that path and why.
- `health series --producer`: select one producer. Buckets never pool producers or sources.
- Apple Health is import-only (`IMPORT_ONLY_SOURCES`). `sync`, `auth`, `context`, `daily-note` and
  synthesis skip it until a producer-aware reconciliation exists (BRO-3793), and `backfill` re-reads
  the export idempotently. Record identity uses the UTC instant, so a re-export under another offset
  updates the row instead of duplicating it.
  Only files whose root is `<HealthData>` are selected. A malformed internal DTD is cut out (up to the `<HealthData>` start tag) before
  parsing. UTF-16 files get a clear refusal.

## [0.13.0] — 2026-11-24

### Added

- **`health food`: a private meal log over a local food-composition table (BRO-4126).**
  - `import-usda DIR` builds `<data_dir>/foods.db` (SQLite + FTS5, 0600) from USDA FoodData Central CSV releases (Foundation, SR Legacy, FNDDS).
    - Energy falls back to the Atwater ids (2048, then 2047) that Foundation foods use.
    - FNDDS releases key nutrients by legacy number (208 for energy); these are mapped through the release's own `nutrient.csv`.
    - Non-finite amounts are dropped.
    - Sample lots and branded foods are skipped.
    - A folder with no importable foods, or a CSV lacking the expected columns, is refused and leaves the table unchanged.
  - `import-csv FILE --source XX` adds a regional per-100 g table; re-importing a source replaces it.
  - `find` does ranked (bm25), accent-folding prefix search, ignoring connecting words such as "and" or "con".
  - `log --item [+]source:id=grams` records a meal in `<data_dir>/meals.jsonl` (0600).
    - A `+` marks a hidden item: oil, sugar or sauce the photo can't show.
    - Each meal is stored with totals and a ±30% band.
    - `partial` lists nutrients that some item does not report, so their total is a lower bound; `show` prints it per meal and per day.
    - `--photo` copies the image into `<data_dir>/meal-photos/` (0600).
  - `show [--days N] [--totals]` reads meals back.
  - Nothing touches the network.
  - Private files are created 0600 and tightened if they already exist. A symlinked `foods.db`, `meals.jsonl` or `meal-photos/` is refused for reading and writing; the data directory itself may be a symlink. A photo is never written through a symlink, and a half-copied photo, or one whose meal cannot be saved, is removed.
  - Imports run in one `BEGIN IMMEDIATE` transaction. They are rolled back whole on any failure, including a failed commit. A release that has foods but no usable values (e.g. an FNDDS release whose `nutrient.csv` is malformed) refuses the entire import.
  - `partial` is derived from the stored items, so older log lines read back correctly. A torn last line in the log does not swallow the next meal.
  - Opening an existing `foods.db` never writes to it, and a new file gets its whole schema in one transaction (no half-created tables). Each failure gets its own message: a busy or locked table, a disk or permission problem, a file that is not a food table, or an unreadable table. Messages give SQLite's error and the next step, and make no claim about what the file holds or whether anything was written. A new table is never created beside a leftover `foods.db-wal`, `-shm` or `-journal` file, which would mix another database's pages into it; the start-again advice names those files so they move together.
  - Locked tables exit 2. `--date` is ASCII `YYYY-MM-DD` and at most tomorrow; `--at` and grams take ASCII digits only.
- `pyproject.toml`: `asyncio_default_fixture_loop_scope = "function"`, so plain `pytest` collects. Without it, pytest-asyncio's warning fails collection under `filterwarnings = error`. The dev floor rises to `pytest-asyncio>=0.24`, which added the setting.
- `Workflows/MealLog.md`: the agent protocol.
  - Break a photo into items with grams, add the recipe prior for hidden ingredients (Open-KNEAD, arXiv 2607.12911), log it, and reply in one line.
  - Includes the measured error of photo estimates and why to read trends, not single meals.

## [0.12.0] — 2026-08-12

### Added

- **`agents/health-analyst.md` — the skill now ships its reasoning layer.**
  An authored Claude Code subagent (prompt-as-data, versioned + released with
  the skill) that answers questions about the user's recorded health data by
  wielding the `health` CLI. Tools are `Bash, Read, Grep` — it reaches data
  **only** through the CLI, never Garmin or the SQLite store directly, keeping
  the split: skill = retrieval substrate, agent = reasoning layer. Encodes the
  dataset's real caveats (VO2max is a meaningless carried-forward land-sport
  estimate for this athlete; CTL/ATL/TSB are Garmin EPOC-load EWMAs, not Coggan
  power-TSS; rising TSB during rest is freshness, not fitness).
- **`install.sh` links `agents/*.md` into `~/.claude/agents/`** so one install
  yields CLI + skill + agent, and a skill upgrade upgrades the agent. Opt out
  with `BROOMVA_HEALTH_NO_AGENTS=1`; override the target with
  `BROOMVA_HEALTH_AGENTS_DIR`.
  The spec was hardened over two adversarial validation rounds plus a targeted
  probe, each run against the real store. Round 1 found `--format` documented
  as a per-subcommand flag when it is global (6 failed calls) and no
  staleness discipline; round 2 found the decay tell stated as a *conjunction*
  (`recovery_score` **and** `hrv_cv_30d` null) when the two drain ~30 days
  apart — silently disabling the guard across the 1–29-day window, where TSB
  flips from a real −10.22 to a fake +4.52 within seven days. The tell is now
  disjunctive (`recovery_score: null` alone is sufficient); the probe confirms
  the prior wording would have advised training hard on an unrecovered load.
- `tests/unit/test_agent_specs.py` — pins the subagent contract (frontmatter
  parses, `name` matches filename, description long enough to route on, `Bash`
  present, no direct-DB/Garmin-access instructions). A malformed spec fails
  silently at the harness, so it is caught in CI instead.

### Fixed

- **Curl-piped install was broken by the monorepo restructure.** `install.sh`
  sparse-checked-out `skills/health`, which no longer exists after skills were
  bucketed into category folders (BRO-1570) — the one-shot
  `curl … | bash` path could not find `pyproject.toml`. It now checks out both
  `skills/healthcare/health` and `skills/health` and resolves whichever exists.
- Stale docs URL in the install summary (pre-restructure path).
- **Unpinned-linter drift.** `ruff>=0.4` resolves to whatever is latest at CI
  time; a newer ruff stabilized `PLR0917` (too-many-positional-arguments),
  which fires on unchanged Typer command signatures — every CLI flag is a
  function parameter. Ignored alongside its sibling `PLR0913`, matching the
  existing `B008` "Typer/Pydantic pattern" carve-out.


## [0.11.0] — 2026-06-13

Closes 3 gaps a full-capability dogfood surfaced.

### Added

- **`health daily-note [--date YYYY-MM-DD]`** — the Obsidian daily-note projection
  is now wired to the CLI. It was documented in SKILL.md/README/install.sh but the
  command didn't exist (`RenderDailyNoteUseCase` was implemented + tested, just
  never registered in `app.py`).

### Fixed

- **`doctor` no longer false-FAILs the Garmin token.** `_check_tokens` delegated
  to the generic filesystem token-store, but the default native backend keeps its
  garth token in `tokens_dir/garmin-garth/<profile>` — so doctor reported FAIL
  while `auth status` reported valid. It now follows each source's `status()`,
  the same contract `auth status` uses.

### Security

- Removed the legacy in-repo biometric store at `~/broomva/health/traces` (a stale
  pre-relocation snapshot; the directory was gitignored, so nothing entered git
  history). `doctor` already warned about it; this purges it.

## [0.10.1] — 2026-06-13

### Changed

- **Self-bootstrapping install.** `SKILL.md` now carries a prominent "Setup
  (first run)" section instructing the agent to run `install.sh` (which installs
  the `health` CLI **with all dependencies** into an isolated venv, idempotently)
  if `health` isn't on PATH — closing the gap where `npx skills add` copies the
  manifest but not the CLI. README install framing softened to match.

## [0.10.0] — 2026-06-13

### Added

- **Training-load synthesis now populates** (CTL / ATL / TSB were `0`). The
  workout mapper reads Garmin's firmware-computed `activityTrainingLoad`
  (Firstbeat/EPOC per-activity load) into `training_stress_score` — the load the
  CTL/ATL/TSB EWMA already consumes — plus `maxHR` into `max_hr`.

### Changed

- Synthesis CTL/ATL/TSB are documented as a 42d/7d EWMA of **per-activity
  training load** (Garmin: EPOC-based; Coggan power-TSS where available). The
  EWMA windows + `TSB = CTL − ATL` form interpretation are unit-agnostic — this
  mirrors Garmin's own Acute/Chronic load. Re-run `health backfill` to populate
  the load on already-ingested workouts.

## [0.9.0] — 2026-06-13

### Added

- **`health series` command** — structured metric time-series, the retrieval
  layer between `context` (latest-in-window snapshot) and `raw` (verbatim JSON).
  Un-bucketed returns every sample (uncapped); `--bucket day|week|month|quarter|year`
  with `--agg mean|sum|min|max|first|last|count` computes processed/enriched
  aggregates at query time.

## [0.8.0] — 2026-06-12

### Added

- **Lossless raw-passthrough layer** — a `raw_document` store (migration `003`)
  persists every upstream response verbatim alongside the curated structured
  metrics, so the agent can reach any field the mapping drops (Garmin's daily
  summary is ~94 fields where ~5 are typed; sleep carries `sleepLevels`/`hrvData`;
  stress carries the intraday array).
- **`health raw` command** — emits verbatim documents for a date range,
  optionally filtered by `--endpoint`; uncapped within range.
- `RawDocument` domain model + `TraceRepository.upsert_raw_document` /
  `query_raw_documents`. Raw is captured on every `sync` and `backfill`.

## [0.7.0] — 2026-06-12

### Added

- **`health synthesis` command** — exposes the derived-metrics service over the
  CLI (HRV-CV, Coggan CTL/ATL/TSB, VO2max quarterly arc, recovery composite),
  computed by traversing the full trace history. Also added as a `synthesis`
  section to the `context` document.

### Fixed

- SKILL.md advertised `context --metric … --bucket …` flags that never existed;
  replaced with the real `health synthesis` interface. Documented that the
  per-metric `health`/`training`/`weight` query commands are v1 stubs.

### Known limitations

- CTL/ATL/TSB read `0` until per-activity TSS is derived (Garmin's activity
  *summary* omits it).

## [0.6.0] — 2026-06-12

### Added

- `health backfill --months N` / `--days N` conveniences alongside `--from/--to`.

### Fixed

- **Historical backfill correctness (4 bugs):** activities now backfill via a
  date-ranged windowed search (was re-pulling the recent set every day); each
  day is explicitly anchored so historical days with empty body-battery no longer
  collapse onto today's upsert key; `end_ts` is clamped to the day boundary; and
  backfill is decoupled from the 15-minute sync poll-floor (it no longer dies on
  day 2 / blocks after a recent sync), pacing itself gently instead.

## [0.5.0] — 2026-06-12

### Added

- **Complete daily ingest (+7 metrics):** stress, SpO2, respiration, sleep-score,
  weight / BMI / body-fat / lean-mass, hydration — 10 → 17 daily metric types.

## [0.4.1] — 2026-06-12

### Security

- **Relocated the biometric trace store out of the workspace git repo** to a
  dedicated `~/broomva-health/` (mode `0700`), a sibling of the Obsidian vault.
  `doctor` warns + prints a migration command if data is found in the old
  in-repo location.

## [0.4.0] — 2026-06-12

### Added

- **In-house native Garmin backend (`native`, default)** — calls Garmin's
  `connectapi` directly through `garth`, riding an existing OAuth token (no
  fresh-login Cloudflare wall). Owns aggregation, mapping, and token lifecycle;
  `health auth import` bootstraps from an existing garth token.

## [0.3.0] — 2026-06-12

### Added

- **`GarminCliTraceSource` (`cli` backend)** — delegates to the maintained
  `eddmann/garmin-connect` CLI as a backend option, with a shared context mapper.
- Backend selection via `[garmin] backend` config (`native` | `cli` | `library`).

## [0.2.3] — earlier

### Added

- Initial skill: hexagonal architecture (domain → ports → application → adapters
  → CLI), Pydantic v2 domain models + `MetricCode` registry, SQLite trace
  repository with migrations, token-bucket rate limiter, filesystem token store,
  `sync` / `backfill` / `status` / `doctor` / `context` commands, Obsidian
  daily-note projection, and the synthesis modules (HRV-CV, CTL/ATL/TSB,
  VO2max arc, recovery).

[Unreleased]: https://github.com/broomva/skills/compare/health-v0.12.0...HEAD
[0.12.0]: https://github.com/broomva/skills/releases/tag/health-v0.12.0
[0.11.0]: https://github.com/broomva/skills/releases/tag/health-v0.11.0
[0.10.1]: https://github.com/broomva/skills/releases/tag/health-v0.10.1
[0.10.0]: https://github.com/broomva/skills/releases/tag/health-v0.10.0
[0.9.0]: https://github.com/broomva/skills/releases/tag/health-v0.9.0
[0.8.0]: https://github.com/broomva/skills/releases/tag/health-v0.8.0
[0.7.0]: https://github.com/broomva/skills/releases/tag/health-v0.7.0
[0.6.0]: https://github.com/broomva/skills/releases/tag/health-v0.6.0
[0.5.0]: https://github.com/broomva/skills/releases/tag/health-v0.5.0
[0.4.1]: https://github.com/broomva/skills/releases/tag/health-v0.4.1
[0.4.0]: https://github.com/broomva/skills/releases/tag/health-v0.4.0
[0.3.0]: https://github.com/broomva/skills/releases/tag/health-v0.3.0
