# Design principles

## Start with intent and hierarchy

Write down the experience in one sentence. Name the person, what they came
to do, and the quality that should come through. A dense operations console
may need rhythm, legibility, and predictable repetition. A launch page may
benefit from a strong editorial pace. Evaluate each choice against the
intended use.

- Give the most important content or action the clearest emphasis. Use
  alignment, type scale, grouping, and whitespace before adding decoration.
- Compare directions with the same content. Look for differences in reading
  order, ease of use, and character.
- Preserve coherent existing choices. Repetition can communicate equivalence,
  and a system font can be the right choice for performance, language
  coverage, or platform familiarity.

## Give the style a reason

- **Typography.** Choose faces for character and legibility. Set line length,
  leading, weight, and size by role. Check long labels, localization needs,
  and font fallback in the actual layout.
- **Color.** Assign colors to semantic roles. Check contrast after
  compositing translucent surfaces and in each supported theme. OKLCH can
  help with palette construction. Validate the rendered result in the
  supported color spaces.
- **Spacing and layout.** Group related content with proximity and alignment.
  Let content determine where the layout changes. Reuse regular spacing
  where it makes reading and scanning easier.
- **Material.** Matte surfaces, paper, glass, and metal can serve different
  experiences. Use depth to communicate layering, interaction, or atmosphere.
  Keep text legible over the backgrounds the user will see. Provide a readable
  opaque treatment when translucency becomes a problem.
- **Motion.** Preserve spatial relationships or communicate a state change.
  Time it according to distance, frequency, and urgency. Keep repeated
  actions quick. Provide a reduced-motion treatment that keeps the same
  information and controls.

## Critique a result

First identify the consequence. If equivalent actions appear at different
emphasis levels, explain what the hierarchy now implies. If glass reduces
legibility, name the text, surface, mode, or state involved. Resolve a repeated
problem at its token or component source when that is where it originates.
Use [visual validation](visual-validation.md) to test the correction.

For further reading, see [Apple’s design principles](https://developer.apple.com/design/human-interface-guidelines/design-principles/)
and [WCAG 2.2](https://www.w3.org/TR/WCAG22/).
