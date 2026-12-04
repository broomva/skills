---
name: design-distill
category: design
description: >
  Distill a visual style from reference sites/products the user likes, then
  articulate it into a validated, dual-mode design system and a ready-to-run
  Claude Design ("Create Design System") handoff. Crystallized from the
  agents-dashboard run (checkit on handrovermeulen/Obsidian-Dashboard →
  moodboard → dual-mode tokens → Claude Design brief). It is a COMPOSITION
  skill — it fires existing tools (agent-browser capture, the Obsidian-Dashboard
  moodboard method, P18 format discipline, P11 dogfood validation,
  arcan-glass / ui-ux-pro-max) in sequence; it does not reimplement them.
  Core principle: MEASURED, NOT INFERRED — the palette and type come from
  computed styles extracted via headless browser, never from the model
  guessing at a screenshot. USE WHEN: distill a style, capture references,
  build a moodboard, "I like the look of X / use these as references",
  extract a palette from a site, design tokens from screenshots, create a
  design system from references, dual-mode (dark+light) design system, make a
  Claude Design brief / "run this through Claude Design". NOT FOR: implementing
  a UI from an existing design system (use design-engineering / impeccable /
  ui-ux-pro-max), brand-facing Broomva styling (use arcan-glass), neutral
  artifact research with no design intent (use checkit), or primitive promotion
  (that's a bstack-engine act). Triggers on the phrases above + /design-distill.
license: MIT
metadata:
  author: "Broomva <carlosdavidescobar@gmail.com>"
  homepage: "https://github.com/broomva/skills/tree/main/skills/design/design-distill"
  repository: "https://github.com/broomva/skills"
  credits: "Moodboard method from handrovermeulen/Obsidian-Dashboard, https://github.com/handrovermeulen/Obsidian-Dashboard"
---

# design-distill — references → design system → Claude Design

Turn "I like the look of these sites" into a **measured**, dual-mode design
system plus a **diff-ready Claude Design brief**. Keep reference measurements,
visual interpretations, and proposed project tokens identifiable in the handoff.

## The one rule

> **Measure what the reference exposes.** For a live reference, use
> `getComputedStyle` to record the returned palette and typography values.
> For an image-only reference, describe visible composition and atmosphere
> and label missing CSS or font data. Identify newly proposed project values
> as design decisions.

Corollary (no-ask-back, inherited from checkit): when the user shares references
with a terse directive ("use these", "a mix of those two"), infer the design
intent, state it in one line, and proceed. Surface costly/irreversible forks
(hero device, accent hue, scaffold target) as **ranked next steps with a
recommended default** — proceed on the default for reversible token-level work.

## Pipeline (what `/design-distill <refs>` does)

1. **Ingest + declare intent** — one line: *"Distilling <refs> into a
   <dark|light|dual>-mode design system for <product>."* Name the originating
   method if there is one (e.g. the Obsidian-Dashboard moodboard step).

2. **Capture + MEASURE** (agent-browser) — for each reference, in each available
   mode: screenshot + `eval` a computed-style extractor (bg/surface/text/muted/
   border, button + link colours, h1 font/size/weight, body font). Handle the
   three site classes (see `references/capture-recipe.md`):
   - respects `set media` → capture dark + light directly;
   - manual toggle (ignores media) → click the theme button, re-measure;
   - single-mode (pins theme) → record as a one-mode anchor, don't fake the other.
   **View the screenshots** to catalogue imagery, layout, and hierarchy. Inspect a
   live interaction or recording for motion. If a reference is image-only or
   inaccessible, describe the visible qualities and label the missing measurements.

3. **Distill** — synthesize the references: find the **shared DNA** and the
   **productive tension** (the axis the user must decide on). Produce the
   moodboard files per the Obsidian-Dashboard method — `Moodboard.md` (per-ref
   catalogue, measured values, confidence tags), `Design-Brief.md`, `Fonts.md`
   (observed faces + self-hostable substitutions). Markdown (P18 substrate).

4. **Articulate dual-mode** (if asked) — build a coherent project palette
   with semantic roles and light and dark variants where requested. Pick anchors honestly
   (e.g. warm-dark from ref A, warm-light from ref B; reject a ref's own
   off-direction mode). State the mix in one line.

5. **Generate the design system** in the target stack. Keep the semantic tokens,
   component roles, and a running specimen as deliverables. Use `colors_and_type.css`
   and `theme.css` with `@theme inline` when the project uses Tailwind v4. Add shadcn
   stubs or an Arcan Glass treatment when they fit the project. Keep source assets
   attributed and translate the reference into a direction suited to the new product.

6. **Validate by interacting** (P11) — render the specimen via agent-browser. Inspect
   every supported mode over representative surfaces and check the toggle where
   present. Check contrast, keyboard focus, and layout with real or representative
   content. Save the screen evidence and console results.

7. **Claude Design handoff** — emit the **upload manifest** (curated,
   non-redundant reference images + the 3 moodboard `.md`) and a **self-contained
   paste-ready prompt** (`templates/claude-design-prompt.template.md`) that
   instructs Claude Design to *refine, not diverge* — so its output is a clean
   **diff** against the in-stack version, not a competing direction. Give
   absolute paths; offer a one-drag zip.

8. **Document proactively** (P6) — file/refresh the entity for any reusable
   insight; if the flow recurs, add/update the bstack-engine candidate-ledger
   row. Never ask permission — file, then report.

## Composition map

| Step | Composes |
|---|---|
| Ingest + intent | **checkit** (no-ask-back artifact intake, P17) |
| Capture + measure | **agent-browser** (`set media`, `eval` computed styles, `screenshot`) — recipe in `references/capture-recipe.md` |
| Distill → moodboard | Obsidian-Dashboard **moodboard method** (`handrovermeulen/Obsidian-Dashboard`) |
| Dual-mode tokens | `[[obsidian-as-middle-layer]]` sibling design work; semantic-token discipline |
| Generate system | **arcan-glass** / **ui-ux-pro-max** (Tailwind v4 + shadcn), P18 (md substrate + HTML specimen) |
| Validate | **P11** dogfood (agent-browser render in both modes) |
| Claude Design handoff | this skill's prompt template; P18 Audience |
| Document | **P6** Bookkeeping + `[[measured-style-capture]]` |

## Worked example

Suppose the brief asks for a quiet research tool with the reading rhythm of a
reference publication. Capture its heading and body measures, then note the
spacing and alignment that create the rhythm. Define new semantic roles for
the tool’s evidence cards and selection states. Verify those choices in the
specimen with long source titles, visible focus, and each supported mode.
Use the [capture recipe](references/capture-recipe.md) and
[handoff template](templates/claude-design-prompt.template.md) to reproduce the flow.

## Anti-rationalization

| Excuse | Reality |
|---|---|
| "I can read the palette off the screenshot." | No. The model approximates colour; CSS is exact. Measure with `getComputedStyle` or it's invented. |
| "`set media light` didn't change it — guess the light mode." | The site pins its theme or uses a manual toggle. Click the toggle, or record it as a single-mode anchor. Never fabricate the missing mode. |
| "A markdown spec is enough." | The specimen must RENDER. Render and inspect each supported mode (P11). |
| "Just give them the in-stack system, skip Claude Design." | If the user asked to run Claude Design, produce the manifest + diff-ready prompt. Don't substitute your output for the tool they chose. |
| "Ask which accent / hero they want." | Recommend a default, proceed on it (token-level = reversible), surface alternatives as ranked next steps. |
| "Should I file a KG entry?" | Never ask (P6). File the insight, report after. |

## Scope

- **In scope**: any "I like the look of X → give me a design system" request;
  reference-driven moodboards; dual-mode token systems; Claude Design briefs.
- **Out of scope**: building the actual app from the system (hand off to
  [design-engineering](https://github.com/broomva/skills/tree/main/skills/design/design-engineering)); brand-facing arcan-glass work;
  neutral research (checkit).

## Validation (skill self-test)

A `/design-distill` run is complete iff: inferred-intent line stated, no
bounce-back on reversible steps · observed palette/type values have
capture provenance or an explicit measurement gap · moodboard `.md` produced with confidence
tags · dual-mode tokens with semantic names (if dual-mode asked) · specimen
rendered and inspected in all supported modes (P11) · Claude
Design manifest + diff-ready prompt emitted with absolute paths · ≥1 insight
filed proactively (P6).

## References

- `references/capture-recipe.md` — the agent-browser measured-capture recipe
  (the load-bearing, reusable mechanism: dual-mode capture + the three site
  classes + the computed-style extractor + dogfood validation).
- `templates/claude-design-prompt.template.md` — parameterized Claude Design
  "Create Design System" prompt (refine-not-diverge).
- `research/entities/pattern/measured-style-capture.md` — the core insight.
- `research/entities/pattern/obsidian-as-middle-layer.md` — origin artifact.
- `research/entities/pattern/bstack-engine.md` — crystallization candidate row.
