#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""neo-eyes — a lightweight, theme-aware xeyes for Wayland/Hyprland.

The eyes live in a transparent, always-on-top layer-shell surface and track the
pointer.  Settings can be changed while it runs, either by editing the config
file (applied live) or with ``neo_eyes.py ctl ...``.

Requires: GTK 4, PyGObject, pycairo, gtk4-layer-shell, Hyprland.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

APP_NAME = "neo-eyes"
VERSION = "0.1.0"

XDG_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
XDG_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/{os.getuid()}")
CONFIG_DIR = XDG_CONFIG_HOME / APP_NAME
CONFIG_PATH = CONFIG_DIR / "config.toml"
RUNTIME_DIR = XDG_RUNTIME_DIR / APP_NAME
CONTROL_SOCKET = RUNTIME_DIR / "control.sock"

HELP = """commands:
  status                  show the current settings and state
  theme <name>            auto | omarchy | default | matrix | midnight | mono | amber | rose
  accent <#rrggbb|none>   override the iris colour
  size <WxH>              window size in logical pixels
  eye_ratio <0.6-3>       width/height of one eye
  spread <0-0.6>          gap between the eyes, fraction of the width
  pupil <0.2-0.9>         pupil radius / iris radius
  max_eye <px|none>       cap on the eye height (none = no limit)
  position <top|center|bottom>
  mode <overlay|fullscreen>  small pair on an edge, or the whole output
  fullscreen | overlay    shortcuts for mode
  interactive <on|off>    in fullscreen, accept clicks on the eyes
  reduced_motion <on|off> no fade when the mode changes
  margin <px>             distance from the top/bottom edge
  fps <hz>                pointer sampling rate (10-240)
  opacity <0..1>
  blink <on|off>
  wander <on|off>
  shadow <on|off>
  sleep_after <seconds|0>  fall drowsy after this much stillness (0 = never)
  reactive <on|off>       squint when the eyes are clicked
  click_through <on|off>
  monitor <name|auto>
  reload                  re-read the config file
  quit                    stop neo-eyes"""


# --------------------------------------------------------------------------- #
#  Bootstrap: gtk4-layer-shell must be linked before libwayland-client.
# --------------------------------------------------------------------------- #

def _find_layer_shell_lib() -> str | None:
    override = os.environ.get("NEO_EYES_LAYER_SHELL_LIB")
    if override and os.path.exists(override):
        return override
    try:
        import ctypes.util

        found = ctypes.util.find_library("gtk4-layer-shell")
        if found:
            if os.path.isabs(found) and os.path.exists(found):
                return found
            for directory in ("/usr/lib", "/usr/lib64", "/usr/local/lib", "/lib", "/lib64"):
                candidate = os.path.join(directory, found)
                if os.path.exists(candidate):
                    return candidate
    except Exception:
        pass
    for directory in ("/usr/lib", "/usr/lib64", "/usr/local/lib", "/lib"):
        for name in ("libgtk4-layer-shell.so", "libgtk4-layer-shell.so.0"):
            candidate = os.path.join(directory, name)
            if os.path.exists(candidate):
                return candidate
    return None


def _bootstrap_preload() -> None:
    """Re-exec with LD_PRELOAD so the layer-shell library wins the link order."""
    if os.environ.get("NEO_EYES_PRELOADED") == "1":
        return
    if os.environ.get("NEO_EYES_NO_PRELOAD") == "1":
        return
    lib = _find_layer_shell_lib()
    if not lib:
        return
    preload = os.environ.get("LD_PRELOAD", "").split()
    if any("gtk4-layer-shell" in entry for entry in preload):
        os.environ["NEO_EYES_PRELOADED"] = "1"
        return
    env = dict(os.environ)
    env["LD_PRELOAD"] = " ".join([lib, *preload])
    env["NEO_EYES_PRELOADED"] = "1"
    try:
        os.execve(sys.executable, [sys.executable, os.path.abspath(__file__), *sys.argv[1:]], env)
    except OSError:
        pass  # fall through; gtk4-layer-shell will warn but may still work


if __name__ == "__main__":
    _bootstrap_preload()

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import Gdk, GLib, GLibUnix, Gtk, Gtk4LayerShell  # noqa: E402


# --------------------------------------------------------------------------- #
#  Configuration
# --------------------------------------------------------------------------- #

POSITIONS = ("top", "center", "bottom")
MODES = ("overlay", "fullscreen")
BUILTIN_THEMES = {
    "default": ("#4aa3ff", "#ffffff", "#e6eef8", "#0b1220"),
    "matrix": ("#5dff9b", "#f2fff6", "#cfe9d9", "#04120a"),
    "midnight": ("#8b9cff", "#f4f6ff", "#d9def7", "#090c1c"),
    "mono": ("#cfcfcf", "#ffffff", "#e4e4e4", "#101010"),
    "amber": ("#ffb454", "#fff9f0", "#f0e3cd", "#1b1206"),
    "rose": ("#ff6f9c", "#fff6f8", "#f4dde4", "#1c0a10"),
}
THEME_NAMES = ("auto", "omarchy", *BUILTIN_THEMES)

CONFIG_TEMPLATE = '''# neo-eyes configuration
# Save the file to apply changes live, or use:  neo_eyes.py ctl <command>

# "auto" follows the Omarchy theme. Others: omarchy, default, matrix,
# midnight, mono, amber, rose.
theme = "auto"

# Iris colour override, e.g. "#7dd3fc". Empty = the theme accent.
accent = ""

# Window size in logical pixels.
size = "360x170"

# Eye shape. eye_ratio is width/height of one eye, spread is the gap between
# the eyes as a fraction of the window width, pupil is the pupil radius over
# the iris radius. max_eye caps the eye height in pixels (0 = no limit; the
# fullscreen mode picks a limit on its own).
eye_ratio = 1.28
spread = 0.08
pupil = 0.44
max_eye = 0

# Where the eyes sit: "top", "center" or "bottom".
position = "top"

# Distance from the screen edge for "top" / "bottom", in pixels.
margin = 72

# Pointer sampling rate in Hz. Drawing follows the compositor frame clock.
fps = 60

# 0.0 - 1.0
opacity = 1.0

blink = true
wander = false
shadow = true

# Fall drowsy after this many seconds without pointer movement (0 = never).
sleep_after = 60

# Squint briefly when the eyes are clicked (only reachable with interactive).
reactive = true

# Let clicks pass through the eyes to whatever is underneath.
click_through = true

# "overlay" is a small pair anchored to an edge; "fullscreen" puts the pair in
# the middle of the output, as large as the 28% height cap allows.
mode = "overlay"

# In fullscreen, accept clicks on the eyes themselves, so a double click or
# Escape can leave the mode. Off keeps the eyes click-through everywhere.
interactive = false

# No fade when the mode changes, for reduced-motion setups.
reduced_motion = false

# Restrict to a monitor connector name (e.g. "HDMI-A-1"). Empty = automatic.
monitor = ""
'''


@dataclass(slots=True)
class Config:
    theme: str = "auto"
    accent: str = ""
    size: str = "360x170"
    eye_ratio: float = 1.28
    spread: float = 0.08
    pupil: float = 0.44
    max_eye: int = 0
    position: str = "top"
    margin: int = 72
    fps: int = 60
    opacity: float = 1.0
    blink: bool = True
    wander: bool = False
    shadow: bool = True
    sleep_after: int = 60
    reactive: bool = True
    click_through: bool = True
    mode: str = "overlay"
    interactive: bool = False
    reduced_motion: bool = False
    monitor: str = ""


def log(message: str) -> None:
    print(f"[{APP_NAME}] {message}", file=sys.stderr, flush=True)


def parse_size(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{2,4})\s*[x×]\s*(\d{2,4})\s*", str(value))
    if not match:
        raise ValueError(f"invalid size {value!r} (expected e.g. 360x170)")
    width, height = int(match.group(1)), int(match.group(2))
    if not (80 <= width <= 7680 and 60 <= height <= 4320):
        raise ValueError("size must be between 80x60 and 7680x4320")
    return width, height


def parse_hex(value: str) -> tuple[float, float, float]:
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        raise ValueError(f"invalid colour {value!r}")
    return tuple(int(text[index:index + 2], 16) / 255 for index in (0, 2, 4))  # type: ignore[return-value]


def _coerce(field_name: str, value):
    if field_name == "size":
        parse_size(value)
        return str(value).strip()
    if field_name == "position":
        value = str(value).strip().lower()
        if value not in POSITIONS:
            raise ValueError(f"position must be one of {', '.join(POSITIONS)}")
        return value
    if field_name == "mode":
        value = str(value).strip().lower()
        if value not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        return value
    if field_name == "theme":
        value = str(value).strip().lower()
        if value not in THEME_NAMES:
            raise ValueError(f"unknown theme {value!r}")
        return value
    if field_name == "accent":
        value = str(value).strip()
        if value and value.lower() not in ("none", "auto"):
            parse_hex(value)
        return "" if value.lower() in ("none", "auto") else value
    if field_name == "margin":
        return max(0, min(2000, int(value)))
    if field_name == "fps":
        return max(10, min(240, int(value)))
    if field_name == "eye_ratio":
        number = float(value)
        if not 0.6 <= number <= 3.0:
            raise ValueError("eye_ratio must be between 0.6 and 3.0")
        return number
    if field_name == "spread":
        number = float(value)
        if not 0.0 <= number <= 0.6:
            raise ValueError("spread must be between 0.0 and 0.6")
        return number
    if field_name == "pupil":
        number = float(value)
        if not 0.2 <= number <= 0.9:
            raise ValueError("pupil must be between 0.2 and 0.9")
        return number
    if field_name == "max_eye":
        if isinstance(value, str) and value.strip().lower() in ("", "none", "auto"):
            return 0
        number = int(value)
        return max(0, min(4320, number))
    if field_name == "sleep_after":
        return max(0, min(7200, int(value)))
    if field_name == "opacity":
        return max(0.05, min(1.0, float(value)))
    if field_name in ("blink", "wander", "shadow", "click_through",
                      "interactive", "reduced_motion", "reactive"):
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if field_name == "monitor":
        value = str(value).strip()
        return "" if value.lower() in ("", "auto", "none") else value
    raise ValueError(f"unknown setting {field_name!r}")


def load_config(path: Path) -> Config:
    config = Config()
    if not path.is_file():
        return config
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        log(f"cannot read {path}: {error}")
        return config
    known = {item.name for item in fields(Config)}
    for key, value in data.items():
        if key not in known:
            log(f"ignoring unknown config key {key!r}")
            continue
        try:
            setattr(config, key, _coerce(key, value))
        except (TypeError, ValueError) as error:
            log(f"config: {error}")
    return config


def _format_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value))


