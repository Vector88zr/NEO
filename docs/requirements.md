# neo-eyes — Requirements

**Document status:** draft, v0.2 scope
**Baseline:** v0.1.0 (`neo_eyes.py`, single file, 1352 lines)
**Owner:** @Vector88zr
**Last updated:** 2026-12-13

This document defines what neo-eyes must do before it is called v0.2. It is the
input for implementation, so every requirement is written to be verifiable:
either by a test, by a measurement, or by an explicit manual check.

The headline of v0.2 is *presence*: the eyes should feel like a small creature
that lives on the desktop, and they should be able to take over a whole monitor
and look like the monitor itself has eyes.

---

## 1. Vision

> A pair of eyes that lives on your desktop: it watches your pointer, blinks,
> gets bored, gets sleepy, and — when you ask it to — fills the whole screen so
> that the monitor itself seems alive.

Three promises, in order of importance:

1. **Alive, not animated.** Motion is driven by attention (pointer, focus,
   idleness), never by a looping canned animation.
2. **Out of the way.** Zero cost when you are working, zero clicks stolen,
   zero pixels when you do not want them.
3. **Yours.** Follows the Omarchy theme, reconfigurable live, no network, no
   telemetry, no daemon hidden in the background.

## 2. Personas and scenarios

| # | Persona | Scenario | What must be true |
|---|---------|----------|-------------------|
| S1 | The author at work | Eyes sit at the top edge while editing code | Imperceptible CPU, never steals focus or clicks |
| S2 | The author showing off | Eyes go fullscreen on the second monitor | Looks deliberate at 1080p/4K, exits instantly with one key |
| S3 | A theme tinkerer | Switches Omarchy theme | Eyes recolour within 1 s with no restart |
| S4 | A visitor / screen share | Eyes are visible to others | Nothing embarrassing or flashing; can be paused |
| S5 | The author leaving | Walks away for 10 minutes | Eyes doze off; laptop does not get hot |

## 3. Priority scheme

- **P0** — v0.2 cannot ship without it.
- **P1** — wanted in v0.2, droppable to v0.3 without breaking the promise.
- **P2** — recorded, deliberately deferred.

---

## 4. Functional requirements

### A. Modes and presence

| ID | Pri | Requirement |
|----|-----|-------------|
| A1 | P0 | Two presentation modes: `overlay` (small, anchored to an edge) and `fullscreen` (fills one whole output). Switching must not restart the process. |
| A2 | P0 | `fullscreen` mode anchors to all four edges of one output, sets exclusive zone `-1`, and never covers other layer-shell panels or the bar. |
| A3 | P0 | Leaving `fullscreen` restores the exact previous size, position, margin, monitor, and opacity. |
| A4 | P0 | In `overlay` mode the surface stays click-through (empty input region) and `KeyboardMode.NONE`, as today. |
| A5 | P1 | `fullscreen` mode is click-through **by default**; if `interactive = true`, it takes input only while the pointer is over the eyes, and releases it after 3 s of no interaction. |
| A6 | P1 | One way out of `fullscreen` must always work without a terminal: `Escape` when interactive, a double-click on an eye, and `neo_eyes.py ctl mode overlay`. |
| A7 | P1 | `neo_eyes.py ctl fullscreen` / `ctl overlay` toggle the mode and write it back to the config. |
| A8 | P2 | Per-monitor surfaces: `screen = "all"` renders an independent pair of eyes on every output. |

### B. Gaze and attention

| ID | Pri | Requirement |
|----|-----|-------------|
| B1 | P0 | Eyes track the pointer with frame-rate-independent easing; the current `LOOK_EASE` behaviour is the baseline. |
| B2 | P0 | Iris travel stays inside the sclera at every window size, with a visible margin of at least 8 % of the eye height at full deflection. |
| B3 | P1 | `follow_window = true` makes the gaze prefer the focused window's centre, falling back to the pointer when the pointer wins by a configurable margin. |
| B4 | P1 | Saccades: when the target jumps more than 25 % of the window width, the gaze moves in one quick motion (≤ 120 ms) instead of a long sweep. |
| B5 | P2 | Micro-saccades while idle: ±2 % involuntary drift, so the eyes never look frozen. |

### C. Expressiveness ("cute")

| ID | Pri | Requirement |
|----|-----|-------------|
| C1 | P0 | Blinks stay random and occasionally doubled; the current distribution is the baseline. |
| C2 | P0 | All expressions are rendered from a single parameter set (`openness`, `lid_curve`, `pupil`, `tilt`), so new expressions do not add new draw code paths. |
| C3 | P1 | Drowsiness: after `sleep_after` seconds without pointer movement the lids fall to ~55 % and the pupils shrink; the first pointer movement wakes the eyes within 200 ms. |
| C4 | P1 | Squint on interaction: a click anywhere in the same output makes the eyes squint briefly (≤ 250 ms) when `reactive = true`. |
| C5 | P2 | Look-at-cursor-on-window: when `follow_window` is on, eyes glance at the active window's title bar on focus change. |
| C6 | P2 | Curious tilt: a small rotation of the eye pair when the pointer is far to one side. |

