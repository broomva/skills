# Visual validation workflow

Verify the implemented experience against the brief. Inspect images for
composition and interact with the running interface to check behavior.

1. **Select the evidence.** Identify the affected route or frame, expected
   hierarchy, key actions, and states. Pick widths from the intended devices
   and content, including narrow widths and likely wrap points. Use long
   labels and representative data.
2. **Render and inspect.** Compare the actual result with the relevant design
   or reference. Check typography, spacing, alignment, visual emphasis, and
   the rendering of assets. Verify each supported theme and preference that
   changes the experience.
3. **Interact.** Exercise the main flow with keyboard and pointer or touch.
   Check relevant loading, empty, error, and success states. Inspect contrast,
   clipping, focus, and the reduced-motion treatment. See
   [accessibility checks](accessibility-enforcement.md).
4. **Record what ran.** Keep a screenshot or test result with the route, state,
   width, and theme. Name any differences you intentionally kept, with the
   reason. Mark checks that were unavailable.

## A recurring material error

Suppose the agreed design calls for a translucent glass treatment on floating
panels. If generated panels repeatedly use solid fills, add a check scoped to
those panels. Require the approved material token and flag a conflicting
override. Exercise one intended example and one known failure, and report the
number of panels checked so an empty match is visible.

Then inspect the rendered panel over realistic content and its fallback
surface. Judge readability, visual weight, and whether it feels related to
the rest of the interface. Keep a solid fallback where users or the platform
need it. A check for one material rule is evidence for that rule.
