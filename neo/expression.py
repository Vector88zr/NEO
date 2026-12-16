"""The lid pose shared by blink, doze and squint."""

from __future__ import annotations

from dataclasses import dataclass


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
    tilt: float = 0.0       # radians, the lid's playful inward slope

    @property
    def idle(self) -> bool:
        return self.upper <= 0.001 and self.lower <= 0.001


@dataclass(frozen=True, slots=True)
class Expression:
    """Everything the painter needs, so an expression is a value, not a path."""

    pupil: float = 0.44     # pupil radius / iris radius
    tilt: float = 0.0       # rotation of the pair, radians
