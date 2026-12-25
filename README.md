# neo-eyes

<p align="center">
  <img src="assets/eyes.png" width="440" alt="neo-eyes">
</p>

A tiny pair of eyes that follow your pointer on Wayland — an `xeyes` for the
modern desktop. Python, one transparent layer-shell surface with GTK 4 on
Linux, and a normal resizable Qt 6 window on Windows — both drawing the same
cairo renderer.

## Features

- **Follows the pointer** with smooth, frame-rate independent easing
- **Smart gaze** (Linux/Hyprland): while the pointer rests it glances at the
  focused window's title bar and the top bar (`follow_window`, `follow_bar`);
  a focus change gives the new title bar a quick look, and moving the pointer
  takes over at once
- **Privacy shield** (Linux/Hyprland): when a sensitive app (password
  manager, keyring) or a private/incognito browser window is focused, the
  eyes snap shut, stay still, and reopen shortly after focus leaves
  (`privacy_shield`, `privacy_apps`, `privacy_titles`). `ctl privacy on|off|auto`
  forces them shut by hand everywhere, including Windows; automatic
  window-based detection is Linux/Hyprland-only for now
- **Follows across monitors**: with `monitor` empty, overlay and fullscreen
  move to whichever output the pointer enters; set a connector name (for
  example `monitor = "HDMI-A-1"`) to pin the pair to one output
- **Scalable shape**: one eye ratio, gap and pupil size, from a 80×60 px
  badge to a whole monitor; the geometry is a pure function, checked by
  `--selfcheck`
- **Fullscreen mode**: fill an output so the monitor itself seems to have
  eyes, below the bar, with a fade in and out — leave it with `Escape`
  (when `interactive`), a double click, or `ctl overlay`
- **Window mode**: a normal, resizable app window with a dark stage behind the
  creature — a pool of iris light, faint ground mist, a vignette and sparse
  dust, kept clear of the eyes. Press `F11` (or `Super+F`) to fullscreen it;
  `Escape` or a double click leaves fullscreen. `backdrop = "black"` keeps the
  stage pure black
- **Click-through overlay**: transparent, always on top, never in the way
  (Linux/Wayland layer shell)
- **Windows support**: the same renderer and settings run as a normal Qt 6
  (PySide6) window on Windows 10/11, with cairo painting straight into a
  `QImage` buffer. The pointer (`QCursor.pos`) and the window rectangle
  (`mapToGlobal`) both come from Qt's logical desktop coordinates, so the
  gaze lines up on mixed-DPI monitors; changes still go over `ctl`/the panel
  through a loopback control channel, and autostart uses the Startup folder.
  The Win32 `ctypes` helpers serve the optional GTK 4 fallback backend
  (`--backend gtk`)
- **Theme aware**: picks up the Omarchy accent colour and light/dark mode,
  mixing it deeper into the iris so a desktop theme switch reads clearly, and
  follows live when you switch themes
- **Built-in palettes**: six classic themes (`default`, `matrix`, `midnight`,
  `mono`, `amber`, `rose`) and six Iranian-deity themes — `mehr` (Mithra, sun
  and covenant, gold), `anahita` (waters, turquoise), `tishtar` (rain and
  stars, ice blue), `azar` (sacred fire, ember), `bahram` (victory, ruby) and
  `sepandarmaz` (earth and devotion, amethyst). Each theme carries its own
  iris, sclera and edge material
- **Custom colours**: `accent` tints the iris, `sclera` sets the eye's white
  and `outline` its edge; each accepts `#rrggbb`/`#rgb`, or `none`/`auto` to
  return to the theme-derived material
- **Presets**: `ctl preset cute|minimal|kaiju` sets a coherent bundle of
  shape, placement and life values in one command
- **Alive**: blinks, snaps its gaze on big pointer jumps, squints when you
  click it, and dozes off with half-closed lids after `sleep_after` seconds of
  stillness (any movement wakes it within 200 ms). While it is still it keeps
  breathing — a slow pupil swell every 8–15 seconds — glances around and then
  comes back to you, and wakes with a soft bloom of light