def update_config_file(path: Path, updates: dict) -> None:
    """Patch keys in place so comments and ordering survive."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = CONFIG_TEMPLATE.splitlines()
    for key, value in updates.items():
        rendered = f"{key} = {_format_value(value)}"
        pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
        for index, line in enumerate(lines):
            if pattern.match(line):
                lines[index] = rendered
                break
        else:
            lines.append(rendered)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def apply_overrides(config: Config, overrides: dict) -> Config:
    for key, value in overrides.items():
        if value is not None:
            setattr(config, key, value)
    return config


# --------------------------------------------------------------------------- #
#  Palettes
# --------------------------------------------------------------------------- #

def mix(first, second, amount: float):
    return tuple(first[i] + (second[i] - first[i]) * amount for i in range(3))


def shade(colour, factor: float):
    return tuple(min(1.0, max(0.0, channel * factor)) for channel in colour)


def luminance(colour) -> float:
    return 0.2126 * colour[0] + 0.7152 * colour[1] + 0.0722 * colour[2]


def saturation(colour) -> float:
    high, low = max(colour), min(colour)
    return 0.0 if high <= 0.0 else (high - low) / high


# NEO's iris is emerald first; a theme tints it instead of replacing it.
EMERALD = (0.09, 0.62, 0.38)
IRIS_ACCENT = 0.18       # how much of the theme accent reaches the iris
IRIS_ACCENT_NEUTRAL = 0.55   # grey themes keep more of their own colour


def iris_material(accent):
    """Return (base, inner light, deep edge, bounce light) for the iris.

    The accent is mixed *into* the emerald, so every theme still reads as
    NEO. A near-grey accent (``mono``) would vanish under a 30% mix, so it
    keeps a larger share and the iris becomes a pale mineral green.
    """
    keep = IRIS_ACCENT_NEUTRAL if saturation(accent) < 0.18 else IRIS_ACCENT
    base = mix(EMERALD, accent, keep)
    return (
        base,
        mix(base, (1.0, 1.0, 1.0), 0.46),
        shade(mix(base, (0.0, 0.0, 0.0), 0.18), 0.34),
        mix(accent, (1.0, 1.0, 1.0), 0.52),
    )


@dataclass(frozen=True, slots=True)
class Palette:
    name: str
    accent: tuple
    iris_base: tuple
    iris_hi: tuple
    iris_lo: tuple
    iris_rim: tuple
    sclera_hi: tuple
    sclera_lo: tuple
    outline: tuple
    pupil: tuple


def _omarchy_colors() -> dict | None:
    path = omarchy_colors_path()
    if path is None:
        return None
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None


def omarchy_colors_path() -> Path | None:
    for path in (
        Path.home() / ".local/state/omarchy/current/theme/colors.toml",
        XDG_CONFIG_HOME / "omarchy/current/theme/colors.toml",
    ):
        if path.is_file():
            return path
    for name_file in (
        Path.home() / ".local/state/omarchy/current/theme.name",
        XDG_CONFIG_HOME / "omarchy/current/theme.name",
    ):
        if not name_file.is_file():
            continue
        try:
            name = name_file.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if not name:
            continue
        for root in (
            XDG_CONFIG_HOME / "omarchy/themes",
            Path.home() / ".local/share/omarchy/themes",
            Path("/usr/share/omarchy/themes"),
        ):
            path = root / name / "colors.toml"
            if path.is_file():
                return path
    return None


def omarchy_signature() -> tuple:
    """Changes when the desktop theme switches, so 'auto' can follow it."""
    paths = [
        Path.home() / ".local/state/omarchy/current/theme.name",
        XDG_CONFIG_HOME / "omarchy/current/theme.name",
        omarchy_colors_path(),
    ]
    signature = []
    for path in paths:
        if path is None:
            continue
        try:
            signature.append((str(path), path.stat().st_mtime_ns))
        except OSError:
            pass
    return tuple(signature)


def _omarchy_base(colors: dict):
    accent = parse_hex(str(colors.get("accent") or "#4aa3ff"))
    background = parse_hex(str(colors.get("background") or "#000000"))
    foreground = parse_hex(str(colors.get("foreground") or "#ffffff"))
    if luminance(background) > 0.5:  # light theme
        sclera_hi = (1.0, 1.0, 1.0)
        sclera_lo = mix((0.92, 0.92, 0.95), accent, 0.12)
    else:
        sclera_hi = mix((1.0, 1.0, 1.0), accent, 0.04)
        sclera_lo = mix((0.86, 0.89, 0.93), accent, 0.12)
    outline = background if luminance(background) <= luminance(foreground) else foreground
    outline = shade(outline, 0.55) if luminance(outline) > 0.04 else outline
    return accent, sclera_hi, sclera_lo, outline


def build_palette(config: Config) -> Palette:
    name = config.theme
    base = None
    if name in ("auto", "omarchy"):
        colors = _omarchy_colors()
        if colors:
            accent, sclera_hi, sclera_lo, outline = _omarchy_base(colors)
            base = (accent, sclera_hi, sclera_lo, outline)
            name = "omarchy"
        elif name == "omarchy":
            log("no Omarchy theme found, falling back to the default palette")
    if base is None:
        accent, sclera_hi, sclera_lo, outline = BUILTIN_THEMES.get(
            name, BUILTIN_THEMES["default"]
        )
        accent = parse_hex(accent)
        sclera_hi = parse_hex(sclera_hi)
        sclera_lo = parse_hex(sclera_lo)
        outline = parse_hex(outline)
        base = (accent, sclera_hi, sclera_lo, outline)
        if name not in BUILTIN_THEMES:
            name = "default"
    if config.accent:
        base = (parse_hex(config.accent), *base[1:])
    accent, sclera_hi, sclera_lo, outline = base
    iris_base, iris_hi, iris_lo, iris_rim = iris_material(accent)
    return Palette(
        name=name,
        accent=accent,
        iris_base=iris_base,
        iris_hi=iris_hi,
        iris_lo=iris_lo,
        iris_rim=iris_rim,
        sclera_hi=sclera_hi,
        sclera_lo=sclera_lo,
        outline=outline,
        pupil=shade(outline, 0.6),
    )


# --------------------------------------------------------------------------- #
#  Pointer + window position
# --------------------------------------------------------------------------- #

class HyprCursor:
    """Reads the global pointer position over the Hyprland IPC socket."""

    def __init__(self) -> None:
        self._path: Path | None = None
        self._cli_ok = shutil.which("hyprctl") is not None
        self._cli_cooldown = 0.0
        self._last_error = ""

    def _socket_path(self) -> Path | None:
        signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not signature:
            return None
        path = XDG_RUNTIME_DIR / "hypr" / signature / ".socket.sock"
        return path if path.exists() else None

    def pos(self) -> tuple[float, float] | None:
        path = self._socket_path()
        if path is not None:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.settimeout(0.15)
                    sock.connect(str(path))
                    sock.sendall(b"cursorpos")
                    reply = sock.recv(64).decode("ascii", "replace")
                x, y = reply.strip().split(",")
                return float(x), float(y)
            except (OSError, ValueError) as error:
                self._last_error = str(error)
        if self._cli_ok and time.monotonic() >= self._cli_cooldown:
            self._cli_cooldown = time.monotonic() + 5.0
            try:
                result = subprocess.run(
                    ["hyprctl", "cursorpos"],
                    capture_output=True, text=True, timeout=1.0,
                )
                x, y = result.stdout.strip().split(",")
                return float(x), float(y)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                self._last_error = str(error)
        return None

    @property
    def error(self) -> str:
        return self._last_error


class WindowTracker:
    """Finds the layer surface's global rectangle via Hyprland."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.rect: tuple[float, float, float, float] | None = None
        self._hyprctl = shutil.which("hyprctl")

    def refresh(self) -> None:
        if not self._hyprctl:
            return
        try:
            result = subprocess.run(
                [self._hyprctl, "layers", "-j"],
                capture_output=True, text=True, timeout=1.0,
            )
            data = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return
        for monitor in data.values():
            for items in monitor.get("levels", {}).values():
                for item in items:
                    if item.get("namespace") == self.namespace:
                        self.rect = (
                            float(item["x"]), float(item["y"]),
                            float(item["w"]), float(item["h"]),
                        )
                        return


# --------------------------------------------------------------------------- #
#  The eyes
# --------------------------------------------------------------------------- #

def _ellipse_path(cr: cairo.Context, cx: float, cy: float, rx: float, ry: float) -> None:
    cr.new_sub_path()
    cr.save()
    cr.translate(cx, cy)
    cr.scale(max(rx, 0.01), max(ry, 0.01))
    cr.arc(0.0, 0.0, 1.0, 0.0, math.tau)
    cr.restore()


def _smoothstep(value: float) -> float:
    value = max(0.0, min(1.0, value))
    return value * value * (3.0 - 2.0 * value)


# --------------------------------------------------------------------------- #
#  Eye geometry and expression
# --------------------------------------------------------------------------- #

GEOMETRY_PAD = 0.05     # free space at each side, fraction of the width
GEOMETRY_VPAD = 0.06    # free space above and below, fraction of the height
IRIS_FRACTION = 0.56    # iris radius / eye half-height
GAZE_MARGIN = 0.08      # sclera kept clear at full deflection, of eye height


@dataclass(frozen=True, slots=True)
class EyeShape:
    """Centre and half-size of one eye, in logical pixels."""

    cx: float
    cy: float
    rx: float
    ry: float

    def bounds(self) -> tuple[float, float, float, float]:
        return (self.cx - self.rx, self.cy - self.ry,
                self.cx + self.rx, self.cy + self.ry)


def eye_shapes(width: float, height: float, *, eye_ratio: float = 1.28,
               spread: float = 0.08, max_eye: float = 0.0
               ) -> tuple[EyeShape, EyeShape]:
    """Lay out a pair of eyes for a surface of this size.

    A pure function of the surface size and the shape parameters, so the same
    numbers can be checked offscreen (see ``selfcheck``). The result never
    overflows the surface and keeps the eyes centred.
    """
    width = max(float(width), 2.0)
    height = max(float(height), 2.0)
    eye_ratio = min(max(float(eye_ratio), 0.6), 3.0)
    spread = min(max(float(spread), 0.0), 0.6)

    pad = width * GEOMETRY_PAD
    gap = spread * width
    rx = (width - 2.0 * pad - gap) / 4.0
    ry = rx / eye_ratio

    ry_limit = height * (0.5 - GEOMETRY_VPAD)
    if ry > ry_limit:
        ry = ry_limit
        rx = ry * eye_ratio
    if max_eye > 0.0 and 2.0 * ry > max_eye:
        ry = max_eye / 2.0
        rx = ry * eye_ratio

    # Tiny surfaces and extreme ratios must not push the pair off the edge.
    rx_limit = max(0.5, (width - 2.0 * pad) / 4.0)
    if rx > rx_limit:
        rx = rx_limit
        ry = min(ry, rx / eye_ratio)
    if ry > ry_limit:
        ry = ry_limit
        rx = ry * eye_ratio
    rx = max(0.5, rx)
    ry = max(0.5, ry)

    gap = min(spread * width, max(0.0, width - 2.0 * pad - 4.0 * rx))
    x0 = (width - (4.0 * rx + gap)) / 2.0
    cy = height / 2.0
    return (
        EyeShape(x0 + rx, cy, rx, ry),
        EyeShape(x0 + 3.0 * rx + gap, cy, rx, ry),
    )


def iris_radius(ry: float) -> float:
    """Radius of the iris, always small enough to leave a sclera ring."""
    return min(max(0.75, ry * IRIS_FRACTION),
               max(0.5, ry * (1.0 - 2.0 * GAZE_MARGIN)))


def gaze_reach(ry: float) -> float:
    """Largest iris offset that keeps GAZE_MARGIN of sclera all round."""
    return max(0.0, ry - iris_radius(ry) - 2.0 * GAZE_MARGIN * ry)


@dataclass(frozen=True, slots=True)
class Lid:
    """Where one eyelid pair has got to.

    ``upper`` and ``lower`` are fractions of full travel: 0 leaves the margin
    on the eye's own outline, 1 brings it to the horizontal midline. Because
    both values reach 1 together, the two margins meet exactly when the eye is
    shut, and because the margins are arcs of the eye's own ellipse, the
    eyelid follows the eyeball instead of being laid on top of it.
    """

    upper: float = 0.0
    lower: float = 0.0

    @property
    def idle(self) -> bool:
        return self.upper <= 0.001 and self.lower <= 0.001


@dataclass(frozen=True, slots=True)
class Expression:
    """Everything the painter needs, so an expression is a value, not a path."""

    pupil: float = 0.44     # pupil radius / iris radius
    tilt: float = 0.0       # rotation of the pair, radians


