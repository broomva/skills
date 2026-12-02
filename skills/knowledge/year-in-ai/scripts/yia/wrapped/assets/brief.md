# Wrapped reel brief: build it in your own style

You are building a 9:16 story film of this person's year with agents, in
**their** visual style. The numbers are already computed in `data.json` next
to this file, and `score.wav` is already cut to the timing below. Your job is
the picture.

## 1. Find the style before you design

Look for the person's own design system, in this order, and use the first one
that exists:

1. a `DESIGN.md`, design tokens (`tokens.json`, `tokens.css`, a Tailwind theme)
   or a brand guide in their projects or workspace;
2. a design skill they have installed (a brand or house-style skill);
3. their public site: take its palette, type and motion from the computed
   styles, never from a guess at a screenshot.

Ask them only if none of these exist. If they would rather not choose, render
the shipped look instead: `wrapped --style standard`.

## 2. The cards and the clock

One card per stat, {{SECONDS}} s in all, at 120 BPM. Each card has its own
length, in whole bars (one bar is 2 s), listed below and in `data.json`
(`plan`, `seconds`): keep them, because `score.wav` is cut to them. The score
drops at {{DROP}} s, on the `{{DROP_CARD}}` card: make that the loudest
picture too.

{{PLAN}}

Every value a card needs is in `data.json` (see `plan`). Show only those
values. Do not invent numbers, rename a measurement, or add a stat the
payload does not hold.

## 3. The page contract (motion-lab)

- One self-contained `index.html`, 1080×1920. Put the literal placeholder
  `/*DATA*/` inside `<script id="data" type="application/json">`; `wrapped`
  replaces it with the payload.
- Expose `window.renderAt(t)` that draws exactly frame `t` (seconds) and is a
  pure function of `t`: no clocks, timers, `requestAnimationFrame` or unseeded
  random. With `?t=` in the URL, draw that frame only. Set
  `window.__ready = true` once fonts and shaders are loaded.
- Fonts and textures inline or local; no network requests.
- Set every label from the data with `textContent`, never `innerHTML`.
- Text inside the safe zone (x 143–938, y 277–1643), except a card's kicker
  and headline, which may sit in the title band (y 121–436); nothing in the bottom
  277 px, and nothing right of x 872 below y 922 (the feed's action rail).
  No text smaller than 30 px.
- Lint it: `python3 <skills>/motion-lab/scripts/motion_lint.py index.html`.

## 4. Render and gate

```bash
python3 year_in_ai.py wrapped --year <YYYY> --page path/to/index.html --outdir <same dir> --render
```

That renders, masters the score, muxes, and runs `filmcraft verify`. Exit 0
means every gate ran and passed. Then look at the contact sheet
(`out/contact.png`): the gates check form, not taste.
