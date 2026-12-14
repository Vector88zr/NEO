"""Small shared helpers: logging and easing."""

from __future__ import annotations

import sys

from . import APP_NAME


def log(message: str) -> None:
    print(f"[{APP_NAME}] {message}", file=sys.stderr, flush=True)


def _smoothstep(value: float) -> float:
    value = max(0.0, min(1.0, value))
    return value * value * (3.0 - 2.0 * value)
