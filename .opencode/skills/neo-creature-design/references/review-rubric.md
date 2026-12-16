# Review rubric and gates

## Visual review (do this every pass)

Render and look at, at 1:1 and 2× zoom:

1. `eyes-zoom.png` — the left eye in all five states, 2× nearest-neighbour, so
   gradients, catchlights and lid edges can be judged honestly.
2. `states-360.png` — the whole pair at overlay size, all five states.
3. `scene-grid.png` — window mode, glow and black, open/half/shut/doze/squint
   (or the subset the pass touches).

For each, answer:

- **Appeal**: would you call this cute/friendly at a glance? Does the open eye
  look bright and alive, the shut eye content rather than spooky?
- **Silhouette**: do the pair read as one face with a close-set gaze?
- **Material**: are the sclera, iris, pupil and lids made of the same soft
  luminous world? Any hard black lines, cold lavender, grey mud or plastic?
- **Catchlights**: crisp, bright, well-placed; not a fuzzy blob.
- **State range**: open/half/doze/shut/squint all distinct and each still
  appealing; a shut eye shows no iris/pupil.
- **Small sizes**: at 80×60 / 110×64 the eye still reads cleanly, no texture
  noise, no clipped highlights.
- **Stage**: dark, calm, sparse; the creature is the loudest thing.
- **Motion** (when relevant): slow, organic, no ticking or jitter.

## Scripted gates

Run before committing any look change:

```sh
python3 neo_eyes.py --selfcheck
python3 tools/contact_sheet.py --out docs/screenshots
```

`--selfcheck` checks geometry, scaling, config coercion, blink return,
no-iris-leak on a shut eye, no pixels outside the eye bounds, the window stage,
the N7 fullscreen cache, and the R4 creature proportions and material (iris
fill, pupil size, mint sclera, emerald hood, lit seam, lit lower iris, a
visible sclera ring and the mirrored squint tilt).

Performance: for renderer changes, compare a headless cairo benchmark of
`EyesView.draw` against the previous commit on a worktree (or record the
numbers for docs/performance.md). Per-frame costs are tiny (~0.3–5 ms) but
shader-like per-frame work (blur, full-window gradients) is not allowed —
cache what is static.

## Delivery

- One concern per pass, with a before/after sheet shown in the browser.
- Wait for approval, then commit with a short `rN: ...` message and push.
- Keep `docs/requirements.md` §12 (R1–R6) and README in sync with what landed.
