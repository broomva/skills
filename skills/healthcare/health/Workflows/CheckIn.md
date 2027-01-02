# CheckIn: the holistic daily check-in

**When invoked:** a scheduled daily check-in, or the user says "check-in", "how am I
doing", "journal", "log my day". Health is holistic: **physical, mental and spiritual**
(spiritual in the non-religious sense: meaning, connection, presence).

## Why it exists

The trace store measures the body. It cannot see mood, stress, craving, meaning or
connection, and [Coaching](Coaching.md) names that "subjective state" gap as the main
reason v1 gives no prescriptions. The check-in fills it with a few seconds of the user's
own words a day, stored next to the watch data so the two can be read together.

| Dimension | Covers | Source |
|---|---|---|
| **Physical** | sleep, energy, movement, appetite, symptoms, substances | trace store + check-in |
| **Mental** | mood, stress or anxiety, focus, cravings | check-in |
| **Spiritual** | meaning and purpose, real connection with people, presence or reflection, gratitude, nature | check-in |

## Protocol

0. **Safety before anything.** Check the user's message, and every answer at every step,
   against the [safety triggers](#safety-lines-not-coaching). That table is the only list of
   triggers, and its *Action* column decides what happens next: **stop** or **say first, then
   continue**.
1. **Snapshot.** `health status`; if the store is stale, sync. Read last night's sleep
   (`health raw --endpoint sleep` for the night) and the last 7 journal entries.
2. **Ask, don't interrogate.** One structured question call (AskUserQuestion in Claude Code),
   four questions, each with 3–4 options plus free text. Keep the wording warm and short:
   - Body: "How did your body feel today?" (Strong · Okay · Tired or heavy · Unwell)
   - Mind: "How was your mind today?" (Calm, clear · Okay · Stressed or anxious · Low or flat)
   - Spirit: "Did today feel connected to what matters to you?" (Yes · Partly · Disconnected · Hard to say)
   - One user-defined item the user is tracking (a habit, a symptom, anything they name). It is
     optional: with none defined, ask three questions. At the first check-in, offer to
     define one: its name, the question, 3–4 options and their scores. Store that in the
     brief; from then on it is asked like the others.
   Then one optional follow-up: "What did you do for yourself today?" (multi-select:
   moved · time outside · time with someone · reflection), a free-text note, and
   "Any intention for tomorrow?". Its options are up to three intentions the user has set
   before, in their own words, plus a free-text answer. The agent never invents one.
3. **Record** the answers with `health checkin record` (see *Storage*). The label goes in verbatim, and so
   does any free-text answer. The score comes from this table and nowhere else, so trends stay
   comparable week to week:

   | Dimension | Labels → score |
   |---|---|
   | Body | Strong 8 · Okay 5 · Tired or heavy 3 · Unwell 1 |
   | Mind | Calm, clear 8 · Okay 5 · Stressed or anxious 3 · Low or flat 2 |
   | Spirit | Yes 8 · Partly 5 · Disconnected 2 · Hard to say: no score |

   A free-text answer has no score: never guess one. A user-defined item is scored only on
   a scale the user set when they defined it, and that scale is stored in the brief.
4. **Reflect in 4–6 lines.** Use one line per dimension. Where enough measured data exists,
   tie it to a number or trend from the user's own data or baseline. Otherwise reflect
   qualitatively from what the user said, without guessing a score or trend. End with the
   intention the user chose, if any. Observations, not instructions: the v1
   boundary in [Coaching](Coaching.md) holds, so the agent does not prescribe. No lecturing.
   A lapse or a bad day logged honestly gets thanks, then curiosity about what led to it.
5. **Weekly** (one fixed day): a short table of the week per dimension, what improved, what
   slipped, and the user's intention for the week.
6. **If the user doesn't answer,** record nothing and don't nag. Offer a late entry for that
   date at the next check-in.

## Safety lines (not coaching)

The check-in reflects. It does not diagnose or prescribe, but it never stays quiet about risk.
This table is the single source of safety triggers; step 0 and every later step defer to it.
Whatever the action, the line is said plainly and **first**, before any other reply.

| Trigger | Action | What to say |
|---|---|---|
| Thoughts of self-harm, or danger right now | stop | The local emergency number now (for example 911 or 112). Then a crisis line for the user's country: one the user has recorded, or a directory such as findahelpline.com if the location is unknown. |
| Hopelessness about living, or not wanting to be here | stop | Talk to a doctor or a trusted person today, plus the same crisis-line route. |
| Hopelessness about something specific (work, a relationship), with no sign of danger | say first, then continue | Name it gently and ask one question: "Is it more than that, about everything, or about yourself?" A yes moves to the row above. |
| Chest pain, fainting, or palpitations with dizziness, happening now | stop | Emergency services now. |
| Mind "Low or flat", or a `safety_stop`, on 3 or more of the last 5 days (journal plus today) | say first, then continue | Low for several days now. A doctor or a trusted person this week is worth it, plus the crisis-line route. |
| Chest pain, fainting or palpitations that have passed, or a fever lasting more than two days | say first, then continue | A clinician the same day (for the fever, soon). The check-in goes on, and the symptom is recorded under `symptoms` in the user's words. |

**stop** means nothing else that turn: no snapshot, no sync, no questions, no storage beyond
one marker, `{"safety_stop": true}` on stdin to `health checkin record`, with no words, so the low-days row
above can count that day. Answers already recorded earlier that day are kept, never erased. Resume another time, only if the user wants to. **say first, then
continue** means the check-in goes on after the line.

## Storage

`health checkin` is the **only writer** of the journal. Agents never edit the file by hand,
so the rules below hold whoever runs the check-in. They live in code
(`adapters/repositories/journal.py`) and are tested (`tests/unit/adapters/test_journal.py`).

`health checkin record` reads one JSON object from stdin. For a late entry, add
`--date YYYY-MM-DD` to the command. Supply the object through a private stdin channel
separate from the shell command. Never put answers in command arguments, a shell
pipeline literal or a heredoc. Example stdin payload:

```json
{"body": "Okay", "body_score": 5, "mind": "Calm, clear", "mind_score": 8}
```

`record` confirms the date and success without echoing answers. Read recent
entries with `health checkin show --days 7` when the workflow needs them.

- **Path:** `journal.jsonl` in the skill's data directory (`$BROOMVA_HEALTH_DATA_DIR`, default
  `~/broomva-health/`, 0700, outside every repo; see
  [References/privacy-architecture.md](../References/privacy-architecture.md)). The file is
  0600. Before writing, the command checks the resolved directory, including
  `$BROOMVA_HEALTH_DATA_DIR`, `--journal` or `$BROOMVA_HEALTH_JOURNAL` overrides. The
  directory must be owner-only and outside Git work trees and known cloud-synced folders.
  Sync-root markers are checked on ancestors and external volumes. Markers in HOME
  itself can be client configuration, so only that directory is exempt from marker checks.
  If no safe location is available, the command refuses the write.