- **A small creature, not a cartoon**: near-circular eyes with a cream
  sclera, a large bright iris (emerald in the default theme) that fills most
  of the opening, a huge near-black pupil, a deep coloured edge and soft lids
  of the eye's own material — no hood at all while the eye is open, so it
  reads as a clean round creature, and a bright, smiling seam when shut. A
  blink masks the eye instead of squashing it, so the iris stays round
- **Change it while it runs**: edit the config (applied within a second) or
  talk to the running instance with `ctl`
- **Pauses when you are away** (Linux/Hyprland): stops its frame clock
  while the session is locked or the eye's output is off (DPMS), and resumes
  without a restart; `ctl status` shows `render paused (…)` while stopped
- **A small settings panel**: `python3 neo_eyes.py panel` opens a settings
  window (GTK 4 on Linux, Qt on Windows) with a live preview of the real
  renderer — theme, accent, sclera, outline, shape, placement and life
  toggles, with Refresh and Quit eyes buttons. Changes apply live when the
  eyes are running and are saved to the config either way
- **Lightweight**: cached eye surfaces, a frame clock that only runs while
  something moves, lids paced at 30 Hz, and a surface cut to the eyes
  themselves — measured ~2 % of a core at rest and a few ms per frame while
  tracking ([numbers](docs/performance.md))

## Requirements

- **Linux/Wayland**: Hyprland (pointer position comes from the Hyprland IPC
  socket), GTK 4, PyGObject, pycairo, gtk4-layer-shell
- **Windows 10/11**: PySide6-Essentials (Qt 6) and pycairo with a minimal
  cairo runtime (nine DLLs, about 6 MB) — no GTK, no PyGObject and no
  gtk4-layer-shell needed. A one-command native installer provisions it and
  Python without MSYS2 and without administrator rights. GTK 4 with
  PyGObject is only needed for the optional fallback backend, whose Win32
  pointer/window helpers use the standard library's `ctypes`.
- Python 3.11+

On Arch:

```sh
sudo pacman -S python-gobject python-cairo gtk4 gtk4-layer-shell
```

On Windows open **cmd.exe** or **PowerShell** in the checkout and run the
native installer — no MSYS2 shell and no administrator rights:

```bat
install_windows.cmd          :: cmd.exe
.\install_windows.cmd       :: PowerShell
```

