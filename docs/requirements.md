# neo-eyes — Requirements

**Document status:** shipped, v0.3.0 (M1–M5; includes the R1–R6 creature pass, the V12 theme pass, the Windows port and the Linux smart gaze / privacy shield)
**Baseline:** v0.1.0 (a single 1352-line `neo_eyes.py`); the program is now
the `neo/` package with `neo_eyes.py` as its entry point (see README)
**Owner:** @Vector88zr
**Last updated:** 2026-12-25

This document defines what neo-eyes must do before a release. It is the input
for implementation, so every requirement is written to be verifiable: either
by a test, by a measurement, or by an explicit manual check.

The headline of v0.2 is *presence*: the eyes should feel like a small creature
that lives on the desktop, and they should be able to take over a whole monitor
and look like the monitor itself has eyes. Sections G and 12 extend that
promise for the v0.3 look and the creature pass shipped in `v0.3.0`.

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
| A9 | P1 | `overlay` can be placed at `top`, `center` or `bottom`, or pinned to any of the four corners (`top-left`, `top-right`, `bottom-left`, `bottom-right`). `margin` insets from the chosen edge, or from both edges in a corner, and `ctl position <name>` moves the pair live. |

### B. Gaze and attention

| ID | Pri | Requirement |
|----|-----|-------------|
| B1 | P0 | Eyes track the pointer with frame-rate-independent easing; the current `LOOK_EASE` behaviour is the baseline. |
| B2 | P0 | Iris travel stays inside the sclera at every window size, with a visible margin of at least 8 % of the eye height at full deflection. |
| B3 | P1 | Smart gaze (Linux/Hyprland): `follow_window = true` glances at the focused window's title bar on focus change and, with `follow_bar`, alternates title-bar and bar glances while the pointer rests. The pointer stays primary and moving it wins immediately. (Windows keeps pointer-only gaze for now; supersedes the earlier prefer-window-centre sketch.) |
| B4 | P1 | Saccades: when the target jumps more than 25 % of the window width, the gaze moves in one quick motion (≤ 120 ms) instead of a long sweep. |
| B5 | P2 | Micro-saccades while idle: ±2 % involuntary drift, so the eyes never look frozen. |
| B6 | P1 | Privacy shield (Linux/Hyprland): close both eyes completely and quickly while the focused window matches `privacy_apps` (sensitive app classes) or `privacy_titles` (private/incognito title markers), or while `privacy_force = true`. Suppress blink, wander, gaze, breath and bloom; hold briefly and reopen after the trigger clears. `ctl privacy on\|off\|auto` is the shortcut; `ctl status` reports the category without the window title. On Windows only manual `privacy_force` is active for now. |

### C. Expressiveness ("cute")

| ID | Pri | Requirement |
|----|-----|-------------|
| C1 | P0 | Blinks stay random and occasionally doubled; the current distribution is the baseline. |
| C2 | P0 | All expressions are rendered from a single parameter set (`openness`, `lid_curve`, `pupil`, `tilt`), so new expressions do not add new draw code paths. |
| C3 | P1 | Drowsiness: after `sleep_after` seconds without pointer movement the lids fall to ~55 % and the pupils shrink; the first pointer movement wakes the eyes within 200 ms. |
| C4 | P1 | Squint on interaction: a click anywhere in the same output makes the eyes squint briefly (≤ 250 ms) when `reactive = true`. |
| C5 | P2 | Look-at-cursor-on-window: when `follow_window` is on, eyes glance at the active window's title bar on focus change. Implemented for Linux/Hyprland together with B3; Windows automatic attention is deferred. |
| C6 | P2 | Curious tilt: a small rotation of the eye pair when the pointer is far to one side. |

### D. Visual design and scaling

| ID | Pri | Requirement |
|----|-----|-------------|
| D1 | P0 | The drawing scales to any size from 80×60 px to 3840×2160 px with no clipping, no sub-pixel shimmer, and no layout change in proportions. |
| D2 | P0 | Separate tunables replace the hardcoded proportions: `eye_ratio` (rx/ry, default 1.06), `spread` (gap, default 0.05 of width), `pupil` (default 0.60 of iris), `max_eye` (px cap, default 0). |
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
| E4 | P1 | Presets: `ctl preset cute\|minimal\|kaiju` set a coherent bundle of values in one command. Implemented in `neo/config.py`. |
| E5 | P1 | Mode changes animate over 250 ms (fade or scale), unless `reduced_motion = true`. |

### F. Lifecycle

