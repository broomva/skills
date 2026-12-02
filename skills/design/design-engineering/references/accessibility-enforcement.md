# Accessibility checks

Use [WCAG 2.2](https://www.w3.org/TR/WCAG22/) as the web reference. Combine
automated checks with keyboard and pointer interaction. Record the surfaces,
states, and themes covered before making a conformance claim.

| Check | What to exercise |
| --- | --- |
| [Text contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) | Normal text needs 4.5:1. Large text needs 3:1, with large defined as at least 18 pt regular or 14 pt bold. Measure over the actual background, including translucency and gradients. |
| [Non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html) | Check the 3:1 requirement against adjacent colors for parts of active controls, states, and graphics needed to understand them. Test color-independent status cues. |
| [Keyboard](https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html) and [focus](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html) | Complete the flow with a keyboard. Check tab order, visible focus, focus after opening or closing overlays, and whether sticky content obscures the focused item. A two-pixel outline is a useful implementation choice. WCAG’s quantified focus appearance criterion is AAA. |
| [Pointer targets](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) | Check 24 by 24 CSS pixels at minimum or a documented applicable exception, including the spacing exception. Prefer larger targets for frequently used touch actions. |
| [Reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) and [text resizing](https://www.w3.org/WAI/WCAG22/Understanding/resize-text.html) | Check the relevant content at the required narrow width and text enlargement. Confirm critical actions and information remain reachable and readable. |
| [Pause, stop, hide](https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide.html) | Check moving or auto-updating content against the criterion. |

Honor [reduced-motion preferences](https://www.w3.org/WAI/WCAG22/Techniques/css/C39.html)
by providing a stable alternative that preserves feedback, progress, and
controls.

Use native controls with accessible names where possible. Associate labels
and error messages with their fields, and announce appropriate status changes.
Screen-reader spot checks are useful for complex controls and async flows.
For glass, review both the composited surface and a readable solid fallback
when effects are unavailable or unwanted.
