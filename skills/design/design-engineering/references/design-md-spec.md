# DESIGN.md guide

A `DESIGN.md` records decisions someone needs in order to design or modify an
interface. Keep it close to the source and describe where to find the
authoritative tokens and components. Keep an existing project's conventions.
If exchanging files with a tool that expects a formal schema, check the
[Google Labs DESIGN.md draft specification](https://github.com/google-labs-code/design.md)
and validate the export against the version that tool accepts.

## A useful project brief

Start with the smallest useful set of sections:

- **Intent and visual direction.** Who is using the product, what do they need
  to do, and which qualities should recur? Say what the direction means on a
  real screen.
- **Color and semantic roles.** Describe the purpose of key tokens, where the
  values live, and any mode-specific behavior or exceptions.
- **Typography and layout.** Document roles, readable line lengths, hierarchy,
  spacing, and the conditions that change layout behavior.
- **Components and interaction.** Link the source components. Describe their
  use and states, including focus, errors, and disabled behavior.
- **Motion and verification.** Describe the motion that serves the experience,
  the reduced treatment, and representative screens or tests.

## Example

> Reserve the accent for primary actions, links, and keyboard focus. Use the
> semantic tokens in `tokens.css` and the existing `Button` component. At
> narrow widths, keep the primary action visible and let supporting actions
> wrap. For the review, render the form with a long label and an error and
> check keyboard focus in each supported theme.

When distilling an outside reference, distinguish measured values from
interpretations and from newly chosen project tokens. When a design changes,
update the source of truth first and reconcile its consumers. The prose
explains the purpose and exceptions. The token or component source owns the
implemented values.
