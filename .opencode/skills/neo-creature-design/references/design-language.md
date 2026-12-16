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

## Motion (R5 and later)

- Breathing: a slow pupil scale pulse (~±2–3 %) driven by the existing ticks.
- Glances: occasional short saccades to the side when idle, returning to the
  pointer smoothly.
- Glow/dust: a slow twinkle or drift in the stage that stops when the eyes are
  at rest so the idle CPU floor stays at zero frames.

## Do not

- Do not paint outside the eye bounds in overlay/fullscreen.
- Do not squash the iris or stretch the eye during a blink (mask only).
- Do not make the lids dark grey or black; they are coloured emerald+ mint.
- Do not flood the stage with particles or gradients that compete with the
  eyes.
- Do not add dependencies beyond cairo + GTK 4.
