# checkit — the portable contract

This is the self-contained behavior reference for the `checkit` skill. In a
**bstack workspace** the in-workspace version is the `roles/checkit.md`
role/x lens; this file is the portable copy bundled with the skill so the full
contract travels to any agent environment installed from skills.sh.

## The no-ask-back contract (the defining invariant)

> An under-specified artifact-pointer **never returns a clarifying question for
> read/research steps**. It returns an inferred-intent statement + a
> contextualized research & knowledge integration + ranked next steps. Costly or
> irreversible steps are bounded by the carve-out below — they are *surfaced as
> next steps*, not executed on a guess.

### How intent is inferred *instead of* asked

1. **Who** is asking — load whatever persona/identity context exists. For a
   focused builder/researcher, the default reading of "check this out" is
   *"does this change how WE build, and should we adopt / reject / file it?"* —
   not a neutral book report.
2. **What** is active — current branch, open PRs, recent work, the last few
   conversation arcs. The artifact is almost always relevant to something in
   flight; find the link.
3. **What's already known** — search existing notes / knowledge first. The
   artifact usually confirms, contradicts, or extends something you already have.
4. **What kind** of artifact — drives the dominant intent (taxonomy below).

### Carve-outs (the only escapes from "just proceed")

- **Costly / irreversible** — proceeding-without-asking covers only *reversible,
  low-cost* steps. Before an expensive multi-agent deep-research fan-out, a
  mutation to an existing note on an inferred contradiction, or filing a ticket:
  do the cheap reversible version first; surface the expensive/destructive option
  as a ranked next step. You still never *ask* — you *defer to a next step*.
- **Irreducible fork** — two readings, materially different deliverables, neither
  favoured by the frame: state both in one line, pick the higher-probability one,
  proceed. Never block.

## Artifact-gate (classify before running the pipeline)

1. **Artifact present** (URL / repo / paper / file / @-mention / image / pasted
   doc) → run the full ingest pipeline using the taxonomy below.
