"""RenderMixin: the painting - cached shell, irises, masks, lids."""

from __future__ import annotations

import math
import random
import time
from typing import TYPE_CHECKING

import cairo

from .colour import mix, shade
from .draw import _ellipse_path
from .expression import Lid
from .geometry import EyeShape, iris_radius
from .scene import paint_scene
from .util import _smoothstep

if TYPE_CHECKING:
    from .gtk import Gtk


class RenderMixin:
    """The painting half of EyesView: sprite caches, masks and lids."""

    IRIS_DETAIL_MIN = 16.0   # px of iris radius below which texture is noise
    BREATH_STEPS = 8         # cached irises across one breath (R5)
    REST_UPPER = 0.00        # no hood while the eye is open: a clean circle
    REST_LOWER = 0.0         # lower lid rests on the bottom rim

    # -- painting ---------------------------------------------------------- #

    def draw(self, area: Gtk.DrawingArea | None, cr: cairo.Context,
             width: int, height: int) -> None:
        """Timed wrapper; the render itself lives in _render (N5)."""
        start = time.perf_counter()
        self._render(area, cr, width, height)
        cost = (time.perf_counter() - start) * 1000.0
        self.draw_ms = cost if not self.draw_ms else self.draw_ms * 0.9 + cost * 0.1

    def _render(self, _area: Gtk.DrawingArea | None, cr: cairo.Context,
                width: int, height: int) -> None:
        if self.design is None:
            self.width, self.height = float(width), float(height)
        else:
            self.width, self.height = self.design
        self.frames += 1
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if getattr(self.config, "mode", "overlay") == "window":
            # The stage is opaque and cached; the eyes composite on top.
            self._ensure_cache()
            if self._scene is not None:
                cr.set_source_surface(self._scene, 0.0, 0.0)
                cr.paint()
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
        if self.pupil_scale < 0.995:
            # The dozing pupil is drawn per frame, so it needs a sprite with
            # iris material where the pupil sits.
            if self._iris_bare is None:
                self._iris_bare = self._build_iris(
                    self._iris_radius, int(self._iris_size), with_pupil=False)
            cr.set_source_surface(self._iris_bare, cx - half, cy - half)
            cr.paint()
            self._paint_pupil(cr, cx, cy, self._iris_radius,
                              self.config.pupil * self.pupil_scale)
            self._paint_glints(cr, cx, cy, self._iris_radius)
            return
        # A breathing pupil is one of a handful of cached sprites, so a breath
        # costs a blit rather than a per-frame pupil painting (R5).
        step = self._breath_step(self.expression().pupil) if self.breath else 0
        cr.set_source_surface(self._iris_at(step), cx - half, cy - half)
        cr.paint()
        if self.glow > 0.004:
            # The bloom lights the iris itself, not just its rim, which is
            # what makes it read as the eye brightening (R5).
            cr.set_source_surface(self._lit_iris(step), cx - half, cy - half)
            cr.paint_with_alpha(min(1.0, self.glow))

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
            # The resting lid, when there is one, is cached: it is painted
            # over the irises so the rest state stays one blit plus two
            # irises. With no hood there is nothing to paint.
            if self._lid_rest is not None:
                cr.set_source_surface(self._lid_rest, *self._lid_box[:2])
                cr.paint()
        else:
            for index, shape in enumerate(shapes):
                lid = lids[index]
                # The lids are a mask, not a squash: the eye is cut open by
                # its own margins, so nothing is stretched or distorted (S2).
                cr.save()
                # A straight aperture lies inside the eye, so its clip is
                # enough. A tilted one can reach past the canthi, so it is
                # also clipped to the eyeball itself.
                if abs(lid.tilt) > 1e-4:
                    _ellipse_path(cr, shape.cx, shape.cy, shape.rx, shape.ry)
                    cr.clip()
                self._aperture_path(cr, shape, lid)
                cr.clip()
                cr.set_source_surface(self._backdrop, *self._backdrop_box[:2])
                cr.paint()
                self._blit_iris(cr, shape, index)
                cr.restore()
                if not lid.idle:
                    self._paint_lids(cr, shape, lid)
        # The bloom rides on top of the finished eye: a short flash when the
        # creature wakes or is clicked, and a fainter one on each breath.
        bloom = max(self.glow, self.breath * self.BREATH_BLOOM)
        if bloom > 0.004 and self._glow is not None:
            cr.set_source_surface(self._glow, *self._backdrop_box[:2])
            cr.paint_with_alpha(min(1.0, bloom))
        for shape in shapes:
            self._stroke_outline(cr, shape)

    def _ensure_cache(self) -> None:
        config = self.config
        mode = getattr(config, "mode", "overlay")
        key = (self.width, self.height, self.origin, self.palette, config.shadow,
               config.eye_ratio, config.spread, config.max_eye, config.pupil,
               mode, getattr(config, "backdrop", "glow"))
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
        # The resting lids are cached too: they are painted over the irises,
        # so their surface only has to cover the top band of the eyes.
        extent = (self.REST_UPPER + 0.34) * shapes[0].ry
        lx0 = max(0, int(math.floor(left - 2.0)))
        ly0 = max(0, int(math.floor(top - 2.0)))
        lx1 = min(int(math.ceil(self.width)), int(math.ceil(right + 2.0)))
        ly1 = min(int(math.ceil(self.height)),
                  int(math.ceil(max(shape.cy - shape.ry for shape in shapes)
                                + extent)) + 2)
        self._lid_box = (lx0, ly0, max(1, lx1 - lx0), max(1, ly1 - ly0))
        if self.REST_UPPER > 0.0:
            self._lid_rest = self._build_rest_lids(shapes)
        else:
            self._lid_rest = None
        iris_r = max(2.0, iris_radius(shapes[0].ry))
        self._iris_radius = iris_r
        self._iris_size = float(int(math.ceil(iris_r * 2.0 + 4.0)))
        self._iris_open = self._build_iris(iris_r, int(self._iris_size))
        self._iris_bare = None
        self._iris_breath = {}
        self._iris_lit = {}
        self._glow = self._build_glow(shapes)
        if mode == "window":
            self._scene = self._build_scene(shapes)
        else:
            self._scene = None

    def _build_scene(self, shapes) -> cairo.ImageSurface:
        """The window stage: full-window, opaque and static (R3)."""
        width = max(1, int(round(self.width)))
        height = max(1, int(round(self.height)))
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(surface)
        paint_scene(cr, width, height, self.palette, shapes,
                    getattr(self.config, "backdrop", "glow"))
        surface.flush()
        return surface

    def _build_glow(self, shapes) -> cairo.ImageSurface:
        """The bloom the creature gives off when it wakes or is clicked (R5).

        It lives inside the eye's own outline, so overlay and fullscreen can
        paint it without touching the desktop (S2), and it is cached: a frame
        only varies its alpha, which makes the bloom one extra paint.
        """
        x0, y0, width, height = self._backdrop_box
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(surface)
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.translate(-x0, -y0)
        light = mix(self.palette.iris_rim, (1.0, 1.0, 1.0), 0.30)
        for shape in shapes:
            reach = max(shape.rx, shape.ry)
            cr.save()
            _ellipse_path(cr, shape.cx, shape.cy, shape.rx, shape.ry)
            cr.clip()
            bloom = cairo.RadialGradient(shape.cx, shape.cy, reach * 0.45,
                                          shape.cx, shape.cy, reach * 1.02)
            bloom.add_color_stop_rgba(0.00, *light, 0.00)
            bloom.add_color_stop_rgba(0.60, *light, 0.10)
            bloom.add_color_stop_rgba(0.88, *light, 0.24)
            bloom.add_color_stop_rgba(1.00, *light, 0.00)
            cr.set_source(bloom)
            cr.paint()
            cr.restore()
        surface.flush()
        return surface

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
        body.add_color_stop_rgb(0.00, *mix(palette.sclera_hi,
                                           palette.sclera_lo, 0.18))
        body.add_color_stop_rgb(0.40, *palette.sclera_hi)
        body.add_color_stop_rgb(0.74, *mix(palette.sclera_hi,
                                           palette.sclera_lo, 0.52))
        body.add_color_stop_rgb(0.92, *mix(palette.sclera_lo,
                                           palette.iris_rim, 0.40))
        body.add_color_stop_rgb(1.00, *mix(palette.sclera_lo,
                                           palette.iris_rim, 0.58))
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
        sphere.add_color_stop_rgba(0.74, *palette.outline, 0.0)
        sphere.add_color_stop_rgba(1.0, *palette.outline, 0.06)
        cr.set_source(sphere)
        cr.paint()

        # A broad specular on the upper left, as if the light were a window.
        spec = cairo.RadialGradient(
            cx - rx * 0.32, cy - ry * 0.44, rx * 0.05,
            cx - rx * 0.30, cy - ry * 0.40, max(rx, ry) * 0.92,
        )
        spec.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.28)
        spec.add_color_stop_rgba(0.45, 1.0, 1.0, 1.0, 0.10)
        spec.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(spec)
        cr.paint()

        # Light bounces off the lower lid, carrying a little of the iris.
        bounce = cairo.LinearGradient(cx, cy + ry * 0.24, cx, cy + ry)
        bounce.add_color_stop_rgba(0.0, *palette.iris_rim, 0.0)
        bounce.add_color_stop_rgba(1.0, *palette.iris_rim, 0.30)
        cr.set_source(bounce)
        cr.paint()

        # The eye's own light catches the inside of its rim, so the sclera
        # glows instead of ending on a hard line.
        rim = cairo.RadialGradient(cx, cy, max(rx, ry) * 0.82,
                                   cx, cy, max(rx, ry) * 1.02)
        rim.add_color_stop_rgba(0.0, *palette.sclera_hi, 0.0)
        rim.add_color_stop_rgba(0.72, *palette.sclera_hi, 0.0)
        rim.add_color_stop_rgba(0.93, *palette.sclera_hi, 0.10)
        rim.add_color_stop_rgba(1.0, *palette.sclera_hi, 0.04)
        cr.set_source(rim)
        cr.paint()

        # Limbus: the sclera thickens where it meets the outline.
        cr.set_source_rgba(*palette.outline, 0.06)
        cr.set_line_width(max(1.0, ry * 0.045))
        _ellipse_path(cr, cx, cy, rx - ry * 0.025, ry - ry * 0.025)
        cr.stroke()

        # A soft upper-lid shade at rest; a blink replaces it with the lid.
        rest = cairo.LinearGradient(cx, cy - ry, cx, cy - ry * 0.35)
        rest.add_color_stop_rgba(0.0, *palette.outline, 0.10)
        rest.add_color_stop_rgba(1.0, *palette.outline, 0.0)
        cr.set_source(rest)
        cr.paint()
        cr.restore()

    def _stroke_outline(self, cr: cairo.Context, shape: EyeShape) -> None:
        """The silhouette is drawn last so a lid can never cover its edge.

        In window mode there is no stroke at all: the stage's own glow closes
        the eye's edge, and a stroke would only add a dark ring around it.
        """
        if getattr(self.config, "mode", "overlay") == "window":
            return
        cr.set_source_rgba(*self.palette.outline, 0.14)
        cr.set_line_width(max(1.0, shape.ry * 0.011))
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

    def _lid_radii(self, shape: EyeShape, lid: Lid) -> tuple[float, float]:
        """The two margin heights above and below the centre, in pixels.

        The upper lid never returns all the way to the eye's rim: it rests a
        little over the top of the iris, which is what stops the pair reading
        as two marbles. That resting pose is painted from the cache, so the
        droop costs nothing per frame.
        """
        upper = min(1.0, self.REST_UPPER + (1.0 - self.REST_UPPER) * lid.upper)
        return shape.ry * (1.0 - upper), shape.ry * (1.0 - lid.lower)

    @staticmethod
    def _shut_factor(ry: float, upper_r: float, lower_r: float) -> float:
        """0 while the opening is wide, 1 once the two margins have met."""
        shut = 1.0 - (upper_r + lower_r) / max(1.0, ry * 0.26)
        return min(1.0, max(0.0, shut))

    def _aperture_path(self, cr: cairo.Context, shape: EyeShape,
                       lid: Lid) -> None:
        """The opening between the two lid margins, as one closed path."""
        cx, cy, rx, _ry = shape.cx, shape.cy, shape.rx, shape.ry
        upper, lower = self._lid_radii(shape, lid)
        cr.new_sub_path()
        tilted = abs(lid.tilt) > 1e-4
        if tilted:
            cr.save()
            cr.translate(cx, cy)
            cr.rotate(lid.tilt)
            cr.translate(-cx, -cy)
        cr.move_to(cx - rx, cy)
        self._lid_arc(cr, cx, cy, rx, upper, math.pi, math.tau)
        self._lid_arc(cr, cx, cy, rx, lower, 0.0, math.pi)
        cr.close_path()
        if tilted:
            cr.restore()

    def _seam_crescent(self, cr: cairo.Context, cx: float, cy: float,
                       rx: float, ry: float, sag: float, shut: float) -> None:
        """The lit lens between two shut lids, tapering into the canthi."""
        top = ry * 0.018 * shut
        end = rx * 0.94
        cr.new_sub_path()
        cr.move_to(cx - end, cy)
        cr.curve_to(cx - end * 0.58, cy - top,
                    cx + end * 0.58, cy - top,
                    cx + end, cy)
        cr.curve_to(cx + end * 0.58, cy + sag * 1.10,
                    cx - end * 0.58, cy + sag * 1.10,
                    cx - end, cy)
        cr.close_path()
        light = cairo.LinearGradient(cx, cy - top, cx, cy + sag * 1.10)
        light.add_color_stop_rgba(0.00, *self.palette.seam, 0.78 * shut)
        light.add_color_stop_rgba(0.40, *self.palette.seam, 0.92 * shut)
        light.add_color_stop_rgba(1.00, *self.palette.lid_edge, 0.34 * shut)
        cr.set_source(light)
        cr.fill()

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

    def _build_rest_lids(self, shapes) -> cairo.ImageSurface:
        """Cache the resting lid: the dome, its shadow and its lit margin."""
        x0, y0, width, height = self._lid_box
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(surface)
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.translate(-x0, -y0)
        for shape in shapes:
            self._paint_lids(cr, shape, Lid(), rest_only=True)
        surface.flush()
        return surface

    def _paint_lids(self, cr: cairo.Context, shape: EyeShape,
                    lid: Lid, rest_only: bool = False) -> None:
        """The lid surfaces, their cast shadow and their margin.

        Both lids are one material: a dome of NEO's own dark emerald, lit on
        its crown, shadowed where it meets the eyeball, and finished with a
        dark lash line while the eye is open. On a shut eye the two margins
        meet in a single seam, so a closed eye is a dome with a bright, bowed
        lens of light in it instead of a blank disc.

        ``rest_only`` paints just the upper lid and its shadow, which is what
        the cache holds: the lower lid at rest is only the bottom rim.
        """
        palette = self.palette
        cx, cy, rx, ry = shape.cx, shape.cy, shape.rx, shape.ry
        upper_r, lower_r = self._lid_radii(shape, lid)
        shut = 0.0 if rest_only else self._shut_factor(ry, upper_r, lower_r)
        cr.save()
        if abs(lid.tilt) > 1e-4:
            # The tilted margin can reach past the eyeball at the canthi.
            _ellipse_path(cr, cx, cy, max(0.5, rx - 0.3), max(0.5, ry - 0.3))
            cr.clip()
            cr.translate(cx, cy)
            cr.rotate(lid.tilt)
            cr.translate(-cx, -cy)
        # Under ~18 px of radius a crease is a dark bar, not a fold.
        fine = ry >= 18.0
        up_apex = cy - upper_r

        # -- the upper dome --------------------------------------------- #
        top = cy - ry * 1.02
        dome = cairo.LinearGradient(cx, top, cx, max(up_apex, top + 1.0))
        dome.add_color_stop_rgb(0.00, *mix(palette.lid_hi, (1.0, 1.0, 1.0),
                                          0.06))
        dome.add_color_stop_rgb(0.08, *palette.lid_hi)
        dome.add_color_stop_rgb(0.30, *mix(palette.lid_hi, palette.lid_lo,
                                          0.55))
        dome.add_color_stop_rgb(0.60, *palette.lid_lo)
        dome.add_color_stop_rgb(0.85, *shade(palette.lid_lo, 0.85))
        dome.add_color_stop_rgb(1.00, *mix(palette.lid_lo, palette.outline,
                                          0.20))
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        self._lid_arc(cr, cx, cy, rx, upper_r, math.pi, math.tau)
        # Back along the eye's own upper rim, so the fill needs no clip.
        self._lid_arc(cr, cx, cy, rx, ry, 0.0, -math.pi, negative=True)
        cr.close_path()
        cr.save()
        cr.clip()
        cr.set_source(dome)
        cr.paint()
        # The crown catches the light, so the dome reads as round, not flat.
        sheen = cairo.RadialGradient(
            cx - rx * 0.20, top + (up_apex - top) * 0.15, 0.0,
            cx - rx * 0.10, top, max(rx, 1.0) * 1.00)
        sheen.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.12)
        sheen.add_color_stop_rgba(0.55, 1.0, 1.0, 1.0, 0.05)
        sheen.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(sheen)
        cr.paint()
        # A mint rim on the crown: the hood's edge catches the light. At
        # rest the hood is a sliver, so the rim fades out instead of turning
        # the sliver into a pale band above the iris.
        hood = min(1.0, max(0.0, 1.0 - upper_r / max(1.0, ry)) / 0.38)
        cr.set_source_rgba(*palette.lid_edge, 0.26 * hood)
        cr.set_line_width(max(1.0, ry * 0.030))
        cr.new_sub_path()
        cr.move_to(cx - rx, cy)
        self._lid_arc(cr, cx, cy, rx * 0.985, ry * 0.985,
                      math.pi, math.tau)
        cr.stroke()
        cr.restore()

        # -- the lower lid ---------------------------------------------- #
        # While the eye is only half closed the lower lid is a thin, bright
        # rim; as the lids meet it becomes the same dark dome as the upper
        # one. That is what keeps a half-closed eye bright and sleepy instead
        # of banded with a heavy lower lid.
        close = _smoothstep(min(1.0, max(0.0, (lid.lower - 0.12) / 0.40)))
        bright = mix(palette.sclera_hi, palette.sclera_lo, 0.55)
        low_tint = mix(bright, palette.lid_lo, close)
        low_edge = mix(palette.iris_rim, palette.lid_hi, close)
        if not rest_only:
            bottom = cy + ry * 1.02
            lower = cairo.LinearGradient(
                cx, min(cy + lower_r, bottom - 1.0), cx, bottom)
            lower.add_color_stop_rgb(0.00, *low_edge)
            lower.add_color_stop_rgb(0.12, *mix(low_edge, low_tint, 0.72))
            lower.add_color_stop_rgb(0.42, *low_tint)
            lower.add_color_stop_rgb(1.00, *shade(low_tint, 0.90))
            cr.new_sub_path()
            cr.move_to(cx + rx, cy)
            self._lid_arc(cr, cx, cy, rx, lower_r, 0.0, math.pi)
            self._lid_arc(cr, cx, cy, rx, ry, math.pi, 0.0, negative=True)
            cr.close_path()
            cr.save()
            cr.clip()
            cr.set_source(lower)
            cr.paint()
            cr.restore()

        # -- the shadow the lid throws on the eyeball ------------------- #
        depth = max(1.5, ry * 0.16)
        cast = cairo.LinearGradient(cx, up_apex, cx, up_apex + depth)
        cast.add_color_stop_rgba(0.00, *palette.outline, 0.22)
        cast.add_color_stop_rgba(0.20, *palette.outline, 0.12)
        cast.add_color_stop_rgba(0.55, *palette.outline, 0.06)
        cast.add_color_stop_rgba(1.00, *palette.outline, 0.0)
        cr.set_source(cast)
        self._aperture_path(cr, shape, lid)
        cr.fill()

        if not rest_only:
            low_depth = max(1.0, ry * 0.12)
            low_cast = cairo.LinearGradient(cx, cy + lower_r - low_depth,
                                            cx, cy + lower_r)
            low_cast.add_color_stop_rgba(0.0, *palette.outline, 0.0)
            low_cast.add_color_stop_rgba(1.0, *palette.outline,
                                         0.02 + 0.12 * close)
            cr.set_source(low_cast)
            self._aperture_path(cr, shape, lid)
            cr.fill()

        # -- the lit margin, and the seam it becomes when shut ---------- #
        cr.save()
        _ellipse_path(cr, cx, cy, max(0.5, rx - 0.5), max(0.5, ry - 0.5))
        cr.clip()
        if shut > 0.02:
            # The seam sits low in the eye and bows like a smile, so a shut
            # eye reads as content rather than as a ball with a line on it.
            base = cy + ry * 0.100 * shut
            sag = ry * 0.170 * shut
            # A soft halo, then a dark upper lip, then the lens of light
            # itself and its bloom: the seam is thick in the middle and
            # thins before the canthi, so it reads as two lids pressed
            # together instead of a line across a ball.
            self._fold_shade(cr, cx, rx, 0.42 * shut, palette.lid_edge)
            cr.set_line_width(max(3.0, ry * 0.150))
            self._seam_path(cr, cx, base, rx, sag)
            cr.stroke()
            # The upper lip: a dark line along the top of the seam, so the
            # light reads as a lens between two lids.
            self._fold_shade(cr, cx, rx, 0.52 * shut, palette.outline)
            cr.set_line_width(max(1.4, ry * 0.055))
            self._seam_path(cr, cx, base - ry * 0.012 * shut, rx, sag * 0.90)
            cr.stroke()
            self._seam_crescent(cr, cx, base, rx, ry, sag, shut)
            bloom = cairo.RadialGradient(cx, base + sag * 1.2, 0.0,
                                         cx, base + sag * 1.2, rx * 0.72)
            bloom.add_color_stop_rgba(0.0, *palette.iris_hi, 0.13 * shut)
            bloom.add_color_stop_rgba(0.55, *palette.iris_hi, 0.05 * shut)
            bloom.add_color_stop_rgba(1.0, *palette.iris_hi, 0.0)
            cr.set_source(bloom)
            cr.paint()
            if fine and shut > 0.4:
                # The fold above a closed eye, so it is not a blank egg.
                self._fold_shade(cr, cx, rx, 0.15 * shut, palette.lid_hi)
                cr.set_line_width(max(2.0, ry * 0.085))
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.new_sub_path()
                cr.move_to(cx - rx * 0.86, cy - ry * 0.33)
                cr.curve_to(cx - rx * 0.42, cy - ry * 0.46,
                            cx + rx * 0.42, cy - ry * 0.46,
                            cx + rx * 0.86, cy - ry * 0.33)
                cr.stroke()
                cr.set_line_cap(cairo.LINE_CAP_BUTT)
        elif not rest_only:
            # The lash: the lid's own edge, a soft dark line. A hair of light
            # sits just above it, on the lid's lower lip. At rest there is no
            # lid, so there is no line either; the eye is a clean circle.
            self._fold_shade(cr, cx, rx, 0.45,
                             mix(palette.lid_lo, palette.outline, 0.30))
            cr.set_line_width(max(1.2, ry * 0.042))
            cr.new_sub_path()
            cr.move_to(cx - rx, cy)
            self._lid_arc(cr, cx, cy, rx, upper_r, math.pi, math.tau)
            cr.stroke()

            self._fold_shade(cr, cx, rx, 0.30, palette.lid_edge)
            cr.set_line_width(max(1.0, ry * 0.016))
            cr.new_sub_path()
            cr.move_to(cx - rx, cy)
            self._lid_arc(cr, cx, cy, rx, max(0.1, upper_r - ry * 0.035),
                          math.pi, math.tau)
            cr.stroke()

            if not rest_only and lower_r < ry - 0.5:
                self._fold_shade(cr, cx, rx, 0.02 + 0.30 * close,
                                 mix(palette.lid_edge, palette.outline,
                                     0.20 + 0.50 * close))
                cr.set_line_width(max(1.0, ry * 0.022))
                cr.new_sub_path()
                cr.move_to(cx + rx, cy)
                self._lid_arc(cr, cx, cy, rx, lower_r, 0.0, math.pi)
                cr.stroke()
        cr.restore()
        cr.restore()

    def _breath_step(self, pupil: float) -> int:
        """Quantise a breathing pupil to one of the cached sprites."""
        base = self.config.pupil
        span = max(1e-6, base * self.BREATH_DEPTH)
        step = int(round((pupil - base) / span * self.BREATH_STEPS))
        return min(max(step, 0), self.BREATH_STEPS)

    def _breath_ratio(self, step: int) -> float:
        span = self.config.pupil * self.BREATH_DEPTH
        return self.config.pupil + span * (step / self.BREATH_STEPS)

    def _iris_at(self, step: int) -> cairo.ImageSurface:
        """The iris with the breath's pupil; step 0 is the resting sprite."""
        if step == 0:
            return self._iris_open
        sprite = self._iris_breath.get(step)
        if sprite is None:
            sprite = self._build_iris(self._iris_radius,
                                      int(self._iris_size),
                                      pupil=self._breath_ratio(step))
            self._iris_breath[step] = sprite
        return sprite

    def _lit_iris(self, step: int) -> cairo.ImageSurface:
        """The same iris with its body lit, blended in by the glow's alpha."""
        sprite = self._iris_lit.get(step)
        if sprite is None:
            sprite = self._build_iris(self._iris_radius,
                                      int(self._iris_size),
                                      pupil=self._breath_ratio(step),
                                      brighten=1.0)
            self._iris_lit[step] = sprite
        return sprite

    def _iris_detail(self, iris_r: float) -> bool:
        """Keep tiny eyes clean: fibres and crypts are noise under ~16 px."""
        return iris_r >= self.IRIS_DETAIL_MIN

    def _build_iris(self, iris_r: float, size: int,
                    with_pupil: bool = True,
                    pupil: float | None = None,
                    brighten: float = 0.0) -> cairo.ImageSurface:
        palette = self.palette
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surface)
        cx = cy = size / 2.0
        detailed = self._iris_detail(iris_r)

        # 1. The body: a luminous ring just outside the pupil, falling to a
        #    dark limbal edge. The bright ring is the emerald read: a jewel
        #    around the pupil, not a flat green disc.
        body = cairo.RadialGradient(cx - iris_r * 0.18, cy - iris_r * 0.22,
                                    iris_r * 0.04, cx, cy, iris_r * 1.01)
        # The bloom's lit iris lifts the body towards its own light while
        # leaving the limbus dark, so the eye gains contrast instead of
        # turning milky (R5).
        def lit(colour):
            # Toward the iris's own bright emerald, not toward white: the
            # bloom should make the eye luminous, not pale (R5).
            return mix(colour, palette.iris_hi, 0.70 * brighten)

        body.add_color_stop_rgb(0.00, *lit(palette.iris_base))
        body.add_color_stop_rgb(0.50, *lit(palette.iris_base))
        body.add_color_stop_rgb(0.68, *lit(mix(palette.iris_base,
                                               palette.iris_hi, 0.30)))
        body.add_color_stop_rgb(0.84, *mix(lit(mix(palette.iris_base,
                                                   palette.iris_hi, 0.46)),
                                           palette.iris_rim,
                                           0.30 * brighten))
        body.add_color_stop_rgb(0.95, *shade(palette.iris_base, 0.92))
        body.add_color_stop_rgb(1.00, *palette.iris_lo)
        cr.set_source(body)
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.fill()

        cr.save()
        cr.arc(cx, cy, iris_r, 0.0, math.tau)
        cr.clip()

        if detailed:
            self._iris_fibres(cr, cx, cy, iris_r)

            # The collarette: the ring where the iris changes texture, lit
            # just outside the pupil.
            cr.set_source_rgba(*mix(palette.iris_base, palette.iris_hi, 0.55),
                               0.10)
            cr.set_line_width(max(1.0, iris_r * 0.034))
            cr.arc(cx, cy, iris_r * 0.70, 0.0, math.tau)
            cr.stroke()

            # Crypts: a few shallow pits, never a pattern.
            rng = random.Random(0x4E454F)
            for _ in range(9):
                angle = rng.uniform(0.0, math.tau)
                radius = iris_r * rng.uniform(0.56, 0.86)
                cr.save()
                cr.translate(cx + math.cos(angle) * radius,
                             cy + math.sin(angle) * radius)
                cr.rotate(angle)
                cr.set_source_rgba(*palette.iris_lo, rng.uniform(0.05, 0.10))
                _ellipse_path(cr, 0.0, 0.0, iris_r * rng.uniform(0.016, 0.034),
                              iris_r * rng.uniform(0.045, 0.095))
                cr.fill()
                cr.restore()

            # The limbus: a thin dark rim, and light caught on its inner lip
            # along the bottom, where the eye's own glow spills back in.
            cr.set_source_rgba(*palette.iris_lo, 0.28)
            cr.set_line_width(max(1.0, iris_r * 0.030))
            cr.arc(cx, cy, iris_r * 0.975, 0.0, math.tau)
            cr.stroke()
            cr.set_source_rgba(*palette.iris_rim, 0.14)
            cr.set_line_width(max(1.0, iris_r * 0.022))
            cr.arc(cx, cy, iris_r * 0.905, math.pi * 0.16, math.pi * 0.84)
            cr.stroke()

        # The lower iris catches the light that bounces off the lower lid:
        # a broad emerald crescent, the creature's warmest glow.
        bounce_light = lit(mix(palette.iris_base, palette.iris_hi, 0.50))
        bounce = cairo.RadialGradient(cx, cy + iris_r * 0.62, iris_r * 0.05,
                                      cx, cy + iris_r * 0.55, iris_r * 0.98)
        bounce.add_color_stop_rgba(0.0, *bounce_light, 0.30)
        bounce.add_color_stop_rgba(0.52, *bounce_light, 0.16)
        bounce.add_color_stop_rgba(1.0, *bounce_light, 0.0)
        cr.set_source(bounce)
        cr.paint()

        # The iris is a sphere too: light from the upper left, shadow on the
        # lower right, which is what keeps it from reading as a flat disc.
        volume = cairo.LinearGradient(cx, cy + iris_r, cx, cy - iris_r)
        volume.add_color_stop_rgba(0.0, *palette.outline, 0.0)
        volume.add_color_stop_rgba(0.55, *palette.outline, 0.0)
        volume.add_color_stop_rgba(1.0, *palette.outline, 0.06)
        cr.set_source(volume)
        cr.paint()
        cr.set_source_rgba(*palette.iris_rim, 0.05)
        cr.paint()

        if with_pupil:
            self._paint_pupil(
                cr, cx, cy, iris_r,
                self.config.pupil if pupil is None else pupil)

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
        a point at the limbus, which reads as texture instead of spokes. They
        are deliberately faint: the creature is glossy, not furry.
        """
        palette = self.palette
        rng = random.Random(0x4E454F)
        for _ in range(120):
            angle = rng.uniform(0.0, math.tau)
            start = iris_r * rng.uniform(0.58, 0.72)
            end = iris_r * rng.uniform(0.86, 1.0)
            if end - start < iris_r * 0.10:
                end = start + iris_r * 0.10
            spread = rng.uniform(0.010, 0.038)
            tip = spread * rng.uniform(0.18, 0.50)
            bend = rng.uniform(-0.10, 0.10)
            light = rng.random() < 0.52
            colour = palette.iris_hi if light else palette.iris_lo
            alpha = (rng.uniform(0.02, 0.06) if light
                     else rng.uniform(0.02, 0.055))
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
        ring = cairo.RadialGradient(cx, cy, pupil_r * 0.96,
                                    cx, cy, pupil_r * 1.12)
        ring.add_color_stop_rgba(0.0, *palette.iris_lo, 0.26)
        ring.add_color_stop_rgba(1.0, *palette.iris_lo, 0.0)
        cr.set_source(ring)
        cr.arc(cx, cy, pupil_r * 1.12, 0.0, math.tau)
        cr.fill()

        pupil = cairo.RadialGradient(cx - pupil_r * 0.20, cy - pupil_r * 0.25,
                                     0.0, cx, cy, pupil_r)
        pupil.add_color_stop_rgba(0.0, *mix(palette.pupil,
                                           palette.iris_lo, 0.10), 1.0)
        pupil.add_color_stop_rgba(0.80, *palette.pupil, 1.0)
        pupil.add_color_stop_rgba(0.97, *palette.pupil, 0.99)
        pupil.add_color_stop_rgba(1.0, *palette.pupil, 0.94)
        cr.set_source(pupil)
        cr.arc(cx, cy, pupil_r, 0.0, math.tau)
        cr.fill()

        if self._iris_detail(iris_r):
            # A thin inner light on the pupil's lower edge: the iris is lit
            # from behind, and the pupil is a well, not a hole.
            cr.set_source_rgba(*palette.iris_hi, 0.18)
            cr.set_line_width(max(0.8, iris_r * 0.014))
            cr.arc(cx, cy, pupil_r * 1.012, math.pi * 0.08, math.pi * 0.92)
            cr.stroke()
            # A soft green floor reflection low in the pupil.
            floor = cairo.RadialGradient(
                cx + pupil_r * 0.06, cy + pupil_r * 0.58, 0.0,
                cx + pupil_r * 0.06, cy + pupil_r * 0.58, pupil_r * 0.55)
            floor.add_color_stop_rgba(0.0, *palette.iris_lo, 0.08)
            floor.add_color_stop_rgba(1.0, *palette.iris_lo, 0.0)
            cr.set_source(floor)
            cr.arc(cx, cy, pupil_r, 0.0, math.tau)
            cr.fill()

    def _paint_glints(self, cr: cairo.Context, cx: float, cy: float,
                      iris_r: float) -> None:
        """Two reflections, soft rather than stamped."""
        cr.save()
        cr.translate(cx - iris_r * 0.30, cy - iris_r * 0.34)
        cr.rotate(0.0)
        halo = cairo.RadialGradient(0.0, 0.0, 0.0, 0.0, 0.0, iris_r * 0.32)
        halo.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.11)
        halo.add_color_stop_rgba(0.55, 1.0, 1.0, 1.0, 0.05)
        halo.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(halo)
        cr.arc(0.0, 0.0, iris_r * 0.32, 0.0, math.tau)
        cr.fill()

        glow = cairo.RadialGradient(0.0, 0.0, 0.0, 0.0, 0.0, iris_r * 0.30)
        glow.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 1.0)
        glow.add_color_stop_rgba(0.72, 1.0, 1.0, 1.0, 1.0)
        glow.add_color_stop_rgba(0.88, 1.0, 1.0, 1.0, 0.92)
        glow.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(glow)
        _ellipse_path(cr, 0.0, 0.0, iris_r * 0.178, iris_r * 0.178)
        cr.fill()
        cr.restore()

        # A small four-point sparkle at four o'clock: a second, tiny light
        # that makes the eye feel wet and alive.
        sx = cx + iris_r * 0.34
        sy = cy + iris_r * 0.30
        if self._iris_detail(iris_r):
            arm = iris_r * 0.085
            thin = max(0.7, iris_r * 0.012)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.45)
            cr.set_line_width(thin)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(sx - arm, sy)
            cr.line_to(sx + arm, sy)
            cr.move_to(sx, sy - arm)
            cr.line_to(sx, sy + arm)
            cr.stroke()
            cr.set_line_cap(cairo.LINE_CAP_BUTT)
        second = cairo.RadialGradient(sx, sy, 0.0, sx, sy, iris_r * 0.10)
        second.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.60)
        second.add_color_stop_rgba(0.55, 1.0, 1.0, 1.0, 0.26)
        second.add_color_stop_rgba(1.0, 1.0, 1.0, 1.0, 0.0)
        cr.set_source(second)
        cr.arc(sx, sy, iris_r * 0.10, 0.0, math.tau)
        cr.fill()
