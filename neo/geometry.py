"""The layout: one pure function from a surface size to two eyes."""

from __future__ import annotations

from dataclasses import dataclass

# --------------------------------------------------------------------------- #
#  Eye geometry and expression
# --------------------------------------------------------------------------- #

GEOMETRY_PAD = 0.05     # free space at each side, fraction of the width
GEOMETRY_VPAD = 0.06    # free space above and below, fraction of the height
IRIS_FRACTION = 0.70    # iris radius / eye half-height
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


def eye_shapes(width: float, height: float, *, eye_ratio: float = 1.06,
               spread: float = 0.05, max_eye: float = 0.0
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