2. **No artifact, but a research-topic** ("research about X", "best practices for
   Y") → run the same pipeline with the topic as the subject.
3. **Neither** (a stray pointer phrase with no artifact and no topic, or an
   off-topic match) → this is not checkit; answer normally. This is the guard
   against spurious activation.

## Intent-inference taxonomy (artifact type → default intent)

| Artifact | Default inferred intent (state it, then do it) |
|---|---|
| **GitHub repo** | Evaluate-against-our-stack: extract mechanism → map to what we build → **build-vs-reuse** decision → file the comparison. |
| **arXiv / research paper** | Extract the load-bearing mechanism + result → map to our design → does it change a decision? → file with HIGH/MED/LOW-tagged claims. |
| **Competitor / product / startup** | Competitive + differentiation analysis: what they do, what we'd adopt, where our edge is → file with a "bearing on our work" note. |
| **Blog post / article / thread** | Extract the insight → is it actionable for us → connect to existing knowledge → a synthesis note if it combines with ≥2 prior notes. **For a social thread / image post (X, Reddit, HN, public LinkedIn, App Store, IG photo, FB):** prefer `rsrc` (`research-sources`, when on `PATH`) as the zero-login Tier-1 direct-lookup fast-path (see §Direct social lookup fast-path below) and **pull the pixels too** — a markdown extractor drops the images. Recipe: `research/entities/pattern/full-fidelity-content-ingest.md`. |
| **Image / screenshot / diagram** | Identify what it is → relevance → if it encodes a decision/architecture, transcribe into text (don't leave knowledge trapped in a PNG). |
| **Video / reel / short / TikTok** | Follow the [video modes](#video-modes). Default to `video=auto` for native inspection where supported. Honor `video=portable` throughout, including embedded media. Report which channels you inspected. |
| **File in our repo / @-mention** | Review current state → trace dependencies → what's the next step → tie to a task. |
| **Bare topic string** | Prospective scoped research: triangulate ≥2 sources → landscape / best-practices map → file + suggest the decision it informs. |

When the artifact doesn't fit a row, default to the **GitHub-repo shape**
(evaluate-against-our-stack) — the highest-probability intent for a builder.

## Video modes

For uploads, files, links and embedded clips, apply this selection **before**
step 3 of [SKILL.md](../SKILL.md). Its video recipe supplies local acquisition
and fallback. A successful native read can finish the inspection on its own.
Treat its Antigravity offload as optional, only in auto mode with explicit
authorization, even for long clips and high-confidence claims.

Choose a mode for this request, including any follow-up windows. Accept
`/checkit video=portable <source>` or the equivalent in plain language.
These are skill options, never flags for the Python script.

- **`video=auto` (default)** uses the active host's video reader for the
  channels the model can consume. Fill gaps with the portable workflow
  below. Check live tools and returned media even on GPT-6.3 Astra.
- **`video=portable`** skips native readers and provider offloads, including
  Antigravity. Use the local workflow in step 3 of SKILL.md, even when Astra is available.

**Native inspection (auto).** Use an existing authorized attachment or
local file. In Codex, pass an upload's exact `sediment://` pointer to
`video_view`. For a local file, call `get_metadata(path)` once and reuse
its `source_ref`. In a host exposing OpenAI's [video_read](https://developers.openai.com/api/docs/guides/tools-video-understanding),
use that tool's own schema. Keep frames in the video reader so Astra
can encode them together. Do not open a separate paid API session,
upload private media elsewhere or switch providers to enable this path.

For a web URL, use the acquisition command in step 3 with `--keep-video`
when a local reader or a second pass is useful. Reuse the successful
manifest's `video_path` and transcript. Never pass a page URL as a file
reference. If the reader cannot open the file, use the same manifest.

Inspect the requested interval first. For long clips, locate candidate
windows with a transcript, scene sheet or sparse overview. Request
frames and audio together when supported and relevant. In `video_view`
use seconds (`start`, exclusive `end`), `fps` and `modalities`. Follow
`next_cursor` with unchanged settings for remaining pages in scope.
Re-read only ambiguous moments at higher fps or resolution. Check
actual timestamps before claiming event order or audiovisual sync.

**Check the returned channels.** Keep usable evidence if a read fails
partway. Metadata, a successful call or a WAV path alone proves no
observation. Skip further extraction when the question is resolved.

| Available evidence | How to complete the read |
| --- | --- |
| Frames only | Use captions or local ASR for speech. Leave tone and sound effects unverified. |
| Audio only | Use the portable sheet and zoom if the model accepts images. Otherwise leave visual claims open. |
| No reader, unsupported file or failed read | Run portable on the accessible source. If an upload has no local copy, use authorized materialization when available. |
| Text-only model | Read the transcript and manifest. Skip image reads. Report any missing speech or visual evidence. |

Distinguish a confirmed absent audio track from an unread one. If no
usable source remains, name the missing input. Report the route used,
relevant windows, channels actually inspected and any gaps. Apply the
same evidence rules in portable mode.

For portable analysis, `VIDEO_URL` may also be a local file path. Read any
available transcript even without vision. Check transcript attempt status
and degradations before inferring silence. For a local zoom, pass the actual
`manifest.video_path` as the quoted source argument in place of the example
`$DIR/video.mp4`. Keep source paths and queries in harness-exported variables.
Use the authorized local acquisition path for gated links and keep cookies local.

## Proportionality: depth follows stakes (BRO-2844)

Size a /checkit to what rides on it, before the first tool call:

- **Light path, the default.** Use it for a social post, reel, thread or link nobody has made a decision on. Read the primary source, write the S/D/P entity, and keep a small evidence folder of declarative files only: captured sources, a `SHA256SUMS`, and any transcript, frames and manifest produced by `video_ingest.py`. For native reads, record the inspected intervals, channels and observations without saving private file handles. Write no checker script, no mutation tests and no extra capture tooling. Anything in the PR that is not a declarative file in the knowledge locations moves it to P20's code tier and its full panel: a script, but also an `.html` page or the `video.mp4` that `--keep-video` leaves. Save pages as `.md` or `.pdf` and drop the kept video. Otherwise the PR is knowledge-only, and P20 runs one claims review, cross-vendor when codex is available (`cross-review` §Stakes tiers lists the file types). Target: one session hour and one review round.
- **Heavy path.** Use it only when the finding feeds a spec, a plan, a public claim or a decision someone is about to take. Say so in the ticket, and run P20 as `cross-review pre-push --strata=A`: the claims rubric stays, and its reviewer must be cross-vendor. Verification scripts are allowed then, but every script is review surface and moves the PR to the code tier, whose rubric does not ask about claims. Add one only when a claim needs it, and then also hand one stratum `cross-review/references/claims-rubric.md` for the page.

If review findings start landing on your scaffolding rather than on your claims, delete the scaffolding. Hardening it is the failure mode: BRO-2829 spent about 3.3M tokens, 14 review subagents and 3 hours on a Low-priority reel whose finding was known 8 minutes in.

### A subagent must earn its context window (BRO-3473)

Before spawning a subagent, name the condition it meets. If it meets none, do the
work inline in the main loop. An Antigravity offload (`video_agy.py`) counts as a
subagent; it meets condition 1.

1. **Bulk reading with a compact result.** The work would read far more than the
   main loop needs afterwards (a large repo tree, a long video, a long transcript),
   or the main context is measurably degrading. The subagent hands back only the
   result.
2. **Parallel disjoint work.** Independent sources are read side by side in contexts
   that are thrown away afterwards.
3. **Black-box verification.** One independent claims review, cross-vendor where
   available, when the chosen proportionality path calls for it. This condition
   allows that review; it never replaces a review configuration P20 requires.

Split by context, never by pipeline step or problem type. A subagent per step
re-sends the same artifact through lossy handoffs, which is slower and loses detail.
Agreement between same-model subagents widens coverage but does not add confidence.
Write each spawn's condition in the response, and put the subagent count in the
final report.

Provenance: Anthropic, "When to fold subagents into your main agent loop"
(2026-10-22), gives three reasons to keep a subagent: measured context-bloat
degradation (condition 1), parallel work in discardable contexts (condition 2), and
tool-selection trouble or conflicting system-prompt instructions. The last is outside
this rule, which governs how /checkit splits its own work, so it is not listed. Condition 3 is a /checkit
adaptation. The article names black-box verification as a good place to split work,
and its `single-agent-loop-kit` README counts independent verification and "work that
reads far more than the main agent needs afterwards" as reasons to keep one. In a
bstack workspace see `research/entities/pattern/subagent-must-earn-its-context.md`.

### Direct social lookup fast-path (`rsrc`)

When `rsrc` (`SamuelZ12/research-sources`) is installed on `PATH`, use it as the
**zero-login Tier-1 direct-lookup fast-path** before spinning up a browser:

- **X:** `rsrc x read|replies <id|status-url|handle-article-url>` (never
  `/i/article/<id>`, which exits `2`; syndication fallback on `x read` only) and
  `rsrc x thread <id|status-url>` (bare ID or `/status/<id>` only). Inspect
  **`raw.media`**, **`raw.article.images`**, and **`raw.quoted.media`** — pass
  videos through the selected video mode and download images to `Read` so pixels
  enter vision. Fall back to `agent-browser` / `interceptor` if FxTwitter leaves
  unresolved article placeholders such as `[image]` in `text`, or when a
  signed-in session or full-page visual capture is needed.
- **Reddit / HN / YouTube / LinkedIn / App Store:** `rsrc reddit read --backend
  arctic-shift <url>` (fall back to `interceptor` / `agent-browser` for live
  search or brand-new posts), `rsrc hn|youtube|appstore search|read`, and
  `rsrc linkedin read <url>` (read-only).
- **Partial-status checks on `ok: true` paths:** Inspect `meta.sources` on mixed
  `rsrc check` runs (all-fail exits non-zero with top-level `error`),
  `meta.truncated` on commands with `--max-requests` (`x search`, `x timeline`,
  `appstore read` — a capped `appstore read` exits `0` with partial reviews and
  no `warning` when ≥1 review is returned, or `1` with no reviews), and
  `raw.transcript.status` on `rsrc youtube read` (exits `0` / `ok: true` with
  `incomplete_metadata` on qualifying `yt-dlp` metadata-run warnings, excluding
  unknown-codec and caption-fetch warnings; upgrade `yt-dlp` or fall back to
  `scripts/video_ingest.py`).

## Procedure

1. **Classify** (artifact-gate) then **infer + declare intent** in one line:
   *"Reading this as: <inferred ask> (artifact type: X; relevant to: <active
   work>)."* Proceed — no question.
2. **Contextualize** — snapshot active work; search existing notes/knowledge for
   the topic. Name what's already known.
3. **Deep research — traverse to the primitives** — right engine per artifact
   type, then **read the primary source verbatim** (a WebFetch/search summary of
   a landing page is *discovery*, not the source): **repo** → walk the full tree
   (`gh api …/git/trees/<ref>?recursive=1` or clone) + read SPEC/README/key
   sources; **docs** → follow the doc tree; **paper** → mechanism-bearing
   sections; **video** → use the selected video mode above and inspect
   unresolved windows more closely; **social thread/image post** → use `rsrc` zero-login
   Tier-1 fast-path when available (§Direct social lookup fast-path) and pull the
   pixels too (full-fidelity-content-ingest), a markdown extractor drops images. **Verify
   every URL.** **Provenance honesty:** a `[HIGH]` tag names
   the artifact actually read; a summary is `[MED]`, labeled — never
   "spec/repo-verified" against a source not opened. **Exhaustion check:** what
   canonical material is still unopened? Scale depth to stakes; never below the
   source's own primitives.
4. **Analyze** — mechanism / claim / result; novel? load-bearing? confirms or
   contradicts existing knowledge? tag HIGH / MED / LOW.
5. **Connect** — ≥1 explicit link to existing knowledge; mutation gated by the
   carve-out.
6. **Document proactively** — file the note / entity / summary; report, don't
   ask. Provenance traces to the artifact.
7. **Next steps** — ranked, tied to active work.
8. **Format** — markdown for knowledge substrate; a richer brief only for a
   human-read decision artifact.

## Common anti-patterns this skill prevents

1. **Bounce-back question** — "what do you want me to do with this?" The single
   worst failure; the whole skill exists to prevent it.
2. **Shallow glance** — a summary with no research, connection, or filing.
3. **Research without integration** — deep research reported but never filed; the
   knowledge stays cold and next session re-solves it.
4. **Re-research of solved problems** — skipping the knowledge-first step.
5. **Hallucinated citations** — citing an unverified URL.
6. **Neutral book report** — ignoring who's asking ("does this change how WE
   build?").
7. **Permission-to-document** — "want me to file this?" Forbidden; file first.
8. **Barreling into a costly/irreversible action on a guess** — running a deep
   fan-out or mutating a note on an inference instead of surfacing it as a next
   step (the carve-out violation).
9. **Landing-page-summary-as-source** — accepting a WebFetch/search summary of an
   artifact's front page as if the primary source were read. The canonical text
   (spec, README, key source files, doc tree, paper sections) must be opened
   verbatim before any `[HIGH]` claim.
10. **False provenance** — tagging a claim `[HIGH — X verified]` against a source
    not actually opened. The confidence tag must name what was read.
11. **Scaffolding as proof** — adding a checker with mutation tests "so the entity is
    airtight" on the light path. Each script becomes review surface and invites its
    own findings; the S/D/P page plus its captured sources is the proof.
12. **Unearned subagent** — spawning a subagent per pipeline step, or to "double
    check" a finding already in hand, when none of the three conditions above holds.
    Each one is a handoff that loses detail and adds a model loop.

## Self-test

A checkit response is well-formed iff:

- [ ] An inferred-intent line appears BEFORE any research, and **no clarifying
      question was asked** for read/research steps (irreducible forks: both
      readings in one line, proceed on the higher-probability one).
- [ ] Any costly/irreversible step was *surfaced as a ranked next step*, not run
      on a guess.
- [ ] Existing knowledge was searched first (what's already known is named).
- [ ] The primary source was traversed to its primitives and read verbatim (repo
      tree walked + spec/README/key files read; doc tree followed; paper sections
      read) — not merely a landing-page/search summary.
- [ ] Every `[HIGH]` tag traces to a verbatim primary-source read; summaries are
      labeled `[MED]`/`[LOW]` as summaries.
- [ ] Deep research ran and every external URL was verified.
- [ ] ≥1 link to existing knowledge was made.
- [ ] ≥1 finding was filed proactively — reported, not asked.
- [ ] A ranked next-steps list ties the finding to active work.
- [ ] Every subagent spawned names the condition that earned its context window
      (bulk reading, parallel disjoint work, black-box verification), and the
      final report states the count. Zero is a valid count.