### D. Visual design and scaling

| ID | Pri | Requirement |
|----|-----|-------------|
| D1 | P0 | The drawing scales to any size from 80×60 px to 3840×2160 px with no clipping, no sub-pixel shimmer, and no layout change in proportions. |
| D2 | P0 | Separate tunables replace the hardcoded proportions: `eye_ratio` (rx/ry, default 1.28), `spread` (gap, default 0.08 of width), `pupil` (default 0.44 of iris), `max_eye` (px cap, default 0). |
| D3 | P0 | In `fullscreen`, the composition is centred and the eye pair is capped by `max_eye` (default: 28 % of the output height) so it reads as "a big pair of eyes", not as two blobs. |
| D4 | P1 | Look tuning: gradient iris, specular highlight (fixed at ~10 o'clock), soft lid shadow, optional rim light. Highlights must not scale below 1.5 % of the eye width. |
| D5 | P1 | Compositions: `pair` (default), `single` (one eye, centred), `grid` (2×2, for the "monitor with eyes" look). |
| D6 | P1 | HiDPI: at `scale-monitor-framebuffer` 1.5×–2× the eyes must be sharp; all geometry is derived from logical pixels, never from device pixels. |
| D7 | P2 | Optional cheek blush and lash silhouettes, both off by default and theme-aware. |

### E. Configuration and control

| ID | Pri | Requirement |
|----|-----|-------------|
| E1 | P0 | Every new P0/P1 requirement is reachable both from `config.toml` and from `ctl`, with the same names and value types. |
| E2 | P0 | Config edits apply within 1 s without restarting; invalid values are rejected with a message and leave the previous value in place. |
| E3 | P0 | `ctl status` reports mode, screen, layout, scale, sleep state, and the reason for the last rejected value, if any. |
| E4 | P1 | Presets: `ctl preset cute\|minimal\|kaiju` set a coherent bundle of values in one command. |
| E5 | P1 | Mode changes animate over 250 ms (fade or scale), unless `reduced_motion = true`. |

### F. Lifecycle

| ID | Pri | Requirement |
|----|-----|-------------|
| F1 | P1 | Start, stop, and autostart are documented and tested on Omarchy: a Hyprland `exec-once` line plus an Omarchy autostart hook. |
| F2 | P1 | The process pauses rendering when the session is locked or the output is off (DPMS), and resumes without a restart. |
| F3 | P2 | Packaging: AUR `neo-eyes` (or `-git`), installs a desktop entry and the config example. |
| F4 | P2 | A settings panel; out of scope for v0.2, recorded so config keys stay stable. |

---

## 5. Non-functional requirements

| ID | Requirement | Measurement |
|----|-------------|-------------|
| N1 | Idle CPU < 0.5 % of one core, `overlay` mode, blink on | `/proc` CPU time over 60 s |
| N2 | Tracking CPU < 10 % of one core at 60 Hz | pointer moved in a circle for 60 s |
| N3 | `fullscreen` tracking < 3 ms per frame on a 1080p-class output; 4K documented as a limit | per-frame CPU at the delivered frame rate |
| N4 | Memory < 100 MiB PSS in either mode | PSS after 5 min (RSS counts shared GTK pages per mapping and is not comparable) |
| N5 | Frame work < 8 ms; a frame is never queued twice | `ctl status` reports `draw` and `tick`, and the CPU:frame ratio is the rest |
| N6 | Startup to first frame < 800 ms | time from exec to the surface appearing in `hyprctl layers` |
| N7 | Cached surfaces never exceed the union of the eye bounding boxes, and the `fullscreen` surface is cut to the eyes rather than the output | code review + `hyprctl layers` |
| N8 | Missing Hyprland socket, missing `hyprctl`, missing layer-shell: log one line, still render, never crash | run with `HYPRLAND_INSTANCE_SIGNATURE` unset |
| N9 | No network access, ever | `strace -f -e trace=network` shows no connect |
| N10 | `reduced_motion = true` removes blinks-from-idle, squints, and mode animations | manual + config test |
| N11 | All user-visible strings and errors go to stderr/stdout, never to a log file | code review |

## 6. Acceptance criteria for the headline feature

**AC-1 — The monitor has eyes.**
*Given* a 2560×1440 output and `mode = "fullscreen"`,
*when* the session starts in that mode,
*then* the eye pair is centred, each eye is at most 28 % of the output height,
the iris follows the pointer with no clipping, and nothing else on the desktop
is covered (bar and panels stay above the eyes).

**AC-2 — Leaving is instant and safe.**
*Given* `fullscreen` with `interactive = true`,
*when* the user presses `Escape` or double-clicks an eye,
*then* within 250 ms the surface returns to the previous size and position, and
clicks pass through again.

**AC-3 — It does not cost anything when idle.**
*Given* either mode, 60 s without pointer movement,
*when* measured with `top`,
*then* CPU stays under the N1/N3 budget for that mode and no frame is emitted
after the last visible change.

**AC-4 — It cannot crash the session.**
*Given* Hyprland restarts,
*when* the socket disappears for 10 s,
*then* the eyes hold their last gaze, log once, and resume when the socket
returns.

**AC-5 — It stays cute at any size.**
*Given* sizes 120×70, 360×170, 900×420, and a fullscreen 4K surface,
*when* a screenshot is taken at each size,
*then* highlights are visible, the outline scales with the eye (never thinner
than 1.2 px, never thicker than 2.5 % of the eye height), and no shape is
clipped.

## 7. Out of scope for v0.2

- A face, mouth, body, or any character beyond the eyes.
- Following the pointer on X11 or non-Hyprland compositors.
- Eye-tracking hardware, webcam input, audio reactions.
- Multi-user or networked control.
- GPU shaders; the cairo path stays the default.

## 8. Open questions (need a decision before build)

| # | Question | Recommended default |
|---|----------|---------------------|
| Q1 | Should `fullscreen` be a persistent mode or a temporary peek-on-keypress action? | Persistent `mode`, because S2 wants it while showing off; `ctl` toggles it. |
| Q2 | In `fullscreen`, may the eyes sit *behind* windows so they show only on the desktop? | No: layer `OVERLAY` above windows, `BACKGROUND` reserved for a future wallpaper mode (P2). |
| Q3 | Is `interactive` (focus stealing for `Escape`) acceptable at all? | Yes but off by default; a Hyprland keybind to `ctl overlay` is the primary exit. |
| Q4 | Which monitor does `fullscreen` take by default? | The one under the pointer at the moment of the switch, else the focused one. |
| Q5 | Do we keep the single-file layout? | Yes until v0.3; v0.2 adds at most one module (`docs/` stays documentation only). |

## 9. Current baseline vs. requirements

**M1, M2 and M3 are implemented** (2026-12-13). M1: D1–D3, C2, E2/E3, B2 and
`--selfcheck`. M2: A1–A3, A5, E5 and Q4. M3: C3, C4, B4, N1–N8 (see
[performance.md](performance.md)).

Fullscreen notes from the implementation:

- the surface keeps the `overlay` layer and is **cut to the eye pair**
  (`EyesView.fit_to_area`), then centred by the compositor: on a 1536×864
  output that is a 798×296 surface at `x = 369, y = 297`, with each eye
  300×242 px (28 % of the output height). Nothing else on the desktop is
  covered, so the bar and other panels need no special handling;
- this is not cosmetic: GTK composites the whole window every frame, so the
  full-output surface cost 13 ms per frame and 59 % of a core while tracking.
  The cut surface costs 2.6 ms (see [performance.md](performance.md));
- `KeyboardMode` cannot change after a layer surface is mapped, so a mode or
  `interactive` change rebuilds the surface and fades the new one in; this is
  what makes `Escape` work after `ctl fullscreen` at runtime.

C4 note: Hyprland publishes no global click event (`IPC` events cover windows
and workspaces only), so a click squint is limited to clicks that actually
reach the eyes, i.e. `fullscreen` with `interactive = true`.

N4 was rewritten from RSS to PSS: a GTK 4 process shows 180–190 MiB RSS because
libgtk, Pango and cairo pages are counted per mapping, while the real footprint
is 83–94 MiB. N2, N3 and N6 were re-stated after measurement; the old numbers
were guesses made before the first profile. N5 and N7 are now measured rather
than reviewed.

Already satisfied by v0.1.0: A4, B1, C1, D6 (checked by the scaling assertions
in `--selfcheck`), N8 (partly), N9 (no sockets other than the Hyprland and
control sockets).

Still open for v0.2: D4 (partial: no idle drift easing), D5, E4, A7, C5–C6.

## 10. Milestones

| Milestone | Contents | Done when |
|-----------|----------|-----------|
| M1 — sizing and shape | D1–D3, C2 refactor, `ctl status` fields | Sizes from the AC-5 set render correctly; parameters are live-editable |
| M2 — fullscreen | A1–A3, A5–A6, E5, Q1/Q4 decided | AC-1 and AC-2 pass on one output |
| M3 — life | C3, C4, B4, N1–N7 measured | AC-3 and AC-4 pass; a measurement note is committed ✓ |
| M4 — polish and ship | A7, E4, F1, F2, docs and README | Tag `v0.2.0`, autostart documented |
| Later | A8, C5–C6, D5, D7, F3, F4 | — |

## 11. How to verify

- Manual: a screenshot at each size in AC-5, saved under `docs/screenshots/`.
- Scripted: `python3 neo_eyes.py --selfcheck` renders nothing and checks the
  geometry grid, the linear scaling, and the config bounds; it exits non-zero
  on an overflow, a broken ratio, a missing gaze margin or a bad coercion.
- Measurement: `python3 neo_eyes.py --duration 60` under `top -p`, `ctl status`
  for the frame counters, and PSS from `/proc/<pid>/smaps_rollup`; results and
  method are recorded in [performance.md](performance.md).
