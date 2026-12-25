"""The settings: defaults, the TOML file, live updates, overrides."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from .colour import parse_hex
from .palette import THEME_NAMES
from .platform import DEFAULT_MODE
from .util import log

# --------------------------------------------------------------------------- #
#  Configuration
# --------------------------------------------------------------------------- #

POSITIONS = ("top", "center", "bottom",
             "top-left", "top-right", "bottom-left", "bottom-right")
MODES = ("overlay", "fullscreen", "window")
BACKDROPS = ("glow", "black")

# Privacy shield defaults: window classes of password managers and keyrings,
# plus title markers browsers put on private/incognito windows.  Matching is a
# case-insensitive substring check so a class like
# ``org.keepassxc.KeePassXC`` matches ``keepassxc``.
DEFAULT_SENSITIVE_APPS = (
    "keepassxc", "keepass", "bitwarden", "1password", "protonpass",
    "enpass", "dashlane", "lastpass", "seahorse", "gnome-keyring",
    "kwallet", "kdewallet", "passwordsafe", "buttercup",
)
DEFAULT_PRIVATE_TITLES = (
    "incognito", "inprivate", "private browsing", "private window",
    "private mode", "private tab", "private session",
    "navegación privada", "navigazione in incognito",
    "fenêtre privée", "privates fenster",
    "ناشناس", "مرور خصوصی", "پنجره خصوصی",
)

# A preset is a coherent bundle of look, placement and life values. It
# deliberately leaves theme, accent, sclera, outline, monitor, fps, opacity
# and reduced_motion alone: those are the user's own setup, not part of the
# creature's shape.
PRESETS = {
    "cute": {
        "size": "360x170", "eye_ratio": 1.06, "spread": 0.05,
        "pupil": 0.60, "max_eye": 0, "position": "top", "margin": 72,
        "mode": "overlay", "backdrop": "glow", "blink": True,
        "wander": True, "shadow": True, "sleep_after": 60,
        "reactive": True, "click_through": True, "interactive": False,
    },
    "minimal": {
        "size": "240x110", "eye_ratio": 1.00, "spread": 0.02,
        "pupil": 0.55, "max_eye": 0, "position": "top", "margin": 48,
        "mode": "overlay", "backdrop": "glow", "blink": True,
        "wander": False, "shadow": False, "sleep_after": 120,
        "reactive": False, "click_through": True, "interactive": False,
    },
    "kaiju": {
        "size": "480x240", "eye_ratio": 1.08, "spread": 0.04,
        "pupil": 0.62, "max_eye": 0, "position": "center", "margin": 72,
        "mode": "fullscreen", "backdrop": "glow", "blink": True,
        "wander": True, "shadow": True, "sleep_after": 60,
        "reactive": True, "click_through": True, "interactive": False,
    },
}
PRESET_NAMES = tuple(PRESETS)


def preset_values(name: str) -> dict:
    """The values for one preset, or a ValueError naming the choices."""
    key = str(name).strip().lower()
    if key not in PRESETS:
        raise ValueError(
            f"preset must be one of {', '.join(PRESET_NAMES)}")
    return dict(PRESETS[key])

CONFIG_TEMPLATE = '''# neo-eyes configuration
# Save the file to apply changes live, or use:  neo_eyes.py ctl <command>

# "auto" follows the Omarchy theme. Others: omarchy, default, matrix,
# midnight, mono, amber, rose, mehr, anahita, tishtar, azar, bahram,
# sepandarmaz.
theme = "auto"

# Iris colour override, e.g. "#7dd3fc". Empty = the theme accent.
accent = ""

# Sclera and outline overrides, e.g. "#f4d7e8" and "#301a24". Empty = the
# theme-derived sclera and edge.
sclera = ""
outline = ""

# Window size in logical pixels.
size = "360x170"

# Eye shape. eye_ratio is width/height of one eye, spread is the gap between
# the eyes as a fraction of the window width, pupil is the pupil radius over
# the iris radius. max_eye caps the eye height in pixels (0 = no limit; the
# fullscreen mode picks a limit on its own).
eye_ratio = 1.06
spread = 0.05
pupil = 0.60
max_eye = 0

# Where the eyes sit: "top", "center", "bottom", or one of the four
# corners (the pair sits in that corner of the output).
position = "top"

# Distance from the screen edge or corner, in pixels.
margin = 72

# Pointer sampling rate in Hz. Drawing follows the compositor frame clock.
fps = 60

# 0.0 - 1.0
opacity = 1.0

blink = true
wander = true
shadow = true

# Fall drowsy after this many seconds without pointer movement (0 = never).
sleep_after = 60

# Squint briefly when the eyes are clicked (only reachable with interactive).
reactive = true

# Let clicks pass through the eyes to whatever is underneath.
click_through = true

# "overlay" is a small pair anchored to an edge; "fullscreen" puts the pair in
# the middle of the output, as large as the 28% height cap allows; "window" is
# a normal resizable app window with a dark stage behind the eyes (F11 or
# Super+F fullscreens it). On Windows "window" is the default and fallback;
# overlay/fullscreen need gtk4-layer-shell on Wayland/Hyprland.
mode = "overlay"

# Window mode backdrop: "glow" derives a dark emerald scene from the iris,
# "black" keeps the stage pure black. Particles are kept in both.
backdrop = "glow"

# In fullscreen, accept clicks on the eyes themselves, so a double click or
# Escape can leave the mode. Off keeps the eyes click-through everywhere.
interactive = false

# No fade when the mode changes, for reduced-motion setups.
reduced_motion = false

# Restrict to a monitor connector name (e.g. "HDMI-A-1"). Empty = follow the
# pointer across outputs.
monitor = ""

# Smart gaze (Linux/Hyprland): while the pointer is still, glance at the
# active window's title bar and the top bar; moving the pointer wins at once.
follow_window = true
follow_bar = true

# Privacy shield (Linux/Hyprland): close the eyes while a sensitive app or a
# browser's private/incognito window is focused.  Lists are case-insensitive
# substrings; [] or "none" empties a list, "auto" restores the defaults.
# privacy_force closes them by hand.
privacy_shield = true
privacy_force = false
privacy_apps = @PRIVACY_APPS@
privacy_titles = @PRIVACY_TITLES@
'''.replace('mode = "overlay"', f'mode = "{DEFAULT_MODE}"')


@dataclass(slots=True)
class Config:
    theme: str = "auto"
    accent: str = ""
    sclera: str = ""
    outline: str = ""
    size: str = "360x170"
    eye_ratio: float = 1.06
    spread: float = 0.05
    pupil: float = 0.60
    max_eye: int = 0
    position: str = "top"
    margin: int = 72
    fps: int = 60
    opacity: float = 1.0
    blink: bool = True
    wander: bool = True
    shadow: bool = True
    sleep_after: int = 60
    reactive: bool = True
    click_through: bool = True
    mode: str = DEFAULT_MODE
    backdrop: str = "glow"
    interactive: bool = False
    reduced_motion: bool = False
    monitor: str = ""
    follow_window: bool = True
    follow_bar: bool = True
    privacy_shield: bool = True
    privacy_force: bool = False
    privacy_apps: tuple[str, ...] = DEFAULT_SENSITIVE_APPS
    privacy_titles: tuple[str, ...] = DEFAULT_PRIVATE_TITLES


DEFAULT_PRIVACY_LISTS = {
    "privacy_apps": DEFAULT_SENSITIVE_APPS,
    "privacy_titles": DEFAULT_PRIVATE_TITLES,
}


def _coerce_string_list(field_name: str, value) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        raw_items = list(value)
    elif isinstance(value, str):
        text = value.strip()
        lowered = text.lower()
        if lowered in ("auto", "default"):
            return DEFAULT_PRIVACY_LISTS.get(field_name, ())
        if not text or lowered in ("none", "off"):
            return ()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except ValueError as error:
                raise ValueError(f"{field_name} must be a list of strings") from error
            if not isinstance(parsed, list):
                raise ValueError(f"{field_name} must be a list of strings")
            raw_items = parsed
        else:
            raw_items = re.split(r"[,\n;]+", text)
    else:
        raise ValueError(f"{field_name} must be a list of strings")
    items: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, str):
            raise ValueError(f"{field_name} must be a list of strings")
        item = raw.strip()
        if not item or len(item) > 200:
            if len(item) > 200:
                raise ValueError(f"{field_name} entries must be under 200 chars")
            continue
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            items.append(item)
    if len(items) > 128:
        raise ValueError(f"{field_name} supports at most 128 entries")
    return tuple(items)


def parse_size(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{2,4})\s*[x×]\s*(\d{2,4})\s*", str(value))
    if not match:
        raise ValueError(f"invalid size {value!r} (expected e.g. 360x170)")
    width, height = int(match.group(1)), int(match.group(2))
    if not (80 <= width <= 7680 and 60 <= height <= 4320):
        raise ValueError("size must be between 80x60 and 7680x4320")
    return width, height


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
    if field_name == "backdrop":
        value = str(value).strip().lower()
        if value not in BACKDROPS:
            raise ValueError(f"backdrop must be one of {', '.join(BACKDROPS)}")
        return value
    if field_name == "theme":
        value = str(value).strip().lower()
        if value not in THEME_NAMES:
            raise ValueError(f"unknown theme {value!r}")
        return value
    if field_name in ("accent", "sclera", "outline"):
        value = str(value).strip()
        lowered = value.lower()
        if lowered in ("", "none", "auto"):
            return ""
        parse_hex(value)
        return value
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
    if field_name in ("privacy_apps", "privacy_titles"):
        return _coerce_string_list(field_name, value)
    if field_name in ("blink", "wander", "shadow", "click_through",
                      "interactive", "reduced_motion", "reactive",
                      "follow_window", "follow_bar", "privacy_shield",
                      "privacy_force"):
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
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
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
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(json.dumps(str(item), ensure_ascii=False)
                                for item in value) + "]"
    return json.dumps(str(value))


CONFIG_TEMPLATE = (CONFIG_TEMPLATE
                   .replace("@PRIVACY_APPS@",
                            _format_value(DEFAULT_SENSITIVE_APPS))
                   .replace("@PRIVACY_TITLES@",
                            _format_value(DEFAULT_PRIVATE_TITLES)))


def update_config_file(path: Path, updates: dict) -> None:
    """Patch keys in place so comments and ordering survive."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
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
