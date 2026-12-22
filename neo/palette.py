"""Themes: what the eyes are made of in each colour scheme."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .colour import luminance, mix, parse_hex, saturation, shade
from .paths import XDG_CONFIG_HOME
from .platform import supports_omarchy
from .util import log

if TYPE_CHECKING:  # config imports this module for the theme names
    from .config import Config


# NEO's iris is emerald first; a theme tints it instead of replacing it.
EMERALD = (0.06, 0.68, 0.32)
IRIS_ACCENT = 0.12       # how much of the theme accent reaches the iris
IRIS_ACCENT_NEUTRAL = 0.50   # grey themes keep more of their own colour
OMARCHY_TINT = 0.40      # desktop accents are mixed deeper so switches read


@dataclass(frozen=True, slots=True)
class Theme:
    """A colour scheme for the whole creature.

    ``accent`` is the theme's signature colour and the default iris tint.
    A legacy theme leaves ``iris`` and ``sclera`` empty: the iris is emerald
    mixed with ``accent`` and the sclera is mint-cream derived from it. A
    full theme names its own iris base and sclera highlight so each palette
    has a distinct material, while the pupil, lids and seam are still derived
    by the same rules. ``sclera_hint`` keeps the original subtle desktop tint
    for the derived sclera.
    """

    accent: str
    outline: str
    iris: str | None = None
    sclera: str | None = None
    sclera_hint: str | None = None
    tint: float = IRIS_ACCENT


BUILTIN_THEMES = {
    # NEO's original emerald creature; kept byte-for-byte as the default.
    "default": Theme("#4aa3ff", "#0b1220", sclera_hint="#ffffff"),
    # Classic palettes, each now with its own eye material.
    "matrix": Theme("#39ff88", "#03160c", iris="#22d96a", sclera="#d9ffe8"),
    "midnight": Theme("#6c7bff", "#070a24", iris="#4f63f0", sclera="#e6e8ff"),
    "mono": Theme("#c9c9c9", "#151515", iris="#aeb9b4", sclera="#f3f3f3"),
    "amber": Theme("#ff9d2e", "#2a1303", iris="#ff9424", sclera="#fff1dc"),
    "rose": Theme("#ff5f93", "#2b0816", iris="#ff5c8f", sclera="#fff0f5"),
    # Iranian deities: sun, water, rain, fire, victory and earth.
    "mehr": Theme("#ffc247", "#3a2105", iris="#ffc23d", sclera="#fff6d9"),
    "anahita": Theme("#37d6e6", "#042730", iris="#2cc9e0", sclera="#e8fbff"),
    "tishtar": Theme("#8fc7ff", "#0a1a36", iris="#86bcff", sclera="#f1f7ff"),
    "azar": Theme("#ff6a2b", "#2b0a04", iris="#ff5a24", sclera="#fff0e2"),
    "bahram": Theme("#ff3d68", "#30060f", iris="#f03560", sclera="#ffecef"),
    "sepandarmaz": Theme("#a97dff", "#1b0a30", iris="#9b6bff",
                         sclera="#f3eeff"),
}
THEME_NAMES = ("auto", "omarchy", *BUILTIN_THEMES)


def _material_from_base(base):
    light = mix(base, (1.0, 1.0, 1.0), 0.38)
    return (
        base,
        light,
        shade(mix(base, (0.0, 0.0, 0.0), 0.22), 0.36),
        # The rim light is the iris's own light, not a wash of the accent:
        # a pastel of the iris that keeps the creature cohesive in every theme.
        mix(light, (1.0, 1.0, 1.0), 0.35),
    )


def iris_material(accent, base=None, keep=None):
    """Return (base, inner light, deep edge, bounce light) for the iris.

    With no explicit base the accent is mixed *into* the emerald, so the
    legacy and Omarchy palettes still read as NEO. A near-grey accent
    (``mono``) would vanish under a 12% mix, so it keeps a larger share and
    the iris becomes a pale mineral green. A full theme passes its own base
    colour instead and the same light/shade rules are applied.
    """
    if base is not None:
        return _material_from_base(base)
    if keep is None:
        keep = (IRIS_ACCENT_NEUTRAL if saturation(accent) < 0.18
                else IRIS_ACCENT)
    return _material_from_base(mix(EMERALD, accent, keep))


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
    if not supports_omarchy():
        return None
    path = omarchy_colors_path()
    if path is None:
        return None
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None


def omarchy_colors_path() -> Path | None:
    if not supports_omarchy():
        return None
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
    if not supports_omarchy():
        return ()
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
    resolved = None
    if name in ("auto", "omarchy"):
        colors = _omarchy_colors()
        if colors:
            accent, sclera_hi, sclera_lo, outline = _omarchy_base(colors)
            resolved = {
                "accent": accent,
                "outline": outline,
                "iris": None,
                "sclera": None,
                "sclera_hint": sclera_hi,
                "tint": OMARCHY_TINT,
            }
            name = "omarchy"
        elif name == "omarchy":
            log("no Omarchy theme found, falling back to the default palette")
    if resolved is None:
        theme = BUILTIN_THEMES.get(name, BUILTIN_THEMES["default"])
        if name not in BUILTIN_THEMES:
            name = "default"
        resolved = {
            "accent": parse_hex(theme.accent),
            "outline": parse_hex(theme.outline),
            "iris": parse_hex(theme.iris) if theme.iris else None,
            "sclera": parse_hex(theme.sclera) if theme.sclera else None,
            "sclera_hint": (parse_hex(theme.sclera_hint)
                            if theme.sclera_hint else (1.0, 1.0, 1.0)),
            "tint": theme.tint,
        }

    accent = parse_hex(config.accent) if config.accent else resolved["accent"]
    if resolved["iris"] is not None:
        iris_base = resolved["iris"]
        if config.accent:
            # A custom accent tints a full theme's iris instead of replacing
            # its material outright.
            iris_base = mix(iris_base, accent, 0.55)
        iris_base, iris_hi, iris_lo, iris_rim = iris_material(
            accent, base=iris_base)
    else:
        tint = resolved["tint"]
        keep = (IRIS_ACCENT_NEUTRAL if saturation(accent) < 0.18
                else tint)
        iris_base, iris_hi, iris_lo, iris_rim = iris_material(
            accent, keep=keep)

    # The sclera belongs to the creature, not to the desktop: a milky
    # cream that carries the iris's light instead of the theme's cold
    # white. This is what stops the eye reading as a glass marble. A full
    # theme names its own highlight; a custom sclera replaces it, shaded
    # from its own colour instead.
    if config.sclera:
        sclera_hi = parse_hex(config.sclera)
        sclera_lo = mix(sclera_hi, shade(sclera_hi, 0.72), 0.55)
    elif resolved["sclera"] is not None:
        sclera_hi = resolved["sclera"]
        sclera_lo = mix(sclera_hi, mix(iris_base, iris_hi, 0.65), 0.35)
    else:
        sclera_hi = mix(mix(iris_hi, (1.0, 1.0, 1.0), 0.78),
                        resolved["sclera_hint"], 0.06)
        sclera_lo = mix(sclera_hi, mix(iris_base, iris_hi, 0.65), 0.35)
    # The edge is a deep shade of the theme's outline, and the lids are made
    # of the eye's own material: a soft dome that shades the eyeball, a lit
    # crown, and a bright margin. A custom outline is used as chosen; the
    # pupil keeps the derived dark edge so it stays near-black whatever the
    # outline colour is.
    derived_outline = shade(mix(resolved["outline"], iris_lo, 0.55), 0.80)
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