In PowerShell, prefix commands in the checkout with `.\` (for example
`.\neo_eyes.cmd`).

The first run downloads the gvsbuild archive into
`%LOCALAPPDATA%\neo-eyes\downloads`, extracts only the nine cairo DLLs and
the pycairo wheel to `%LOCALAPPDATA%\neo-eyes\cairo`, and — if no installed
64-bit CPython matches that wheel — installs the matching python.org Python
for the current user under `%LOCALAPPDATA%\neo-eyes\python-<tag>`. It then
creates `.venv` in the checkout, installs pycairo and PySide6-Essentials,
and runs `--selfcheck` plus a cairo/Qt import check.

Advanced options live on the PowerShell script:
`powershell -ExecutionPolicy Bypass -File tools\install_windows.ps1`
accepts `-Reinstall`, `-GtkVersion latest` (the gvsbuild release tag),
`-GtkArchive <zip>` and `-Python <path>`. An existing MSYS2 UCRT64 GTK 4
setup still works for the fallback backend: run
`C:\msys64\ucrt64\bin\python.exe neo_eyes.py --backend gtk` from
cmd/PowerShell and the UCRT64 DLL/typelib folders are discovered
automatically (and `neo_eyes.cmd` picks up an installed GTK runtime in
`%LOCALAPPDATA%\neo-eyes\gtk4` for the fallback).

## Run

```sh
python3 neo_eyes.py
```

On Windows, after `install_windows.cmd`, start and control it from cmd or
PowerShell with the native launcher (it uses the checkout's `.venv`; the
cairo runtime in `%LOCALAPPDATA%\neo-eyes\cairo` is found automatically):

```bat
neo_eyes.cmd
neo_eyes.cmd ctl status
neo_eyes.cmd --selfcheck
neo_eyes.cmd --backend gtk          :: optional fallback if GTK 4 is present
```

You can also run `python neo_eyes.py` (or `py neo_eyes.py`) directly when
your Python environment already has Qt/cairo (or GTK 4). `--backend auto`
(the default) chooses Qt on Windows when `PySide6` is importable and GTK
otherwise (Linux defaults to GTK); `--backend qt` or `--backend gtk` force
one. Stop it with `Ctrl+C`, `neo_eyes.py ctl quit`, or `pkill -f neo_eyes.py`
on Linux.

The first run writes a commented config to `~/.config/neo-eyes/config.toml`
on Linux, and to `%APPDATA%\neo-eyes\config.toml` on Windows. On Windows
`mode` defaults to `"window"`; an `overlay` or `fullscreen` request logs a
notice and runs in a normal window, because gtk4-layer-shell is Wayland-only.
`F11` / `Super+F` toggles fullscreen in the window on both platforms.

## Autostart

```sh
python3 neo_eyes.py autostart install          # both hooks
python3 neo_eyes.py autostart status
python3 neo_eyes.py autostart remove           # undo both
```

This installs two independent startup hooks:

- the Omarchy post-boot hook,
  `~/.config/omarchy/hooks/post-boot.d/neo-eyes`, an executable script that
  starts neo-eyes detached after the desktop is up;
- the Hyprland autostart line in `~/.config/hypr/autostart.lua`,
  `o.launch_on_start("/usr/bin/python3 /path/to/neo_eyes.py")` — the Lua
  equivalent of `exec-once` in current Omarchy. If only a classic
  `~/.config/hypr/hyprland.conf` exists, an `exec-once = ...` line is added
  there instead.

`autostart install hook` and `autostart install hyprland` install one at a
time. Both are idempotent, leave the rest of the file alone, and `remove`
restores it; an unrelated hook file is never overwritten. Since neo-eyes is
single-instance, a login that runs both hooks is harmless. Changes apply at
the next login — start it now with `python3 neo_eyes.py` or the panel's
**Start eyes** button.

On Windows the same command manages a Startup-folder launcher (use
`neo_eyes.cmd autostart ...` after the native install):

```bat
neo_eyes.cmd autostart install startup
neo_eyes.cmd autostart status
neo_eyes.cmd autostart remove
```

It writes a marked `neo-eyes.cmd` into
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`, preferring
`pythonw.exe` when present so no console window appears at login. A file
without the neo-eyes marker is never overwritten, and `remove` deletes only
that launcher.

## Change settings

Everything can be changed at runtime. Edit the config file and save — the
change is picked up in about a second:

```toml
theme = "matrix"    # classic or deity: see `--list-themes`
accent = ""         # iris tint, e.g. "#7dd3fc"; empty = the theme accent
sclera = ""         # eye white, e.g. "#f4d7e8"; empty = the theme sclera
outline = ""        # eye edge, e.g. "#301a24"; empty = the theme edge
size = "420x200"
eye_ratio = 1.06
spread = 0.05
pupil = 0.60
max_eye = 0
position = "center"
margin = 72
fps = 60
opacity = 1.0
blink = true
wander = true
shadow = true
click_through = true
mode = "overlay"      # overlay | fullscreen | window
                      # (window is the default and fallback on Windows)
backdrop = "glow"     # window mode: glow | black
interactive = false
reduced_motion = false
sleep_after = 60
reactive = true
follow_window = true      # glance at the focused window's title bar (Linux)
follow_bar = true         # glance at the top bar when the pointer rests (Linux)
privacy_shield = true     # close the eyes for sensitive/private windows (Linux)
privacy_force = false     # manually force the eyes shut (all platforms)
privacy_apps = ["keepassxc", "bitwarden", "1password"]  # sensitive window classes
privacy_titles = ["incognito", "inprivate", "private window"]  # private markers
# config.toml starts with the full built-in lists; "auto" in ctl restores
# them, while "none" or [] empties a list
```