| ID | Pri | Requirement |
|----|-----|-------------|
| F1 | P1 | Start, stop, and autostart are documented and tested on Omarchy: a Hyprland `exec-once` line plus an Omarchy autostart hook. Implemented in `neo/autostart.py`: `o.launch_on_start` in `~/.config/hypr/autostart.lua` (the Lua form of `exec-once`; classic `hyprland.conf` gets `exec-once = ...`) and `~/.config/omarchy/hooks/post-boot.d/neo-eyes`. On Windows it writes a marker-guarded `neo-eyes.cmd` to the current user's Startup folder, preferring `pythonw.exe` (W5). |
| F2 | P1 | The process pauses rendering when the session is locked or the output is off (DPMS), and resumes without a restart. Implemented in `neo/power.py`: polls Hyprland `j/locked` and `j/monitors` (falling back to `hyprctl`), watches the output the surface is on, stops the frame clock while paused, and exposes the reason as `render` in `ctl status`. This is Hyprland-specific; on Windows the watcher timer is skipped and rendering stays on. |
| F3 | P2 | Packaging: AUR `neo-eyes` (or `-git`), installs a desktop entry and the config example. |
| F4 | P2 | A settings panel; implemented as `neo_eyes.py panel` (GTK 4 on Linux, Qt 6 on Windows; live preview, ctl-backed with config fallback). |

---

### G. The look (v0.3)

The redesign replaces the flat cartoon eye with a material that reads as a wet
sphere behind real eyelids, without leaving the theme system.

| ID | Pri | Requirement |
|----|-----|-------------|
| V1 | P0 | The eyeball reads as a sphere: a broad specular on the upper left, light falling away towards every edge rather than only the bottom, and a little iris colour bouncing into the lower lid. |
| V2 | P0 | The iris carries the identity: it fills 82 % of the eye height and the pupil 60 % of the iris; a bright ring just outside the pupil, tapered radial fibres, a collarette, a few crypts, a thin limbal rim and two soft highlights. Below a 16 px iris radius the texture is dropped, so small eyes stay clean instead of noisy. |
| V3 | P0 | The default and Omarchy palettes keep NEO's emerald identity: an accent is mixed *into* the emerald base rather than replacing it. Full built-in themes name their own iris material, but the same sphere, pupil, lid and seam rules keep every palette reading as NEO. |
| V4 | P0 | Eyelids follow the eyeball. A margin is an arc of the eye's own ellipse, anchored at the canthi; the lid surface is a dome of the eye's own dark emerald, lit on its crown, resting a little over the top of the iris and finished with a dark lash line — no skin, no face, no eyebrows. |
| V5 | P0 | A blink is a mask, never a squash: the iris stays round, both margins reach the midline together, and a shut eye shows no iris or pupil at all. |
| V6 | P0 | A completed blink returns to the resting frame byte for byte, and no state paints a pixel outside the eye bounds. |
| V7 | P0 | Blink, doze and squint share one lid pose with different weights: a blink moves both lids, a squint narrows symmetrically, and doze drops mostly the upper lid. A crease appears as the lid travels and a shut eye gets a bright, bowed seam that tapers into the canthi, not a ruler line. |
| V8 | P1 | Blinks vary: close and open durations drawn per blink (±15 %), an occasional double blink, and a few milliseconds of lag between the eyes. |
| V10 | P0 | The pair reads as a small creature: near-circular eyes (`eye_ratio` 1.06), a close-set pair (`spread` 0.05), a large bright iris (emerald in the default theme) with a large pupil, soft rounded lids of the eye's own coloured material, and a bright seam when shut. The resting look is cached, so the extra lid surface costs one blit, not a redraw. |
| V9 | P0 | Lid frames are paced at 30 Hz, and the redesign must not cost more than 1.3× the M3 frame budget in any mode — measured 1.21–1.23× at overlay size and 1.20–1.23× at fullscreen size (see [performance.md](performance.md)). |
| V11 | P1 | Colour overrides are independent: `accent` tints the iris, `sclera` replaces the eyeball base and `outline` replaces the edge. Each accepts `#rgb`/`#rrggbb`, or `none`/`auto` to return to the theme-derived material; empty values keep the default look byte-for-byte, and the pupil stays dark. |
| V12 | P1 | Themes are complete materials: `default` stays the emerald creature; the classic palettes and six Iranian-deity palettes (`mehr`, `anahita`, `tishtar`, `azar`, `bahram`, `sepandarmaz`) each name an iris base, sclera highlight and edge, with pupil, lids and seam derived by the same rules. Every theme builds a bright sclera, dark pupil, lit seam and a distinct iris; a custom `accent` still tints a full theme's iris. `auto`/`omarchy` mixes the desktop accent deeper into the emerald so theme switches read. |

