---
name: design-engineering
description: >
  Design and implement interfaces with a clear visual direction, accessible
  interactions, and a portable DESIGN.md. Use when creating or reviewing
  product UI, translating between Pencil, Figma, Stitch, and code, or checking
  whether agent-generated work follows an existing design system. Common tasks
  include design tokens, visual design review, and improving UI quality. Start with
  the user's task and the project's identity, then verify decisions in the
  rendered interface.
version: 1.0.1
category: design
tags:
  - design-engineering
  - design-system
  - pencil
  - figma
  - stitch
  - design-md
  - accessibility
  - visual-validation
  - design-tokens
license: MIT
metadata:
  author: "Broomva <carlosdavidescobar@gmail.com>"
  homepage: "https://github.com/broomva/skills/tree/main/skills/design/design-engineering"
  repository: "https://github.com/broomva/skills"
---

# Design Engineering

Carry the project's design decisions from the brief to the interface. The goal
is a usable, recognizable experience that fits the product and holds up when
someone actually interacts with it.

## 1. Understand the work

- Read the existing `DESIGN.md`, token source, relevant components, and product
  brief. Inspect the actual screen or supplied references.
- Identify the user, the task, the key decision or action, and the content and
  failure states that affect it. State uncertain assumptions.
- For a reference, identify which qualities the user wants to carry over.
  Separate observed facts such as a measured type scale from interpretations
  such as a calm atmosphere. Use [design-distill](https://github.com/broomva/skills/tree/main/skills/design/design-distill)
  for a fuller reference-to-system workflow.
- Choose a direction that fits the product. Start with hierarchy, readable
  typography, useful spacing, and clear affordances. Add materials or motion
  when they support the task or the agreed atmosphere. Preserve an established
  brand and platform conventions.

## 2. Record decisions where they belong

Use the project's `DESIGN.md` as the design brief when it exists. For a
reusable system, record the design intent, token roles and source, typography,
layout behavior, interaction states, and motion preferences there. Keep the
implemented values in the project's authoritative token or component source
and reconcile intentional changes across both. For a small edit, use the
existing documentation unless a new decision needs to be recorded.

Keep the project's file format. If a tool requires a specific exchange
format, check the current specification. See the
[DESIGN.md guide](references/design-md-spec.md) for a template and examples.

## 3. Use the shortest useful path to a render

| Need | Path |
| --- | --- |
| Explore a new direction | Compare two or three treatments in the available canvas or browser, using the same content and task. Stitch is an option. |
| Work from a Pencil file | Read the editor state and relevant nodes, reuse the file's variables, and capture the frame after editing. Check layout and clipping. |
| Implement a Figma design | Read the target node's design context, variables, and screenshot. Map the design onto existing components and assets. |
| Change an existing interface | Edit the existing component and token sources, then render the affected route, state, and viewport. |

Pencil, Figma, and Stitch are optional surfaces. Read the installed tool
schemas before calling them, especially for write access. If a connector is
unavailable, work from the supplied export, screenshot, or code and state what
could be checked. Tool-specific instructions are in
[Pencil](references/pencil-mcp-reference.md),
[Figma](references/figma-mcp-reference.md), and
[Stitch](references/stitch-integration.md).

## 4. Design the states and verify their behavior

- Use real or representative content. Check reading order, label clarity,
  focus, and feedback. Exercise the primary task and the relevant loading,
  empty, error, and success states.
- Check layout at representative widths and where content or labels may wrap.
  Review each supported theme. Compare the rendered result with the intended
  hierarchy and states.
- Check [WCAG 2.2 AA](https://www.w3.org/TR/WCAG22/) for web work. Validate
  contrast against rendered backgrounds, keyboard access, visible and
  unobscured focus, reflow, and usable pointer targets. Preserve meaning when
  motion or effects are reduced.
- Turn repeatable drift into a narrowly scoped check where it helps. A
  required material token, an accessible name, or a missing state can be
  tested. Demonstrate that the check sees the intended elements and fails for
  a known bad case. Inspect the actual render for composition, typography,
  visual continuity, and feel.
- Report the screens, themes, and interactions actually checked, with a
  capture or test result when available. Report any unavailable check.

Use the [design principles](references/premium-design-principles.md),
[accessibility checks](references/accessibility-enforcement.md), and
[visual validation workflow](references/visual-validation.md) for details.
For a codebase-wide audit of repeated UI defaults and missing product states,
use [Unslop](https://github.com/broomva/skills/tree/main/skills/design/unslop).
