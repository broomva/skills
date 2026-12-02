# Design skills

Design starts with what someone is trying to do and how the experience should feel. These skills help agents carry those decisions from references and prototypes into working interfaces. A shared set of tokens makes the work easier to reproduce. The renders make it possible to see where the system holds up and where it needs more judgment.

## Start with a specimen

| Liquid Dawn | Liquid Midnight |
| --- | --- |
| ![Daylight specimen with a translucent composer over pale tidal glyphs](../../docs/design-specimens/liquid-dawn.jpg) | ![Midnight specimen with blue typography and a glass plasma orb on a dark ground](../../docs/design-specimens/liquid-midnight.jpg) |

Both images show the bundled specimens at six seconds. [Reproduce the captures](../../docs/design-specimens/README.md).

| System | Design direction | What to inspect |
| --- | --- | --- |
| [Liquid Dawn](liquid-dawn/SKILL.md) | Warm paper, quiet typography, and scenes drawn in type | [Specimen source](liquid-dawn/assets/specimen/index.html) · [Design decisions](liquid-dawn/DESIGN.md) |
| [Liquid Midnight](liquid-midnight/SKILL.md) | Blue-black grounds, translucent glass, and moving metal edges | [Specimen source](liquid-midnight/assets/specimen/index.html) · [Design decisions](liquid-midnight/DESIGN.md) |
| [Broomva Design](broomva-design/SKILL.md) | Matte surfaces, a restrained blue accent, and clear hierarchy for product work | [Design system](broomva-design/assets/system/Design%20System.html) · [Interaction example](broomva-design/references/dogfood/decision-receipt-dialog.png) |

## Choose a skill

| If you need to… | Start here |
| --- | --- |
| Learn from references and translate them into a new palette, type system, and handoff | [Design Distill](design-distill/SKILL.md) |
| Carry design decisions across a canvas, design files, and production code | [Design Engineering](design-engineering/SKILL.md) |
| Find repeated visual defaults and verify a fix on actual screens | [Unslop](unslop/SKILL.md) |
| Apply a dark-first glass system to a Broomva web project | [Arcan Glass](arcan-glass/SKILL.md) |
| Adapt a brand mark to small icons, install surfaces, and social previews | [Brand Icons](brand-icons/SKILL.md) |
| Co-design a system architecture and inspect its dependencies together | [Tekton](tekton/SKILL.md) |

## How the work gets reviewed

- **Start with the task.** Decide what should read first, which action should stand out, and what the experience needs at a narrow width or with long content.
- **Give the visual direction a reason.** Use type, space, color, material, and motion to communicate hierarchy, state, or atmosphere. The same choices can produce a very different experience in a product console and a publication.
- **Make repeatable decisions testable.** For a glass panel with an agreed material token, a checker can flag a solid override and report how many panels it inspected. Inspect the rendered panel with real content to judge depth, readability, and fit. See [visual validation](design-engineering/references/visual-validation.md).
- **Include the states people actually use.** Check keyboard and pointer behavior, contrast, resizing, and supported motion and transparency preferences. Check loading, empty, and error states when the flow has them. See [accessibility checks](design-engineering/references/accessibility-enforcement.md).