## 5. Non-functional requirements

| ID | Requirement | Measurement |
|----|-------------|-------------|
| N1 | Idle CPU ≤ 2.5 % of one core, `overlay` mode, blink and drift on; ≤ 0.5 % once dozing; 0.14 % with `blink = false` | `/proc` CPU time over 30–60 s |
| N2 | Tracking CPU ≤ 18 % of one core, `overlay` mode; ≤ 30 % `fullscreen` | pointer moved in a circle at ~60 Hz for 15 s |
| N3 | `fullscreen` tracking ≤ 6 ms per frame at the cut surface size; 4K documented as a limit | per-frame CPU at the delivered frame rate |
| N4 | Memory < 100 MiB PSS in either mode | PSS after 5 min (RSS counts shared GTK pages per mapping and is not comparable) |
| N5 | Frame work < 8 ms; a frame is never queued twice | `ctl status` reports `draw` and `tick`, and the CPU:frame ratio is the rest |
| N6 | Startup to first frame < 800 ms | time from exec to the surface appearing in `hyprctl layers` |
| N7 | Cached surfaces never exceed the union of the eye bounding boxes, and the `fullscreen` surface is cut to the eyes rather than the output | code review + `hyprctl layers` |
| N8 | Missing Hyprland socket, missing `hyprctl`, missing layer-shell: log one line, still render, never crash | run with `HYPRLAND_INSTANCE_SIGNATURE` unset |
| N9 | No external network access, ever; the Windows control channel listens on loopback `127.0.0.1` only | `strace -f -e trace=network` shows no external connect; Windows endpoint review |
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

**AC-3 — It does not cost anything when you are away.**
*Given* either mode and 60 s without pointer movement,
*when* measured as `/proc` CPU time,
*then* blinking and drifting stay inside N1/N2, and once `sleep_after` passes
the eyes doze, stop blinking and emit no frame at all until the pointer moves
again.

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
| Q5 | Do we keep the single-file layout? | No — decided 2026-12-14. The renderer outgrew one file, so v0.3 splits it into the `neo/` package (bootstrap, cli/app, config, palette, geometry, view, render, selfcheck) with no behaviour change; `neo_eyes.py` stays the entry point and the byte-identical contact sheets guard the move. |

## 9. Current baseline vs. requirements

**The single file is now the `neo/` package** (split 2026-12-14, no visual
or timing change: the contact sheets are byte-identical, `--selfcheck`
passes).

**M1–M5 are implemented.** M1: D1–D3, C2, E2/E3, B2 and `--selfcheck`. M2:
A1–A3, A5, E5 and Q4. M3: C3, C4, B4, N1–N8 (see
[performance.md](performance.md)). M4 (2026-12-14): V1–V9, the visual
redesign. M5 (2026-12-21): A7, A9, E4, F1, F2, F4, V11, the monitors and
colour work, the panel, docs and the `v0.3.0` tag.

The redesign is held to its own invariants by `--selfcheck`: a half blink may
not stretch the pupil, a shut eye may not show the pupil, the margin has to be
a visible line across the eye, no state may paint outside the eye bounds, and a
completed blink must reproduce the resting frame exactly.

Measured cost of the redesign, with M3 re-measured back to back on the same
machine ([full method and tables](performance.md)):

- idle overlay with blinks and drift: 2.2–2.5 %, versus 1.5–1.7 % for M3;
- idle overlay with blinks only: 1.25 % (M3 0.83 %); 0.14 % with
  `blink = false`; 0.33 % once dozing;
- idle fullscreen: 4.1–4.6 %, versus 3.1–3.2 % for M3;
- tracking: 15.6–15.8 % of a core at overlay size (M3 12.7–12.8 %) and
  26.3–26.9 % fullscreen (M3 21.6 %), i.e. 3.1–3.2 ms and 5.3–5.4 ms per frame
  against 2.6 ms and 4.4 ms for M3 — **1.2×** in both modes, the price of the
  larger cached sphere and the lid pass;
- startup 0.48–0.67 s, PSS 85–91 MiB.