or use the control socket:

```sh
python3 neo_eyes.py ctl status
python3 neo_eyes.py ctl preset cute    # the default creature, overlay top
python3 neo_eyes.py ctl preset minimal # a small, quiet badge
python3 neo_eyes.py ctl preset kaiju   # giant eyes across the output
python3 neo_eyes.py ctl theme matrix
python3 neo_eyes.py ctl theme anahita    # a deity palette
python3 neo_eyes.py ctl accent '#ff2d95'
python3 neo_eyes.py ctl sclera '#f4d7e8'
python3 neo_eyes.py ctl outline '#301a24'
python3 neo_eyes.py ctl sclera none          # back to the theme sclera
python3 neo_eyes.py ctl size 420x200
python3 neo_eyes.py ctl eye_ratio 1.1
python3 neo_eyes.py ctl spread 0.2
python3 neo_eyes.py ctl pupil 0.5
python3 neo_eyes.py ctl position center      # or a corner: top-right
python3 neo_eyes.py ctl blink off
python3 neo_eyes.py ctl fullscreen    # eyes on the whole output, or: ctl overlay
python3 neo_eyes.py ctl window        # normal app window with the stage
python3 neo_eyes.py ctl backdrop black
python3 neo_eyes.py ctl interactive on
python3 neo_eyes.py ctl sleep_after 0   # never doze off
python3 neo_eyes.py ctl privacy on       # force the eyes shut now
python3 neo_eyes.py ctl privacy auto     # return to window-based privacy
python3 neo_eyes.py ctl follow_window off
python3 neo_eyes.py ctl follow_bar off
python3 neo_eyes.py ctl privacy_apps keepassxc,bitwarden
python3 neo_eyes.py ctl privacy_titles incognito,inprivate
python3 neo_eyes.py ctl quit
```

In overlay the pair can sit `top`, `center` or `bottom`, or be pinned to one
of the four corners (`top-left`, `top-right`, `bottom-left`, `bottom-right`);
`margin` is then the inset from the edge, or from both edges in a corner.
The CLI takes the same names: `--position bottom-right`. In fullscreen the
pair is capped at 28 % of the output height; set `max_eye` to your own limit
if you want bigger or smaller eyes. Leaving fullscreen
restores the previous size, position and margin. With `monitor` empty, the
pair moves with the pointer from one output to another in both overlay and
fullscreen; `--monitor DP-1` (or `ctl monitor DP-1`) pins it to that output.
`ctl status` shows the configured choice and the output the surface is on. In
`window` mode the pair is
capped at 48 % of the window height so the stage stays visible around it, the
window is a normal client (Hyprland tiles it unless you float it), and
`size` is its starting size — the user can drag-resize it freely.

`ctl` writes the value back to the config file, so it survives a restart.
`neo_eyes.py ctl help` lists every command. A preset changes size, shape,
placement, mode and the life toggles together; it leaves theme, accent,
sclera, outline, monitor, fps, opacity and reduced_motion alone.

Smart gaze and privacy use the focused window reported by Hyprland's command
socket (`j/activewindow`, `j/monitors`, `j/layers`). `privacy_apps` matches
window classes and `privacy_titles` matches title text, both as
case-insensitive substrings; `ctl privacy_apps` and `ctl privacy_titles` take
comma-separated values, `none` empties a list and `auto` restores the
built-in defaults. The shield is a convenience heuristic, not a security
boundary: it closes the eyes whenever the focused window looks sensitive,
holds the pose still, and reopens after a short grace period when it clears.
`ctl status` reports `privacy open`, `disabled`, or `closed (sensitive app)`
/ `closed (private window)` / `closed (manual)` without printing the window
title. On Windows the same config keys and `privacy_force` work, but
automatic window detection and bar gaze are deferred, so the eyes keep
following the pointer only.

