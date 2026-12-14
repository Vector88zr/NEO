"""Cairo path helpers shared by the sprite builders."""

from __future__ import annotations

import math

import cairo


def _ellipse_path(cr: cairo.Context, cx: float, cy: float,
                  rx: float, ry: float) -> None:
    cr.new_sub_path()
    cr.save()
    cr.translate(cx, cy)
    cr.scale(max(rx, 0.01), max(ry, 0.01))
    cr.arc(0.0, 0.0, 1.0, 0.0, math.tau)
    cr.restore()
