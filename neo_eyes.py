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
  position <top|center|bottom>
  margin <px>             distance from the top/bottom edge
  fps <hz>                pointer sampling rate (10-240)
  opacity <0..1>
  blink <on|off>
  wander <on|off>
  shadow <on|off>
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

# Let clicks pass through the eyes to whatever is underneath.
click_through = true

# Restrict to a monitor connector name (e.g. "HDMI-A-1"). Empty = automatic.
monitor = ""
'''


@dataclass(slots=True)
class Config:
    theme: str = "auto"
    accent: str = ""
    size: str = "360x170"
    position: str = "top"
    margin: int = 72
    fps: int = 60
    opacity: float = 1.0
    blink: bool = True
    wander: bool = False
    shadow: bool = True
    click_through: bool = True
    monitor: str = ""


def log(message: str) -> None:
    print(f"[{APP_NAME}] {message}", file=sys.stderr, flush=True)


def parse_size(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{2,4})\s*[x×]\s*(\d{2,4})\s*", str(value))
    if not match:
        raise ValueError(f"invalid size {value!r} (expected e.g. 360x170)")
    width, height = int(match.group(1)), int(match.group(2))
    if not (80 <= width <= 2000 and 60 <= height <= 2000):
        raise ValueError("size must be between 80x60 and 2000x2000")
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
    if field_name == "opacity":
        return max(0.05, min(1.0, float(value)))
    if field_name in ("blink", "wander", "shadow", "click_through"):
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


@dataclass(frozen=True, slots=True)
class Palette:
    name: str
    accent: tuple
    iris_hi: tuple
    iris_lo: tuple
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
    return Palette(
        name=name,
        accent=accent,
        iris_hi=mix(accent, (1.0, 1.0, 1.0), 0.55),
        iris_lo=shade(accent, 0.45),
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


class EyesView:
    """Holds the gaze state and paints the eyes."""

    LOOK_EASE = 16.0      # 1/s
    BLINK_CLOSE = 0.075   # s
    BLINK_OPEN = 0.13     # s
    IDLE_AFTER = 2.5      # s before wandering / slow polling

    def __init__(self, config: Config, palette: Palette, cursor: HyprCursor,
                 tracker: WindowTracker, demo: bool = False) -> None:
        self.config = config
        self.palette = palette
        self.cursor = cursor
        self.tracker = tracker
        self.demo = demo

        self.width = 360
        self.height = 170
        self.look = [(0.0, 0.0), (0.0, 0.0)]
        self.openness = 1.0

        self._pointer: tuple[float, float] | None = None
        self._last_move = time.monotonic()
        self._last_poll = 0.0

        self._cache_key: tuple | None = None
        self._backdrop: cairo.ImageSurface | None = None
        self._iris_sprite: cairo.ImageSurface | None = None
        self._iris_size = 0.0
        self.frames = 0

        now = time.monotonic()
        self._blink_start = -1.0
        self._next_blink = now + random.uniform(2.0, 5.0)
        self._wander_until = 0.0
        self._wander_dir = (0.0, 0.0)

    # -- geometry ---------------------------------------------------------- #

    def geometry(self):
        width, height = max(self.width, 40.0), max(self.height, 30.0)
        pad_x = width * 0.05
        gap = (width - 2 * pad_x) * 0.08
        rx = max(8.0, (width - 2 * pad_x - gap) / 4.0)
        ry = max(6.0, min(rx / 1.28, height * 0.5 - height * 0.06))
        cy = height / 2.0
        return (
            (pad_x + rx, cy, rx, ry),
            (pad_x + 3 * rx + gap, cy, rx, ry),
        )

    # -- state ------------------------------------------------------------- #

    def _origin(self) -> tuple[float, float]:
        if self.tracker.rect:
            return self.tracker.rect[0], self.tracker.rect[1]
        return 0.0, 0.0

    @property
    def pointer(self) -> tuple[float, float] | None:
        return self._pointer

    def _gaze(self, cx: float, cy: float, ry: float) -> tuple[float, float]:
        if self._pointer is None:
            return 0.0, 0.0
        origin_x, origin_y = self._origin()
        dx = self._pointer[0] - (origin_x + cx)
        dy = self._pointer[1] - (origin_y + cy)
        distance = math.hypot(dx, dy)
        if distance < 0.5:
            return 0.0, 0.0
        reach = ry * 0.42 * distance / (distance + 160.0)
        return dx / distance * reach, dy / distance * reach

    def _update_blink(self, now: float) -> float:
        if not self.config.blink:
            self.openness = 1.0
            return self.openness
        if self._blink_start < 0.0:
            if now < self._next_blink:
                return self.openness
            self._blink_start = now
        elapsed = now - self._blink_start
        if elapsed < self.BLINK_CLOSE:
            self.openness = 1.0 - _smoothstep(elapsed / self.BLINK_CLOSE)
        elif elapsed < self.BLINK_CLOSE + self.BLINK_OPEN:
            self.openness = _smoothstep(
                (elapsed - self.BLINK_CLOSE) / self.BLINK_OPEN
            )
        else:
            self.openness = 1.0
            self._blink_start = -1.0
            if random.random() < 0.18:
                self._next_blink = now + 0.16
            else:
                self._next_blink = now + random.uniform(2.5, 6.5)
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
        before = (self.openness, self.look[0], self.look[1])
        self._update_blink(now)

        eyes = self.geometry()
        idle = now - self._last_move > self.IDLE_AFTER
        targets = []
        if self.config.wander and idle:
            if now >= self._wander_until:
                angle = random.uniform(0.0, math.tau)
                reach = random.uniform(0.35, 0.95)
                self._wander_dir = (math.cos(angle) * reach, math.sin(angle) * reach)
                self._wander_until = now + random.uniform(1.2, 3.5)
            for _, _, _, ry in eyes:
                targets.append((self._wander_dir[0] * ry * 0.42,
                                self._wander_dir[1] * ry * 0.42))
        else:
            targets = [self._gaze(cx, cy, ry) for cx, cy, _, ry in eyes]

        ease = 1.0 - math.exp(-dt * self.LOOK_EASE)
        moved = False
        for index, target in enumerate(targets):
            old_x, old_y = self.look[index]
            new_x = old_x + (target[0] - old_x) * ease
            new_y = old_y + (target[1] - old_y) * ease
            if abs(new_x - old_x) > 0.05 or abs(new_y - old_y) > 0.05:
                moved = True
            self.look[index] = (new_x, new_y)

        if abs(self.openness - before[0]) > 0.002:
            moved = True
        return moved

    # -- painting ---------------------------------------------------------- #

    FAST_OPEN = 0.995

    def draw(self, _area: Gtk.DrawingArea, cr: cairo.Context,
             width: int, height: int) -> None:
        self.width, self.height = float(width), float(height)
        self.frames += 1
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        if self.openness >= self.FAST_OPEN:
            # Static parts are cached; only the two iris sprites move.
            self._ensure_cache()
            cr.set_source_surface(self._backdrop, 0.0, 0.0)
            cr.paint()
            half = self._iris_size / 2.0
            for index, (cx, cy, rx, ry) in enumerate(self.geometry()):
                look_x, look_y = self.look[index]
                cr.save()
                _ellipse_path(cr, cx, cy, rx - 0.6, ry - 0.6)
                cr.clip()
                cr.set_source_surface(
                    self._iris_sprite, cx + look_x - half, cy + look_y - half
                )
                cr.paint()
                cr.restore()
            return

        for index, (cx, cy, rx, ry) in enumerate(self.geometry()):
            self._draw_eye(cr, cx, cy, rx, ry, self.look[index])

    def _ensure_cache(self) -> None:
        key = (self.width, self.height, self.palette, self.config.shadow)
        if key == self._cache_key:
            return
        self._cache_key = key
        self._backdrop = self._build_backdrop()
        iris_r = max(2.0, self.geometry()[0][3] * 0.56)
        self._iris_size = float(int(math.ceil(iris_r * 2.0 + 4.0)))
        self._iris_sprite = self._build_iris(iris_r, int(self._iris_size))

    def _build_backdrop(self) -> cairo.ImageSurface:
        surface = cairo.ImageSurface(
            cairo.FORMAT_ARGB32, max(1, int(self.width)), max(1, int(self.height))
        )
        cr = cairo.Context(surface)
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        for cx, cy, rx, ry in self.geometry():
            self._paint_base(cr, cx, cy, rx, ry)
        surface.flush()
        return surface

    def _paint_base(self, cr: cairo.Context, cx: float, cy: float,
                    rx: float, ry: float) -> None:
        """Shadow, sclera, outline and eyelid shading — independent of gaze."""
        palette = self.palette
        if self.config.shadow:
            for grow, alpha in ((7.0, 0.03), (4.5, 0.04), (2.5, 0.05)):
                cr.set_source_rgba(0.0, 0.0, 0.0, alpha)
                _ellipse_path(cr, cx, cy + ry * 0.07, rx + grow, ry + grow)
                cr.fill()

        sclera = cairo.LinearGradient(cx, cy - ry, cx, cy + ry)
        sclera.add_color_stop_rgb(0.0, *palette.sclera_hi)
        sclera.add_color_stop_rgb(1.0, *palette.sclera_lo)
        cr.set_source(sclera)
        _ellipse_path(cr, cx, cy, rx, ry)
        cr.fill()

        cr.set_source_rgba(*palette.outline, 0.92)
        cr.set_line_width(max(1.2, ry * 0.045))
        _ellipse_path(cr, cx, cy, rx, ry)
        cr.stroke()

        cr.save()
        _ellipse_path(cr, cx, cy, rx - 0.6, ry - 0.6)
        cr.clip()
        lid = cairo.LinearGradient(cx, cy - ry, cx, cy - ry + ry * 0.6)
        lid.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.16)
        lid.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.0)
        cr.set_source(lid)
        cr.paint()
        cr.restore()

    def _build_iris(self, iris_r: float, size: int) -> cairo.ImageSurface:
        palette = self.palette
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surface)
        cx = cy = size / 2.0

        iris = cairo.RadialGradient(
            cx - iris_r * 0.28, cy - iris_r * 0.32, iris_r * 0.08,
            cx, cy, iris_r,
        )
        iris.add_color_stop_rgb(0.0, *palette.iris_hi)
        iris.add_color_stop_rgb(0.62, *palette.accent)
        iris.add_color_stop_rgb(1.0, *palette.iris_lo)
        cr.set_source(iris)
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.fill()

        cr.set_source_rgba(*palette.iris_lo, 0.85)
        cr.set_line_width(max(0.8, iris_r * 0.045))
        cr.arc(cx, cy, iris_r - 0.5, 0.0, math.tau)
        cr.stroke()

        cr.set_source_rgba(*palette.pupil, 0.97)
        cr.arc(cx, cy, iris_r * 0.44, 0.0, math.tau)
        cr.fill()

        cr.set_source_rgba(1.0, 1.0, 1.0, 0.85)
        cr.arc(cx - iris_r * 0.30, cy - iris_r * 0.34,
               iris_r * 0.20, 0.0, math.tau)
        cr.fill()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.35)
        cr.arc(cx + iris_r * 0.30, cy + iris_r * 0.28,
               iris_r * 0.10, 0.0, math.tau)
        cr.fill()

        cr.save()
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.clip()
        shade = cairo.LinearGradient(cx, cy - iris_r, cx, cy + iris_r * 0.2)
        shade.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.10)
        shade.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.0)
        cr.set_source(shade)
        cr.paint()
        cr.restore()

        surface.flush()
        return surface

    def _draw_eye(self, cr: cairo.Context, cx: float, cy: float,
                  rx: float, ry: float, look: tuple[float, float]) -> None:
        palette = self.palette
        eye_ry = ry * max(0.045, self.openness)
        self._paint_base(cr, cx, cy, rx, eye_ry)

        cr.save()
        _ellipse_path(cr, cx, cy, rx - 0.6, eye_ry - 0.6)
        cr.clip()

        iris_x = cx + look[0]
        iris_y = cy + look[1]
        iris_r = max(2.0, min(ry * 0.56, eye_ry * 1.15))
        iris = cairo.RadialGradient(
            iris_x - iris_r * 0.28, iris_y - iris_r * 0.32, iris_r * 0.08,
            iris_x, iris_y, iris_r,
        )
        iris.add_color_stop_rgb(0.0, *palette.iris_hi)
        iris.add_color_stop_rgb(0.62, *palette.accent)
        iris.add_color_stop_rgb(1.0, *palette.iris_lo)
        cr.set_source(iris)
        cr.arc(iris_x, iris_y, iris_r, 0.0, math.tau)
        cr.fill()

        cr.set_source_rgba(*palette.iris_lo, 0.85)
        cr.set_line_width(max(0.8, iris_r * 0.045))
        cr.arc(iris_x, iris_y, iris_r - 0.5, 0.0, math.tau)
        cr.stroke()

        pupil_r = iris_r * 0.44
        cr.set_source_rgba(*palette.pupil, 0.97)
        cr.arc(iris_x, iris_y, pupil_r, 0.0, math.tau)
        cr.fill()

        if self.openness > 0.28:
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.85)
            cr.arc(iris_x - iris_r * 0.30, iris_y - iris_r * 0.34,
                   iris_r * 0.20, 0.0, math.tau)
            cr.fill()
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.35)
            cr.arc(iris_x + iris_r * 0.30, iris_y + iris_r * 0.28,
                   iris_r * 0.10, 0.0, math.tau)
            cr.fill()

        cr.restore()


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

    # -- lifecycle --------------------------------------------------------- #

    def run(self) -> int:
        Gtk.init()
        if not Gtk4LayerShell.is_supported():
            log("gtk4-layer-shell is not supported on this compositor")
            return 1
        if not self._acquire_control_socket():
            return 1

        self.window = Gtk.Window()
        self.window.set_title(APP_NAME)
        Gtk4LayerShell.init_for_window(self.window)
        Gtk4LayerShell.set_namespace(self.window, "neo-eyes")
        Gtk4LayerShell.set_layer(self.window, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_keyboard_mode(self.window, Gtk4LayerShell.KeyboardMode.NONE)
        Gtk4LayerShell.set_exclusive_zone(self.window, -1)

        self.area = Gtk.DrawingArea()
        self.area.set_draw_func(self.view.draw)
        self.window.set_child(self.area)
        self.window.connect("realize", lambda *_: self._apply_input_region())
        self.window.connect("map", lambda *_: self._apply_input_region())

        provider = Gtk.CssProvider()
        provider.load_from_data(b"window { background: transparent; }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self._apply_size()
        self._apply_placement()
        self._apply_monitor()
        self.area.set_opacity(self.config.opacity)
        self.window.present()
        self._apply_input_region()

        self.area.add_tick_callback(self._on_tick)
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

    def _on_quit_signal(self) -> bool:
        self.quit()
        return False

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
        now = time.monotonic()
        interval = 1.0 / self.config.fps
        if now - self._last_update < interval * 0.9:
            return True
        dt = 0.0 if self._last_update == 0.0 else min(0.12, now - self._last_update)
        self._last_update = now
        if dt > 0.0 and self.view.tick(now, dt):
            self.area.queue_draw()
        return True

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
        if config.size != old.size:
            self._apply_size()
        if (config.position, config.margin) != (old.position, old.margin):
            self._apply_placement()
        if config.opacity != old.opacity:
            self.area.set_opacity(config.opacity)
        if config.click_through != old.click_through:
            self._apply_input_region()
        if config.monitor != old.monitor:
            self._apply_monitor()
        if config.blink != old.blink and not config.blink:
            self.view.openness = 1.0
            self.area.queue_draw()
        if (config.size, config.position, config.margin) != (
            old.size, old.position, old.margin
        ):
            GLib.timeout_add(600, self._track_window)

    def _apply_size(self) -> None:
        width, height = parse_size(self.config.size)
        self.area.set_size_request(width, height)
        self.window.set_default_size(width, height)
        GLib.idle_add(self._apply_input_region)

    def _apply_input_region(self) -> None:
        """An empty input region makes the overlay click-through."""
        surface = self.window.get_surface()
        if surface is None:
            return
        if self.config.click_through:
            surface.set_input_region(cairo.Region())
        else:
            surface.set_input_region(
                cairo.Region(
                    cairo.RectangleInt(0, 0, surface.get_width(), surface.get_height())
                )
            )

    def _apply_placement(self) -> None:
        window = self.window
        for edge in (
            Gtk4LayerShell.Edge.TOP, Gtk4LayerShell.Edge.BOTTOM,
            Gtk4LayerShell.Edge.LEFT, Gtk4LayerShell.Edge.RIGHT,
        ):
            Gtk4LayerShell.set_anchor(window, edge, False)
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

        if command in ("theme", "accent", "size", "position", "margin",
                       "fps", "opacity", "blink", "wander", "shadow",
                       "click_through", "monitor"):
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
            f"position  {config.position} (margin {config.margin})",
            f"fps       {config.fps}",
            f"opacity   {config.opacity:g}",
            f"blink     {'on' if config.blink else 'off'}",
            f"wander    {'on' if config.wander else 'off'}",
            f"shadow    {'on' if config.shadow else 'off'}",
            f"clickthru {'on' if config.click_through else 'off'}",
            f"monitor   {config.monitor or 'auto'}",
            f"rect      {rect}",
            f"frames    {self.view.frames}",
            f"cursor    {pointer if pointer else 'unknown'}",
        ]
        if pointer is None and self.cursor.error:
            lines.append(f"cursor error: {self.cursor.error}")
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
#  CLI
# --------------------------------------------------------------------------- #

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
    parser.add_argument("--position", choices=POSITIONS)
    parser.add_argument("--margin", type=int, help="edge distance in pixels")
    parser.add_argument("--fps", type=int, help="pointer sampling rate (10-240)")
    parser.add_argument("--opacity", type=float)
    parser.add_argument("--monitor", help="monitor connector name")
    parser.add_argument("--blink", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--wander", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--shadow", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--click-through", action=argparse.BooleanOptionalAction,
                        default=None, dest="click_through")
    parser.add_argument("--init-config", action="store_true",
                        help="write the default config file and exit")
    parser.add_argument("--list-themes", action="store_true")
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
    for key in ("theme", "accent", "size", "position", "margin", "fps",
                "opacity", "monitor", "blink", "wander", "shadow",
                "click_through"):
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
