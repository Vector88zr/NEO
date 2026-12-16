# Reference breakdown

The user's reference (`~/Downloads/eyes-sample.png`, six panels: open, half,
shut, doze, squint, cute mode) is not a pixel target; it is a mood and a set
of decisions to borrow.

## What makes it feel alive and cute

- **Almost all emerald**: the eye is a glowing green jewel; sclera is only a
  milky-mint crescent, never a large cold white ring.
- **Huge glossy dark pupil** with a big crisp white catchlight and a second
  smaller one; a faint emerald reflection at the bottom of the pupil.
- **Soft, rounded emerald lids**: the upper lid is a smooth hood with a soft
  crown; no black eyeliner. Half-open eyes are sleepy, not angry.
- **Closed eye is a smile**: the shut eye is a dark rounded dome with a bright,
  milky crescent seam that curves like a smile below the centre; a faint
  crease sits above it.
- **Squint reads playful**: one side of the lid dips; the eye still glows.
- **Everything sits in green atmosphere**: a soft pool of light, drifting
  bokeh/dust, dark mossy ground with a few leaf silhouettes, and a gentle
  bloom around the pair.

## What we deliberately do differently

- Symmetric expressions driven by one lid-pose parameter set (no slanted
  one-eye squints unless added to the expression model).
- No eyebrows or animal ears in the eye bounds (keeps overlay mode clean and
  click-through); the "hood" is the upper lid itself.
- A quiet, minimal stage: glow, mist, vignette and sparse dust — no rocks,
  plants or text as in the illustration sheet, unless a later pass adds a very
  subtle ground silhouette far from the eyes.
- Soft volume shading from our own renderer is kept; the goal is a cute
  storybook creature, 2D-friendly but not flat clip-art.
