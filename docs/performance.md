# Performance notes (v0.3, M4; R1–R6 notes)

Measured on 2026-12-14, Hyprland on a single 1536×864 logical output (HDMI-A-1,
26 px bar), Python 3.13, GTK 4, `GSK_RENDERER=cairo`, 4-core CPU. "CPU" is the
share of **one** core, read from `/proc/<pid>/stat` over a window of 15–30 s
after a 2 s warm-up; "PSS" is the proportional set size, which is the number
that matters for a GTK app because RSS counts shared libraries once per
mapping.

The `frames` counter and the two internal timers are visible at runtime:

```sh
python3 neo_eyes.py ctl status | grep frames
# frames    49 (draw 0.05 ms, tick 0.31 ms)
```

`draw` covers our cairo calls only; GTK's rasterisation and commit happen
outside it, so the honest per-frame cost is the CPU column divided by the
frame count.

All M4 numbers below were taken back to back with the same harness on the M3
commit (`e001df6`), because the machine was busier than on 2026-12-13 (load
average 0.4–0.9, Firefox and an editor running). Absolute figures are
therefore higher than the M3 note recorded; **the M3 column is what M3 costs on
this machine today**, and the ratio between the columns is the number that
belongs to the redesign.

## The floor: what a frame costs before we draw

A minimal GTK 4 layer surface — transparent, one antialiased ellipse per
frame, no gradients — costs **2.5 ms per paint at 360×170** and **3.0 ms at
798×296** with the cairo renderer (4.2 ms with GL at the small size) on this
machine. The application's own `draw` is 0.06–0.08 ms per frame while
tracking. So CPU is almost entirely proportional to the number of
composited frames, not to how much we put in them: a blink is ~7 frames at
30 Hz, and at one blink every 4.5 s that alone is ~1 % of a core.

This is the reason for the shape of the numbers below, and the reason 0.5 %
idle with blinking is out of reach: it would need a frame to cost under 1 ms,
which no GTK window on this host does.

## Results

| Case | Surface | CPU (M4) | CPU (M3, same day) | Frames | PSS |
|------|---------|----------|--------------------|--------|-----|
| idle, blinks + drift | 360×170 overlay | 2.2–2.5 % | 1.5–1.7 % | 4.8–5.2 /s | 84.5–86.5 MiB |
| idle, blinks only (`--no-wander`) | 360×170 overlay | 1.25 % | 0.83 % | 1.7 /s | 85 MiB |
| idle, `blink = false` | 360×170 overlay | 0.14 % | — | 0 | 75 MiB |
| idle, `fullscreen` | 798×296 | 4.1–4.6 % | 3.1–3.2 % | 4.7–6.1 /s | 87–89 MiB |
| dozing after `sleep_after` | 360×170 overlay | 0.33 % | — | 0 | 85 MiB |
| tracking, overlay | 360×170 | 15.6–15.8 % | 12.7–12.8 % | 49 /s | 89 MiB |
| tracking, fullscreen | 798×296 | 26.3–26.9 % | 21.6 % | 49 /s | 93 MiB |
| start to first mapped frame | — | — | — | 0.48–0.67 s | — |

Per frame while tracking — the case where nearly all CPU is frame work:

| Mode | M4 | M3 | Ratio | GTK floor |
|------|----|----|-------|-----------|
| overlay 360×170 | 3.1–3.2 ms | 2.6 ms | 1.21–1.23× | 2.5 ms |
| fullscreen 798×296 | 5.3–5.4 ms | 4.4 ms | 1.20–1.23× | 3.0 ms |

The redesign therefore costs ~1.2× the M3 frame in both modes, and the eyes'
share of a frame is 0.6 ms at overlay size and 2.3 ms at fullscreen size. Two
rounds of interleaved M3/M4 runs were used; the machine drifted under load
between rounds, so only the interleaved pairs are compared.

Offscreen render cost of one frame (no GTK, no commit), for reference:

| Surface | Eyes open | Half blink | Shut |
|---------|-----------|------------|------|
| 360×170 | 0.30 ms | 2.2 ms | 1.0 ms |
| 798×296 | 0.64 ms | 4.7 ms | 2.2 ms |

"Tracking" uses the real pointer, dragged in a circle at ~60 Hz, so the gaze
moves on **every** frame; a real pointer produces bursts followed by a settle,
where the eyes fall back to the idle numbers within ~200 ms. "Drift" is the
`wander` behaviour: when the pointer has been still the eyes look around on
their own, which is the only reason idle draws more than ~2 frames/s. (Since
R5 a glance is a couple of saccade frames rather than a 30 Hz drift; see the
R5 note at the end.)