class EyesView:
    """Holds the gaze state and paints the eyes."""

    LOOK_EASE = 16.0      # 1/s
    BLINK_CLOSE = 0.075   # s, the middle of the range used per blink
    BLINK_OPEN = 0.130    # s, reopening is slower than closing
    BLINK_LAG = 0.012     # s, the right eye trails the left by a hair
    IDLE_AFTER = 2.5      # s before wandering / slow polling
    SLEEP_LID = 0.55      # lid droop while dozing
    SLEEP_PUPIL = 0.72    # pupil scale while dozing
    WAKE_RATE = 14.0      # 1/s, opening again is quick (C3: under 200 ms)
    DOZE_RATE = 1.2       # 1/s, falling asleep is slow
    SACCADE_TIME = 0.12   # s, a big target jump snaps instead of sweeping (B4)

    def __init__(self, config: Config, palette: Palette, cursor: HyprCursor,
                 tracker: WindowTracker, demo: bool = False) -> None:
        self.config = config
        self.palette = palette
        self.cursor = cursor
        self.tracker = tracker
        self.demo = demo

        self.width = 360
        self.height = 170
        # In fullscreen the surface is only as large as the eyes (N7), so the
        # geometry is designed on the whole output and then offset into it.
        self.design: tuple[float, float] | None = None
        self.origin = (0.0, 0.0)
        self.look = [(0.0, 0.0), (0.0, 0.0)]
        self.openness = 1.0
        # Blinking is per eye, with the right one trailing by a few ms.
        self.openness_eyes = [1.0, 1.0]
        self.lid = 0.0
        self.tilt = 0.0
        self.pupil_scale = 1.0
        self.squint_level = 0.0
        self.sleeping = False
        self._saccade_until = 0.0
        self._last_targets: list[tuple[float, float]] = []

        self._pointer: tuple[float, float] | None = None
        self._last_move = time.monotonic()
        self._last_poll = 0.0

        self._cache_key: tuple | None = None
        self._backdrop: cairo.ImageSurface | None = None
        self._backdrop_box = (0, 0, 1, 1)
        self._iris_open: cairo.ImageSurface | None = None
        self._iris_bare: cairo.ImageSurface | None = None
        self._iris_size = 0.0
        self._iris_radius = 1.0
        self.frames = 0
        self.draw_ms = 0.0

        now = time.monotonic()
        self._blink_start = -1.0
        self._blink_close = self.BLINK_CLOSE
        self._blink_open = self.BLINK_OPEN
        self._next_blink = now + random.uniform(2.0, 5.0)
        self._wander_until = 0.0
        self._wander_dir = (0.0, 0.0)

    # -- geometry ---------------------------------------------------------- #

    def _max_eye(self) -> float:
        """Eye height cap. Zero means: only fullscreen caps it (D3)."""
        if self.config.max_eye > 0:
            return float(self.config.max_eye)
        if getattr(self.config, "mode", "overlay") == "fullscreen":
            return self.height * 0.28
        return 0.0

    def fit_to_area(self, width: float, height: float) -> tuple[int, int]:
        """Lay the eyes out on a full output and return the surface to use.

        The geometry is designed on the whole output, then the surface is cut
        down to the eyes themselves: a 1536x864 output needs a 798x296
        surface, which composites five times faster (N5, N7).
        """
        self.design = (float(width), float(height))
        self.width, self.height = self.design
        shapes = self.shapes()
        pad = 10.0 + shapes[0].ry * 0.14
        left = min(shape.bounds()[0] for shape in shapes) - pad
        top = min(shape.bounds()[1] for shape in shapes) - pad
        right = max(shape.bounds()[2] for shape in shapes) + pad
        bottom = max(shape.bounds()[3] for shape in shapes) + pad
        x0 = max(0, int(math.floor(left)))
        y0 = max(0, int(math.floor(top)))
        self.origin = (float(x0), float(y0))
        return (max(1, int(math.ceil(right)) - x0),
                max(1, int(math.ceil(bottom)) - y0))

    def clear_design(self) -> None:
        self.design = None
        self.origin = (0.0, 0.0)

    def shapes(self) -> tuple[EyeShape, EyeShape]:
        config = self.config
        return eye_shapes(
            self.width, self.height,
            eye_ratio=config.eye_ratio,
            spread=config.spread,
            max_eye=self._max_eye(),
        )

    def expression(self) -> Expression:
        return Expression(
            pupil=self.config.pupil * self.pupil_scale,
            tilt=self.tilt,
        )

    def lids(self) -> tuple[Lid, Lid]:
        """One pose per eye: blink, drowsiness and squint share this model.

        They stay distinct by weighting: a blink moves both lids, a squint
        narrows symmetrically, and drowsiness drops the upper lid while the
        lower one barely moves, which is what a sleepy eye looks like.
        """
        droop = min(max(self.lid, 0.0), 0.9)
        squint = min(max(self.squint_level, 0.0), 0.9)
        poses = []
        for openness in self.openness_eyes:
            blink = 1.0 - openness
            upper = min(1.0, blink + 0.72 * droop + 0.73 * squint)
            lower = min(1.0, blink ** 1.6 + 0.28 * droop + 0.73 * squint)
            poses.append(Lid(upper, lower))
        return poses[0], poses[1]

    def squint(self) -> None:
        """C4: a short squint; only when interactive clicks can reach us."""
        if self.config.reactive and not self.config.reduced_motion:
            self.squint_level = 0.55

    # -- state ------------------------------------------------------------- #

    def _origin(self) -> tuple[float, float]:
        if self.tracker.rect:
            return self.tracker.rect[0], self.tracker.rect[1]
        return 0.0, 0.0

    @property
    def pointer(self) -> tuple[float, float] | None:
        return self._pointer

    @property
    def blinking(self) -> bool:
        return self._blink_start >= 0.0

    @property
    def slow_pose(self) -> bool:
        """True while only eyelids move. Such frames need far fewer of them."""
        return (self._blink_start >= 0.0 or self.openness < 0.995
                or self.lid > 0.01 or self.squint_level > 0.01
                or self.pupil_scale < 0.99)

    @property
    def idle(self) -> float:
        return time.monotonic() - self._last_move

    @property
    def drifting(self) -> bool:
        """True when the eyes wander on their own, with no pointer to follow.

        A drift is slow, so 30 Hz is indistinguishable from 60 Hz here and
        costs half: this keeps an idle overlay near the N1 budget.
        """
        return (self.config.wander and not self.sleeping
                and self.idle > self.IDLE_AFTER)

    def _gaze(self, cx: float, cy: float, ry: float) -> tuple[float, float]:
        if self._pointer is None:
            return 0.0, 0.0
        origin_x, origin_y = self._origin()
        dx = self._pointer[0] - (origin_x + cx)
        dy = self._pointer[1] - (origin_y + cy)
        distance = math.hypot(dx, dy)
        if distance < 0.5:
            return 0.0, 0.0
        reach = gaze_reach(ry) * distance / (distance + 160.0)
        return dx / distance * reach, dy / distance * reach

    @staticmethod
    def _openness_at(elapsed: float, close: float,
                     reopen: float) -> float | None:
        """Lid openness at ``elapsed`` into a blink; None once it has ended."""
        if elapsed < 0.0:
            return 1.0
        if elapsed < close:
            return 1.0 - _smoothstep(elapsed / close)
        if elapsed < close + reopen:
            return _smoothstep((elapsed - close) / reopen)
        return None

    def _update_blink(self, now: float) -> float:
        if not self.config.blink or self.config.reduced_motion:
            self.openness_eyes = [1.0, 1.0]
            self.openness = 1.0
            return self.openness
        if self.sleeping and self._blink_start < 0.0:
            # A dozing eye holds still; this is also the idle floor for N1.
            self.openness_eyes = [1.0, 1.0]
            self.openness = 1.0
            self._next_blink = max(self._next_blink, now + 1.5)
            return self.openness
        if self._blink_start < 0.0:
            if now < self._next_blink:
                return self.openness
            self._blink_start = now
            # Every blink gets its own speed, within a narrow band.
            self._blink_close = random.uniform(0.068, 0.088)
            self._blink_open = random.uniform(0.115, 0.160)
        elapsed = now - self._blink_start
        left = self._openness_at(elapsed, self._blink_close, self._blink_open)
        right = self._openness_at(elapsed - self.BLINK_LAG,
                                  self._blink_close, self._blink_open)
        if left is None and right is None:
            self.openness_eyes = [1.0, 1.0]
            self.openness = 1.0
            self._blink_start = -1.0
            if random.random() < 0.18:
                self._next_blink = now + 0.16      # an occasional double blink
            else:
                self._next_blink = now + random.uniform(2.5, 6.5)
            return self.openness
        self.openness_eyes = [1.0 if left is None else left,
                              1.0 if right is None else right]
        self.openness = min(self.openness_eyes)
        return self.openness

    def _poll_pointer(self, now: float) -> None:
        if self.demo:
            origin_x, origin_y = self._origin()
            self._pointer = (
                origin_x + self.width / 2 + math.cos(now * 0.9) * 620,
                origin_y + self.height / 2 + math.sin(now * 1.3) * 380,
            )
            self._last_move = now
            return
        idle = now - self._last_move > self.IDLE_AFTER
        interval = 1.0 / self.config.fps if not idle else 0.1
        if now - self._last_poll < interval:
            return
        self._last_poll = now
        position = self.cursor.pos()
        if position is None:
            return
        if self._pointer is None or (
            abs(position[0] - self._pointer[0]) > 0.5
            or abs(position[1] - self._pointer[1]) > 0.5
        ):
            self._last_move = now
        self._pointer = position

    def tick(self, now: float, dt: float) -> bool:
        """Advance the animation. Returns True when a redraw is needed."""
        self._poll_pointer(now)
        before = (self.openness, self.look[0], self.look[1],
                  self.lid, self.pupil_scale, self.squint_level)
        self._update_blink(now)
        self._update_mood(now, dt)
        self.squint_level *= math.exp(-dt * 9.0)
        if self.squint_level < 0.01:
            self.squint_level = 0.0

        eyes = self.shapes()
        idle = now - self._last_move > self.IDLE_AFTER
        targets = []
        if self.config.wander and idle and not self.sleeping:
            if now >= self._wander_until:
                angle = random.uniform(0.0, math.tau)
                reach = random.uniform(0.35, 0.95)
                self._wander_dir = (math.cos(angle) * reach, math.sin(angle) * reach)
                self._wander_until = now + random.uniform(1.2, 3.5)
            for shape in eyes:
                limit = gaze_reach(shape.ry)
                targets.append((self._wander_dir[0] * limit,
                                self._wander_dir[1] * limit))
        else:
            targets = [self._gaze(shape.cx, shape.cy, shape.ry) for shape in eyes]

        # A jump bigger than a quarter of the surface is a saccade (B4).
        if len(self._last_targets) == len(targets):
            for (old_x, old_y), (new_x, new_y) in zip(self._last_targets, targets):
                if math.hypot(new_x - old_x, new_y - old_y) > self.width * 0.25:
                    self._saccade_until = now + self.SACCADE_TIME
                    break
        self._last_targets = list(targets)
        rate = 45.0 if now < self._saccade_until else self.LOOK_EASE

        ease = 1.0 - math.exp(-dt * rate)
        moved = False
        for index, target in enumerate(targets):
            old_x, old_y = self.look[index]
            new_x = old_x + (target[0] - old_x) * ease
            new_y = old_y + (target[1] - old_y) * ease
            if abs(new_x - old_x) > 0.05 or abs(new_y - old_y) > 0.05:
                moved = True
            self.look[index] = (new_x, new_y)

        for current, previous in zip(
            (self.openness, self.lid, self.pupil_scale, self.squint_level),
            (before[0], before[3], before[4], before[5]),
        ):
            if abs(current - previous) > 0.002:
                moved = True
        return moved

    def _update_mood(self, now: float, dt: float) -> None:
        """Doze off after sleep_after seconds of stillness, wake up quickly."""
        self.sleeping = (
            self.config.sleep_after > 0
            and now - self._last_move > self.config.sleep_after
        )
        target_lid = self.SLEEP_LID if self.sleeping else 0.0
        target_pupil = self.SLEEP_PUPIL if self.sleeping else 1.0
        waking = target_lid < self.lid or target_pupil > self.pupil_scale
        ease = 1.0 - math.exp(-dt * (self.WAKE_RATE if waking else self.DOZE_RATE))
        self.lid += (target_lid - self.lid) * ease
        self.pupil_scale += (target_pupil - self.pupil_scale) * ease
        if self.lid < 0.002:
            self.lid = 0.0
        if abs(self.pupil_scale - 1.0) < 0.002:
            self.pupil_scale = 1.0

    # -- painting ---------------------------------------------------------- #

    def draw(self, area: Gtk.DrawingArea, cr: cairo.Context,
             width: int, height: int) -> None:
        """Timed wrapper; the render itself lives in _render (N5)."""
        start = time.perf_counter()
        self._render(area, cr, width, height)
        cost = (time.perf_counter() - start) * 1000.0
        self.draw_ms = cost if not self.draw_ms else self.draw_ms * 0.9 + cost * 0.1

    def _render(self, _area: Gtk.DrawingArea, cr: cairo.Context,
                width: int, height: int) -> None:
        if self.design is None:
            self.width, self.height = float(width), float(height)
        else:
            self.width, self.height = self.design
        self.frames += 1
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if self.origin != (0.0, 0.0):
            cr.translate(-self.origin[0], -self.origin[1])
        expression = self.expression()
        shapes = self.shapes()
        lids = self.lids()

        cr.save()
        if expression.tilt:
            cr.translate(self.width / 2.0, self.height / 2.0)
            cr.rotate(expression.tilt)
            cr.translate(-self.width / 2.0, -self.height / 2.0)

        if lids[0].idle and lids[1].idle:
            # Rest: the shell and the irises are cached, nothing else moves.
            self._draw_cached(cr, shapes)
        else:
            self._draw_cached(cr, shapes, lids)
        cr.restore()

    def _blit_iris(self, cr: cairo.Context, shape: EyeShape, index: int) -> None:
        """Paint one iris; the sprite already holds the gaze-independent detail."""
        look_x, look_y = self.look[index]
        cx = shape.cx + look_x
        cy = shape.cy + look_y
        half = self._iris_size / 2.0
        bare = self.pupil_scale < 0.995
        if bare and self._iris_bare is None:
            # The dozing pupil is drawn per frame, so it needs a sprite with
            # iris material where the pupil sits.
            self._iris_bare = self._build_iris(
                self._iris_radius, int(self._iris_size), with_pupil=False)
        sprite = self._iris_bare if bare else self._iris_open
        cr.set_source_surface(sprite, cx - half, cy - half)
        cr.paint()
        if bare:
            self._paint_pupil(cr, cx, cy, self._iris_radius,
                              self.config.pupil * self.pupil_scale)
            self._paint_glints(cr, cx, cy, self._iris_radius)

    def _draw_cached(self, cr: cairo.Context, shapes,
                     lids: tuple[Lid, Lid] | None = None) -> None:
        """Blit the cached shell and irises, adding moving lids when needed."""
        self._ensure_cache()
        idle = lids is None or all(lid.idle for lid in lids)
        if idle:
            # The backdrop already carries the eye's own alpha, so the rest
            # state needs no clip at all: one blit, two irises, two outlines.
            # An anti-aliased clip here makes every fill ten times dearer.
            cr.set_source_surface(self._backdrop, *self._backdrop_box[:2])
            cr.paint()
            for index, shape in enumerate(shapes):
                self._blit_iris(cr, shape, index)
        else:
            for index, shape in enumerate(shapes):
                lid = lids[index]
                # The lids are a mask, not a squash: the eye is cut open by
                # its own margins, so nothing is stretched or distorted (S2).
                cr.save()
                # The aperture lies inside the eye, so its clip is enough;
                # a second, stacked anti-aliased clip only costs time.
                self._aperture_path(cr, shape, lid)
                cr.clip()
                cr.set_source_surface(self._backdrop, *self._backdrop_box[:2])
                cr.paint()
                self._blit_iris(cr, shape, index)
                cr.restore()
                if not lid.idle:
                    self._paint_lids(cr, shape, lid)
        for shape in shapes:
            self._stroke_outline(cr, shape)

    def _ensure_cache(self) -> None:
        config = self.config
        key = (self.width, self.height, self.origin, self.palette, config.shadow,
               config.eye_ratio, config.spread, config.max_eye, config.pupil,
               getattr(config, "mode", "overlay"))
        if key == self._cache_key:
            return
        self._cache_key = key
        shapes = self.shapes()
        # N7: the cached backdrop covers the eyes, not the whole output. In
        # fullscreen that is the difference between 5.1 MiB and 0.7 MiB.
        left = min(shape.bounds()[0] for shape in shapes)
        top = min(shape.bounds()[1] for shape in shapes)
        right = max(shape.bounds()[2] for shape in shapes)
        bottom = max(shape.bounds()[3] for shape in shapes)
        pad = 8.0 + shapes[0].ry * 0.12
        x0 = max(0, int(math.floor(left - pad)))
        y0 = max(0, int(math.floor(top - pad)))
        x1 = min(int(math.ceil(self.width)), int(math.ceil(right + pad)))
        y1 = min(int(math.ceil(self.height)), int(math.ceil(bottom + pad)))
        self._backdrop_box = (x0, y0, max(1, x1 - x0), max(1, y1 - y0))
        self._backdrop = self._build_backdrop(shapes)
        iris_r = max(2.0, iris_radius(shapes[0].ry))
        self._iris_radius = iris_r
        self._iris_size = float(int(math.ceil(iris_r * 2.0 + 4.0)))
        self._iris_open = self._build_iris(iris_r, int(self._iris_size))
        self._iris_bare = None

    def _build_backdrop(self, shapes) -> cairo.ImageSurface:
        x0, y0, width, height = self._backdrop_box
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(surface)
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.translate(-x0, -y0)
        for shape in shapes:
            self._paint_base(cr, shape)
        surface.flush()
        return surface

    def _paint_base(self, cr: cairo.Context, shape: EyeShape) -> None:
        """Shadow, sclera and surface light — the gaze-independent shell."""
        palette = self.palette
        cx, cy, rx, ry = shape.cx, shape.cy, shape.rx, shape.ry
        if self.config.shadow:
            for grow, alpha in ((9.0, 0.02), (6.0, 0.03),
                                (3.5, 0.045), (1.5, 0.05)):
                cr.set_source_rgba(0.0, 0.0, 0.0, alpha)
                _ellipse_path(cr, cx, cy + ry * 0.06, rx + grow, ry + grow)
                cr.fill()

        body = cairo.LinearGradient(cx, cy - ry, cx, cy + ry)
        body.add_color_stop_rgb(0.00, *palette.sclera_hi)
        body.add_color_stop_rgb(0.46, *mix(palette.sclera_hi,
                                          palette.sclera_lo, 0.28))
        body.add_color_stop_rgb(0.82, *palette.sclera_lo)
        body.add_color_stop_rgb(1.00, *shade(palette.sclera_lo, 0.94))
        cr.set_source(body)
        _ellipse_path(cr, cx, cy, rx, ry)
        cr.fill()

        cr.save()
        _ellipse_path(cr, cx, cy, rx - 0.4, ry - 0.4)
        cr.clip()

        # An eyeball is a sphere: the light dies away towards every edge, not
        # just at the bottom, which is what makes it read as round.
        sphere = cairo.RadialGradient(
            cx - rx * 0.16, cy - ry * 0.34, max(rx, ry) * 0.10,
            cx - rx * 0.10, cy - ry * 0.26, max(rx, ry) * 1.06,
        )
        sphere.add_color_stop_rgba(0.0, *palette.outline, 0.0)
        sphere.add_color_stop_rgba(0.62, *palette.outline, 0.0)
        sphere.add_color_stop_rgba(1.0, *palette.outline, 0.13)
        cr.set_source(sphere)
        cr.paint()

        # A broad specular on the upper left, as if the light were a window.
        spec = cairo.RadialGradient(
            cx - rx * 0.32, cy - ry * 0.44, rx * 0.05,
            cx - rx * 0.30, cy - ry * 0.40, max(rx, ry) * 0.92,
        )
        spec.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.50)
        spec.add_color_stop_rgba(0.45, 1.0, 1.0, 1.0, 0.16)
        spec.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(spec)
        cr.paint()

        # Light bounces off the lower lid, carrying a little of the iris.
        bounce = cairo.LinearGradient(cx, cy + ry * 0.30, cx, cy + ry)
        bounce.add_color_stop_rgba(0.0, *palette.iris_rim, 0.0)
        bounce.add_color_stop_rgba(1.0, *palette.iris_rim, 0.11)
        cr.set_source(bounce)
        cr.paint()

        # Limbus: the sclera thickens where it meets the outline.
        cr.set_source_rgba(*palette.outline, 0.10)
        cr.set_line_width(max(1.0, ry * 0.055))
        _ellipse_path(cr, cx, cy, rx - ry * 0.025, ry - ry * 0.025)
        cr.stroke()

        # A soft upper-lid shade at rest; a blink replaces it with the lid.
        rest = cairo.LinearGradient(cx, cy - ry, cx, cy - ry * 0.35)
        rest.add_color_stop_rgba(0.0, *palette.outline, 0.13)
        rest.add_color_stop_rgba(1.0, *palette.outline, 0.0)
        cr.set_source(rest)
        cr.paint()
        cr.restore()

    def _stroke_outline(self, cr: cairo.Context, shape: EyeShape) -> None:
        """The silhouette is drawn last so a lid can never cover its edge."""
        palette = self.palette
        cr.set_source_rgba(*palette.outline, 0.90)
        cr.set_line_width(max(1.2, shape.ry * 0.022))
        _ellipse_path(cr, shape.cx, shape.cy, shape.rx, shape.ry)
        cr.stroke()

    # -- eyelid geometry --------------------------------------------------- #

    @staticmethod
    def _lid_arc(cr: cairo.Context, cx: float, cy: float, rx: float,
                 ry: float, start: float, end: float,
                 negative: bool = False) -> None:
        """Append an elliptical arc centred on (cx, cy), in user space."""
        if ry <= 0.001:
            # Fully shut: the margin is the straight line through cy.
            cr.line_to(cx + math.cos(start) * rx, cy)
            cr.line_to(cx + math.cos(end) * rx, cy)
            return
        cr.save()
        cr.translate(cx, cy)
        cr.scale(rx, ry)
        if negative:
            cr.arc_negative(0.0, 0.0, 1.0, start, end)
        else:
            cr.arc(0.0, 0.0, 1.0, start, end)
        cr.restore()

    def _aperture_path(self, cr: cairo.Context, shape: EyeShape,
                       lid: Lid) -> None:
        """The opening between the two lid margins, as one closed path."""
        cx, cy, rx, ry = shape.cx, shape.cy, shape.rx, shape.ry
        upper = ry * max(0.0, 1.0 - lid.upper)
        lower = ry * max(0.0, 1.0 - lid.lower)
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        self._lid_arc(cr, cx, cy, rx, upper, math.pi, math.tau)
        self._lid_arc(cr, cx, cy, rx, lower, 0.0, math.pi)
        cr.close_path()

    @staticmethod
    def _seam_path(cr: cairo.Context, cx: float, cy: float, rx: float,
                   sag: float) -> None:
        """The line where two nearly shut lids meet: straight, bowed a little.

        A ruler-straight seam instantly reads as a line drawn on a ball; two
        lids pressed together sag in the middle instead.
        """
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        cr.curve_to(cx - rx * 0.45, cy + sag * 1.35,
                    cx + rx * 0.45, cy + sag * 1.35,
                    cx + rx, cy)

    def _fold_shade(self, cr: cairo.Context, cx: float, rx: float,
                    alpha: float, colour: tuple | None = None) -> None:
        """A lid shade that fades out at both canthi.

        Stroked at a constant alpha, any line across the eye ends in a blunt
        stub at each corner, which reads as an eyeliner flick or a wire. The
        margin and the crease are both drawn with this, so both dissolve into
        the canthi and the lid stays a fold of the eye rather than an object
        laid on top of it.
        """
        red, green, blue = colour or self.palette.outline
        grad = cairo.LinearGradient(cx - rx, 0.0, cx + rx, 0.0)
        grad.add_color_stop_rgba(0.00, red, green, blue, 0.0)
        grad.add_color_stop_rgba(0.18, red, green, blue, alpha)
        grad.add_color_stop_rgba(0.82, red, green, blue, alpha)
        grad.add_color_stop_rgba(1.00, red, green, blue, 0.0)
        cr.set_source(grad)

    def _paint_lids(self, cr: cairo.Context, shape: EyeShape,
                    lid: Lid) -> None:
        """The lid surfaces, their cast shadow, the margin and the crease."""
        palette = self.palette
        cx, cy, rx, ry = shape.cx, shape.cy, shape.rx, shape.ry
        upper_r = ry * max(0.0, 1.0 - lid.upper)
        lower_r = ry * max(0.0, 1.0 - lid.lower)
        up_apex = cy - upper_r
        low_apex = cy + lower_r
        # 0 when the opening is still wide, 1 when the lids have met.
        shut = max(0.0, 1.0 - (upper_r + lower_r) / max(1.0, ry * 0.26))
        shut = min(1.0, shut)

        # Under ~18 px of radius a crease is a dark bar, not a fold.
        fine = ry >= 18.0

        # The upper lid is a fold of the eye's own material: it catches the
        # light on the margin, turns away into a crease, and lightens again
        # towards the brow. Without that fold it is white on white.
        top = cy - ry * 1.06
        # The crease sits close to the margin, so the lid is mostly shadowed
        # and only a thin lip at the edge catches the light. A fold lit over
        # most of its height reads as a shell, not as skin over an eyeball.
        crease = 0.66 + 0.28 * shut
        lip = mix(palette.sclera_hi, (1.0, 1.0, 1.0), 0.16)
        upper_fill = cairo.LinearGradient(cx, top, cx, max(up_apex, top + 1.0))
        upper_fill.add_color_stop_rgba(
            0.00, *mix(palette.sclera_lo, palette.outline, 0.30), 1.0)
        upper_fill.add_color_stop_rgba(
            0.20, *mix(palette.sclera_hi, palette.sclera_lo, 0.62), 1.0)
        upper_fill.add_color_stop_rgba(
            0.60, *mix(palette.sclera_hi, palette.sclera_lo,
                       0.26 + 0.14 * shut), 1.0)
        upper_fill.add_color_stop_rgba(
            crease, *mix(palette.sclera_lo, palette.outline,
                         0.26 - 0.10 * shut), 1.0)
        upper_fill.add_color_stop_rgba(
            crease + (1.0 - crease) * 0.55, *mix(lip, palette.sclera_lo, 0.15), 1.0)
        upper_fill.add_color_stop_rgba(1.00, *lip, 1.0)
        cr.set_source(upper_fill)
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        self._lid_arc(cr, cx, cy, rx, upper_r, math.pi, math.tau)
        # Back along the eye's own upper rim, so the fill needs no clip.
        self._lid_arc(cr, cx, cy, rx, ry, 0.0, -math.pi, negative=True)
        cr.close_path()
        cr.fill()

        # The lower lid: lit along the margin, falling into shade below it.
        bottom = cy + ry * 1.06
        lower_fill = cairo.LinearGradient(
            cx, min(low_apex, bottom - 1.0), cx, bottom)
        lower_fill.add_color_stop_rgba(
            0.00, *mix(palette.sclera_hi, palette.sclera_lo, 0.10), 1.0)
        lower_fill.add_color_stop_rgba(
            0.30, *mix(palette.sclera_hi, palette.sclera_lo, 0.40), 1.0)
        lower_fill.add_color_stop_rgba(0.72, *palette.sclera_lo, 1.0)
        lower_fill.add_color_stop_rgba(
            1.00, *mix(palette.sclera_lo, palette.outline, 0.20), 1.0)
        cr.set_source(lower_fill)
        cr.new_sub_path()
        cr.move_to(cx + rx, cy)
        self._lid_arc(cr, cx, cy, rx, lower_r, 0.0, math.pi)
        self._lid_arc(cr, cx, cy, rx, ry, math.pi, 0.0, negative=True)
        cr.close_path()
        cr.fill()

        # A crease line appears as the upper lid travels, the way a real one
        # does; it is a soft band, never a second lash line.
        if fine and lid.upper > 0.22 and shut < 0.5:
            cr.save()
            _ellipse_path(cr, cx, cy, max(0.5, rx - 0.5), max(0.5, ry - 0.5))
            cr.clip()
            self._fold_shade(cr, cx, rx,
                             0.10 * _smoothstep((lid.upper - 0.22) / 0.6))
            cr.set_line_width(max(1.6, ry * 0.090))
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.new_sub_path()
            self._lid_arc(cr, cx, cy, rx * 0.95, upper_r + ry * 0.26,
                          math.pi * 1.10, math.pi * 1.90)
            cr.stroke()
            cr.set_line_cap(cairo.LINE_CAP_BUTT)
            cr.restore()

        # Shadow thrown by the upper lid onto the eyeball, following the
        # margin; the lower lid throws a much weaker one the other way.
        depth = max(1.5, ry * 0.22)
        cast = cairo.LinearGradient(cx, up_apex, cx, up_apex + depth)
        cast.add_color_stop_rgba(0.00, *palette.outline, 0.32)
        cast.add_color_stop_rgba(0.18, *palette.outline, 0.19)
        cast.add_color_stop_rgba(0.50, *palette.outline, 0.06)
        cast.add_color_stop_rgba(1.00, *palette.outline, 0.0)
        cr.set_source(cast)
        self._aperture_path(cr, shape, lid)
        cr.fill()

        low_depth = max(1.0, ry * 0.12)
        low_cast = cairo.LinearGradient(cx, low_apex - low_depth, cx, low_apex)
        low_cast.add_color_stop_rgba(0.0, *palette.outline, 0.0)
        low_cast.add_color_stop_rgba(1.0, *palette.outline, 0.12)
        cr.set_source(low_cast)
        self._aperture_path(cr, shape, lid)
        cr.fill()

        # The margin itself: a thin dark line, tinted with the eye's own
        # material and fading into the canthi, so the lid reads as a fold of
        # the eye rather than a wire laid across it.
        lash = mix(palette.outline, palette.sclera_lo, 0.10)
        cr.save()
        _ellipse_path(cr, cx, cy, max(0.5, rx - 0.5), max(0.5, ry - 0.5))
        cr.clip()
        if shut > 0.02:
            # Nearly shut: one seam, bowed, with a soft band either side.
            sag = ry * 0.055 * shut
            cr.set_source_rgba(*palette.outline, 0.18 * shut)
            cr.set_line_width(max(1.4, ry * 0.090))
            self._seam_path(cr, cx, cy, rx, sag)
            cr.stroke()
            if shut > 0.45:
                cr.set_source_rgba(*palette.sclera_hi, 0.36)
                cr.set_line_width(1.0)
                self._seam_path(cr, cx, cy + 1.5, rx, sag)
                cr.stroke()
            self._fold_shade(cr, cx, rx, 0.55 + 0.25 * shut, lash)
            cr.set_line_width(max(1.1, ry * 0.026))
            self._seam_path(cr, cx, cy, rx, sag)
            cr.stroke()
            if fine and shut > 0.35:
                # The fold above a closed eye, so it is not a blank egg.
                self._fold_shade(cr, cx, rx, 0.18 * shut)
                cr.set_line_width(max(2.0, ry * 0.10))
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.new_sub_path()
                cr.move_to(cx - rx * 0.92, cy - ry * 0.26)
                cr.curve_to(cx - rx * 0.42, cy - ry * 0.42,
                            cx + rx * 0.42, cy - ry * 0.42,
                            cx + rx * 0.92, cy - ry * 0.26)
                cr.stroke()
                cr.set_line_cap(cairo.LINE_CAP_BUTT)
        else:
            cr.set_line_width(max(1.2, ry * 0.026))
            self._fold_shade(cr, cx, rx, 0.52, lash)
            cr.new_sub_path()
            cr.move_to(cx - rx, cy)
            self._lid_arc(cr, cx, cy, rx, upper_r, math.pi, math.tau)
            cr.stroke()

            cr.set_line_width(max(1.1, ry * 0.018))
            self._fold_shade(cr, cx, rx, 0.26, lash)
            cr.new_sub_path()
            cr.move_to(cx + rx, cy)
            self._lid_arc(cr, cx, cy, rx, lower_r, 0.0, math.pi)
            cr.stroke()

        cr.restore()

    # -- iris -------------------------------------------------------------- #

    IRIS_DETAIL_MIN = 16.0   # px of iris radius below which texture is noise

    def _iris_detail(self, iris_r: float) -> bool:
        """Keep tiny eyes clean: fibres and crypts are noise under ~16 px."""
        return iris_r >= self.IRIS_DETAIL_MIN

    def _build_iris(self, iris_r: float, size: int,
                    with_pupil: bool = True) -> cairo.ImageSurface:
        palette = self.palette
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surface)
        cx = cy = size / 2.0
        detailed = self._iris_detail(iris_r)

        # 1. The body: light falls from the upper left, so the bright inner
        #    ring sits off-centre and the outer edge falls into shadow.
        body = cairo.RadialGradient(cx - iris_r * 0.24, cy - iris_r * 0.28,
                                    iris_r * 0.05, cx, cy, iris_r * 1.01)
        # The iris is brightest in the ring just outside the pupil, then
        # falls away to a thin dark limbal edge — that is the emerald read.
        body.add_color_stop_rgb(0.00, *palette.iris_base)
        body.add_color_stop_rgb(0.47, *mix(palette.iris_base,
                                          palette.iris_hi, 0.38))
        body.add_color_stop_rgb(0.62, *palette.iris_base)
        body.add_color_stop_rgb(0.88, *shade(palette.iris_base, 0.66))
        body.add_color_stop_rgb(1.00, *palette.iris_lo)
        cr.set_source(body)
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.fill()

        cr.save()
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.clip()

        if detailed:
            self._iris_fibres(cr, cx, cy, iris_r)

            # The collarette: the ring where the iris changes texture.
            cr.set_source_rgba(*palette.iris_hi, 0.22)
            cr.set_line_width(max(1.0, iris_r * 0.030))
            cr.arc(cx, cy, iris_r * 0.56, 0.0, math.tau)
            cr.stroke()
            cr.set_source_rgba(*palette.iris_lo, 0.10)
            cr.arc(cx, cy, iris_r * 0.64, 0.0, math.tau)
            cr.set_line_width(max(1.0, iris_r * 0.055))
            cr.stroke()

            # Crypts: a few shallow pits, never a pattern.
            rng = random.Random(0x4E454F)
            for _ in range(13):
                angle = rng.uniform(0.0, math.tau)
                radius = iris_r * rng.uniform(0.52, 0.83)
                cr.save()
                cr.translate(cx + math.cos(angle) * radius,
                             cy + math.sin(angle) * radius)
                cr.rotate(angle)
                cr.set_source_rgba(*palette.iris_lo, rng.uniform(0.07, 0.14))
                _ellipse_path(cr, 0.0, 0.0, iris_r * rng.uniform(0.018, 0.040),
                              iris_r * rng.uniform(0.05, 0.11))
                cr.fill()
                cr.restore()

            # The limbus: a thin dark rim, and light caught on its inner lip.
            cr.set_source_rgba(*palette.iris_lo, 0.38)
            cr.set_line_width(max(1.2, iris_r * 0.050))
            cr.arc(cx, cy, iris_r * 0.975, 0.0, math.tau)
            cr.stroke()
            cr.set_source_rgba(*palette.iris_rim, 0.20)
            cr.set_line_width(max(1.0, iris_r * 0.028))
            cr.arc(cx, cy, iris_r * 0.905, math.pi * 0.16, math.pi * 0.84)
            cr.stroke()

        # The iris is a sphere too: light from the upper left, shadow on the
        # lower right, which is what keeps it from reading as a flat disc.
        volume = cairo.LinearGradient(cx - iris_r, cy - iris_r,
                                      cx + iris_r, cy + iris_r)
        volume.add_color_stop_rgba(0.0, *palette.outline, 0.0)
        volume.add_color_stop_rgba(0.48, *palette.outline, 0.0)
        volume.add_color_stop_rgba(1.0, *palette.outline, 0.10)
        cr.set_source(volume)
        cr.paint()
        cr.set_source_rgba(*palette.iris_rim, 0.05)
        cr.paint()

        if with_pupil:
            self._paint_pupil(cr, cx, cy, iris_r, self.config.pupil)

        # The upper lid always shades the top of the iris a little.
        lid_shade = cairo.LinearGradient(cx, cy - iris_r, cx, cy - iris_r * 0.25)
        lid_shade.add_color_stop_rgba(0.0, *palette.outline, 0.16)
        lid_shade.add_color_stop_rgba(1.0, *palette.outline, 0.0)
        cr.set_source(lid_shade)
        cr.paint()

        if with_pupil:
            self._paint_glints(cr, cx, cy, iris_r)
        cr.restore()

        surface.flush()
        return surface

    def _iris_fibres(self, cr: cairo.Context, cx: float, cy: float,
                     iris_r: float) -> None:
        """Tapered radial fibres, deterministic, drawn once into the sprite.

        Each fibre is a thin wedge: wide where it leaves the collarette and
        a point at the limbus, which reads as texture instead of spokes.
        """
        palette = self.palette
        rng = random.Random(0x4E454F)
        for _ in range(230):
            angle = rng.uniform(0.0, math.tau)
            start = iris_r * rng.uniform(0.36, 0.64)
            end = iris_r * rng.uniform(0.78, 1.0)
            if end - start < iris_r * 0.12:
                end = start + iris_r * 0.12
            spread = rng.uniform(0.010, 0.040)
            tip = spread * rng.uniform(0.18, 0.50)
            bend = rng.uniform(-0.10, 0.10)
            light = rng.random() < 0.56
            colour = palette.iris_hi if light else palette.iris_lo
            alpha = (rng.uniform(0.05, 0.15) if light
                     else rng.uniform(0.05, 0.13))
            cr.set_source_rgba(*colour, alpha)
            cr.move_to(cx + math.cos(angle - spread) * start,
                       cy + math.sin(angle - spread) * start)
            cr.line_to(cx + math.cos(angle + bend - tip) * end,
                       cy + math.sin(angle + bend - tip) * end)
            cr.line_to(cx + math.cos(angle + bend + tip) * end,
                       cy + math.sin(angle + bend + tip) * end)
            cr.line_to(cx + math.cos(angle + spread) * start,
                       cy + math.sin(angle + spread) * start)
            cr.close_path()
            cr.fill()

    def _paint_pupil(self, cr: cairo.Context, cx: float, cy: float,
                     iris_r: float, ratio: float) -> None:
        palette = self.palette
        pupil_r = max(1.5, iris_r * ratio)
        # The iris darkens where it dives into the pupil.
        ring = cairo.RadialGradient(cx, cy, pupil_r * 0.92,
                                    cx, cy, pupil_r * 1.22)
        ring.add_color_stop_rgba(0.0, *palette.iris_lo, 0.30)
        ring.add_color_stop_rgba(1.0, *palette.iris_lo, 0.0)
        cr.set_source(ring)
        cr.arc(cx, cy, pupil_r * 1.22, 0.0, math.tau)
        cr.fill()

        pupil = cairo.RadialGradient(cx - pupil_r * 0.20, cy - pupil_r * 0.25,
                                     0.0, cx, cy, pupil_r)
        pupil.add_color_stop_rgba(0.0, *mix(palette.pupil,
                                           palette.iris_lo, 0.14), 0.99)
        pupil.add_color_stop_rgba(0.70, *palette.pupil, 0.99)
        pupil.add_color_stop_rgba(0.94, *palette.pupil, 0.97)
        pupil.add_color_stop_rgba(1.0, *palette.pupil, 0.76)
        cr.set_source(pupil)
        cr.arc(cx, cy, pupil_r, 0.0, math.tau)
        cr.fill()

        if self._iris_detail(iris_r):
            cr.set_source_rgba(*palette.iris_rim, 0.20)
            cr.set_line_width(max(0.8, iris_r * 0.016))
            cr.arc(cx, cy, pupil_r + iris_r * 0.022, 0.0, math.tau)
            cr.stroke()

    def _paint_glints(self, cr: cairo.Context, cx: float, cy: float,
                      iris_r: float) -> None:
        """Two reflections, soft rather than stamped."""
        cr.save()
        cr.translate(cx - iris_r * 0.30, cy - iris_r * 0.36)
        cr.rotate(-0.42)
        glow = cairo.RadialGradient(0.0, 0.0, 0.0, 0.0, 0.0, iris_r * 0.32)
        glow.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.92)
        glow.add_color_stop_rgba(0.55, 1.0, 1.0, 1.0, 0.55)
        glow.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(glow)
        _ellipse_path(cr, 0.0, 0.0, iris_r * 0.19, iris_r * 0.26)
        cr.fill()
        cr.restore()

        second = cairo.RadialGradient(cx + iris_r * 0.27, cy + iris_r * 0.25,
                                      0.0, cx + iris_r * 0.27,
                                      cy + iris_r * 0.25, iris_r * 0.11)
        second.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.26)
        second.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(second)
        cr.arc(cx + iris_r * 0.27, cy + iris_r * 0.25,
               iris_r * 0.11, 0.0, math.tau)
        cr.fill()


