# Read a visual explanation over time

Use the smallest set of views that can explain the mechanism. Start with the question a visitor brings. Keep a source key for each frame or clip (URL or supplied file, viewport, interaction, scroll position or media time). Link claims back to keys. Separate measured behavior, visible observations, interpretation and proposed adaptations.

## 1. Motion grammar

At a live reference, scroll through once to locate changes. Revisit the important transitions.

- Capture entry, an intermediate state and rest. Hold the viewport still for a second sample. Advance, pause and reverse. Try an available control separately. Compare a narrow viewport. For reduced motion, distinguish a CSS rule from an exercised preference.
- For a pin, log the sticky element's viewport top alongside document scroll and the selected item. Sample on either side of release. A constant top with changing selection suggests a pinned sequence. Sample positions bracket a change, they do not establish exact thresholds.
- For each consequential change record trigger, target, property, order, duration, delay, easing, replay or reversal, and what stays fixed. Mark unavailable fields unknown. Check keyframe easing as well as effect timing. Measure stagger between observed onsets. Subtract delays only for a shared start at normal playback speed.
- For canvas, WebGL or video, compare frames at fixed scroll with timestamps. Record video playback time, loop, muted and pause state where available. Changes with a stationary viewport show time dependence. They do not establish the rendering algorithm or pointer control. Empty animation lists can coexist with active rendering.
- For recordings use timecodes and visible state changes. For stills describe composition, leave timing and triggers unknown and label any suggested motion as a proposal. Do not infer scroll order from unrelated stills.

Example read-only browser evaluation. Run at chosen checkpoints, adapting the selector to the reference. Save the returned rows with the corresponding frames. Keep only relevant public content.

```js
(() => {
  // Keys join rows within this sample. DOM order can change between frames.
  const elements = [...document.querySelectorAll('*')];
  const key = el => el && ({tag: el.localName, id: el.id, index: elements.indexOf(el)});
  const timing = effect => {
    const t = effect?.getTiming();
    return t && {...t, iterations: t.iterations === Infinity ? 'Infinity' : t.iterations};
  };
  return {
    t: performance.now(), y: scrollY, viewport: [innerWidth, innerHeight],
    reduce: matchMedia('(prefers-reduced-motion: reduce)').matches,
    states: [...document.querySelectorAll('[aria-selected=true], [aria-pressed=true], [data-active=true], video')].map(el => ({
      target: key(el), top: el.getBoundingClientRect().top,
      label: el.innerText?.trim().slice(0, 60), time: el.currentTime,
      paused: el.paused, loop: el.loop, muted: el.muted, transition: getComputedStyle(el).transition
    })),
    effects: document.getAnimations().slice(0, 24).map(a => ({
      name: a.animationName || a.transitionProperty, target: key(a.effect?.target),
      pseudo: a.effect?.pseudoElement,
      id: a.id, startTime: a.startTime, currentTime: a.currentTime,
      playbackRate: a.playbackRate, playState: a.playState,
      timing: timing(a.effect), frames: a.effect?.getKeyframes?.()
    }))
  };
})()
```

## 2. How the visual explains a complex idea

Map a claim to its visible marks. Name the subject, unit, relationships, scale and change. What do position, color, texture, labels, framing, sound or movement encode? Distinguish actual data with units and provenance, an illustrative model, a metaphor, and mood. A single scene can mix these.

For each key scene write the strongest supported reading and one tempting misreading. Ask what would be lost if the visual disappeared. For example, two connected dots can suggest a relationship. Without a legend the length of the line cannot support a claim about strength. Propose a caption, legend, explicit uncertainty or static equivalent where needed. Preserve the explanatory function when adapting the motif to a different domain.

## 3. Narrative architecture

Build a storyboard in verified encounter order. For each beat include a frame key, visitor question, visible copy or action, visual device, transition, intended takeaway and next question. Mark emotional readings as hypotheses. Show where the scale changes, where evidence enters, how the pace changes and where a decision becomes possible. Map alternate branches separately. A single static screen can have a reading hierarchy without a verified temporal sequence.

## Delivery and test

Put the motion record, concept map and storyboard in the brief or a linked companion. For a deep study include an inspectable sequence of frames or a scrubber. Make annotations readable without autoplay. Select one transferable interaction and specify its starting state, trigger, final state, reversal and reduced-motion equivalent. In a runnable specimen exercise it forward and backward, with keyboard and narrow layout. Verify the same essential claim survives without animation. Label untested variants. Carry the mechanism, evidence limits and acceptance test into the handoff.