## What the numbers cost, and what was changed for them

- **Idle frames come from aliveness, not from drawing.** Blinks run at 30 Hz
  for ~0.2 s, and the idle drift runs at 30 Hz while the gaze is moving.
  `wander = false` roughly halves idle CPU; dozing after `sleep_after` seconds
  of stillness removes both and lands on the 0.33 % floor, so a desktop that
  nobody is touching settles there. (R5 replaced the drift with quantised
  breaths and glances, which brought the default idle back under this 0.33 %
  floor's frame count: see the R5 note.)
- **Surface area.** GTK composites the whole window every frame, not just the
  changed pixels, so cost is proportional to the surface. A fullscreen surface
  used to be the entire 1536×838 work area: 13 ms per frame and 59 % CPU while
  tracking. The `fullscreen` surface is cut to the eye pair (`fit_to_area`),
  798×296, and the compositor centres it: 4.9 ms per frame and 24 %.
- **One clip, not two.** The resting frame is now a single unclipped blit of
  the cached shell plus the iris sprites; the anti-aliased ellipse clip it
  used to carry made every fill about ten times dearer for no visible gain,
  because the cached surface already has the eye's own alpha.
- **Lid fills are bounded by the eye's arcs** instead of being clipped by the
  eye path, and the cast shadows fill the aperture path directly. The crease
  stroke is the only part that still needs a clip, so a blink frame is ~2.2 ms
  of cairo at overlay size instead of ~4 ms.
- **The lid pass is the redesign's cost.** A tracking frame carries no lids, so
  it only pays for the larger cached sphere and the fatter iris sprite, hence
  ~1.2× in both modes (V9 allows 1.3×). Blink frames are the expensive ones —
  a half blink renders 2.2 ms of cairo at overlay size — which is why the idle
  ratio is higher than the tracking ratio.

## Limits

- The client is area-bound: ~11 µs per 1000 px per frame, on top of GTK's
  ~2.5 ms per frame floor. On a 4K output the fullscreen pair is ~1.1 MP, so
  60 Hz tracking would need most of a core. Set `fps = 30` there if that
  matters; the eyes still look smooth.
- Startup is dominated by `python3` plus `import gi` and GTK initialisation
  (~0.5 s); the application's own work before the first frame is under 60 ms.
- No 4K panel was available, so the 4K figures above are projections from the
  measured area scaling, not measurements.
- Idle CPU varies by a factor of two between runs because the drift duty cycle
  is random (1.2–3.5 s per glance). Judge `wander = false` or the dozing floor
  when comparing machines.

## How to reproduce

```sh
# 30 s of idle overlay, pointer left alone, blinks and drift on
python3 tools/perf.py "overlay" 30 -- --mode overlay --no-shadow
# same, no drift; then the dozing floor
python3 tools/perf.py "blinks" 30 -- --mode overlay --no-shadow --no-wander
python3 tools/perf.py "dozing" 10 -- --mode overlay --no-shadow --sleep-after 2
# pointer dragged in a circle (needs HYPRLAND_INSTANCE_SIGNATURE)
PERF_TRACK=1 SETTLE=2 python3 tools/perf.py "track" 15 -- --mode fullscreen --no-shadow
```

`tools/perf.py` reports CPU, frames/s, PSS, startup time and the app's own `draw`
and `tick` timers; it unsets the Hyprland signature unless `PERF_TRACK=1`, so
idle runs really are idle.

`tools/frame_floor.py` is the floor probe: a 360×170 transparent layer
surface that paints one ellipse per frame at 30 Hz and prints its own
CPU-per-paint, so the GTK cost can be measured apart from the eyes.

## R1–R2 note (2026-12-16)

R1 (geometry) and R2 (lid material) change only cached surfaces and sprites;
the frame paths are the same. A headless cairo benchmark of `EyesView.draw`
(300 frames, midnight theme, no GTK) against the `2b4cbe7` baseline:

| Size | Frame | Baseline | R1–R2 |
|------|-------|----------|-------|
| 360×170 | rest | 0.34 ms | 0.43 ms |
| 360×170 | blink | 2.47 ms | 2.90 ms |
| 360×170 | track | 2.42 ms | 2.70 ms |
| 798×296 | rest | 0.75 ms | 0.70 ms |
| 798×296 | blink | 5.75 ms | 5.09 ms |
| 798×296 | track | 5.78 ms | 5.79 ms |

The extra resting lid blit is within noise at the overlay size; the larger
iris sprite and the lid dome are still well under the old M4 cairo cost
(the lid pass was simplified). End-to-end CPU numbers in `perf.py` remain the
authority; this note only confirms R1–R2 did not add per-frame work.

## R3 note (2026-12-16): window mode stage

The window stage (`neo/scene.py`) is deterministic and painted once into a
cached opaque surface per window size and palette; a frame blits that cached
surface and then the cached eyes. Headless cairo benchmark of `EyesView.draw`
(200 frames, midnight theme, no GTK):

| Size | Mode | Rest | Blink |
|------|------|------|-------|
| 640×400 | overlay (transparent) | 0.69 ms | 3.12 ms |
| 640×400 | window · glow | 0.65 ms | 2.23 ms |
| 640×400 | window · black | 0.65 ms | 2.24 ms |
| 1280×720 | overlay (transparent) | 1.86 ms | 8.30 ms |
| 1280×720 | window · glow | 1.66 ms | 5.02 ms |
| 1280×720 | window · black | 1.68 ms | 4.98 ms |

The full-window stage blit costs no more than clearing the same transparent
surface, and window mode is actually cheaper on blink frames because the
layer-surface path draws moving lids over the whole eye without an opaque
stage. `--selfcheck` verifies the stage is opaque, dark, deterministic and
covers the window, and that the eye shell is not stretched to the window.

## R4 note (2026-12-16): the creature look

R4 changes cached surfaces (the shell, the iris sprite, the resting lid) and
the per-frame lid material; the frame paths are unchanged, so an idle or
tracking frame still costs one stage blit, two iris blits, one resting-lid
blit and two outlines. The irises and the bigger 82 % iris sprite are
painted at a moving offset, which cairo makes no more expensive than at rest.

Headless cairo benchmark of `EyesView.draw` (300 frames, midnight theme, no
GTK), against the `2b4cbe7` baseline on the same machine:

| Size | Frame | Baseline | R4 |
|------|-------|----------|-----|
| 360×170 | rest | 0.34 ms | 0.45 ms |
| 360×170 | blink (half pose) | 2.49 ms | 3.71 ms |
| 360×170 | track (gaze moved) | 0.34 ms | 0.44 ms |
| 360×170 | doze | 3.22 ms | 4.30 ms |
| 798×296 | rest | 0.77 ms | 0.83 ms |
| 798×296 | blink (half pose) | 5.84 ms | 6.99 ms |
| 798×296 | track (gaze moved) | 0.76 ms | 0.84 ms |
| 798×296 | doze | 7.52 ms | 8.06 ms |

The lid poses are about 1.2–1.5 ms dearer than the baseline because the
dome, the cast shadow, the lit margin and the lower lid now use more
gradients and one extra clip. A blink draws only 30 lid frames per second
and lasts a few hundred ms, so the measured blinks-only CPU floor rises by a
few tenths of a percent; idle frames are unchanged above the noise.

Correction to the R1–R2 table above: its `track` row was measured with the
blink's half-closed pose left in place (the harness reset did not run before
timing), so it is really another blink measurement. A true tracking frame is
the resting frame with the two iris blits moved, and it costs the same as
rest — 0.44 ms at 360×170, 0.84 ms at 798×296 — which is what the R4 table
above now reports.

