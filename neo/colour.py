"""Colour primitives: parsing, mixing, shading and saturation."""

from __future__ import annotations

import re


def parse_hex(value: str) -> tuple[float, float, float]:
    text = value.strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        raise ValueError(f"invalid colour {value!r}")
    return tuple(int(text[index:index + 2], 16) / 255 for index in (0, 2, 4))  # type: ignore[return-value]


def mix(first, second, amount: float):
    return tuple(first[i] + (second[i] - first[i]) * amount for i in range(3))


def shade(colour, factor: float):
    return tuple(min(1.0, max(0.0, channel * factor)) for channel in colour)


def luminance(colour) -> float:
    return 0.2126 * colour[0] + 0.7152 * colour[1] + 0.0722 * colour[2]


def saturation(colour) -> float:
    high, low = max(colour), min(colour)
    return 0.0 if high <= 0.0 else (high - low) / high
