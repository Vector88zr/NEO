"""Render the design-review sheets for the creature pass.

    python3 .opencode/skills/neo-creature-design/scripts/design_review.py \
        --out /tmp/opencode/design-review

Writes four 1:1/2x sheets:
  eyes-zoom.png    the left eye in all five states, 2x nearest-neighbour
  states-360.png   the pair at overlay size, all five states
  scene-grid.png   window mode, glow/black, five states
  life-grid.png    window mode, a breath and the wake bloom at four strengths

Everything imports the package from the repository root, so it always renders
the current checkout.
"""
import argparse
import sys
from pathlib import Path

import cairo

ROOT = Path(__file__).resolve().parents[4]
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


def make(size, theme="midnight", mode="overlay", backdrop="glow", **state):
    config = Config(theme=theme, mode=mode, backdrop=backdrop)
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view.width, view.height = float(size[0]), float(size[1])
    view.openness_eyes = [state.get("openness", 1.0)] * 2
    view.openness = view.openness_eyes[0]
    view.lid = state.get("lid", 0.0)
    view.squint_level = state.get("squint", 0.0)
    view.pupil_scale = state.get("scale", 1.0)
    view.breath = state.get("breath", 0.0)
    view.glow = state.get("glow", 0.0)
    view.look = [(0.0, 0.0), (0.0, 0.0)]
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size[0], size[1])
    cr = cairo.Context(surface)
    if mode != "window":
        cr.set_source_rgb(*BG)
        cr.paint()
    view.draw(None, cr, size[0], size[1])
    surface.flush()
    return view, surface


def text(cr, x, y, value, size=12.0, ink=INK):
    cr.save()
    cr.set_source_rgb(*ink)
    cr.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    cr.move_to(x, y)
    cr.show_text(value)
    cr.restore()


def zoom_crop(surface, box, scale):
    x, y, w, h = box
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32,
                             int(w * scale), int(h * scale))
    cr = cairo.Context(out)
    cr.scale(scale, scale)
    cr.set_source_surface(surface, -x, -y)
    cr.get_source().set_filter(cairo.FILTER_NEAREST)
    cr.paint()
    return out


def sheet_eyes_zoom(path, theme):
    """One eye, five states, 2x nearest-neighbour, with labels."""
    size = (360, 170)
    scale = 2
    crops = []
    view, surface = make(size, theme)
    left, _right = view.shapes()
    box = (max(0, int(left.cx - left.rx - 8)),
           max(0, int(left.cy - left.ry - 8)),
           int(left.rx * 2 + 16), int(left.ry * 2 + 16))
    for name, state in STATES:
        _view, surf = make(size, theme, **state)
        crops.append((name, zoom_crop(surf, box, scale)))
    pad, head = 14, 30
    cell_w = crops[0][1].get_width()
    cell_h = crops[0][1].get_height()
    width = len(crops) * cell_w + (len(crops) + 1) * pad
    height = head + cell_h + 30
    sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(sheet)
    cr.set_source_rgb(*BG)
    cr.paint()
    text(cr, pad, 20, f"neo-eyes · eye zoom 2× · {theme}", 14)
    for index, (name, image) in enumerate(crops):
        x = pad + index * (cell_w + pad)
        cr.set_source_surface(image, x, head)
        cr.paint()
        text(cr, x, head + cell_h + 18, name, 11)
    sheet.write_to_png(str(path))
    return path


def sheet_states(path, theme):
    """The pair at overlay size, all five states, 1:1."""
    size = (360, 170)
    pad, head = 14, 30
    width = pad + len(STATES) * (size[0] + 10)
    height = head + size[1] + 28
    sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(sheet)
    cr.set_source_rgb(*BG)
    cr.paint()
    text(cr, pad, 20, f"neo-eyes · states · 360×170 · {theme}", 14)
    for index, (name, state) in enumerate(STATES):
        _view, surface = make(size, theme, **state)
        x = pad + index * (size[0] + 10)
        cr.set_source_surface(surface, x, head)
        cr.paint()
        text(cr, x, head + size[1] + 18, name, 11)
    sheet.write_to_png(str(path))
    return path


def sheet_scene(path, theme, cols=2):
    """Window mode: glow/black, every state, 1:1."""
    size = (640, 400)
    pad, head = 14, 30
    tiles = [
        ("glow · open", "glow", STATES[0][1]),
        ("glow · half", "glow", STATES[1][1]),
        ("glow · shut", "glow", STATES[2][1]),
        ("glow · doze", "glow", STATES[3][1]),
        ("glow · squint", "glow", STATES[4][1]),
        ("black · open", "black", STATES[0][1]),
    ]
    rows = (len(tiles) + cols - 1) // cols
    width = cols * size[0] + (cols + 1) * pad
    height = head + rows * (size[1] + 24) + pad
    sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(sheet)
    cr.set_source_rgb(*BG)
    cr.paint()
    text(cr, pad, 20, f"neo-eyes · window stage · {theme}", 14)
    for index, (name, backdrop, state) in enumerate(tiles):
        col, row = index % cols, index // cols
        x = pad + col * (size[0] + pad)
        y = head + row * (size[1] + 24)
        _view, surface = make(size, theme, mode="window",
                              backdrop=backdrop, **state)
        cr.set_source_surface(surface, x, y)
        cr.paint()
        text(cr, x, y + size[1] + 16, name, 11)
    sheet.write_to_png(str(path))
    return path


def sheet_life(path, theme):
    """Window mode: a breath and the bloom, so life can be judged at 1:1."""
    size = (420, 260)
    pad, head = 14, 30
    tiles = [
        ("rest", "glow", dict()),
        ("breath · half", "glow", dict(breath=0.5)),
        ("breath · peak", "glow", dict(breath=1.0)),
        ("bloom · 0.45", "glow", dict(glow=0.45)),
        ("bloom · 1.0", "glow", dict(glow=1.0)),
        ("black · bloom 1.0", "black", dict(glow=1.0)),
    ]
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    width = cols * size[0] + (cols + 1) * pad
    height = head + rows * (size[1] + 24) + pad
    sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(sheet)
    cr.set_source_rgb(*BG)
    cr.paint()
    text(cr, pad, 20, f"neo-eyes · life · {theme}", 14)
    for index, (name, backdrop, state) in enumerate(tiles):
        col, row = index % cols, index // cols
        x = pad + col * (size[0] + pad)
        y = head + row * (size[1] + 24)
        _view, surface = make(size, theme, mode="window",
                              backdrop=backdrop, **state)
        cr.set_source_surface(surface, x, y)
        cr.paint()
        text(cr, x, y + size[1] + 16, name, 11)
    sheet.write_to_png(str(path))
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="/tmp/opencode/design-review")
    parser.add_argument("--theme", default="midnight")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for path in (sheet_eyes_zoom(out / "eyes-zoom.png", args.theme),
                 sheet_states(out / "states-360.png", args.theme),
                 sheet_scene(out / "scene-grid.png", args.theme),
                 sheet_life(out / "life-grid.png", args.theme)):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