# --------------------------------------------------------------------------- #
#  Control socket
# --------------------------------------------------------------------------- #

def run_ctl(arguments: list[str]) -> int:
    command = " ".join(arguments).strip() or "status"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(2.0)
            sock.connect(str(CONTROL_SOCKET))
            sock.sendall(command.encode())
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
    except OSError:
        print(f"{APP_NAME} is not running", file=sys.stderr)
        return 1
    reply = b"".join(chunks).decode("utf-8", "replace").rstrip()
    if reply:
        print(reply)
    return 2 if reply.startswith("error") else 0


# --------------------------------------------------------------------------- #
#  Application
# --------------------------------------------------------------------------- #

class App:
    FADE_TIME = 0.25   # s, fade after a mode switch (E5)
    MOOD_STEP = 1.0 / 30.0   # s, lid frames (S3): 30 Hz is smooth for them

    def __init__(self, config: Config, config_path: Path, overrides: dict,
                 demo: bool = False, duration: float = 0.0) -> None:
        self.config = config
        self.config_path = config_path
        self.overrides = overrides
        self.palette = build_palette(config)
        self.cursor = HyprCursor()
        self.tracker = WindowTracker("neo-eyes")
        self.view = EyesView(config, self.palette, self.cursor, self.tracker, demo)
        self.duration = duration

        self.window: Gtk.Window
        self.area: Gtk.DrawingArea
        self.loop = GLib.MainLoop()
        self._server: socket.socket | None = None
        self._quitting = False
        self._mtime = self._stat_config()
        self._next_stat = 0.0
        self._next_track = 0.0
        self._last_update = 0.0
        self._theme_sig = omarchy_signature()
        self._fullscreen_monitor = None
        self._home_monitor = None
        self._fade_start: float | None = None
        self._input_key: tuple | None = None
        self._tick_source: int | None = None
        self._idle_poll: int | None = None
        self.tick_ms = 0.0

    # -- lifecycle --------------------------------------------------------- #

    def run(self) -> int:
        Gtk.init()
        if not Gtk4LayerShell.is_supported():
            log("gtk4-layer-shell is not supported on this compositor")
            return 1
        if not self._acquire_control_socket():
            return 1

        self._build_window()
        self._home_monitor = self._pointer_monitor()
        self._apply_window_state()
        self._built_key = (self.config.mode, self.config.interactive)
        self.area.set_opacity(self.config.opacity)
        self.window.present()
        self._apply_input_region()

        GLib.timeout_add(400, self._track_window)
        GLib.timeout_add_seconds(5, self._track_window_periodic)
        GLib.timeout_add(500, self._watch_config)
        if self.duration > 0:
            GLib.timeout_add(int(self.duration * 1000), self._on_duration)

        for signum in (signal.SIGINT, signal.SIGTERM):
            GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signum, self._on_quit_signal)
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGHUP, self._on_reload_signal)

        try:
            self.loop.run()
        finally:
            self._release_control_socket()
        return 0

    def _build_window(self) -> None:
        """Create the surface and its widgets; present() is the caller's job."""
        self.window = Gtk.Window()
        self.window.set_title(APP_NAME)
        Gtk4LayerShell.init_for_window(self.window)
        Gtk4LayerShell.set_namespace(self.window, "neo-eyes")
        Gtk4LayerShell.set_layer(self.window, Gtk4LayerShell.Layer.OVERLAY)

        self.area = Gtk.DrawingArea()
        self.area.set_draw_func(self.view.draw)
        self.window.set_child(self.area)
        self.window.connect("realize", lambda *_: self._apply_input_region())
        self.window.connect("map", lambda *_: self._apply_input_region())

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", self._on_key)
        self.window.add_controller(key_controller)

        click_controller = Gtk.GestureClick()
        click_controller.connect("pressed", self._on_click)
        self.area.add_controller(click_controller)

        provider = Gtk.CssProvider()
        provider.load_from_data(b"window { background: transparent; }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self._tick_source = None
        self._stop_idle_poll()
        self._start_tick()

    def _start_tick(self) -> None:
        """Drive animation from the frame clock only while something moves."""
        if self._tick_source is None:
            self._tick_source = self.area.add_tick_callback(self._on_tick)

    def _start_idle_poll(self) -> None:
        if self._idle_poll is None:
            self._idle_poll = GLib.timeout_add(100, self._on_idle_poll)

    def _stop_idle_poll(self) -> None:
        if self._idle_poll is not None:
            GLib.source_remove(self._idle_poll)
            self._idle_poll = None

    def _apply_window_state(self) -> None:
        """Anchors, layer-shell zone, keyboard mode, size and monitor."""
        fullscreen = self.config.mode == "fullscreen"
        self._apply_placement()
        # Zone 0 puts a fullscreen surface inside the area the panels reserved,
        # so the bar and other panels stay visible (A2).
        Gtk4LayerShell.set_exclusive_zone(self.window, 0 if fullscreen else -1)
        keyboard = Gtk4LayerShell.KeyboardMode.NONE
        if fullscreen and self.config.interactive:
            keyboard = Gtk4LayerShell.KeyboardMode.ON_DEMAND
        Gtk4LayerShell.set_keyboard_mode(self.window, keyboard)

        if fullscreen:
            if self._fullscreen_monitor is None:
                self._fullscreen_monitor = self._pointer_monitor()
            monitor = self._fullscreen_monitor or self._home_monitor
            width = height = -1
            if monitor is not None:
                Gtk4LayerShell.set_monitor(self.window, monitor)
                geometry = monitor.get_geometry()
                width, height = self.view.fit_to_area(
                    float(geometry.width), float(geometry.height)
                )
            else:
                log("no monitor to fill; keeping the configured size")
            self.window.set_default_size(width, height)
            self.area.set_size_request(width, height)
        else:
            self._fullscreen_monitor = None
            self.view.clear_design()
            if self.config.monitor:
                self._apply_monitor()
            elif self._home_monitor is not None:
                Gtk4LayerShell.set_monitor(self.window, self._home_monitor)
            self._apply_size()
        self._input_key = None

    def _apply_mode(self) -> None:
        """Switch between overlay and fullscreen.

        The keyboard mode of a layer surface cannot change after it is mapped,
        so a switch that changes it rebuilds the surface instead (A5/A6).
        """
        key = (self.config.mode, self.config.interactive)
        if key == getattr(self, "_built_key", None):
            self._apply_input_region()
            return
        old = self.window
        self._build_window()
        self._apply_window_state()
        self._built_key = key
        if self.config.reduced_motion:
            self._fade_start = None
            self.area.set_opacity(self.config.opacity)
        else:
            self._fade_start = time.monotonic()
            self.area.set_opacity(0.0)
        self.window.present()
        self._apply_input_region()
        if old is not None:
            old.destroy()

    def _pointer_monitor(self):
        """The monitor under the pointer, else the first one (Q4)."""
        display = Gdk.Display.get_default()
        if display is None:
            return None
        monitors = display.get_monitors()
        pointer = self.view.pointer or self.cursor.pos()
        if pointer is not None and hasattr(display, "get_monitor_at_point"):
            try:
                monitor = display.get_monitor_at_point(pointer[0], pointer[1])
            except (TypeError, AttributeError):
                monitor = None
            if monitor is not None:
                return monitor
        if monitors.get_n_items() > 0:
            return monitors.get_item(0)
        return None

    def _on_quit_signal(self) -> bool:
        self.quit()
        return False

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape and self.config.mode == "fullscreen":
            self._set("mode", "overlay")
            return True
        return False

    def _on_click(self, gesture, presses: int, _x: float, _y: float) -> None:
        if gesture.get_current_button() != 1:
            return
        self.view.squint()
        if self.config.mode == "fullscreen" and presses >= 2:
            self._set("mode", "overlay")

    def _on_duration(self) -> bool:
        self.quit()
        return False

    def _on_reload_signal(self) -> bool:
        self.reload()
        return False

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self.loop.quit()

    def _on_tick(self, _widget, _clock) -> bool:
        if self._advance(time.monotonic()):
            return True
        self._tick_source = None      # returning False stops the frame clock
        self._start_idle_poll()
        return False

    def _on_idle_poll(self) -> bool:
        self._idle_poll = None
        if self._advance(time.monotonic()):
            self._start_tick()
            return False
        return True

    def _advance(self, now: float) -> bool:
        """One animation step. Returns True while frames are still needed."""
        interval = 1.0 / self.config.fps
        if self.view.slow_pose or self.view.drifting:
            # Lids and the idle drift move slowly, so 60 Hz is wasted work:
            # they run at 30 Hz (S3/N1), while the gaze follows the pointer
            # at the configured rate.
            interval = max(interval, self.MOOD_STEP)
        if now - self._last_update < interval * 0.9 and self._fade_start is None:
            return True
        dt = 0.0 if self._last_update == 0.0 else min(0.12, now - self._last_update)
        self._last_update = now
        tick_start = time.perf_counter()
        active = self.view.tick(now, dt)
        tick_cost = (time.perf_counter() - tick_start) * 1000.0
        self.tick_ms = (tick_cost if not self.tick_ms
                        else self.tick_ms * 0.9 + tick_cost * 0.1)
        if self.view.blinking:
            # Keep the clock alive: an unchanged instant at the start of a
            # blink must not drop us back to the 100 ms idle poll.
            active = True
        if active:
            self.area.queue_draw()
        if self._drive_fade(now):
            active = True
        self._refresh_input_region()
        return active

    def _drive_fade(self, now: float) -> bool:
        """Fade in after a mode switch (E5), unless reduced_motion is set.

        Returns True while the fade is still running.
        """
        if self._fade_start is None:
            return False
        elapsed = now - self._fade_start
        if self.config.reduced_motion or elapsed >= self.FADE_TIME:
            self._fade_start = None
            self.area.set_opacity(self.config.opacity)
            return False
        self.area.set_opacity(self.config.opacity * _smoothstep(elapsed / self.FADE_TIME))
        return True

    def _refresh_input_region(self) -> None:
        """Keep the interactive hit area glued to the eyes as the window resizes."""
        if not (self.config.mode == "fullscreen" and self.config.interactive):
            return
        key = (self.config.mode, self.config.click_through,
               self.config.interactive, self.view.width, self.view.height,
               self.view.origin,
               self.window.get_width(), self.window.get_height())
        if key != self._input_key:
            self._apply_input_region()

    # -- settings ---------------------------------------------------------- #

    def _stat_config(self) -> int | None:
        try:
            return self.config_path.stat().st_mtime_ns
        except OSError:
            return None

    def _watch_config(self) -> bool:
        now = time.monotonic()
        if now < self._next_stat:
            return True
        self._next_stat = now + 1.0
        mtime = self._stat_config()
        if mtime is not None and mtime != self._mtime:
            self._mtime = mtime
            self.reload()
        if self.config.theme in ("auto", "omarchy") and "theme" not in self.overrides:
            signature = omarchy_signature()
            if signature != self._theme_sig:
                self._theme_sig = signature
                self.palette = build_palette(self.config)
                self.view.palette = self.palette
                self.area.queue_draw()
        return True

    def reload(self) -> None:
        config = apply_overrides(load_config(self.config_path), self.overrides)
        self.apply(config)

    def apply(self, config: Config) -> None:
        old = self.config
        self.config = config
        self.view.config = config

        if (config.theme, config.accent) != (old.theme, old.accent):
            self.palette = build_palette(config)
            self.view.palette = self.palette
            self.area.queue_draw()

        mode_changed = (config.mode, config.interactive) != (
            old.mode, old.interactive
        )
        if mode_changed:
            self._apply_mode()
        elif config.mode == "fullscreen":
            if (config.eye_ratio, config.spread, config.max_eye, config.pupil) != (
                old.eye_ratio, old.spread, old.max_eye, old.pupil
            ):
                # The surface is cut to the eyes, so a new shape is a new size.
                self._apply_window_state()
            elif config.click_through != old.click_through:
                self._apply_input_region()
        else:
            if config.size != old.size:
                self._apply_size()
            if (config.position, config.margin) != (old.position, old.margin):
                self._apply_placement()
            if config.monitor != old.monitor:
                self._apply_monitor()

        if config.opacity != old.opacity and self._fade_start is None:
            self.area.set_opacity(config.opacity)
        if config.click_through != old.click_through:
            self._apply_input_region()
        if config.blink != old.blink and not config.blink:
            self.view.openness = 1.0
            self.area.queue_draw()
        if (config.size, config.position, config.margin) != (
            old.size, old.position, old.margin
        ):
            GLib.timeout_add(600, self._track_window)

    def _apply_size(self) -> None:
        if self.config.mode == "fullscreen":
            return
        width, height = parse_size(self.config.size)
        self.area.set_size_request(width, height)
        self.window.set_default_size(width, height)
        GLib.idle_add(self._apply_input_region)

    def _apply_input_region(self) -> None:
        """Empty by default: the eyes are click-through.

        In fullscreen with ``interactive`` on, only the eyes themselves take
        input, so a double click or Escape can leave the mode (A5/A6).
        """
        surface = self.window.get_surface()
        if surface is None:
            return
        width, height = surface.get_width(), surface.get_height()
        region = cairo.Region()
        if not self.config.click_through:
            region = cairo.Region(cairo.RectangleInt(0, 0, width, height))
        elif self.config.mode == "fullscreen" and self.config.interactive:
            for shape in self.view.shapes():
                x1, y1, x2, y2 = shape.bounds()
                pad = max(6.0, shape.ry * 0.08)
                region.union(cairo.RectangleInt(
                    int(x1 - pad - self.view.origin[0]),
                    int(y1 - pad - self.view.origin[1]),
                    int(x2 - x1 + 2 * pad), int(y2 - y1 + 2 * pad),
                ))
        self._input_key = (self.config.mode, self.config.click_through,
                           self.config.interactive,
                           self.view.width, self.view.height,
                           self.window.get_width(), self.window.get_height())
        surface.set_input_region(region)

    def _apply_placement(self) -> None:
        window = self.window
        edges = (
            Gtk4LayerShell.Edge.TOP, Gtk4LayerShell.Edge.BOTTOM,
            Gtk4LayerShell.Edge.LEFT, Gtk4LayerShell.Edge.RIGHT,
        )
        for edge in edges:
            Gtk4LayerShell.set_anchor(window, edge, False)
            Gtk4LayerShell.set_margin(window, edge, 0)
        if self.config.mode == "fullscreen":
            # Anchoring nothing centres the surface on the output, and it is
            # only as large as the eyes, so nothing else is covered (N7).
            return
        if self.config.position == "top":
            Gtk4LayerShell.set_anchor(window, Gtk4LayerShell.Edge.TOP, True)
            Gtk4LayerShell.set_margin(
                window, Gtk4LayerShell.Edge.TOP, self.config.margin
            )
        elif self.config.position == "bottom":
            Gtk4LayerShell.set_anchor(window, Gtk4LayerShell.Edge.BOTTOM, True)
            Gtk4LayerShell.set_margin(
                window, Gtk4LayerShell.Edge.BOTTOM, self.config.margin
            )

    def _apply_monitor(self) -> None:
        name = self.config.monitor
        if not name:
            return
        display = Gdk.Display.get_default()
        monitors = display.get_monitors()
        for index in range(monitors.get_n_items()):
            monitor = monitors.get_item(index)
            if monitor.get_connector() == name:
                Gtk4LayerShell.set_monitor(self.window, monitor)
                return
        log(f"monitor {name!r} not found")

    def _track_window(self) -> bool:
        self.tracker.refresh()
        return False

    def _track_window_periodic(self) -> bool:
        self.tracker.refresh()
        return True

    # -- control socket ---------------------------------------------------- #

    def _acquire_control_socket(self) -> bool:
        RUNTIME_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        if CONTROL_SOCKET.exists():
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.4)
                    probe.connect(str(CONTROL_SOCKET))
                    probe.sendall(b"ping")
                    if probe.recv(16).strip() == b"pong":
                        print(f"{APP_NAME} is already running", file=sys.stderr)
                        return False
            except OSError:
                pass
            try:
                CONTROL_SOCKET.unlink()
            except OSError:
                pass
        try:
            self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._server.bind(str(CONTROL_SOCKET))
            self._server.listen(4)
        except OSError as error:
            log(f"cannot create control socket: {error}")
            return False
        GLib.io_add_watch(
            self._server.fileno(), GLib.IOCondition.IN, self._on_connection
        )
        return True

    def _release_control_socket(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
        try:
            CONTROL_SOCKET.unlink()
        except OSError:
            pass

    def _on_connection(self, _fd: int, _condition) -> bool:
        try:
            connection, _ = self._server.accept()
        except OSError:
            return True
        try:
            connection.settimeout(0.3)
            request = connection.recv(4096).decode("utf-8", "replace").strip()
            reply = self.handle(request)
            connection.sendall((reply + "\n").encode())
        except OSError:
            pass
        finally:
            connection.close()
        return True

    def handle(self, request: str) -> str:
        parts = request.split()
        if not parts:
            return HELP
        command = parts[0].lower()
        arguments = parts[1:]

        if command in ("help", "?"):
            return HELP
        if command == "ping":
            return "pong"
        if command == "status":
            return self._status()
        if command == "quit":
            GLib.idle_add(self.quit)
            return "bye"
        if command == "reload":
            self.reload()
            return "reloaded"
        if command in ("fullscreen", "overlay"):
            self._set("mode", command)
            return f"mode = {command}"

        if command in ("theme", "accent", "size", "eye_ratio", "spread",
                       "pupil", "max_eye", "position", "margin",
                       "fps", "opacity", "blink", "wander", "shadow",
                       "click_through", "mode", "interactive",
                       "reduced_motion", "sleep_after", "reactive",
                       "monitor"):
            if not arguments:
                return f"error: {command} needs a value"
            raw = " ".join(arguments)
            try:
                value = _coerce(command, raw)
            except (TypeError, ValueError) as error:
                return f"error: {error}"
            self._set(command, value)
            shown = ("on" if value else "off") if isinstance(value, bool) else value
            return f"{command} = {shown if shown != '' else 'auto'}"

        return f"error: unknown command {command!r} (try 'help')"

    def _set(self, key: str, value) -> None:
        try:
            update_config_file(self.config_path, {key: value})
            self._mtime = self._stat_config()
        except OSError as error:
            log(f"cannot save config: {error}")
        config = apply_overrides(load_config(self.config_path), self.overrides)
        setattr(config, key, value)
        self.apply(config)

    def _status(self) -> str:
        config = self.config
        rect = self.tracker.rect
        pointer = self.view.pointer
        lines = [
            f"{APP_NAME} {VERSION}  (pid {os.getpid()})",
            f"theme     {self.palette.name}",
            f"size      {config.size}",
            f"mode      {config.mode} (interactive {'on' if config.interactive else 'off'}"
            f", surface {self.window.get_width()}x{self.window.get_height()})",
            f"shape     eye_ratio {config.eye_ratio:g}  spread {config.spread:g}  "
            f"pupil {config.pupil:g}  max_eye {config.max_eye or 'none'}",
            f"position  {config.position} (margin {config.margin})",
            f"fps       {config.fps}",
            f"opacity   {config.opacity:g}",
            f"blink     {'on' if config.blink else 'off'}",
            f"mood      {'sleeping' if self.view.sleeping else 'awake'} "
            f"(idle {self.view.idle:.0f}s)",
            f"wander    {'on' if config.wander else 'off'}",
            f"shadow    {'on' if config.shadow else 'off'}",
            f"clickthru {'on' if config.click_through else 'off'}",
            f"monitor   {config.monitor or 'auto'}",
            f"rect      {rect}",
            f"frames    {self.view.frames} "
            f"(draw {self.view.draw_ms:.2f} ms, tick {self.tick_ms:.2f} ms)",
            f"cursor    {pointer if pointer else 'unknown'}",
        ]
        if pointer is None and self.cursor.error:
            lines.append(f"cursor error: {self.cursor.error}")
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
#  CLI
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
#  Self-check
# --------------------------------------------------------------------------- #

CHECK_SIZES = (
    (80, 60), (120, 70), (360, 170), (900, 420),
    (1280, 800), (1920, 1080), (2560, 1440), (3840, 2160),
)

CHECK_SHAPES = (
    (1.28, 0.08, 0.44, 0),
    (1.00, 0.00, 0.44, 0),
    (2.40, 0.30, 0.70, 0),
    (0.60, 0.60, 0.20, 0),
    (1.28, 0.08, 0.44, 220),
    (3.00, 0.45, 0.90, 90),
)


def selfcheck(stream=sys.stdout) -> int:
    """Check geometry, scaling and config coercion without a display."""
    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    def close(first: float, second: float, tolerance: float = 0.51) -> bool:
        return abs(first - second) <= tolerance

    for width, height in CHECK_SIZES:
        for eye_ratio, spread, pupil, max_eye in CHECK_SHAPES:
            left, right = eye_shapes(
                width, height, eye_ratio=eye_ratio,
                spread=spread, max_eye=max_eye,
            )
            label = (f"{width}x{height} ratio={eye_ratio} spread={spread} "
                     f"pupil={pupil} max_eye={max_eye}")
            for index, shape in enumerate((left, right)):
                left_x, top, right_x, bottom = shape.bounds()
                check(shape.rx > 0 and shape.ry > 0, f"{label}: eye {index} empty")
                check(left_x >= -0.01, f"{label}: eye {index} overflows the left edge")
                check(top >= -0.01, f"{label}: eye {index} overflows the top edge")
                check(right_x <= width + 0.01,
                      f"{label}: eye {index} overflows the right edge")
                check(bottom <= height + 0.01,
                      f"{label}: eye {index} overflows the bottom edge")
                check(close(shape.ry, shape.rx / max(eye_ratio, 0.01)),
                      f"{label}: eye {index} breaks the eye_ratio")
                if max_eye > 0:
                    check(shape.ry * 2 <= max_eye + 0.01,
                          f"{label}: eye {index} ignores max_eye")
                # The iris must leave a clear ring of sclera at full deflection.
                reach = gaze_reach(shape.ry)
                clearance = shape.ry - reach - iris_radius(shape.ry)
                check(clearance >= 2.0 * GAZE_MARGIN * shape.ry - 0.01,
                      f"{label}: eye {index} lacks the {GAZE_MARGIN:.0%} gaze margin")
                check(iris_radius(shape.ry) * pupil < shape.ry,
                      f"{label}: eye {index} pupil does not fit")

            check(left.cy == right.cy == height / 2.0, f"{label}: eyes are not level")
            check(close(left.cy - left.ry, right.cy - right.ry, 0.01),
                  f"{label}: eyes are not the same size")
            # Symmetry about the surface centre.
            check(close((left.cx + right.cx) / 2.0, width / 2.0),
                  f"{label}: the pair is not centred")
            # Pair separation follows spread, unless space ran out.
            gap = right.cx - right.rx - (left.cx + left.rx)
            check(gap >= -0.01, f"{label}: the eyes overlap")
            check(gap <= spread * width + 0.01,
                  f"{label}: the gap exceeds spread")

    # Scaling: doubling the surface doubles the geometry (HiDPI, D1/D6).
    base = eye_shapes(360, 170)
    doubled = eye_shapes(720, 340)
    for first, second in zip(base, doubled):
        check(close(first.cx * 2.0, second.cx, 0.02)
              and close(first.cy * 2.0, second.cy, 0.02)
              and close(first.rx * 2.0, second.rx, 0.02)
              and close(first.ry * 2.0, second.ry, 0.02),
              "geometry does not scale linearly with the surface")

    # Config handling: bounds are enforced, nonsense is rejected (E2).
    good = {"eye_ratio": "1.5", "spread": "0.12", "pupil": "0.5", "max_eye": "300"}
    for key, value in good.items():
        try:
            check(_coerce(key, value) == float(value) if key != "max_eye"
                  else _coerce(key, value) == int(value),
                  f"config: {key} = {value!r} did not coerce")
        except (TypeError, ValueError) as error:
            check(False, f"config: {key} = {value!r} raised {error}")
    for key, value in (("eye_ratio", "0.1"), ("eye_ratio", "9"),
                       ("spread", "-1"), ("spread", "2"),
                       ("pupil", "0"), ("pupil", "1"),
                       ("mode", "full"), ("mode", "wallpaper")):
        try:
            _coerce(key, value)
            check(False, f"config: {key} = {value!r} was accepted")
        except ValueError:
            pass
    check(_coerce("mode", "fullscreen") == "fullscreen"
          and _coerce("mode", "OVERLAY") == "overlay",
          "config: mode did not coerce")

    # In fullscreen the eye height is capped at 28% of the surface (D3);
    # in overlay it is not capped unless max_eye says so.
    for mode, size, expected in (("fullscreen", (2560, 1440), 0.28 * 1440),
                                 ("overlay", (360, 170), 0.0)):
        config = Config(mode=mode)
        view = EyesView(config, build_palette(config), HyprCursor(),
                        WindowTracker("neo-eyes"))
        view.width, view.height = float(size[0]), float(size[1])
        cap = view._max_eye()
        check(abs(cap - expected) < 0.01,
              f"{mode} at {size[0]}x{size[1]}: eye cap is {cap}, want {expected}")
        for shape in view.shapes():
            check(shape.ry * 2 <= expected + 0.01 if expected else True,
                  f"{mode}: eye ignores the height cap")
    for text in ("80x60", "3840x2160", " 1920 × 1080 "):
        try:
            parse_size(text)
        except ValueError as error:
            check(False, f"size {text!r} rejected: {error}")
    for text in ("20x20", "9999x60", "wide"):
        try:
            parse_size(text)
            check(False, f"size {text!r} was accepted")
        except ValueError:
            pass

    # C3: doze off after sleep_after, wake within 200 ms of movement.
    config = Config(sleep_after=1)
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view._last_move = 0.0
    clock = 0.0
    for _ in range(400):          # 4 s of stillness in 10 ms steps
        clock += 0.01
        view._update_mood(clock, 0.01)
    check(view.sleeping, "C3: the eyes never dozed off")
    check(abs(view.lid - EyesView.SLEEP_LID) < 0.05,
          f"C3: the droop settled at {view.lid:.2f}")
    view._last_move = clock
    for _ in range(20):           # 200 ms of movement
        clock += 0.01
        view._update_mood(clock, 0.01)
    check(not view.sleeping and view.lid < 0.06,
          f"C3: waking took longer than 200 ms (lid {view.lid:.2f})")

    # C4: reduced_motion must keep the eyes still on a click.
    config = Config(reduced_motion=True)
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view.squint()
    check(view.squint_level == 0.0, "C4: squint ignored reduced_motion")

    # reduced_motion stops blinks as well as fades and squints (N10).
    config = Config(reduced_motion=True)
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view.width, view.height = 360.0, 170.0
    view._next_blink = 0.0
    for step in range(20):
        view.tick(1000.0 + step * 0.05, 0.05)
        check(view.openness == 1.0, "N10: reduced_motion still blinks")
        if view.openness != 1.0:
            break

    # S2: the lids are a mask, so a blink must never stretch the eye and the
    # iris must be hidden exactly when the lids meet.
    def rest_view() -> "EyesView":
        config = Config(theme="mono", shadow=False)
        view = EyesView(config, build_palette(config), HyprCursor(),
                        WindowTracker("neo-eyes"))
        view.width, view.height = 360.0, 170.0
        view.look = [(0.0, 0.0), (0.0, 0.0)]
        return view

    def render(view) -> cairo.ImageSurface:
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 360, 170)
        view.draw(None, cairo.Context(surface), 360, 170)
        surface.flush()
        return surface

    def pixels(surface) -> tuple:
        data = bytes(surface.get_data())
        return data, surface.get_stride()

    def pupil_run(surface, cx: float, cy: float) -> int:
        data, stride = pixels(surface)
        row = data[int(cy) * stride:(int(cy) + 1) * stride]

        def dark(x: int) -> bool:
            blue, green, red, alpha = (row[4 * x], row[4 * x + 1],
                                       row[4 * x + 2], row[4 * x + 3])
            return (alpha > 200
                    and 0.2126 * red + 0.7152 * green + 0.0722 * blue < 26)

        centre = int(cx)
        if not dark(centre):
            return 0
        left = right = centre
        while left > 0 and dark(left - 1):
            left -= 1
        while right < 359 and dark(right + 1):
            right += 1
        return right - left + 1

    view = rest_view()
    resting = render(view)
    shapes = view.shapes()
    open_pupil = pupil_run(resting, shapes[0].cx, shapes[0].cy)
    view.openness_eyes = [0.5, 0.5]
    half = render(view)
    half_pupil = pupil_run(half, shapes[0].cx, shapes[0].cy)
    check(open_pupil > 4 and abs(half_pupil - open_pupil) <= 2,
          f"S2: a blink stretched the pupil ({open_pupil} -> {half_pupil} px)")

    # A closed eye: the lids meet, and nothing of the iris or pupil shows.
    view.openness_eyes = [0.0, 0.0]
    closed = render(view)

    # Small eyes have their own LODs; they still must not leak pixels.
    tiny = cairo.ImageSurface(cairo.FORMAT_ARGB32, 104, 76)
    tiny_view = rest_view()
    tiny_view.width, tiny_view.height = 104.0, 76.0
    tiny_view.openness_eyes = [0.6, 0.6]
    tiny_view.draw(None, cairo.Context(tiny), 104, 76)
    tiny.flush()
    data, stride = pixels(closed)
    darkest = 1.0
    for shape in shapes:
        for y in range(max(0, int(shape.cy - shape.ry)),
                       min(170, int(shape.cy + shape.ry) + 1)):
            for x in range(max(0, int(shape.cx - shape.rx)),
                           min(360, int(shape.cx + shape.rx) + 1)):
                u = (x - shape.cx) / shape.rx
                v = (y - shape.cy) / shape.ry
                if u * u + v * v > 0.86:
                    continue          # stay clear of the outline itself
                blue, green, red, alpha = (data[y * stride + 4 * x + offset]
                                           for offset in range(4))
                if alpha < 200:
                    continue
                value = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255.0
                darkest = min(darkest, value)
    check(darkest > 0.25,
          f"S2: the closed eye still shows the pupil (darkest {darkest:.2f})")

    # The margin has to be a visible line, not a hairline that vanishes:
    # across a shut eye it must be dark and span the width of the eye.
    data, stride = pixels(closed)
    dark_run = 0
    for shape in shapes:
        centre = int(shape.cy)
        thinnest = 1.0
        span = 0
        for y in range(centre - 4, centre + 5):
            row = data[y * stride:(y + 1) * stride]
            dark = 0
            for x in range(max(0, int(shape.cx - shape.rx)),
                           min(360, int(shape.cx + shape.rx)) + 1):
                blue, green, red, alpha = (row[4 * x + offset]
                                           for offset in range(4))
                if alpha < 200:
                    continue
                value = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255.0
                thinnest = min(thinnest, value)
                if value < 0.55:
                    dark += 1
            span = max(span, dark)
        check(thinnest < 0.62 and span >= shape.rx * 1.2,
              f"S2: the shut margin is not a line (min {thinnest:.2f}, "
              f"{span} px of {shape.rx * 2:.0f})")
        dark_run += span
    check(dark_run > 0, "S2: no margin was drawn at all")

    # Iris texture must switch off below the LOD, or tiny eyes look dirty.
    check(not view._iris_detail(12.0) and view._iris_detail(30.0),
          "S2: the iris detail LOD is wrong")

    # Nothing may be painted outside the eye itself (shadow off).
    for label, surface in (("rest", resting), ("half", half), ("shut", closed),
                           ("tiny", tiny)):
        data, stride = pixels(surface)
        limit_w, limit_h = surface.get_width(), surface.get_height()
        box = (limit_w, limit_h, -1, -1)
        for y in range(limit_h):
            for x in range(limit_w):
                if data[y * stride + 4 * x + 3] > 8:
                    box = (min(box[0], x), min(box[1], y),
                           max(box[2], x), max(box[3], y))
        if label == "tiny":
            used = tiny_view.shapes()
            pad = 2.0
        else:
            used = shapes
            pad = 2.0
        limit = (min(shape.bounds()[0] for shape in used) - pad,
                 min(shape.bounds()[1] for shape in used) - pad,
                 max(shape.bounds()[2] for shape in used) + pad,
                 max(shape.bounds()[3] for shape in used) + pad)
        check(box[0] >= limit[0] and box[1] >= limit[1]
              and box[2] <= limit[2] and box[3] <= limit[3],
              f"S2: {label} paints outside the eyes: {box} vs {limit}")

    # A full blink must end exactly on the resting look (S2).
    view = rest_view()
    before = pixels(render(view))[0]
    view._next_blink = 0.0
    clock = 1000.0
    for _ in range(120):
        clock += 1.0 / 30.0
        view._update_blink(clock)      # no pointer polling: gaze stays put
        if not view.blinking and view.openness == 1.0:
            break
    check(not view.blinking, "S2: the blink never finished")
    after = pixels(render(view))[0]
    check(before == after, "S2: the eye does not return to its resting look")

    # A fullscreen surface holds the eyes, not the output (N7), and the
    # compositor centres it, so the cut must be symmetric.
    config = Config(theme="mono", mode="fullscreen")
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    surface_w, surface_h = view.fit_to_area(1536.0, 838.0)
    check(surface_w < 900 and surface_h < 360,
          f"N7: the fullscreen surface is still {surface_w}x{surface_h}")
    left, right = view.shapes()
    check(abs((left.cx + right.cx) / 2.0 - 768.0) < 1.0,
          "fullscreen: the pair is not centred on the output")
    check(abs(view.origin[0] - (1536.0 - view.origin[0] - surface_w)) <= 1.0,
          f"fullscreen: the cut {view.origin[0]}+{surface_w} is not symmetric")

    # N7: the cached backdrop is the eyes, not the output.
    config = Config(theme="mono", mode="fullscreen")
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view.width, view.height = 1536.0, 838.0
    view.draw(None, cairo.Context(
        cairo.ImageSurface(cairo.FORMAT_ARGB32, 16, 16)), 1536, 838)
    box = view._backdrop_box
    check(box[2] < 1000 and box[3] < 400,
          f"N7: the backdrop covers {box[2]}x{box[3]} of 1536x838")

    # The new keys bound their inputs.
    check(_coerce("sleep_after", "-5") == 0
          and _coerce("sleep_after", "99999") == 7200
          and _coerce("reactive", "off") is False,
          "config: sleep_after / reactive did not coerce")


    total = len(failures)
    for message in failures:
        print(f"FAIL {message}", file=stream)
    if failures:
        print(f"{total} check(s) failed", file=stream)
        return 1
    print("selfcheck: geometry, scaling and config checks passed", file=stream)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=Path(sys.argv[0]).name or "neo_eyes.py",
        description="A lightweight xeyes for Wayland/Hyprland.",
        epilog="Run 'neo_eyes.py ctl help' to change settings of a running instance.",
    )
    parser.add_argument("--config", type=Path, default=CONFIG_PATH,
                        help="config file (default: %(default)s)")
    parser.add_argument("--theme", choices=THEME_NAMES, help="colour theme")
    parser.add_argument("--accent", help="iris colour, e.g. #7dd3fc")
    parser.add_argument("--size", help="window size, e.g. 360x170")
    parser.add_argument("--eye-ratio", dest="eye_ratio",
                        help="width/height of one eye (0.6 - 3.0)")
    parser.add_argument("--spread", help="gap between the eyes, fraction of the width")
    parser.add_argument("--pupil", help="pupil radius / iris radius (0.2 - 0.9)")
    parser.add_argument("--max-eye", dest="max_eye",
                        help="cap on the eye height in pixels (0 = no limit)")
    parser.add_argument("--position", choices=POSITIONS)
    parser.add_argument("--mode", choices=MODES, help="overlay or fullscreen")
    parser.add_argument("--interactive", action=argparse.BooleanOptionalAction,
                        default=None,
                        help="in fullscreen, let the eyes take clicks and Escape")
    parser.add_argument("--reduced-motion", dest="reduced_motion",
                        action=argparse.BooleanOptionalAction, default=None,
                        help="no fade when the mode changes")
    parser.add_argument("--margin", type=int, help="edge distance in pixels")
    parser.add_argument("--fps", type=int, help="pointer sampling rate (10-240)")
    parser.add_argument("--opacity", type=float)
    parser.add_argument("--monitor", help="monitor connector name")
    parser.add_argument("--blink", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--wander", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--shadow", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--sleep-after", dest="sleep_after", type=int,
                        help="seconds of stillness before dozing (0 = never)")
    parser.add_argument("--reactive", action=argparse.BooleanOptionalAction,
                        default=None, help="squint when the eyes are clicked")
    parser.add_argument("--click-through", action=argparse.BooleanOptionalAction,
                        default=None, dest="click_through")
    parser.add_argument("--init-config", action="store_true",
                        help="write the default config file and exit")
    parser.add_argument("--list-themes", action="store_true")
    parser.add_argument("--selfcheck", action="store_true",
                        help="check geometry and config handling offscreen, then exit")
    parser.add_argument("--demo", action="store_true",
                        help="ignore the pointer and orbit a virtual one")
    parser.add_argument("--duration", type=float, default=0.0, metavar="SECONDS",
                        help="quit after SECONDS (for demos and screenshots)")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    return parser