N1, N2 and N3 were re-stated after this measurement, and the reason is worth
naming: on this host a **bare** GTK 4 layer surface of the same size, painting
one antialiased ellipse per frame, costs ~2.5 ms per composited frame at
360×170 and ~3.0 ms at 798×296 (`tools/frame_floor.py`). Our own `draw` is 0.1 ms of that. CPU therefore
tracks the number of frames, not the amount of drawing: 0.5 % idle with
blinking would need a frame to cost under 1 ms, which nothing on this GTK
stack does. The earlier M3 note recorded 0.3–0.5 % idle; that does not
reproduce today even on the M3 commit (1.5–1.7 %), so the new targets are the
dozing floor plus the frame-based budget in N5.

Fullscreen notes from the implementation:

- the surface keeps the `overlay` layer and is **cut to the eye pair**
  (`EyesView.fit_to_area`), then centred by the compositor: on a 1536×864
  output that is a 798×296 surface at `x = 369, y = 297`, with each eye
  300×242 px (28 % of the output height). Nothing else on the desktop is
  covered, so the bar and other panels need no special handling;
- this is not cosmetic: GTK composites the whole window every frame, so the
  full-output surface cost 13 ms per frame and 59 % of a core while tracking.
  The cut surface costs 3.8 ms per frame on M3 and 4.9 ms with the redesigned
  material (see [performance.md](performance.md));
- `KeyboardMode` cannot change after a layer surface is mapped, so a mode or
  `interactive` change rebuilds the surface and fades the new one in; this is
  what makes `Escape` work after `ctl fullscreen` at runtime.

Multi-monitor note: with `monitor` empty, `overlay` and `fullscreen` follow the pointer to whichever output it enters. GTK 4 has no pointer-to-monitor lookup on Wayland, so the global pointer point from `cursorpos` is matched against each `GdkMonitor`'s logical geometry; outputs are matched by connector so hotplugging and rebuilt monitors keep working, and a connector name in `monitor` pins the pair to that output. A8 (`screen = "all"`, independent pairs on every output) remains open.

C4 note: Hyprland publishes no global click event (`IPC` events cover windows
and workspaces only), so a click squint is limited to clicks that actually
reach the eyes, i.e. `fullscreen` with `interactive = true`.

N4 was rewritten from RSS to PSS: a GTK 4 process shows 180–190 MiB RSS because
libgtk, Pango and cairo pages are counted per mapping, while the real footprint
is 85–91 MiB. N1, N2, N3 and N6 were re-stated after measurement; the old
numbers were guesses made before the first profile, and N1/N2/N3 were guesses
about a platform floor that turned out to be ~2.5 ms per frame. N5 and N7 are
now measured rather than reviewed.

Already satisfied by v0.1.0: A4, B1, C1, D6 (checked by the scaling assertions
in `--selfcheck`), N8 (partly), N9 (no sockets other than the Hyprland and
control sockets).

Deferred after `v0.3.0`: C6 (curious tilt), D7 (blush and lashes) and F3
(AUR packaging). A8 (all outputs, `screen = "all"`) and D5 (`single`/`grid`
compositions) are parked at the very end of the roadmap, after those. A7, E4,
F1, F2, F4 and V11 have landed; D4's idle-drift easing note is superseded by
the R5 glance saccades, V12 (theme redesign and Iranian-deity palettes)
landed after the `v0.3.0` tag, and the Windows port (W1–W8) landed on
2026-12-22; the native cmd/PowerShell setup (W9) landed on 2026-12-23, and
the Qt 6 Windows backend with the shared core (W10) landed on 2026-12-25.
Linux smart gaze (B3/C5) and the privacy shield (B6) landed on 2026-12-25;
the Windows automatic attention/privacy provider is deliberately deferred, so
Windows keeps pointer-only gaze and manual `privacy_force` for now.

## 10. Milestones

| Milestone | Contents | Done when |
|-----------|----------|-----------|
| M1 — sizing and shape | D1–D3, C2 refactor, `ctl status` fields | Sizes from the AC-5 set render correctly; parameters are live-editable |
| M2 — fullscreen | A1–A3, A5–A6, E5, Q1/Q4 decided | AC-1 and AC-2 pass on one output |
| M3 — life | C3, C4, B4, N1–N7 measured | AC-3 and AC-4 pass; a measurement note is committed ✓ |
| M4 — the look | V1–V9, contact sheet, measured cost | The eyes read as spheres with real lids at every size; `--selfcheck` holds the invariants ✓ |
| M5 — polish and ship | A7, A9, E4, F1, F2, F4, V11, docs and README | Tag `v0.3.0`; autostart documented ✓ |
| Platform — Windows port | W1–W8: window fallback, Qt logical pointer/window tracking with DPI, TCP control, Startup launcher, platform paths | Offscreen selfcheck covers both control endpoints and Windows startup; Linux/Wayland behaviour unchanged ✓ (2026-12-22) |
| Platform — native Windows setup | W9–W10: cmd/PowerShell installer and launcher without MSYS2, minimal cairo runtime + PySide6, shared core with Qt/GTK backends, matching Python/.venv | Installer script, runtime discovery and backend selection covered by selfcheck; real Windows run still manual |
| Feature — Linux smart gaze + privacy | B3/C5/B6: Hyprland attention provider, config/ctl/panel/status, forced-shut lids, docs and selfcheck | Selfcheck covers parsing, matching, gaze targets, closure rendering and release hold ✓ (2026-12-25; Windows automatic detection deferred) |
| Later | C6, D7, F3; then D5 and A8 at the end | — |