The control channel is an `AF_UNIX` socket under `$XDG_RUNTIME_DIR/neo-eyes`
on Linux. On Windows the app binds a loopback TCP port on `127.0.0.1` and
publishes it in `%LOCALAPPDATA%\neo-eyes\run\control.port`, so `ctl` and the
panel work with the same commands and protocol.

`default` keeps NEO's original emerald creature. The other full themes name
their own iris base, sclera highlight and edge, while the pupil, lids and
seam are derived by the same rules. `auto` and `omarchy` follow the desktop
theme and mix its accent deeper into the emerald iris; the deity themes are
named after Iranian yazatas: `mehr` (Mithra), `anahita` (waters), `tishtar`
(rain and stars), `azar` (sacred fire), `bahram` (victory) and `sepandarmaz`
(earth and devotion). `python3 neo_eyes.py --list-themes` prints every name.

The same settings are in a small panel (GTK 4 on Linux, Qt on Windows, a
normal window on both):

```sh
python3 neo_eyes.py panel
```

On Windows, after `install_windows.cmd`, open the Qt panel with the native
launcher (no GTK needed; use `.\neo_eyes.cmd` in PowerShell):

```bat
neo_eyes.cmd panel
neo_eyes.cmd panel --config C:\path\to\config.toml
```

It shows a live preview drawn by the real renderer, with three pages —
**Look** (theme, accent, sclera, outline, size, eye ratio, spread, pupil),
**Place** (mode, position, margin, backdrop) and **Life** (frame rate,
opacity, doze delay and the behaviour toggles). Changes apply through the
control socket while the eyes are running, or are written straight to the
config when they are not;
the footer shows whether the app is running, has **Refresh**, and a power
button — **Start eyes** launches neo-eyes in the background (detached, like
nohup), **Quit eyes** stops it. `panel --config PATH` edits another config
file. The panel is a normal resizable window, so Hyprland tiles it like any
other app and the preview and controls grow with the tile; float it with your
usual toggle or a window rule when you prefer.

<p align="center">
  <img src="docs/screenshots/panel.png" width="380" alt="the settings panel">
</p>

## Command line

```sh
python3 neo_eyes.py --theme matrix --size 420x200 --position center
python3 neo_eyes.py --theme anahita --size 420x200 --position center
python3 neo_eyes.py --eye-ratio 1.1 --spread 0.2 --pupil 0.5
python3 neo_eyes.py --sclera '#f4d7e8' --outline '#301a24'   # creature colours
python3 neo_eyes.py --mode fullscreen --interactive   # monitors with eyes
python3 neo_eyes.py --init-config      # write the default config and exit
python3 neo_eyes.py --list-themes
python3 neo_eyes.py --version         # print the release version
python3 neo_eyes.py panel              # settings panel with live preview (GTK 4 / Qt)
neo_eyes.cmd panel                     # native Windows Qt settings panel
python3 neo_eyes.py autostart install  # Linux hooks (Windows: startup target)
neo_eyes.cmd autostart install startup # native Windows Startup folder entry
python3 neo_eyes.py --selfcheck     # geometry and config invariants, no window
python3 neo_eyes.py --demo --duration 10   # virtual pointer, for screenshots
```

## Layout

`neo_eyes.py` is the entry point; the program is the `neo` package:

```
neo/
  bootstrap.py    preload gtk4-layer-shell (Linux) or Windows runtime paths
  cli.py          argument parsing, backend selection and startup
  runtime.py      shared app core: control server, live config, animation, tracking
  app.py          the GTK 4 backend: window, layer surface, frame clock
  qt_app.py       the Qt 6 (PySide6) backend used on Windows
  config.py       settings, the TOML file, live updates and overrides
  palette.py      themes and their eye material (classic and deity palettes)
  geometry.py     the layout: one pure function from a size to two eyes
  view.py         state, gaze, blinking and the frame tick
  render.py       the painting: sprite caches, masked lids, iris detail
  scene.py        the window stage: glow, mist, vignette and sparse dust
  control.py      the control channel client/server helpers and help text
  panel.py        the GTK 4 settings window with a live preview (Linux)
  qt_panel.py     the Qt 6 settings window with a live preview (Windows)
  autostart.py    Omarchy/Hyprland hooks and the Windows Startup launcher
  monitors.py     output matching and pointer-to-monitor lookup
  platform.py     platform facts: default mode, paths, launcher, capabilities
  windows.py      Win32 pointer/window/DPI, cairo and GTK runtime discovery
  power.py        the lock / DPMS pause watcher (F2, Linux/Hyprland)
  attention.py    focused window, bar geometry and privacy matching (Linux)
  selfcheck.py    the offscreen invariants (`--selfcheck`)
  hyprland.py     Hyprland pointer/window and platform backend selection
  expression.py   the lid pose shared by blink, doze and squint
  paths.py, colour.py, draw.py, util.py, gtk.py

install_windows.cmd  native Windows bootstrap entry point (calls the PS1)
neo_eyes.cmd         native cmd/PowerShell launcher for the checkout's .venv

tools/
  install_windows.ps1  minimal cairo runtime + PySide6 + Python/.venv setup (Windows)
  perf.py         CPU, frames, PSS, startup, the app's own timers (Linux)
  frame_floor.py  what a bare GTK layer surface costs per frame (Linux/Wayland)
  contact_sheet.py  the 1:1 sheets in docs/screenshots/ (cross-platform)
```

The full survey is in [docs/requirements.md](docs/requirements.md) and the
measurements in [docs/performance.md](docs/performance.md).

## How it works

- The eyes are drawn into a transparent `gtk4-layer-shell` surface on the
  overlay layer with an **empty input region**, so clicks reach the window
  below. Keyboard mode is off, so it never steals focus.
- Fullscreen designs the pair on the whole output (capped at 28 % of its
  height), then **cuts the surface down to the eyes** and leaves it to be
  centred, so the bar, panels and windows are untouched and each frame
  composites 0.24 MP instead of the full output. Leaving restores the previous
  size, position and monitor.
- A layer surface cannot change its keyboard mode after it is mapped, so
  entering or leaving fullscreen rebuilds the surface; the new one fades in
  over 250 ms (`reduced_motion` turns that off).
- `window` mode is a normal GTK window instead of a layer surface: it keeps
  the default full input region so it can be focused, moved and fullscreened,
  and it never touches `click_through`. Its stage is painted once into a
  cached opaque surface per window size and palette, so a resting frame is
  one stage blit plus the cached eyes and nothing animates while the gaze is
  settled. `F11` toggles fullscreen, `Escape` and double-click leave it, and
  `window` falls back to `hyprctl clients` to find its own position for gaze.
- **Pauses when you are away**: while the session is locked or the output
  the eyes are on is off (DPMS) or disabled, the frame clock and idle poll
  stop and only a 500 ms power watcher runs. It reads `j/locked` and
  `j/monitors` from the Hyprland command socket (falling back to `hyprctl`
  if the socket is unavailable) and resumes on the same poll when the screen
  is back. A stranded lock (`LOCK` in `solitaryBlockedBy`) also pauses;
  missing compositor state fails open so the eyes keep rendering.
- The pointer position is read from the Hyprland command socket on Linux. At
  rest the sampling rate drops to 10 Hz; a moving pointer is sampled at `fps`.
- **Smart gaze and privacy** read Hyprland's focused window and monitor
  geometry over the command socket at a low rate (active window every 0.25 s,
  bar geometry every 5 s, falling back to `hyprctl` if the socket is
  unavailable). A focus change glances at the new window's title bar for a
  moment; while the pointer rests, glances alternate between the title bar
  and the bar (using the monitor's reserved margin, with layer geometry as
  fallback). If the window class or title matches the privacy lists, or
  `privacy_force` is on, both lids ease shut in about 0.2 s, the iris is
  completely hidden, blink/wander/breath/bloom are held still, and after the
  trigger clears they wait 0.35 s before reopening. Matching never runs on
  the pointer or exits, and the status line only names the category.
