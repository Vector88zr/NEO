"""RenderMixin: the painting - cached shell, irises, masks, lids."""

from __future__ import annotations

import math
import random
import time

import cairo

from .colour import mix, shade
from .draw import _ellipse_path
from .expression import Lid
from .geometry import EyeShape, iris_radius
from .gtk import Gtk
from .util import _smoothstep


class RenderMixin:
    """The painting half of EyesView: sprite caches, masks and lids."""

    IRIS_DETAIL_MIN = 16.0   # px of iris radius below which texture is noise

    # -- painting ---------------------------------------------------------- #

    def draw(self, area: Gtk.DrawingArea, cr: cairo.Context,
             width: int, height: int) -> None:
        """Timed wrapper; the render itself lives in _render (N5)."""
        start = time.perf_counter()
        self._render(area, cr, width, height)
        cost = (time.perf_counter() - start) * 1000.0
        self.draw_ms = cost if not self.draw_ms else self.draw_ms * 0.9 + cost * 0.1

    def _render(self, _area: Gtk.DrawingArea, cr: cairo.Context,
                width: int, height: int) -> None:
        if self.design is None:
            self.width, self.height = float(width), float(height)
        else:
            self.width, self.height = self.design
        self.frames += 1
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if self.origin != (0.0, 0.0):
            cr.translate(-self.origin[0], -self.origin[1])
        expression = self.expression()
        shapes = self.shapes()
        lids = self.lids()

        cr.save()
        if expression.tilt:
            cr.translate(self.width / 2.0, self.height / 2.0)
            cr.rotate(expression.tilt)
            cr.translate(-self.width / 2.0, -self.height / 2.0)

        if lids[0].idle and lids[1].idle:
            # Rest: the shell and the irises are cached, nothing else moves.
            self._draw_cached(cr, shapes)
        else:
            self._draw_cached(cr, shapes, lids)
        cr.restore()

    def _blit_iris(self, cr: cairo.Context, shape: EyeShape, index: int) -> None:
        """Paint one iris; the sprite already holds the gaze-independent detail."""
        look_x, look_y = self.look[index]
        cx = shape.cx + look_x
        cy = shape.cy + look_y
        half = self._iris_size / 2.0
        bare = self.pupil_scale < 0.995
        if bare and self._iris_bare is None:
            # The dozing pupil is drawn per frame, so it needs a sprite with
            # iris material where the pupil sits.
            self._iris_bare = self._build_iris(
                self._iris_radius, int(self._iris_size), with_pupil=False)
        sprite = self._iris_bare if bare else self._iris_open
        cr.set_source_surface(sprite, cx - half, cy - half)
        cr.paint()
        if bare:
            self._paint_pupil(cr, cx, cy, self._iris_radius,
                              self.config.pupil * self.pupil_scale)
            self._paint_glints(cr, cx, cy, self._iris_radius)

    def _draw_cached(self, cr: cairo.Context, shapes,
                     lids: tuple[Lid, Lid] | None = None) -> None:
        """Blit the cached shell and irises, adding moving lids when needed."""
        self._ensure_cache()
        idle = lids is None or all(lid.idle for lid in lids)
        if idle:
            # The backdrop already carries the eye's own alpha, so the rest
            # state needs no clip at all: one blit, two irises, two outlines.
            # An anti-aliased clip here makes every fill ten times dearer.
            cr.set_source_surface(self._backdrop, *self._backdrop_box[:2])
            cr.paint()
            for index, shape in enumerate(shapes):
                self._blit_iris(cr, shape, index)
        else:
            for index, shape in enumerate(shapes):
                lid = lids[index]
                # The lids are a mask, not a squash: the eye is cut open by
                # its own margins, so nothing is stretched or distorted (S2).
                cr.save()
                # The aperture lies inside the eye, so its clip is enough;
                # a second, stacked anti-aliased clip only costs time.
                self._aperture_path(cr, shape, lid)
                cr.clip()
                cr.set_source_surface(self._backdrop, *self._backdrop_box[:2])
                cr.paint()
                self._blit_iris(cr, shape, index)
                cr.restore()
                if not lid.idle:
                    self._paint_lids(cr, shape, lid)
        for shape in shapes:
            self._stroke_outline(cr, shape)

    def _ensure_cache(self) -> None:
        config = self.config
        key = (self.width, self.height, self.origin, self.palette, config.shadow,
               config.eye_ratio, config.spread, config.max_eye, config.pupil,
               getattr(config, "mode", "overlay"))
        if key == self._cache_key:
            return
        self._cache_key = key
        shapes = self.shapes()
        # N7: the cached backdrop covers the eyes, not the whole output. In
        # fullscreen that is the difference between 5.1 MiB and 0.7 MiB.
        left = min(shape.bounds()[0] for shape in shapes)
        top = min(shape.bounds()[1] for shape in shapes)
        right = max(shape.bounds()[2] for shape in shapes)
        bottom = max(shape.bounds()[3] for shape in shapes)
        pad = 8.0 + shapes[0].ry * 0.12
        x0 = max(0, int(math.floor(left - pad)))
        y0 = max(0, int(math.floor(top - pad)))
        x1 = min(int(math.ceil(self.width)), int(math.ceil(right + pad)))
        y1 = min(int(math.ceil(self.height)), int(math.ceil(bottom + pad)))
        self._backdrop_box = (x0, y0, max(1, x1 - x0), max(1, y1 - y0))
        self._backdrop = self._build_backdrop(shapes)
        iris_r = max(2.0, iris_radius(shapes[0].ry))
        self._iris_radius = iris_r
        self._iris_size = float(int(math.ceil(iris_r * 2.0 + 4.0)))
        self._iris_open = self._build_iris(iris_r, int(self._iris_size))
        self._iris_bare = None

    def _build_backdrop(self, shapes) -> cairo.ImageSurface:
        x0, y0, width, height = self._backdrop_box
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(surface)
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.translate(-x0, -y0)
        for shape in shapes:
            self._paint_base(cr, shape)
        surface.flush()
        return surface

    def _paint_base(self, cr: cairo.Context, shape: EyeShape) -> None:
        """Shadow, sclera and surface light — the gaze-independent shell."""
        palette = self.palette
        cx, cy, rx, ry = shape.cx, shape.cy, shape.rx, shape.ry
        if self.config.shadow:
            for grow, alpha in ((9.0, 0.02), (6.0, 0.03),
                                (3.5, 0.045), (1.5, 0.05)):
                cr.set_source_rgba(0.0, 0.0, 0.0, alpha)
                _ellipse_path(cr, cx, cy + ry * 0.06, rx + grow, ry + grow)
                cr.fill()

        body = cairo.LinearGradient(cx, cy - ry, cx, cy + ry)
        body.add_color_stop_rgb(0.00, *palette.sclera_hi)
        body.add_color_stop_rgb(0.46, *mix(palette.sclera_hi,
                                          palette.sclera_lo, 0.28))
        body.add_color_stop_rgb(0.82, *palette.sclera_lo)
        body.add_color_stop_rgb(1.00, *shade(palette.sclera_lo, 0.94))
        cr.set_source(body)
        _ellipse_path(cr, cx, cy, rx, ry)
        cr.fill()

        cr.save()
        _ellipse_path(cr, cx, cy, rx - 0.4, ry - 0.4)
        cr.clip()

        # An eyeball is a sphere: the light dies away towards every edge, not
        # just at the bottom, which is what makes it read as round.
        sphere = cairo.RadialGradient(
            cx - rx * 0.16, cy - ry * 0.34, max(rx, ry) * 0.10,
            cx - rx * 0.10, cy - ry * 0.26, max(rx, ry) * 1.06,
        )
        sphere.add_color_stop_rgba(0.0, *palette.outline, 0.0)
        sphere.add_color_stop_rgba(0.62, *palette.outline, 0.0)
        sphere.add_color_stop_rgba(1.0, *palette.outline, 0.13)
        cr.set_source(sphere)
        cr.paint()

        # A broad specular on the upper left, as if the light were a window.
        spec = cairo.RadialGradient(
            cx - rx * 0.32, cy - ry * 0.44, rx * 0.05,
            cx - rx * 0.30, cy - ry * 0.40, max(rx, ry) * 0.92,
        )
        spec.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.50)
        spec.add_color_stop_rgba(0.45, 1.0, 1.0, 1.0, 0.16)
        spec.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(spec)
        cr.paint()

        # Light bounces off the lower lid, carrying a little of the iris.
        bounce = cairo.LinearGradient(cx, cy + ry * 0.30, cx, cy + ry)
        bounce.add_color_stop_rgba(0.0, *palette.iris_rim, 0.0)
        bounce.add_color_stop_rgba(1.0, *palette.iris_rim, 0.11)
        cr.set_source(bounce)
        cr.paint()

        # Limbus: the sclera thickens where it meets the outline.
        cr.set_source_rgba(*palette.outline, 0.10)
        cr.set_line_width(max(1.0, ry * 0.055))
        _ellipse_path(cr, cx, cy, rx - ry * 0.025, ry - ry * 0.025)
        cr.stroke()

        # A soft upper-lid shade at rest; a blink replaces it with the lid.
        rest = cairo.LinearGradient(cx, cy - ry, cx, cy - ry * 0.35)
        rest.add_color_stop_rgba(0.0, *palette.outline, 0.13)
        rest.add_color_stop_rgba(1.0, *palette.outline, 0.0)
        cr.set_source(rest)
        cr.paint()
        cr.restore()

    def _stroke_outline(self, cr: cairo.Context, shape: EyeShape) -> None:
        """The silhouette is drawn last so a lid can never cover its edge."""
        palette = self.palette
        cr.set_source_rgba(*palette.outline, 0.90)
        cr.set_line_width(max(1.2, shape.ry * 0.022))
        _ellipse_path(cr, shape.cx, shape.cy, shape.rx, shape.ry)
        cr.stroke()

    # -- eyelid geometry --------------------------------------------------- #

    @staticmethod
    def _lid_arc(cr: cairo.Context, cx: float, cy: float, rx: float,
                 ry: float, start: float, end: float,
                 negative: bool = False) -> None:
        """Append an elliptical arc centred on (cx, cy), in user space."""
        if ry <= 0.001:
            # Fully shut: the margin is the straight line through cy.
            cr.line_to(cx + math.cos(start) * rx, cy)
            cr.line_to(cx + math.cos(end) * rx, cy)
            return
        cr.save()
        cr.translate(cx, cy)
        cr.scale(rx, ry)
        if negative:
            cr.arc_negative(0.0, 0.0, 1.0, start, end)
        else:
            cr.arc(0.0, 0.0, 1.0, start, end)
        cr.restore()

    def _aperture_path(self, cr: cairo.Context, shape: EyeShape,
                       lid: Lid) -> None:
        """The opening between the two lid margins, as one closed path."""
        cx, cy, rx, ry = shape.cx, shape.cy, shape.rx, shape.ry
        upper = ry * max(0.0, 1.0 - lid.upper)
        lower = ry * max(0.0, 1.0 - lid.lower)
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        self._lid_arc(cr, cx, cy, rx, upper, math.pi, math.tau)
        self._lid_arc(cr, cx, cy, rx, lower, 0.0, math.pi)
        cr.close_path()

    @staticmethod
    def _seam_path(cr: cairo.Context, cx: float, cy: float, rx: float,
                   sag: float) -> None:
        """The line where two nearly shut lids meet: straight, bowed a little.

        A ruler-straight seam instantly reads as a line drawn on a ball; two
        lids pressed together sag in the middle instead.
        """
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        cr.curve_to(cx - rx * 0.45, cy + sag * 1.35,
                    cx + rx * 0.45, cy + sag * 1.35,
                    cx + rx, cy)

    def _fold_shade(self, cr: cairo.Context, cx: float, rx: float,
                    alpha: float, colour: tuple | None = None) -> None:
        """A lid shade that fades out at both canthi.

        Stroked at a constant alpha, any line across the eye ends in a blunt
        stub at each corner, which reads as an eyeliner flick or a wire. The
        margin and the crease are both drawn with this, so both dissolve into
        the canthi and the lid stays a fold of the eye rather than an object
        laid on top of it.
        """
        red, green, blue = colour or self.palette.outline
        grad = cairo.LinearGradient(cx - rx, 0.0, cx + rx, 0.0)
        grad.add_color_stop_rgba(0.00, red, green, blue, 0.0)
        grad.add_color_stop_rgba(0.18, red, green, blue, alpha)
        grad.add_color_stop_rgba(0.82, red, green, blue, alpha)
        grad.add_color_stop_rgba(1.00, red, green, blue, 0.0)
        cr.set_source(grad)

    def _paint_lids(self, cr: cairo.Context, shape: EyeShape,
                    lid: Lid) -> None:
        """The lid surfaces, their cast shadow, the margin and the crease."""
        palette = self.palette
        cx, cy, rx, ry = shape.cx, shape.cy, shape.rx, shape.ry
        upper_r = ry * max(0.0, 1.0 - lid.upper)
        lower_r = ry * max(0.0, 1.0 - lid.lower)
        up_apex = cy - upper_r
        low_apex = cy + lower_r
        # 0 when the opening is still wide, 1 when the lids have met.
        shut = max(0.0, 1.0 - (upper_r + lower_r) / max(1.0, ry * 0.26))
        shut = min(1.0, shut)

        # Under ~18 px of radius a crease is a dark bar, not a fold.
        fine = ry >= 18.0

        # The upper lid is a fold of the eye's own material: it catches the
        # light on the margin, turns away into a crease, and lightens again
        # towards the brow. Without that fold it is white on white.
        top = cy - ry * 1.06
        # The crease sits close to the margin, so the lid is mostly shadowed
        # and only a thin lip at the edge catches the light. A fold lit over
        # most of its height reads as a shell, not as skin over an eyeball.
        crease = 0.66 + 0.28 * shut
        lip = mix(palette.sclera_hi, (1.0, 1.0, 1.0), 0.16)
        upper_fill = cairo.LinearGradient(cx, top, cx, max(up_apex, top + 1.0))
        upper_fill.add_color_stop_rgba(
            0.00, *mix(palette.sclera_lo, palette.outline, 0.30), 1.0)
        upper_fill.add_color_stop_rgba(
            0.20, *mix(palette.sclera_hi, palette.sclera_lo, 0.62), 1.0)
        upper_fill.add_color_stop_rgba(
            0.60, *mix(palette.sclera_hi, palette.sclera_lo,
                       0.26 + 0.14 * shut), 1.0)
        upper_fill.add_color_stop_rgba(
            crease, *mix(palette.sclera_lo, palette.outline,
                         0.26 - 0.10 * shut), 1.0)
        upper_fill.add_color_stop_rgba(
            crease + (1.0 - crease) * 0.55, *mix(lip, palette.sclera_lo, 0.15), 1.0)
        upper_fill.add_color_stop_rgba(1.00, *lip, 1.0)
        cr.set_source(upper_fill)
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        self._lid_arc(cr, cx, cy, rx, upper_r, math.pi, math.tau)
        # Back along the eye's own upper rim, so the fill needs no clip.
        self._lid_arc(cr, cx, cy, rx, ry, 0.0, -math.pi, negative=True)
        cr.close_path()
        cr.fill()

        # The lower lid: lit along the margin, falling into shade below it.
        bottom = cy + ry * 1.06
        lower_fill = cairo.LinearGradient(
            cx, min(low_apex, bottom - 1.0), cx, bottom)
        lower_fill.add_color_stop_rgba(
            0.00, *mix(palette.sclera_hi, palette.sclera_lo, 0.10), 1.0)
        lower_fill.add_color_stop_rgba(
            0.30, *mix(palette.sclera_hi, palette.sclera_lo, 0.40), 1.0)
        lower_fill.add_color_stop_rgba(0.72, *palette.sclera_lo, 1.0)
        lower_fill.add_color_stop_rgba(
            1.00, *mix(palette.sclera_lo, palette.outline, 0.20), 1.0)
        cr.set_source(lower_fill)
        cr.new_sub_path()
        cr.move_to(cx + rx, cy)
        self._lid_arc(cr, cx, cy, rx, lower_r, 0.0, math.pi)
        self._lid_arc(cr, cx, cy, rx, ry, math.pi, 0.0, negative=True)
        cr.close_path()
        cr.fill()

        # A crease line appears as the upper lid travels, the way a real one
        # does; it is a soft band, never a second lash line.
        if fine and lid.upper > 0.22 and shut < 0.5:
            cr.save()
            _ellipse_path(cr, cx, cy, max(0.5, rx - 0.5), max(0.5, ry - 0.5))
            cr.clip()
            self._fold_shade(cr, cx, rx,
                             0.10 * _smoothstep((lid.upper - 0.22) / 0.6))
            cr.set_line_width(max(1.6, ry * 0.090))
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.new_sub_path()
            self._lid_arc(cr, cx, cy, rx * 0.95, upper_r + ry * 0.26,
                          math.pi * 1.10, math.pi * 1.90)
            cr.stroke()
            cr.set_line_cap(cairo.LINE_CAP_BUTT)
            cr.restore()

        # Shadow thrown by the upper lid onto the eyeball, following the
        # margin; the lower lid throws a much weaker one the other way.
        depth = max(1.5, ry * 0.22)
        cast = cairo.LinearGradient(cx, up_apex, cx, up_apex + depth)
        cast.add_color_stop_rgba(0.00, *palette.outline, 0.32)
        cast.add_color_stop_rgba(0.18, *palette.outline, 0.19)
        cast.add_color_stop_rgba(0.50, *palette.outline, 0.06)
        cast.add_color_stop_rgba(1.00, *palette.outline, 0.0)
        cr.set_source(cast)
        self._aperture_path(cr, shape, lid)
        cr.fill()

        low_depth = max(1.0, ry * 0.12)
        low_cast = cairo.LinearGradient(cx, low_apex - low_depth, cx, low_apex)
        low_cast.add_color_stop_rgba(0.0, *palette.outline, 0.0)
        low_cast.add_color_stop_rgba(1.0, *palette.outline, 0.12)
        cr.set_source(low_cast)
        self._aperture_path(cr, shape, lid)
        cr.fill()

        # The margin itself: a thin dark line, tinted with the eye's own
        # material and fading into the canthi, so the lid reads as a fold of
        # the eye rather than a wire laid across it.
        lash = mix(palette.outline, palette.sclera_lo, 0.10)
        cr.save()
        _ellipse_path(cr, cx, cy, max(0.5, rx - 0.5), max(0.5, ry - 0.5))
        cr.clip()
        if shut > 0.02:
            # Nearly shut: one seam, bowed, with a soft band either side.
            sag = ry * 0.055 * shut
            cr.set_source_rgba(*palette.outline, 0.18 * shut)
            cr.set_line_width(max(1.4, ry * 0.090))
            self._seam_path(cr, cx, cy, rx, sag)
            cr.stroke()
            if shut > 0.45:
                cr.set_source_rgba(*palette.sclera_hi, 0.36)
                cr.set_line_width(1.0)
                self._seam_path(cr, cx, cy + 1.5, rx, sag)
                cr.stroke()
            self._fold_shade(cr, cx, rx, 0.55 + 0.25 * shut, lash)
            cr.set_line_width(max(1.1, ry * 0.026))
            self._seam_path(cr, cx, cy, rx, sag)
            cr.stroke()
            if fine and shut > 0.35:
                # The fold above a closed eye, so it is not a blank egg.
                self._fold_shade(cr, cx, rx, 0.18 * shut)
                cr.set_line_width(max(2.0, ry * 0.10))
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.new_sub_path()
                cr.move_to(cx - rx * 0.92, cy - ry * 0.26)
                cr.curve_to(cx - rx * 0.42, cy - ry * 0.42,
                            cx + rx * 0.42, cy - ry * 0.42,
                            cx + rx * 0.92, cy - ry * 0.26)
                cr.stroke()
                cr.set_line_cap(cairo.LINE_CAP_BUTT)
        else:
            cr.set_line_width(max(1.2, ry * 0.026))
            self._fold_shade(cr, cx, rx, 0.52, lash)
            cr.new_sub_path()
            cr.move_to(cx - rx, cy)
            self._lid_arc(cr, cx, cy, rx, upper_r, math.pi, math.tau)
            cr.stroke()

            cr.set_line_width(max(1.1, ry * 0.018))
            self._fold_shade(cr, cx, rx, 0.26, lash)
            cr.new_sub_path()
            cr.move_to(cx + rx, cy)
            self._lid_arc(cr, cx, cy, rx, lower_r, 0.0, math.pi)
            cr.stroke()

        cr.restore()

    def _iris_detail(self, iris_r: float) -> bool:
        """Keep tiny eyes clean: fibres and crypts are noise under ~16 px."""
        return iris_r >= self.IRIS_DETAIL_MIN

    def _build_iris(self, iris_r: float, size: int,
                    with_pupil: bool = True) -> cairo.ImageSurface:
        palette = self.palette
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surface)
        cx = cy = size / 2.0
        detailed = self._iris_detail(iris_r)

        # 1. The body: light falls from the upper left, so the bright inner
        #    ring sits off-centre and the outer edge falls into shadow.
        body = cairo.RadialGradient(cx - iris_r * 0.24, cy - iris_r * 0.28,
                                    iris_r * 0.05, cx, cy, iris_r * 1.01)
        # The iris is brightest in the ring just outside the pupil, then
        # falls away to a thin dark limbal edge — that is the emerald read.
        body.add_color_stop_rgb(0.00, *palette.iris_base)
        body.add_color_stop_rgb(0.47, *mix(palette.iris_base,
                                          palette.iris_hi, 0.38))
        body.add_color_stop_rgb(0.62, *palette.iris_base)
        body.add_color_stop_rgb(0.88, *shade(palette.iris_base, 0.66))
        body.add_color_stop_rgb(1.00, *palette.iris_lo)
        cr.set_source(body)
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.fill()

        cr.save()
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.clip()

        if detailed:
            self._iris_fibres(cr, cx, cy, iris_r)

            # The collarette: the ring where the iris changes texture.
            cr.set_source_rgba(*palette.iris_hi, 0.22)
            cr.set_line_width(max(1.0, iris_r * 0.030))
            cr.arc(cx, cy, iris_r * 0.56, 0.0, math.tau)
            cr.stroke()
            cr.set_source_rgba(*palette.iris_lo, 0.10)
            cr.arc(cx, cy, iris_r * 0.64, 0.0, math.tau)
            cr.set_line_width(max(1.0, iris_r * 0.055))
            cr.stroke()

            # Crypts: a few shallow pits, never a pattern.
            rng = random.Random(0x4E454F)
            for _ in range(13):
                angle = rng.uniform(0.0, math.tau)
                radius = iris_r * rng.uniform(0.52, 0.83)
                cr.save()
                cr.translate(cx + math.cos(angle) * radius,
                             cy + math.sin(angle) * radius)
                cr.rotate(angle)
                cr.set_source_rgba(*palette.iris_lo, rng.uniform(0.07, 0.14))
                _ellipse_path(cr, 0.0, 0.0, iris_r * rng.uniform(0.018, 0.040),
                              iris_r * rng.uniform(0.05, 0.11))
                cr.fill()
                cr.restore()

            # The limbus: a thin dark rim, and light caught on its inner lip.
            cr.set_source_rgba(*palette.iris_lo, 0.38)
            cr.set_line_width(max(1.2, iris_r * 0.050))
            cr.arc(cx, cy, iris_r * 0.975, 0.0, math.tau)
            cr.stroke()
            cr.set_source_rgba(*palette.iris_rim, 0.20)
            cr.set_line_width(max(1.0, iris_r * 0.028))
            cr.arc(cx, cy, iris_r * 0.905, math.pi * 0.16, math.pi * 0.84)
            cr.stroke()

        # The iris is a sphere too: light from the upper left, shadow on the
        # lower right, which is what keeps it from reading as a flat disc.
        volume = cairo.LinearGradient(cx - iris_r, cy - iris_r,
                                      cx + iris_r, cy + iris_r)
        volume.add_color_stop_rgba(0.0, *palette.outline, 0.0)
        volume.add_color_stop_rgba(0.48, *palette.outline, 0.0)
        volume.add_color_stop_rgba(1.0, *palette.outline, 0.10)
        cr.set_source(volume)
        cr.paint()
        cr.set_source_rgba(*palette.iris_rim, 0.05)
        cr.paint()

        if with_pupil:
            self._paint_pupil(cr, cx, cy, iris_r, self.config.pupil)

        # The upper lid always shades the top of the iris a little.
        lid_shade = cairo.LinearGradient(cx, cy - iris_r, cx, cy - iris_r * 0.25)
        lid_shade.add_color_stop_rgba(0.0, *palette.outline, 0.16)
        lid_shade.add_color_stop_rgba(1.0, *palette.outline, 0.0)
        cr.set_source(lid_shade)
        cr.paint()

        if with_pupil:
            self._paint_glints(cr, cx, cy, iris_r)
        cr.restore()

        surface.flush()
        return surface

    def _iris_fibres(self, cr: cairo.Context, cx: float, cy: float,
                     iris_r: float) -> None:
        """Tapered radial fibres, deterministic, drawn once into the sprite.

        Each fibre is a thin wedge: wide where it leaves the collarette and
        a point at the limbus, which reads as texture instead of spokes.
        """
        palette = self.palette
        rng = random.Random(0x4E454F)
        for _ in range(230):
            angle = rng.uniform(0.0, math.tau)
            start = iris_r * rng.uniform(0.36, 0.64)
            end = iris_r * rng.uniform(0.78, 1.0)
            if end - start < iris_r * 0.12:
                end = start + iris_r * 0.12
            spread = rng.uniform(0.010, 0.040)
            tip = spread * rng.uniform(0.18, 0.50)
            bend = rng.uniform(-0.10, 0.10)
            light = rng.random() < 0.56
            colour = palette.iris_hi if light else palette.iris_lo
            alpha = (rng.uniform(0.05, 0.15) if light
                     else rng.uniform(0.05, 0.13))
            cr.set_source_rgba(*colour, alpha)
            cr.move_to(cx + math.cos(angle - spread) * start,
                       cy + math.sin(angle - spread) * start)
            cr.line_to(cx + math.cos(angle + bend - tip) * end,
                       cy + math.sin(angle + bend - tip) * end)
            cr.line_to(cx + math.cos(angle + bend + tip) * end,
                       cy + math.sin(angle + bend + tip) * end)
            cr.line_to(cx + math.cos(angle + spread) * start,
                       cy + math.sin(angle + spread) * start)
            cr.close_path()
            cr.fill()

    def _paint_pupil(self, cr: cairo.Context, cx: float, cy: float,
                     iris_r: float, ratio: float) -> None:
        palette = self.palette
        pupil_r = max(1.5, iris_r * ratio)
        # The iris darkens where it dives into the pupil.
        ring = cairo.RadialGradient(cx, cy, pupil_r * 0.92,
                                    cx, cy, pupil_r * 1.22)
        ring.add_color_stop_rgba(0.0, *palette.iris_lo, 0.30)
        ring.add_color_stop_rgba(1.0, *palette.iris_lo, 0.0)
        cr.set_source(ring)
        cr.arc(cx, cy, pupil_r * 1.22, 0.0, math.tau)
        cr.fill()

        pupil = cairo.RadialGradient(cx - pupil_r * 0.20, cy - pupil_r * 0.25,
                                     0.0, cx, cy, pupil_r)
        pupil.add_color_stop_rgba(0.0, *mix(palette.pupil,
                                           palette.iris_lo, 0.14), 0.99)
        pupil.add_color_stop_rgba(0.70, *palette.pupil, 0.99)
        pupil.add_color_stop_rgba(0.94, *palette.pupil, 0.97)
        pupil.add_color_stop_rgba(1.0, *palette.pupil, 0.76)
        cr.set_source(pupil)
        cr.arc(cx, cy, pupil_r, 0.0, math.tau)
        cr.fill()

        if self._iris_detail(iris_r):
            cr.set_source_rgba(*palette.iris_rim, 0.20)
            cr.set_line_width(max(0.8, iris_r * 0.016))
            cr.arc(cx, cy, pupil_r + iris_r * 0.022, 0.0, math.tau)
            cr.stroke()

    def _paint_glints(self, cr: cairo.Context, cx: float, cy: float,
                      iris_r: float) -> None:
        """Two reflections, soft rather than stamped."""
        cr.save()
        cr.translate(cx - iris_r * 0.30, cy - iris_r * 0.36)
        cr.rotate(-0.42)
        glow = cairo.RadialGradient(0.0, 0.0, 0.0, 0.0, 0.0, iris_r * 0.32)
        glow.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.92)
        glow.add_color_stop_rgba(0.55, 1.0, 1.0, 1.0, 0.55)
        glow.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(glow)
        _ellipse_path(cr, 0.0, 0.0, iris_r * 0.19, iris_r * 0.26)
        cr.fill()
        cr.restore()

        second = cairo.RadialGradient(cx + iris_r * 0.27, cy + iris_r * 0.25,
                                      0.0, cx + iris_r * 0.27,
                                      cy + iris_r * 0.25, iris_r * 0.11)
        second.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.26)
        second.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(second)
        cr.arc(cx + iris_r * 0.27, cy + iris_r * 0.25,
               iris_r * 0.11, 0.0, math.tau)
        cr.fill()
