"""Contact sheets for the design review: every size, lid state and palette.

    python3 tools/contact_sheet.py [--out docs/screenshots]

Everything is drawn at 1:1 — no resampling anywhere — so what you see is
exactly what the app paints. The sheets are the manual half of AC-5.
"""
import argparse
import sys
from pathlib import Path

import cairo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from neo.config import Config  # noqa: E402
from neo.hyprland import HyprCursor, WindowTracker  # noqa: E402
from neo.palette import build_palette  # noqa: E402
from neo.view import EyesView  # noqa: E402

BG = (0.055, 0.062, 0.082)
INK = (0.62, 0.66, 0.74)
STATES = [
    ("open", dict(openness=1.0)),
    ("half", dict(openness=0.5)),
    ("shut", dict(openness=0.0)),
    ("doze", dict(openness=1.0, lid=0.75, scale=0.72)),
    ("squint", dict(openness=1.0, squint=1.0)),
]
SIZES = [(80, 60), (110, 64), (170, 90), (240, 120), (360, 170), (798, 296)]


def make(size, theme="default", **kwargs):
    config = Config(theme=theme, **kwargs)
    view = EyesView(config, build_palette(config), HyprCursor(),
                       WindowTracker("neo-eyes"))
    view.width, view.height = float(size[0]), float(size[1])
    return view


def paint(view, size):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size[0], size[1])
    cr = cairo.Context(surface)
    cr.set_source_rgb(*BG)
    cr.paint()
    view.draw(None, cr, size[0], size[1])
    surface.flush()
    return surface


def picture(size, theme="default", **state):
    view = make(size, theme)
    view.openness_eyes = [state.get("openness", 1.0)] * 2
    view.openness = view.openness_eyes[0]
    view.lid = state.get("lid", 0.0)
    view.squint_level = state.get("squint", 0.0)
    view.pupil_scale = state.get("scale", 1.0)
    view.look = [(0.0, 0.0), (0.0, 0.0)]
    return paint(view, size)


def scene_picture(size, theme="default", backdrop="glow", **state):
    """Window mode with its stage: an opaque frame, 1:1."""
    view = make(size, theme, mode="window", backdrop=backdrop)
    view.openness_eyes = [state.get("openness", 1.0)] * 2
    view.openness = view.openness_eyes[0]
    view.lid = state.get("lid", 0.0)
    view.squint_level = state.get("squint", 0.0)
    view.pupil_scale = state.get("scale", 1.0)
    view.breath = state.get("breath", 0.0)
    view.glow = state.get("glow", 0.0)
    view.look = [(0.0, 0.0), (0.0, 0.0)]
    return paint(view, size)


def label(cr, x, y, text, size=13.0, ink=INK):
    cr.save()
    cr.set_source_rgb(*ink)
    cr.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    cr.move_to(x, y)
    cr.show_text(text)
    cr.restore()


def blank(width, height):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(*BG)
    cr.paint()
    return surface, cr


def sheet_sizes(path):
    """Every role size, eyes wide open, 1:1."""
    pad, head = 16, 34
    width = sum(size[0] for size in SIZES) + pad * (len(SIZES) + 1)
    height = max(size[1] for size in SIZES) + head + pad
    out, cr = blank(width, height)
    label(cr, pad, 22, "neo-eyes · size ramp · default · open", 14)
    x = pad
    for size in SIZES:
        surface = picture(size)
        cr.set_source_surface(surface, x, head)
        cr.paint()
        label(cr, x, head + size[1] + 16, f"{size[0]}×{size[1]}", 11)
        x += size[0] + pad
    out.write_to_png(str(path))
    return path


def sheet_states(path, size=(360, 170)):
    """Every lid state at one surface size, 1:1."""
    pad, head = 16, 34
    width = size[0] + pad * 2
    height = len(STATES) * (size[1] + 30) + head
    out, cr = blank(width, height)
    label(cr, pad, 22, f"neo-eyes · lid states · {size[0]}×{size[1]} · default", 14)
    y = head + 6
    for name, state in STATES:
        label(cr, pad, y + 13, name, 12)
        surface = picture(size, **state)
        cr.set_source_surface(surface, pad, y + 18)
        cr.paint()
        y += size[1] + 26
    out.write_to_png(str(path))
    return path


def sheet_themes(path, themes=("default", "matrix", "midnight", "mono",
                               "amber", "rose"),
                 title="neo-eyes · classic themes · open / half / shut / "
                       "doze / squint"):
    """The same fold in every palette of a group, at the overlay size."""
    size = (360, 170)
    pad, head = 16, 34
    width = len(STATES) * (size[0] + 10) + pad
    height = len(themes) * (size[1] + 26) + head
    out, cr = blank(width, height)
    label(cr, pad, 22, title, 14)
    for row, theme in enumerate(themes):
        y = head + 6 + row * (size[1] + 26)
        label(cr, pad, y + 12, theme, 11)
        for col, (_name, state) in enumerate(STATES):
            surface = picture(size, theme=theme, **state)
            cr.set_source_surface(surface, pad + col * (size[0] + 10), y + 18)
            cr.paint()
    out.write_to_png(str(path))
    return path


def sheet_scene(path):
    """Window mode: the glow stage, the black stage and the lid states."""
    size = (640, 400)
    pad, head = 16, 34
    tiles = [
        ("window · glow · open", dict()),
        ("window · glow · half", dict(openness=0.5)),
        ("window · glow · shut", dict(openness=0.0)),
        ("window · black · open", dict(backdrop="black")),
    ]
    cols = 2
    rows = 2
    width = cols * size[0] + (cols + 1) * pad
    height = head + rows * (size[1] + 24) + pad
    out, cr = blank(width, height)
    label(cr, pad, 22, "neo-eyes · window mode · default", 14)
    for index, (name, kwargs) in enumerate(tiles):
        col, row = index % cols, index // cols
        x = pad + col * (size[0] + pad)
        y = head + row * (size[1] + 24)
        surface = scene_picture(size, **kwargs)
        cr.set_source_surface(surface, x, y)
        cr.paint()
        label(cr, x, y + size[1] + 16, name, 11)
    out.write_to_png(str(path))
    return path


def sheet_life(path):
    """Window mode: the breath and the wake bloom, 1:1 (R5)."""
    size = (520, 320)
    pad, head = 16, 34
    tiles = [
        ("rest", dict()),
        ("breath · peak", dict(breath=1.0)),
        ("bloom · wake", dict(glow=1.0)),
        ("black · bloom", dict(backdrop="black", glow=1.0)),
    ]
    width = len(tiles) * size[0] + (len(tiles) + 1) * pad
    height = head + size[1] + 30
    out, cr = blank(width, height)
    label(cr, pad, 22, "neo-eyes · life · default", 14)
    for index, (name, kwargs) in enumerate(tiles):
        x = pad + index * (size[0] + pad)
        surface = scene_picture(size, **kwargs)
        cr.set_source_surface(surface, x, head)
        cr.paint()
        label(cr, x, head + size[1] + 18, name, 11)
    out.write_to_png(str(path))
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for path in (sheet_sizes(out / "sizes.png"),
                 sheet_states(out / "states-360.png"),
                 sheet_states(out / "states-798.png", (798, 296)),
                 sheet_themes(out / "themes.png"),
                 sheet_themes(
                     out / "deities.png",
                     themes=("mehr", "anahita", "tishtar", "azar", "bahram",
                             "sepandarmaz"),
                     title="neo-eyes · Iranian-deity themes · open / half / "
                           "shut / doze / squint"),
                 sheet_scene(out / "scene.png"),
                 sheet_life(out / "life.png")):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