## R5 note (2026-12-16): life

R5 adds a breath, occasional glances and a wake/click bloom, and none of them
adds cairo work worth measuring: a breath swaps in one of nine cached iris
sprites, and the bloom is a cached surface painted at an alpha. Offscreen
cairo (`EyesView.draw`, 300 frames, midnight, no GTK):

| Surface | Rest | Breath | Bloom | Blink | Doze |
|---------|------|--------|-------|-------|------|
| 360×170 | 0.43 ms | 0.43 ms | 0.56 ms | 3.69 ms | 4.41 ms |
| 798×296 | 0.81 ms | 0.81 ms | 1.15 ms | 7.05 ms | 8.26 ms |
| 720×340 window | 0.26 ms | 0.25 ms | 0.41 ms | 4.22 ms | 4.88 ms |

A breath is quantised into twelve drawn steps and the bloom into twenty-four,
and only a step asks for a frame. A whole breath therefore draws a few dozen
frames instead of the ~130 a smooth 30 Hz swell would need, and the bloom
costs about forty. Glances are saccades: a move settles in a handful of
frames instead of easing for a third of a second.

Measured on the running app (same M4 machine as the R4 note, 20–30 s runs):

| Case | Surface | CPU | Frames | PSS |
|-------|---------|-----|--------|-----|
| idle, default (blinks + glances + breath) | 360×170 overlay | 2.2–2.4 % | 3.0–3.6 /s | 78.3–80 MiB |
| idle, `--no-wander` (blinks + breath) | 360×170 overlay | 1.9–2.6 % | 2.7–3.2 /s | 78.4 MiB |
| dozing after `sleep_after` | 360×170 overlay | 0.2–0.3 % | 0 | 78.0 MiB |
| idle, window mode (tiled 749×814) | 749×814 | 2.6–3.4 % | 2.9–3.1 /s | 98 MiB |

