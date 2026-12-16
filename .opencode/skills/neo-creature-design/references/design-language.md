# Design language — "soft glowing storybook creature"

## Personality

A small, curious forest spirit. Friendly, slightly sly when it squints,
sleepy and trusting when it dozes, happy when its eyes close. It should feel
like a character from an illustrated storybook that happens to be softly lit,
not a medical eyeball.

## Proportions

| Part | Target | Notes |
|------|--------|-------|
| Eye outline | near-circular, `eye_ratio` 1.06 | never squashed by expressions |
| Pair spacing | close-set, `spread` 0.05 | reads as one face |
| Iris | 82 % of eye height | fills the opening so only a thin mint sclera shows |
| Pupil | 58–62 % of iris (default 60 %) | huge and glossy; breathing in R5 is ±2–3 % |
| Resting upper lid | none while open | a clean round opening; no hood or lash line |
| Window stage eyes | 48 % of window height | room for glow, dust and ground |

## Palette roles

- **Emerald core**: `EMERALD` tinted by the theme accent (`iris_material`).
  Every theme stays recognisably NEO.
- **Sclera**: milky mint-cream derived from the iris and a little of the theme's
  bright sclera — never a cold lavender or pure paper white.
- **Outline / shadow**: deep forest-teal derived from the iris, not black navy.
  Lines are soft and coloured, so the creature sits in its own light.
- **Lids**: the same dark emerald as the iris, lit on the crown, with a mint
  rim rather than a heavy black lash. When shut, the seam becomes a warm milky
  mint bow (a quiet smile), placed a little below the eye's centre.
- **Iris light**: luminous emerald gradient, brighter in the ring just outside
  the pupil and in the lower crescent; a thin dark limbus holds it together.
- **Catchlights**: one large warm-white oval at ~10–11 o'clock and one small
  dot at ~4–5 o'clock. Crisp core, tiny soft halo, never a grey blur.

## Material and line

- Soft volume shading stays (spherical sclera, iris depth, lid dome), but
  contrast is forgiving: smooth gradients, low-noise fibres, few crypts.
- No hard black outline, no flat neon strokes, no harsh specular plastic.
- In window mode the stage may carry the glow around the pair (a tight halo
  behind each eye plus the broad pool of light); in overlay and fullscreen the
  eye bounds are sacred — keep every pixel inside the ellipse.

## Expressions (one pose, different weights)

- **open**: friendly, wide, a clean round opening with no lid, the iris glows
  and the catchlights are crisp.
- **half**: a heavy soft lid, still a sliver of bright iris and a glint.
- **doze**: upper lid drops ~75 %, lower lid follows to ~52 %, pupil shrinks
  to ~72 %, lid shadow soft.
- **shut**: a rounded dome with a bright bowed seam below centre, plus a faint
  crease; no iris or pupil may leak through.
- **squint**: playful narrowing (a bit less extreme than a threat-squint),
  keeping the emerald visible.

## Stage (window mode)

- A dark pool of iris light behind the pair, a faint ground mist, a vignette
  and sparse dust kept clear of the eyes (`backdrop = "glow"`).
- `backdrop = "black"` is pure black with the same sparse dust.
- Anything added to the stage (foliage silhouettes, fireflies, glow pulse)
  stays quiet, low-contrast and behind the creature; no panels or UI.
- Placement: in overlay the pair can sit `top`, `center` or `bottom`, or be
  pinned to any corner; `margin` is the inset from the edge, or from both
  edges in a corner. A corner is a composition choice — check the pair does
  not collide with a bar, dock or the pointer's usual home.

## Motion (R5, as landed)

- Breathing: one slow breath every 8–15 s — the pupil swells by 5 % of its
  radius over 2.2 s. It is drawn in 12 steps and served from ~9 cached iris
  sprites, so a breath is a handful of blits, not a second of 30 Hz frames.
- Glances: when the pointer is still, a saccade to a random point within
  `gaze_reach`, a hold of 0.6–1.3 s, then back to centre; a look about every
  four seconds, with the gaze resting at centre in between.
- Bloom: waking from a doze or being clicked lights the iris (body lifted
  toward its own bright emerald, limbus still dark) and a soft mint ring
  inside the rim; it holds a fifth of a second and settles over ~1.5 s. It is
  one cached surface, so a glowing frame is one extra paint.
- Frame economy: the breath and the bloom are quantised, and a frame is only
  requested when a step changes. Dozing and a settled gaze draw no frames;
  `reduced_motion` holds the breath and the bloom entirely.
- Glow/dust: the stage's dust and pool are baked; nothing in the stage
  animates on its own yet, so the idle floor stays at zero frames.

## Do not

- Do not paint outside the eye bounds in overlay/fullscreen.
- Do not squash the iris or stretch the eye during a blink (mask only).
- Do not make the lids dark grey or black; they are coloured emerald+ mint.
- Do not flood the stage with particles or gradients that compete with the
  eyes.
- Do not add dependencies beyond cairo + GTK 4.