## 11. How to verify

- Visual: `python3 tools/contact_sheet.py` renders every size and lid state
  at 1:1 into `docs/screenshots/` (size ramp, overlay states, fullscreen
  states, classic and Iranian-deity palettes, the window stage and the breath/bloom) — the manual
  half of AC-5, and the sheet that has to be reviewed before the look is
  called done. The design review script under
  `.opencode/skills/neo-creature-design/scripts/` renders the same look at 2×
  plus a life grid.
- Scripted: `python3 neo_eyes.py --selfcheck` renders nothing and checks the
  geometry grid, the linear scaling, and the config bounds; it exits non-zero
  on an overflow, a broken ratio, a missing gaze margin or a bad coercion.
  It also checks the platform defaults, Windows backend selection, the
  layer-shell fallback (including that the renderer and eye cap follow the
  effective window mode), the Win32 helper fallbacks, `pythonw.exe` launcher
  selection, the Windows Startup install/remove round-trip and both control
  endpoint kinds (Unix socket and loopback TCP) inside temp directories.
  It also checks the smart-gaze/privacy settings, Hyprland active-window,
  bar and monitor reply parsing, privacy matching and own-window filtering,
  focus/bar target selection, pointer override, complete forced-shut lid
  rendering with no iris leak, the still closed floor and the release hold.
