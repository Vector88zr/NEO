---
name: NEO Creature Design
description: Design and review the look and feel of neo-eyes as a cute, living creature — eyes, iris material, soft coloured lids, expression states, the window stage and small motions. Use when asked to make neo-eyes prettier/cuter, redesign the eyes, tune the material, add expressions, or review visual changes with contact sheets.
---

# NEO creature design

neo-eyes is a small emerald creature that lives in the corner of the desktop or
in its own window. Its appeal comes from **soft, glowing simplicity**: big
round eyes, a large luminous emerald iris and pupil, gentle coloured lids and a
quiet dark stage. It is allowed to read as a stylised 2D illustration while
keeping the soft volume shading of the current renderer.

## Workflow

1. Read `references/design-language.md` for palette roles, proportions,
   material and motion rules — and the things not to break.
2. Read `references/review-rubric.md` for what "done" means visually and the
   scripted gates.
3. Render the current look before touching code:

   ```sh
   python3 scripts/design_review.py --out /tmp/opencode/design-review
   ```

   Open `eyes-zoom.png`, `states-360.png` and `scene-grid.png` and judge them
   against the rubric and `references/reference-breakdown.md`.
4. Change one design concern at a time (material, geometry, states, stage,
   motion) so each pass can be reviewed on its own.
5. Re-render the same sheets, compare before/after at 1:1 and 2× zoom, and run
   the gates:

   ```sh
   python3 neo_eyes.py --selfcheck
   python3 tools/contact_sheet.py --out docs/screenshots
   ```

6. Show the user the before/after sheet in the browser (copy it into the
   workspace first — the browser only shows workspace files), explain what
   changed and what it costs, and wait for approval before committing and
   pushing.
7. Update `docs/screenshots/`, `docs/requirements.md`,
   `docs/performance.md` and `README.md` when the look lands.

## Rules of thumb

- Cute first: large round eyes, big glossy pupil, crisp catchlights, soft
  gradients, no hard black linework, no clutter.
- Nothing outside the eye silhouette in the transparent modes (overlay and
  fullscreen); glow that surrounds the pair belongs in the cached window stage.
- Lids stay a mask anchored at the canthi, never a vertical squash, and a
  finished blink returns to the resting frame byte for byte.
- The emerald identity survives every theme: accents tint the iris, they do
  not replace it.
- New life (breathing, glances, glow pulse) rides on the existing frame ticks
  and must not spin the clock while the creature is at rest.
- Show, don't tell: every claim about the look is backed by a 1:1 sheet and a
  `--selfcheck` run.
