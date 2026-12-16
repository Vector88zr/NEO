"""The window backdrop: a dark stage with an emerald glow and sparse dust.

The scene is painted once into a cached surface per window size and palette;
nothing here runs per frame. It is deliberately quiet: a pool of the iris's
own light, a faint ground mist, a vignette and a handful of dust motes kept
clear of the eyes, so the creature stays the only thing that reads loudly.
"""

from __future__ import annotations

import math
import random

import cairo

from .colour import mix, shade
from .draw import _ellipse_path

DUST = 26               # total particles in a full scene
BIG_SHARE = 0.22        # the soft bokeh among them
SEED = 0x4E454F


def paint_scene(cr: cairo.Context, width: float, height: float,
                palette, shapes, backdrop: str = "glow") -> None:
    """Paint an opaque, deterministic stage for a window of this size."""
    width = max(1.0, float(width))
    height = max(1.0, float(height))
    cx, cy = width / 2.0, height / 2.0
    span = max(width, height)
    glow = backdrop != "black"

    if glow:
        base = mix(shade(palette.outline, 0.40),
                   shade(palette.iris_base, 0.12), 0.30)
    else:
        base = (0.0, 0.0, 0.0)
    cr.set_source_rgb(*base)
    cr.paint()

    if glow:
        # A pool of iris light behind the pair, a little above the centre so
        # the bottom of the window settles into a darker ground.
        lr, lg, lb = mix(palette.iris_base, palette.iris_lo, 0.35)
        halo = cairo.RadialGradient(
            cx, cy - height * 0.06, 0.0,
            cx, cy - height * 0.06, span * 0.45,
        )
        halo.add_color_stop_rgba(0.00, lr, lg, lb, 0.08)
        halo.add_color_stop_rgba(0.38, lr, lg, lb, 0.035)
        halo.add_color_stop_rgba(0.72, lr, lg, lb, 0.02)
        halo.add_color_stop_rgba(1.00, lr, lg, lb, 0.0)
        cr.set_source(halo)
        cr.paint()

        # A tight halo of each eye's own light, so the pair sits in a glow
        # rather than being pasted onto the stage (R4).
        for shape in shapes:
            radius = max(shape.rx, shape.ry) * 1.7
            around = cairo.RadialGradient(
                shape.cx, shape.cy, shape.ry * 0.55,
                shape.cx, shape.cy, radius)
            around.add_color_stop_rgba(0.0, *palette.iris_hi, 0.14)
            around.add_color_stop_rgba(0.40, *palette.iris_hi, 0.06)
            around.add_color_stop_rgba(1.0, *palette.iris_hi, 0.0)
            cr.set_source(around)
            cr.paint()

        # A faint band of ground mist near the bottom edge.
        mr, mg, mb = mix(palette.iris_base, palette.iris_hi, 0.25)
        mist = cairo.LinearGradient(0.0, height * 0.60, 0.0, height)
        mist.add_color_stop_rgba(0.00, mr, mg, mb, 0.0)
        mist.add_color_stop_rgba(0.70, mr, mg, mb, 0.045)
        mist.add_color_stop_rgba(1.00, mr, mg, mb, 0.015)
        cr.set_source(mist)
        cr.paint()

    # Vignette: the corners fall away to black so the centre stays the stage.
    vignette = cairo.RadialGradient(
        cx, cy, span * 0.28, cx, cy, span * 0.80)
    vignette.add_color_stop_rgba(0.00, 0.0, 0.0, 0.0, 0.0)
    vignette.add_color_stop_rgba(0.55, 0.0, 0.0, 0.0, 0.16)
    vignette.add_color_stop_rgba(0.85, 0.0, 0.0, 0.0, 0.40)
    vignette.add_color_stop_rgba(1.00, 0.0, 0.0, 0.0, 0.66)
    cr.set_source(vignette)
    cr.paint()

    _paint_dust(cr, width, height, palette, shapes, glow)


def _paint_dust(cr: cairo.Context, width: float, height: float,
                palette, shapes, glow: bool) -> None:
    """Sparse dust motes and a few soft bokeh, kept clear of the eyes."""
    rng = random.Random(SEED)
    scale = min(width, height)
    margin = scale * 0.035
    boxes = []
    for shape in shapes:
        x1, y1, x2, y2 = shape.bounds()
        grow = shape.ry * 0.72
        boxes.append((x1 - grow, y1 - grow, x2 + grow, y2 + grow))

    placed = 0
    attempts = 0
    while placed < DUST and attempts < DUST * 16:
        attempts += 1
        if placed % 4 == 3:
            # Every fourth mote hugs the lower edge, like drifting embers.
            x = rng.uniform(margin, width - margin)
            y = rng.uniform(height * 0.68, height - margin)
        else:
            x = rng.uniform(margin, width - margin)
            y = rng.uniform(margin, height - margin)
        if any(x1 <= x <= x2 and y1 <= y <= y2 for x1, y1, x2, y2 in boxes):
            continue
        placed += 1
        big = rng.random() < BIG_SHARE
        if big:
            radius = scale * rng.uniform(0.010, 0.024)
            alpha = rng.uniform(0.045, 0.10) * (1.0 if glow else 0.7)
        else:
            radius = scale * rng.uniform(0.0016, 0.0048)
            alpha = rng.uniform(0.16, 0.52) * (1.0 if glow else 0.8)
        tint = rng.uniform(0.25, 0.75)
        red, green, blue = mix(palette.iris_hi, (1.0, 1.0, 1.0), tint)
        if big:
            halo = cairo.RadialGradient(x, y, 0.0, x, y, radius)
            halo.add_color_stop_rgba(0.0, red, green, blue, alpha)
            halo.add_color_stop_rgba(0.55, red, green, blue, alpha * 0.55)
            halo.add_color_stop_rgba(1.0, red, green, blue, 0.0)
            cr.set_source(halo)
            cr.arc(x, y, radius, 0.0, math.tau)
            cr.fill()
        else:
            spot = cairo.RadialGradient(x, y, 0.0, x, y, max(radius, 0.6))
            spot.add_color_stop_rgba(0.0, red, green, blue, alpha)
            spot.add_color_stop_rgba(0.50, red, green, blue, alpha * 0.55)
            spot.add_color_stop_rgba(1.0, red, green, blue, 0.0)
            cr.set_source(spot)
            cr.arc(x, y, max(radius * 1.7, 0.9), 0.0, math.tau)
            cr.fill()