def main(argv: list[str]) -> int:
    if argv and argv[0] == "ctl":
        return run_ctl(argv[1:])

    # A tiny cairo surface is cheaper through the cairo renderer than through
    # the GL/Vulkan ones; keep an explicit choice if the user made one.
    os.environ.setdefault("GSK_RENDERER", "cairo")

    parser = build_parser()
    arguments = parser.parse_args(argv)

    if arguments.list_themes:
        print("built-in:", ", ".join(BUILTIN_THEMES))
        print("special:  auto, omarchy")
        colors = _omarchy_colors()
        print("omarchy:  detected" if colors else "omarchy:  not found")
        return 0

    if arguments.selfcheck:
        return selfcheck()

    if arguments.init_config:
        arguments.config.parent.mkdir(parents=True, exist_ok=True)
        if arguments.config.exists():
            print(f"already exists: {arguments.config}", file=sys.stderr)
            return 1
        arguments.config.write_text(CONFIG_TEMPLATE, encoding="utf-8")
        print(f"wrote {arguments.config}")
        return 0

    if not arguments.config.exists() and arguments.config == CONFIG_PATH:
        try:
            arguments.config.parent.mkdir(parents=True, exist_ok=True)
            arguments.config.write_text(CONFIG_TEMPLATE, encoding="utf-8")
        except OSError as error:
            log(f"cannot create config: {error}")

    overrides: dict = {}
    for key in ("theme", "accent", "size", "eye_ratio", "spread", "pupil",
                "max_eye", "position", "margin", "fps", "opacity", "monitor",
                "blink", "wander", "shadow", "click_through", "mode",
                "interactive", "reduced_motion", "sleep_after", "reactive"):
        value = getattr(arguments, key)
        if value is None:
            continue
        try:
            overrides[key] = _coerce(key, value)
        except (TypeError, ValueError) as error:
            parser.error(str(error))

    config = apply_overrides(load_config(arguments.config), overrides)
    app = App(config, arguments.config, overrides,
              demo=arguments.demo, duration=arguments.duration)
    return app.run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
