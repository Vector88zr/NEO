# neo-eyes

<p align="center">
  <img src="assets/eyes.png" width="440" alt="neo-eyes">
</p>

A tiny pair of eyes that follow your pointer on Wayland — an `xeyes` for the
modern desktop. Python, GTK 4, one transparent layer-shell surface.

## Features

- **Follows the pointer** with smooth, frame-rate independent easing
- **Scalable shape**: one eye ratio, gap and pupil size, from a 80×60 px
  badge to a whole monitor; the geometry is a pure function, checked by
  `--selfcheck`
- **Fullscreen mode**: fill an output so the monitor itself seems to have
  eyes, below the bar, with a fade in and out — leave it with `Escape`
  (when `interactive`), a double click, or `ctl overlay`
- **Click-through overlay**: transparent, always on top, never in the way
- **Theme aware**: picks up the Omarchy accent colour and light/dark mode,
  and follows live when you switch themes
- **Built-in palettes**: `default`, `matrix`, `midnight`, `mono`, `amber`, `rose`
- **Alive**: blinks, and can wander around while you are idle
- **Change it while it runs**: edit the config (applied within a second) or
  talk to the running instance with `ctl`
- **Lightweight**: cached eye sprites, dirty-flag redraws, a single unix-socket
  round trip per sample — roughly 0 % CPU at rest and 2–4 % while tracking

## Requirements

- Hyprland (pointer position comes from the Hyprland IPC socket)
- GTK 4, PyGObject, pycairo, gtk4-layer-shell
- Python 3.11+

On Arch:

```sh
sudo pacman -S python-gobject python-cairo gtk4 gtk4-layer-shell
```

## Run

```sh
python3 neo_eyes.py
```

Stop it with `Ctrl+C`, `neo_eyes.py ctl quit`, or `pkill -f neo_eyes.py`.

The first run writes a commented config to `~/.config/neo-eyes/config.toml`.

## Change settings

Everything can be changed at runtime. Edit the config file and save — the
change is picked up in about a second:

```toml
theme = "matrix"
size = "420x200"
eye_ratio = 1.28
spread = 0.08
pupil = 0.44
max_eye = 0
position = "center"
margin = 72
fps = 60
opacity = 1.0
blink = true
wander = false
shadow = true
click_through = true
mode = "overlay"
interactive = false
reduced_motion = false
```

or use the control socket:

```sh
python3 neo_eyes.py ctl status
python3 neo_eyes.py ctl theme matrix
python3 neo_eyes.py ctl accent '#ff2d95'
python3 neo_eyes.py ctl size 420x200
python3 neo_eyes.py ctl eye_ratio 1.1
python3 neo_eyes.py ctl spread 0.2
python3 neo_eyes.py ctl pupil 0.5
python3 neo_eyes.py ctl position center
python3 neo_eyes.py ctl blink off
python3 neo_eyes.py ctl fullscreen    # the whole output, or: ctl overlay
python3 neo_eyes.py ctl interactive on
python3 neo_eyes.py ctl quit
```

In fullscreen the pair is capped at 28 % of the output height; set `max_eye`
to your own limit if you want bigger or smaller eyes. Leaving fullscreen
restores the previous size, position and margin.

`ctl` writes the value back to the config file, so it survives a restart.
`neo_eyes.py ctl help` lists every command.

## Command line

```sh
python3 neo_eyes.py --theme matrix --size 420x200 --position center
python3 neo_eyes.py --eye-ratio 1.1 --spread 0.2 --pupil 0.5
python3 neo_eyes.py --mode fullscreen --interactive   # monitors with eyes
python3 neo_eyes.py --init-config      # write the default config and exit
python3 neo_eyes.py --list-themes
python3 neo_eyes.py --selfcheck     # geometry and config invariants, no window
python3 neo_eyes.py --demo --duration 10   # virtual pointer, for screenshots
```

## How it works

- The eyes are drawn into a transparent `gtk4-layer-shell` surface on the
  overlay layer with an **empty input region**, so clicks reach the window
  below. Keyboard mode is off, so it never steals focus.
- Fullscreen keeps the same layer but anchors to all four edges with an
  exclusive zone of `0`, so the surface is laid out inside the area the bar
  reserved and never covers it. The pair is capped at 28 % of the output
  height and centred.
- A layer surface cannot change its keyboard mode after it is mapped, so
  entering or leaving fullscreen rebuilds the surface; the new one fades in
  over 250 ms (`reduced_motion` turns that off).
- The pointer position is read from the Hyprland command socket. At rest the
  sampling rate drops to 10 Hz; a moving pointer is sampled at `fps`.
- The static part of each eye (shadow, sclera, outline, eyelid shade) is
  rendered once into an offscreen surface, and the iris/pupil into a small
  sprite. A normal frame is two blits instead of ~20 cairo operations, and
  nothing is redrawn when the gaze has settled.
- `GSK_RENDERER=cairo` is selected by default because for a surface this small
  it is measurably cheaper than GL/Vulkan. Override it in the environment if
  you like.

## Roadmap

The next release is specified in [docs/requirements.md](docs/requirements.md).
In short, v0.2 makes the eyes *alive* and gives them a fullscreen mode, so a
whole monitor can look like it has eyes.

- [x] v0.1 — overlay eyes that follow the pointer, theme-aware, live config
- [ ] v0.2 — scalable, expressive eyes and a `fullscreen` mode
  ([details](docs/requirements.md#10-milestones))
  - [x] M1 — scalable shape, one expression path, `--selfcheck`
  - [x] M2 — fullscreen mode, click-through, fade, Escape / double click
  - [ ] M3 — drowsy eyes, click squints, measured performance
  - [ ] M4 — presets, autostart, docs
- [ ] follow the pointer across monitors and move between them
- [ ] custom sclera/outline colours, not just the accent
- [ ] a small settings panel
- [ ] Omarchy autostart hook
- [ ] packaging (AUR)

## License

MIT — see [LICENSE](LICENSE).