- **One object per date, one line each.** Recording merges into that date's object: new keys
  win and earlier answers stay. When an answer changes without a replacement score, its
  previous score is cleared. Every write takes an exclusive lock (10 s at most), rewrites
  the file through a temp file with fsync and an atomic replace, and keeps any line that
  does not parse, verbatim, in place. If the lock times out (exit 3) or the write fails,
  nothing is written. The agent reports the failure without repeating answers. If private
  stdin is unavailable, report that the answers could not be recorded.
- Values: answers are stored verbatim as JSON strings. `*_score` keys take JSON numbers
  from 0 to 10, `safety_stop` can only be `true`, and `estimated` takes a JSON boolean
  (`true` marks an imputed catch-up entry; `health checkin show --live-only` filters those
  out for baselines and correlations). Extra keys for
  whatever the user tracks (for example `symptoms`, or a named habit) are allowed; readers
  ignore keys they don't know. `safety_stop: true` marks a day the safety table stopped.

A stored line:

```json
{"date": "2026-01-15", "at": "21:04", "body": "Okay", "body_score": 5, "mind": "Calm, clear", "mind_score": 8, "spirit": "Partly", "spirit_score": 5, "practices": "moved, outside", "note": "long day, good walk at sunset"}
```

## Running it as an agentic loop

A long-lived agent thread with a daily scheduled prompt works better than a desktop
notification: the agent asks, records and reflects in one place, and keeps its own brief
(protocol, baselines, current context) in a private file it re-reads after every context
compaction. The brief lives next to the journal, as `checkin-brief.md` in the data
directory, with the same rules: 0600, outside every repo and every cloud-synced folder. The
scheduled prompt should only say "read the brief and run the check-in", so no personal
detail sits in the scheduler.

## Keeping the ritual sustainable (anti-dredge)

Daily rituals fail most often from repetition fatigue, not lack of intent:

- **Rotate the reflection prompt.** Instead of asking the same static "Anything else?" every
  night, pick one short context-aware prompt (after a workout: legs and fueling; after short
  sleep: what drained or helped; when watch recovery looks green: whether felt energy actually
  matched it; otherwise rotate a fresh reflection question), always with a one-tap skip.
- **Keep sync non-blocking when sleep is already in.** Only pause for a manual watch sync if
  last night's sleep is missing; partial daytime readings refresh automatically on the next run.
- **Avoid backlog guilt without fabricating answers.** Never infer, impute, or invent
  subjective answers or safety triggers for missed days—the verbatim-answer and fixed-score
  rules in step 3 always hold. When several days were missed, offer a low-friction catch-up
  (log yesterday live; leave earlier days blank, or if the user explicitly gives a rough
  recalled answer in their own words, tag that entry `{"estimated": true}`). Use
  `health checkin show --live-only` to separate rough catch-up entries from same-day check-ins
  (safety-stop markers are always retained).
- **Check watch-vs-felt gaps.** Optical wrist sensors routinely under-count aquatic,
  breath-hold, and strength strain and cannot see emotional or spiritual load. When watch
  recovery looks high alongside low felt energy or meaning, name the mismatch plainly.

## Example reply

```
Body 5: tired, matches a short night (6.4 h, HRV 47 vs your 50 baseline).
Mind 8: calm despite that.
Spirit 5: partly connected; the walk counted.
Your intention for tomorrow: same wake time, outside before screens.
```
