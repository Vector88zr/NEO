"""Themes: what the eyes are made of in each colour scheme."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .colour import luminance, mix, parse_hex, saturation, shade
from .paths import XDG_CONFIG_HOME
from .util import log

if TYPE_CHECKING:  # config imports this module for the theme names
    from .config import Config

BUILTIN_THEMES = {
    "default": ("#4aa3ff", "#ffffff", "#e6eef8", "#0b1220"),
    "matrix": ("#5dff9b", "#f2fff6", "#cfe9d9", "#04120a"),
    "midnight": ("#8b9cff", "#f4f6ff", "#d9def7", "#090c1c"),
    "mono": ("#cfcfcf", "#ffffff", "#e4e4e4", "#101010"),
    "amber": ("#ffb454", "#fff9f0", "#f0e3cd", "#1b1206"),
    "rose": ("#ff6f9c", "#fff6f8", "#f4dde4", "#1c0a10"),
}
THEME_NAMES = ("auto", "omarchy", *BUILTIN_THEMES)

# NEO's iris is emerald first; a theme tints it instead of replacing it.
EMERALD = (0.06, 0.68, 0.32)
IRIS_ACCENT = 0.12       # how much of the theme accent reaches the iris
IRIS_ACCENT_NEUTRAL = 0.50   # grey themes keep more of their own colour


def iris_material(accent):
    """Return (base, inner light, deep edge, bounce light) for the iris.

    The accent is mixed *into* the emerald, so every theme still reads as
    NEO. A near-grey accent (``mono``) would vanish under the 12% mix, so it
    keeps a much larger share and the iris becomes a pale mineral green.
    """
    keep = IRIS_ACCENT_NEUTRAL if saturation(accent) < 0.18 else IRIS_ACCENT
    base = mix(EMERALD, accent, keep)
    light = mix(base, (1.0, 1.0, 1.0), 0.38)
    return (
        base,
        light,
        shade(mix(base, (0.0, 0.0, 0.0), 0.22), 0.36),
        # The rim light is the iris's own light, not a wash of the accent:
        # a mint-white that keeps the creature green in every theme.
        mix(light, (1.0, 1.0, 1.0), 0.35),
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
    lid_hi: tuple
    lid_lo: tuple
    lid_edge: tuple
    seam: tuple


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
    # The sclera belongs to the creature, not to the desktop: a milky
    # mint-cream that carries the iris's light instead of the theme's cold
    # white. This is what stops the eye reading as a glass marble. A custom
    # sclera replaces it, shaded from its own colour instead.
    if config.sclera:
        sclera_hi = parse_hex(config.sclera)
        sclera_lo = mix(sclera_hi, shade(sclera_hi, 0.72), 0.55)
    else:
        sclera_hi = mix(mix(iris_hi, (1.0, 1.0, 1.0), 0.78), sclera_hi, 0.06)
        sclera_lo = mix(sclera_hi, mix(iris_base, iris_hi, 0.65), 0.35)
    # The edge is a deep forest-teal, never the theme's navy or black, and
    # the lids are made of the eye's own material: a soft dome that shades
    # the eyeball, a lit crown, and a bright mint margin. A custom outline is
    # used as chosen; the pupil keeps the derived dark edge so it stays
    # near-black whatever the outline colour is.
    derived_outline = shade(mix(outline, iris_lo, 0.55), 0.80)
    outline = parse_hex(config.outline) if config.outline else derived_outline
    lid_lo = shade(mix(iris_base, outline, 0.38), 0.60)
    lid_hi = mix(lid_lo, mix(iris_hi, sclera_hi, 0.25), 0.45)
    lid_edge = mix(iris_hi, (1.0, 1.0, 1.0), 0.30)
    seam = mix(lid_edge, (1.0, 1.0, 1.0), 0.60)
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
        pupil=shade(derived_outline, 0.55),
        lid_hi=lid_hi,
        lid_lo=lid_lo,
        lid_edge=lid_edge,
        seam=seam,
    )