- Measurement: `python3 tools/perf.py LABEL SECONDS -- <args>` (CPU, frames,
  PSS, startup, the app's own timers), `tools/frame_floor.py` for the GTK floor,
  and `ctl status` for the live counters; results and method are recorded in
  [performance.md](performance.md).

## 12. The creature pass (R1–R6)

The v0.4 brief turns the pair from realistic eyes into a cute, living digital
creature: near-circular eyes, large vibrant emerald irises, soft coloured
lids, an atmospheric background, delivered in six reviewable steps.

Decisions taken with the user before R1:

- **Q6 — environment.** The dark, softly glowing backdrop with sparse
  particles lives in a normal app window that the user can fullscreen
  themselves (F11 / Super+F). The window background may derive from the iris
  colour or be pure black. (This replaces the v0.2 "fullscreen is a cut layer
  surface" behaviour in R3.)
- **Q7 — proportions.** `eye_ratio` 1.06 with a large pupil. R1 set
  `pupil` 0.52, a 70 % iris and an 8 % gaze margin; the R4 look review
  enlarged the iris to 82 % of the eye height, the pupil to 0.60 and the gaze
  margin to 5 % so the ring around the pupil stays wide enough to read.
- **Q8 — lids.** Lids are coloured, not skin-toned, with a bright closed seam.
  The v0.3 "no skin colour" rule is retired; lids are still a mask anchored at
  the canthi and never a squash.
- **Q5 (revised) — structure.** The single file is replaced by the `neo/`
  package (`neo_eyes.py` stays the entry point); a professional project
  layout, done in `2b4cbe7`.

R3 details: mode `window` is a normal GTK window (titled `neo-eyes`, resizable,
with the default input region — `click_through` and `interactive` belong to
the layer-surface modes). `F11` toggles fullscreen, `Escape` or a double click
leaves it, and `Super+F` works through the compositor. The pair is capped at
48 % of the window height. `backdrop = "glow"` paints an opaque, deterministic
stage derived from the iris and outline colours (pool of light behind the
pair, faint bottom mist, vignette, 26 dust motes and soft bokeh kept out of
the eyes); `backdrop = "black"` keeps the stage pure black but keeps the dust.
The stage is one cached surface per window size and palette; a frame is one
stage blit plus the cached eyes. In window mode `WindowTracker` falls back to
`hyprctl clients` to find the window's own rectangle for gaze direction.

| Step | Contents | State |
|------|----------|-------|
| R1 — geometry | rounder eyes, closer pair, larger iris and pupil, gaze reach recomputed | ✓ |
| R2 — material | coloured lid dome with lit crown and dark lash, bright tapered seam when shut, crisper glints, mint sclera bounce | ✓ |
| R3 — window + environment | normal resizable window, F11/Super+F fullscreen, atmospheric background baked into the cache, sparse particles | ✓ |
| R4 — creature look | storybook material and states (Pass A): 82 % emerald iris, 60 % near-black pupil, mint sclera, deep forest-teal outline, emerald hood with lit crown and mint rim, glowing shut seam, no hood while open, mirrored squint | ✓ |
| R5 — life | breathing pupil, occasional glances, a wake/click bloom; all driven by the existing ticks, drawn only when the picture changes (Pass B) | ✓ |
| R6 — docs, perf, sheets | contact sheets regenerated, measurements restated, README/docs, corner placements (A9) | ✓ |

R4 details (Pass A, after studying the user's reference sheet): the sclera is
a mint-cream derived from the iris rather than the theme's cold white; the
outline is a deep forest-teal at low alpha (no outline at all in window mode,
where the stage carries the edge); the iris body is one soft rise to a bright
outer ring with a thin dark limbus, a lit collarette, fainter fibres, a lower
bounce crescent and a crisp large catchlight plus a four-point sparkle; the
pupil is near-black with a quiet floor reflection. While the eye is open
there is no hood or lash line at all: the user chose a clean round opening,
so `REST_UPPER` is 0 and the resting lid cache is skipped. The lower lid is
nearly the sclera while the eye is half closed and becomes the same dome as
the upper one once the lids meet;
the shut seam sits below centre, bows like a smile, tapers inside the canthi
and is followed by a soft bloom. A squint slopes both margins inwards
(mirrored tilt, ±0.10 rad), and a doze drops the upper lid to 75 % with the
lower following. `--selfcheck` now also asserts the creature proportions and
material (iris ≥ 75 % of the eye, pupil in 0.54–0.68, mint sclera, dark
emerald hood, seam brighter than the hood, a lit lower iris, a visible sclera
ring and a mirrored squint).

R5 details (Pass B): a still, awake creature breathes — one slow swell of the
pupil (5 % of its radius) every 8–15 s, quantised into twelve drawn steps so
a breath costs a handful of frames instead of a second of 30 Hz animation, and
served from nine cached iris sprites so even a breath frame is a blit.
While the pointer is still it glances: a saccade to a random point within
`gaze_reach`, a short hold, then back to centre, about every four seconds
(`wander = true` is now the default). Waking from a doze, or being clicked,
lights a bloom — the iris body brightens towards its own light while the
limbus stays dark, and a mint ring rises inside the eye's rim — which holds
for a fifth of a second and settles over about 1.5 s; it is a cached surface,
so a glowing frame is one extra paint. `reduced_motion` holds the breath and
the bloom. Only steps in the breath or the bloom request a frame, and
`--selfcheck` asserts the pupil range across a breath, its pacing, the bloom's
rise and exact settle, the glance's reach and return, and that no life frame
paints outside the eye.

R6 details: the pass closes with the sheets and the numbers.
`tools/contact_sheet.py` regenerates every sheet in `docs/screenshots/` (size
ramp, overlay states, fullscreen states, classic and deity palettes, the window stage)
and now also `life.png` (rest, a breath at its peak, the bloom on glow and on
black); the design review script adds `life-grid.png`. Running the whole set
against the R6 tree reproduces the R4 sheets byte-for-byte — the life work is
motion only, the resting look is unchanged. Measurements are restated in
[docs/performance.md](performance.md), including the honest caveat that the
GTK paint floor had drifted from 2.5 to 3.8 ms/paint between sessions, so the
frame counts, not the absolute CPU percentages, are what compare across days.
`overlay` also gained the four corner placements (A9) in this step.

V11 details: `accent`, `sclera` and `outline` are all colour overrides in
`config.toml`, the CLI and `ctl` (with `none`/`auto` to reset), and all three
have a colour swatch and auto reset in the panel's Look page. `accent` tints the iris (mixing into the emerald base in the legacy and
Omarchy palettes, or into a full theme's iris base); a custom `sclera` becomes the highlight and
its shadow is shaded from that same hue instead of the iris; a custom
`outline` is used as chosen, the pupil keeps the derived dark base, and the
lids blend the chosen edge. `ctl status` lists each override (`auto` or the
value), and `--selfcheck` checks the coercion, that the overrides are
independent, and that a custom sclera reaches the rendered pixel.

V12 details (2026-12-21): `Theme` in `neo/palette.py` now carries optional
`iris`, `sclera` and `sclera_hint` fields alongside `accent` and `outline`.
`default` keeps the original derivation byte-for-byte; the five classic
palettes (`matrix`, `midnight`, `mono`, `amber`, `rose`) and the six
Iranian-deity palettes (`mehr`, `anahita`, `tishtar`, `azar`, `bahram`,
`sepandarmaz`) name their own material. The pupil, lids and seam remain
derived, so custom colour overrides keep working unchanged. `auto`/`omarchy`
uses a deeper accent mix (`OMARCHY_TINT`) while staying emerald-rooted.
`--selfcheck` checks every theme builds a coherent material, the deity themes
are present, their irises are distinct and a custom accent tints a full
theme's iris. `docs/screenshots/themes.png` and `deities.png` are rendered by
`tools/contact_sheet.py`.

M5 details (2026-12-21): the polish and ship pass closes the release with tag
`v0.3.0`. The version reported by `--version` and `ctl status` is `0.3.0`; the
README, the requirements status, the panel screenshot and the performance
notes match the shipped tree. Presets, the Omarchy/Hyprland autostart hooks,
lock/DPMS pausing, multi-monitor pointer following, the settings panel and
custom colours are documented alongside the existing features. AUR packaging
(F3) is deliberately deferred to a later pass.

## 13. Windows port (2026-12-22)

The renderer, themes, geometry, panel and config model stay platform-neutral;
only desktop integration is selected per platform. The Windows port keeps the
same single-instance app, `ctl` protocol and settings panel.

| ID | Pri | Requirement |
|----|-----|-------------|
| W1 | P0 | `neo/platform.py` owns platform facts: `DEFAULT_MODE` is `window` on Windows and `overlay` elsewhere, config lives in `%APPDATA%\neo-eyes\config.toml` on Windows (`~/.config/neo-eyes/config.toml` on POSIX), runtime state and the control endpoint live in `%LOCALAPPDATA%\neo-eyes\run` on Windows, and background launches prefer `pythonw.exe` when it exists. |
| W2 | P0 | `neo/gtk.py` treats `Gtk4LayerShell` and `GLibUnix` as optional; `Gtk4LayerShell` is only required on Wayland. Without layer-shell (always on Windows), `overlay` and `fullscreen` requests fall back to `window` mode with one log line and a `ctl status` note instead of exiting, and Unix signal setup falls back to Python `signal` handlers. |
| W3 | P0 | On Windows a Qt 6 (PySide6) window backend paints the shared cairo renderer into a `QImage` buffer, scaled by the device pixel ratio; both the pointer (`QCursor.pos`) and the window rectangle (`mapToGlobal`) use Qt's logical coordinate space, so the gaze lines up on mixed-DPI monitors. The optional GTK 4 fallback keeps the Win32 `GetCursorPos` / `FindWindowW` + `GetClientRect`/`ClientToScreen` helpers with `GetDpiForWindow`/`GetDpiForMonitor` scaling, using only `ctypes` from the standard library. |
| W4 | P0 | The control channel uses `AF_UNIX` on POSIX and a loopback TCP listener on `127.0.0.1` on Windows, publishing the chosen port in `control.port`; `ctl`, `probe_control` and the panel use the same protocol, and stale endpoint files are replaced on start and removed on quit. Commands that request an unavailable layer mode report the effective window mode. |
| W5 | P0 | Windows autostart manages a marker-guarded `neo-eyes.cmd` launcher in `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`: install is idempotent, status reports the state, remove deletes only a launcher written by neo-eyes, and a foreign file is never overwritten. |
| W6 | P0 | Linux/Wayland behaviour is unchanged: gtk4-layer-shell, Hyprland pointer/window IPC, Omarchy theme following and hooks, `AF_UNIX` control and lock/DPMS pausing remain the defaults. On Windows the Hyprland lock/DPMS watcher is skipped and Omarchy theme lookup falls back to the default palette without warnings unless `theme = "omarchy"` was explicitly chosen. |
| W7 | P0 | The Qt panel (`neo/qt_panel.py`) mirrors the GTK panel on Windows: live cairo preview, Look/Place/Life pages, Refresh and Start/Quit buttons, config polling, and detached start with `DETACHED_PROCESS` and `pythonw.exe` when available; its preview uses the same platform window tracker. |
| W8 | P1 | `--selfcheck` and the docs cover the platform layer without needing a Windows session: mode fallback, config template default, `pythonw.exe` selection, Startup formatting/install/remove, and both Unix-socket and loopback-TCP control endpoints in temporary directories. Linux/Omarchy hook checks are skipped on Windows (autostart is covered by the Startup-folder checks there). |
| W9 | P0 | Native Windows setup and launch from cmd.exe/PowerShell without an MSYS2 shell: `install_windows.cmd` (PowerShell bootstrap) fetches the gvsbuild archive, extracts only the nine cairo DLLs and the pycairo wheel into `%LOCALAPPDATA%\neo-eyes\cairo`, installs a matching per-user 64-bit CPython if needed, creates a checkout `.venv`, installs pycairo and PySide6-Essentials, and runs `--selfcheck` plus a cairo/Qt import check; `neo_eyes.cmd` launches through that environment; `neo/windows.py` puts the cairo runtime (`NEO_EYES_CAIRO_ROOT` or the per-user default) and, when present for the optional `--backend gtk` fallback, the GTK runtime DLL, typelib, schema and pixbuf-loader paths (including `NEO_EYES_GTK_ROOT` and MSYS2/conda prefixes) on the DLL search path before imports, and `--selfcheck` covers the discovery. |
| W10 | P0 | The shared core (`neo/runtime.py`) is toolkit-independent; `--backend auto|qt|gtk` selects Qt 6 (Windows default when PySide6 is importable) or the GTK 4 backend (Linux default), and Linux/Wayland behaviour and the GTK backend remain unchanged. |

Known Windows limitation: session-lock and DPMS pausing are Hyprland-only
(F2); Windows keeps rendering while the session is rendered. `overlay` and
`fullscreen` remain Wayland layer-shell modes and are not available as
borderless/transparent overlays on Windows; `window` and its F11 fullscreen
are the supported presentation there.


## 14. Smart gaze and privacy shield (Linux, 2026-12-25)

This pass adds desktop awareness on top of pointer gaze without changing the
shared renderer or the Windows default behaviour.

| Key / surface | Behaviour |
|---------------|-----------|
| `follow_window` (default `true`) | On focus change, glance at the focused window's title bar for about 0.9 s; while the pointer rests, the title bar is one of the smart glance targets. Moving the pointer cancels the focus glance immediately. |
| `follow_bar` (default `true`) | While the pointer rests, glance at the bar on the eyes' output (the nearest bar if several). Bar rectangles come from the monitor's `reserved` margin, falling back to `j/layers` geometry offset by each monitor's origin. |
| `privacy_shield` (default `true`) | Enables automatic matching on Linux/Hyprland. |
| `privacy_apps` | Case-insensitive substring patterns matched against the focused window's class and initial class. Defaults cover common password managers and keyrings (`keepassxc`, `bitwarden`, `1password`, `seahorse`, `kwallet`, ...). |
| `privacy_titles` | Case-insensitive substring patterns matched against the focused window's title. Defaults include `incognito`, `inprivate`, `private window`, `private browsing`, plus a few localized variants. |
| `privacy_force` / `ctl privacy on\|off\|auto` | Manual shut-eyes switch, active on every platform including Windows. `on` forces closed; `auto` returns to window-based matching. |
| `ctl status` | Reports `privacy open`, `privacy disabled`, or `privacy closed (sensitive app\|private window\|manual)`, never the window title. |

Implementation notes:

- `neo/attention.py` polls `j/activewindow` every 0.25 s and monitor/bar
  geometry every 5 s over the Hyprland command socket, with a throttled
  `hyprctl` fallback and an inert `NullAttention` on Windows. neo-eyes' own
  windows are ignored as focus/privacy targets.
- Forced closure eases both lids to meet in roughly 0.2 s; at full closure
  the iris/pupil are completely hidden. While held, blink, wander, gaze,
  breathing, bloom and mood animation are frozen and the frame loop settles
  to zero frames. Releasing waits 0.35 s before reopening.
- Privacy matching is a useful heuristic, not a security boundary: a
  mislabeled window class/title can miss or over-trigger. Users can tune both
  lists in `config.toml`, through `ctl`, or restore defaults with `auto`.
- Windows automatic attention/privacy detection is deliberately deferred;
  the config keys parse there and `privacy_force` works manually.
- `--selfcheck` covers config coercion and templates, Hyprland reply parsing,
  privacy matching, bar/title-bar target selection, pointer override, forced
  closure pixel equality and the release hold.