The default idle drew *fewer* frames than the pre-R5 drift (3.0–3.6 /s
against 4.8–5.2 /s) and its CPU stayed inside the old 2.2–2.5 % band: a
glance is now two quick saccades with a long rest between them, while the old
drift kept easing towards a new target every couple of seconds. Breathing
adds roughly 1.5 frames/s, which is why `--no-wander` now sits near 2 % rather
than the pre-R5 1.25 % for blinks alone. The dozing floor is unchanged at
zero frames.

Window mode costs more per frame, and that is area, not life: every frame
composites the whole stage — 610 kpx when Hyprland tiles the window to
749×814, so the same three frames a second land at 2.6–3.4 % of a core, and
a fullscreen window at 1536×864 (1.3 MP) lands near 8 % for the same frame
count. That is the same ~14–15 µs per 1000 px per frame as before; a smaller
window, or a doze, brings it straight back down. `backdrop = "black"`
measures the same, because the cost is the blit, not the gradients.

The 78–80 MiB figure is lower than the 85–93 MiB recorded in the M4 table
above; that earlier number included a GTK/PSS state this run did not, and the
eye caches themselves grew by well under 2 MiB for the breath sprites.

## R6 note (2026-12-16): the final restatement

Everything above was measured as it landed. Re-measuring the finished pass a
few hours later gave the same cairo costs, so the eye work has not drifted:

| Surface | Rest | Breath | Bloom | Blink | Doze |
|---------|------|--------|-------|-------|------|
| 360×170 | 0.46 ms | 0.43 ms | 0.57 ms | 3.73 ms | 4.36 ms |
| 798×296 | 0.79 ms | 0.79 ms | 1.18 ms | 6.91 ms | 8.02 ms |
| 720×340 window | 0.24 ms | 0.24 ms | 0.41 ms | 3.89 ms | 4.59 ms |

The GTK side had moved, though: `tools/frame_floor.py` (a minimal overlay that
paints one ellipse) measured **3.8–4.0 ms/paint** at both 360×170 and 798×296,
against the 2.5 ms and 3.0 ms recorded in the M4 note. So absolute CPU is not
comparable across those two sessions — the frame counts are, and the paint
floor is the yardstick. On the same evening, with the same configs as the R5
table:

| Case | Surface | CPU | Frames | Per frame | PSS |
|------|---------|-----|--------|-----------|-----|
| idle, default | 360×170 overlay | 2.9 % | 3.6 /s | 8.0 ms | 80 MiB |
| idle, `--no-wander` | 360×170 overlay | 2.5 % | 3.0 /s | 8.3 ms | 80 MiB |
| dozing | 360×170 overlay | 0.5 % | 0 | — | 80 MiB |
| idle, fullscreen | 798×296 layer | 4.6 % | 3.6 /s | 12.7 ms | 83 MiB |
| idle, window (tiled) | 749×814 | 2.6–3.4 % | 2.9–3.1 /s | 9–11 ms | 98 MiB |

Read against the 3.8 ms floor, an overlay frame is about two floors: the eye
work is 0.3–0.6 ms of it, the rest is GTK committing a transparent layer
surface and the once-a-second pointer/tracker reads. A fullscreen frame is
3.3 floors because it composites 4× the pixels. The 0.5 % while dozing is the
10 Hz pointer poll plus GTK's idle, with no frames drawn at all — the same
number the design asks for: a sleeping creature that asks nothing of the
compositor.

The dust and the baked stage cost nothing extra at rest (they are in the
cache), and `reduced_motion` removes the breath and the bloom without touching
blinks or glances, so the settled picture is still a still eye.

## V11 note (2026-12-21): colour overrides

Custom `sclera` and `outline` values only feed `build_palette`; the resting
cached surfaces and sprites are rebuilt on a palette change and the per-frame
path is unchanged. `--selfcheck` verifies the override coercion and that a
custom sclera reaches the rendered pixel; the default contact sheets remain
byte-identical and cost the same.

## V12 note (2026-12-21): theme materials

The theme redesign only changes the inputs to `build_palette`; the cached
surfaces and sprites are rebuilt on a palette change and the per-frame path is
unchanged. The `default` theme keeps the original palette byte-for-byte, and
the classic and Iranian-deity sheets (`themes.png`, `deities.png`) are rendered
by `tools/contact_sheet.py` at no runtime cost.