- **Platforms**: `neo/platform.py` chooses the default mode, config and
  runtime paths, and the background launcher (`pythonw.exe` on Windows);
  `neo/gtk.py` treats gtk4-layer-shell and GLibUnix as optional. The shared
  core in `neo/runtime.py` owns the control server, live config reload,
  animation and window tracking, so the GTK 4 backend (`neo/app.py`, Linux)
  and the Qt 6 backend (`neo/qt_app.py`, Windows) only differ in their window
  toolkit. The Qt backend paints the same cairo renderer into a `QImage`
  surface (scaled by the device pixel ratio) and blits it once per frame;
  cursor and window coordinates both use Qt's logical space, so gaze lines up
  on mixed-DPI monitors. Without layer-shell (always on Windows, or on a
  compositor that lacks it), `overlay` and `fullscreen` fall back to the
  normal window with a log line and a note in `ctl status`, and the renderer
  uses the effective window mode's stage and eye cap rather than the
  configured layer mode. On Windows the control server uses a loopback TCP
  port published in the runtime folder; the Win32 `ctypes` pointer/window
  helpers remain for the optional GTK fallback. Before cairo (or the
  optional Gtk) is imported, `neo/bootstrap.py` and `neo/windows.py` put the
  minimal cairo runtime (`%LOCALAPPDATA%\neo-eyes\cairo\bin`, override
  `NEO_EYES_CAIRO_ROOT`) and, when present, the GTK runtime
  (`NEO_EYES_GTK_ROOT`, `%LOCALAPPDATA%\neo-eyes\gtk4`, or the active
  Python's own MSYS2/conda folders) on the DLL search path with the GI,
  schema and pixbuf loader variables, so `neo_eyes.cmd`, the Startup entry
  and a plain `.venv\Scripts\python.exe neo_eyes.py` work from
  cmd/PowerShell without activating MSYS2. Linux/Wayland keeps the
  layer-shell, Hyprland IPC and Omarchy paths unchanged, and its lock/DPMS
  pause watcher is skipped on Windows.
- **Multi-monitor**: outputs are matched by connector rather than object
  identity, and a global pointer point is matched against each monitor's
  logical `GdkMonitor` geometry. In auto overlay and fullscreen the pair
  checks the pointer's output about 10 times a second and remaps the layer
  surface when it crosses an output boundary; a pinned `monitor` ignores the
  pointer. Hotplug events and resuming from lock/DPMS re-resolve the output.
- **Themes are materials**: `default` keeps NEO's emerald iris and mint-cream
  sclera; the other built-ins name their own iris base, sclera highlight and
  edge, and the pupil, lids and seam are derived from them by the same rules.
  `auto`/`omarchy` mixes the desktop accent deeper into the emerald so theme
  switches read. `accent`, `sclera` and `outline` override the chosen theme
  independently: `accent` tints the iris (mixing into a full theme's base),
  `sclera` replaces the eyeball base and shades its lower stop from its own
  hue, and `outline` replaces the edge, while the pupil keeps the derived dark
  base. Empty values reproduce the theme-derived material exactly.
- The eye is painted whole — sphere shading, sclera, iris — and then **cut
  open by its own lids**: each margin is an arc of the eye's ellipse anchored
  at the canthi, and the lid surface is a dome of the eye's own iris-coloured
  material, lit on its crown with a bright rim. While the eye is open there is no lid at all,
  so it reads as a clean round opening; when the lids meet the margin becomes
  a bright, smiling seam. A blink is therefore a mask over a round iris, never
  a vertical squash.
- Blink, doze and squint share one lid pose with different weights (a doze
  drops mostly the upper lid, a squint narrows symmetrically and slopes the
  two margins inwards). Lid frames run
  at 30 Hz, each blink draws its own close/open durations, and a dozing eye
  holds still — that is the idle floor.
- Life is quantised so it stays nearly free: a breath is one of nine cached
  iris sprites (twelve drawn steps over 2.2 s), a glance is a saccade that
  settles in a few frames instead of easing, and the wake/click bloom is one
  cached surface painted at an alpha. A frame is requested only when a breath
  or bloom step changes, so the settled floor is still a still eye, and
  `reduced_motion` holds the breath and the bloom entirely.
- The static shell of each eye is rendered once into an offscreen surface,
  the iris/pupil into a small sprite, and the resting lid into its own top
  band. A resting frame is one shell blit, two iris blits, one lid blit and
  two outlines instead of ~20 cairo operations, and nothing is redrawn when
  the gaze has settled.
- Iris texture (fibres, crypts, collarette) is dropped below a 16 px iris
  radius, and the crease below an 18 px eye radius, so small eyes stay clean
  instead of noisy.
- `GSK_RENDERER=cairo` is selected by default because for a surface this small
  it is measurably cheaper than GL/Vulkan. Override it in the environment if
  you like.

## Roadmap

The current release is **v0.3.0**; the specification is in
[docs/requirements.md](docs/requirements.md). v0.2 made the eyes *alive* and
gave them a fullscreen mode; v0.3 redid the look so the eyes read as spheres
behind real eyelids at every size; the v0.4 creature pass — storybook
material, a breathing pupil, glances of its own, and a soft bloom when it
wakes — is included in this release.

- [x] v0.1 — overlay eyes that follow the pointer, theme-aware, live config
- [x] v0.2 — scalable, expressive eyes and a `fullscreen` mode
  ([details](docs/requirements.md#10-milestones))
  - [x] M1 — scalable shape, one expression path, `--selfcheck`
  - [x] M2 — fullscreen mode, click-through, fade, Escape / double click
  - [x] M3 — drowsy eyes, click squints, measured performance
- [x] v0.3 — the look
  - [x] M4 — spherical eyeball, emerald iris material, masked eyelids,
        contact sheet, measured cost
  - [x] M5 — polish and ship
    - [x] presets: `ctl preset cute|minimal|kaiju`
    - [x] autostart hook: `neo_eyes.py autostart install|status|remove`
    - [x] pause rendering when locked or the output is off (DPMS)
    - [x] docs and tag `v0.3.0`
- [x] v0.4 — the creature pass ([R1–R6](docs/requirements.md#12-the-creature-pass-r1r6))
  - [x] R1 — rounder geometry, larger iris and pupil
  - [x] R2 — coloured lids, lit seam, crisper glints
  - [x] R3 — normal window with glow/black stage and sparse dust
  - [x] R4 — the creature look: storybook material and states
  - [x] R5 — life: breathing pupil, glances, wake/click bloom
  - [x] R6 — docs, perf, sheets, corner placements
- [x] follow the pointer across monitors and move between them
- [x] custom sclera/outline colours, not just the accent
- [x] theme/tint redesign and Iranian-deity palettes
- [x] a small settings panel
- [x] Omarchy autostart hook
- [x] pause rendering when the session is locked or an output is off (DPMS)
- [x] Windows port: window-first Qt 6 backend sharing the cairo renderer and
      core, Qt logical pointer/window tracking, DPI-aware geometry, TCP control
      channel, Startup-folder autostart, Windows paths and docs
- [x] native Windows setup: `install_windows.cmd` / `neo_eyes.cmd` with no
      MSYS2 shell, minimal cairo runtime + PySide6 and matching Python/.venv
      setup (GTK 4 fallback optional via `--backend gtk`)
- [x] Linux smart gaze (active window title bar and bar) and privacy shield
      for sensitive apps and private/incognito windows, with manual
      `ctl privacy` on every platform (automatic detection on Windows is
      deferred)
- [ ] packaging (AUR)
- [ ] deferred / lowest priority (parked at the end of the roadmap):
  - [ ] D5 — `single` / `grid` eye compositions (`pair` stays the default)
  - [ ] A8 — `screen = "all"`: independent pairs of eyes on every output

## License

MIT — see [LICENSE](LICENSE).
