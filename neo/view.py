"""EyesView: state, gaze, blinking and the frame tick."""

from __future__ import annotations

import math
import random
import time

from .config import Config
from .expression import Expression, Lid
from .geometry import EyeShape, eye_shapes, gaze_reach
from .hyprland import HyprCursor, WindowTracker
from .palette import Palette
from .render import RenderMixin
from .util import _smoothstep


class EyesView(RenderMixin):
    """Holds the gaze state and paints the eyes."""

    LOOK_EASE = 16.0      # 1/s
    BLINK_CLOSE = 0.075   # s, the middle of the range used per blink
    BLINK_OPEN = 0.130    # s, reopening is slower than closing
    BLINK_LAG = 0.012     # s, the right eye trails the left by a hair
    IDLE_AFTER = 2.5      # s before wandering / slow polling
    SLEEP_LID = 0.75      # lid droop while dozing
    SLEEP_PUPIL = 0.72    # pupil scale while dozing
    WAKE_RATE = 14.0      # 1/s, opening again is quick (C3: under 200 ms)
    DOZE_RATE = 1.2       # 1/s, falling asleep is slow
    SACCADE_TIME = 0.12   # s, a big target jump snaps instead of sweeping (B4)
    SCENE_EYE = 0.48      # window mode: eye height as a fraction of the window
    BREATH_DEPTH = 0.05   # pupil swell at the top of a breath, of its radius
    BREATH_TIME = 2.2     # s, one slow in-and-out breath
    BREATH_LEVELS = 12    # drawn steps across a breath: frames only on change
    GLOW_LEVELS = 24      # drawn steps across the bloom, for the same reason
    GLOW_RISE = 9.0       # 1/s, the bloom comes up quickly
    GLOW_FALL = 1.7       # 1/s, and leaves slowly, like an afterimage
    GLOW_HOLD = 0.22      # s the bloom stays at full before it decays
    BREATH_BLOOM = 0.18   # how much of the bloom a breath carries
    PRIVACY_CLOSE = 28.0  # 1/s, forced shut: quick, like a flinch
    PRIVACY_OPEN = 11.0   # 1/s, reopening after the shield clears
    PRIVACY_HOLD = 0.35   # s to stay shut after leaving a sensitive window
    FOCUS_GLANCE = 0.9    # s to glance at a newly focused window's title bar

    def __init__(self, config: Config, palette: Palette, cursor: HyprCursor,
                 tracker: WindowTracker, demo: bool = False) -> None:
        self.config = config
        self.palette = palette
        self.cursor = cursor
        self.tracker = tracker
        self.demo = demo
        # The toolkit's effective presentation mode ("window" when the
        # platform has no layer-shell, even if config.mode asks for overlay
        # or fullscreen).  Left as None for standalone previews, which use
        # config.mode directly.
        self.mode: str | None = None

        self.width = 360
        self.height = 170
        # In fullscreen the surface is only as large as the eyes (N7), so the
        # geometry is designed on the whole output and then offset into it.
        self.design: tuple[float, float] | None = None
        self.origin = (0.0, 0.0)
        self.look = [(0.0, 0.0), (0.0, 0.0)]
        self.openness = 1.0
        # Blinking is per eye, with the right one trailing by a few ms.
        self.openness_eyes = [1.0, 1.0]
        self.lid = 0.0
        self.tilt = 0.0
        self.pupil_scale = 1.0
        self.squint_level = 0.0
        # Life: a slow breath now and then, and a short bloom when it wakes or
        # is clicked. Both rest at zero, so a still creature costs no frames.
        self.breath = 0.0
        self.glow = 0.0
        self._glow_value = 0.0
        self.sleeping = False
        self._saccade_until = 0.0
        self._last_targets: list[tuple[float, float]] = []

        # Smart gaze and privacy shield (fed by neo.attention).  The preview
        # leaves these at rest, so it keeps the pointer-only stand-in.
        self.focus_target: tuple[float, float] | None = None
        self.bar_rects: list[tuple[float, float, float, float]] = []
        self.forced_closed = False
        self.privacy = 0.0
        self.privacy_reason = ""
        self._privacy_hold_until = 0.0
        self._focus_glance_until = 0.0
        self._focus_glance_point: tuple[float, float] | None = None
        self._focus_glance_pointer: tuple[float, float] | None = None
        self._glance_point: tuple[float, float] | None = None
        self._smart_turn = 0

        self._pointer: tuple[float, float] | None = None
        self._last_move = time.monotonic()
        self._last_poll = 0.0

        self._cache_key: tuple | None = None
        self._backdrop: cairo.ImageSurface | None = None
        self._backdrop_box = (0, 0, 1, 1)
        self._lid_rest: cairo.ImageSurface | None = None
        self._lid_box = (0, 0, 1, 1)
        self._scene: cairo.ImageSurface | None = None
        self._iris_open: cairo.ImageSurface | None = None
        self._iris_bare: cairo.ImageSurface | None = None
        self._iris_size = 0.0
        self._iris_radius = 1.0
        self.frames = 0
        self.draw_ms = 0.0

        now = time.monotonic()
        self._blink_start = -1.0
        self._blink_close = self.BLINK_CLOSE
        self._blink_open = self.BLINK_OPEN
        self._next_blink = now + random.uniform(2.0, 5.0)
        self._next_breath = now + random.uniform(3.0, 7.0)
        self._breath_start = -1.0
        self._glow_hold_until = 0.0
        self._wander_until = 0.0
        self._wander_dir = (0.0, 0.0)
        self._glancing = False

    # -- geometry ---------------------------------------------------------- #

    def active_mode(self) -> str:
        """The presentation mode the renderer and geometry must follow."""
        return self.mode or getattr(self.config, "mode", "overlay")

    def _max_eye(self) -> float:
        """Eye height cap. Zero means: no mode caps it, only max_eye."""
        if self.config.max_eye > 0:
            return float(self.config.max_eye)
        mode = self.active_mode()
        if mode == "fullscreen":
            return self.height * 0.28
        if mode == "window":
            # The creature sits in a stage, not edge to edge: 44 % of the
            # window height leaves room for the glow, dust and ground.
            return self.height * self.SCENE_EYE
        return 0.0

    def fit_to_area(self, width: float, height: float) -> tuple[int, int]:
        """Lay the eyes out on a full output and return the surface to use.

        The geometry is designed on the whole output, then the surface is cut
        down to the eyes themselves: a 1536x864 output needs a 798x296
        surface, which composites five times faster (N5, N7).
        """
        self.design = (float(width), float(height))
        self.width, self.height = self.design
        shapes = self.shapes()
        pad = 10.0 + shapes[0].ry * 0.14
        left = min(shape.bounds()[0] for shape in shapes) - pad
        top = min(shape.bounds()[1] for shape in shapes) - pad
        right = max(shape.bounds()[2] for shape in shapes) + pad
        bottom = max(shape.bounds()[3] for shape in shapes) + pad
        x0 = max(0, int(math.floor(left)))
        y0 = max(0, int(math.floor(top)))
        self.origin = (float(x0), float(y0))
        return (max(1, int(math.ceil(right)) - x0),
                max(1, int(math.ceil(bottom)) - y0))

    def clear_design(self) -> None:
        self.design = None
        self.origin = (0.0, 0.0)

    def shapes(self) -> tuple[EyeShape, EyeShape]:
        config = self.config
        return eye_shapes(
            self.width, self.height,
            eye_ratio=config.eye_ratio,
            spread=config.spread,
            max_eye=self._max_eye(),
        )

    def expression(self) -> Expression:
        return Expression(
            pupil=self.config.pupil * self.pupil_scale
            * (1.0 + self.BREATH_DEPTH * self.breath),
            tilt=self.tilt,
        )

    def lids(self) -> tuple[Lid, Lid]:
        """One pose per eye: blink, drowsiness and squint share this model.

        They stay distinct by weighting: a blink moves both lids, a squint
        narrows both and slopes them inwards, and drowsiness drops the upper
        lid far more than the lower one, which is what a sleepy eye looks
        like.
        """
        droop = min(max(self.lid, 0.0), 0.9)
        squint = min(max(self.squint_level, 0.0), 1.0)
        forced = min(max(self.privacy, 0.0), 1.0)
        poses = []
        for index, openness in enumerate(self.openness_eyes):
            blink = 1.0 - openness
            # The upper lid does most of the work, as a real blink does; the
            # lower one only follows late. A doze and a squint close both;
            # the privacy shield adds the same amount to both lids, so at 1
            # they meet exactly and nothing of the iris can show.
            upper = min(1.0, blink ** 0.80 + 1.00 * droop
                        + 0.58 * squint + forced)
            lower = min(1.0, blink ** 2.40 + 0.70 * droop
                        + 0.34 * squint + forced)
            # A squint slopes inwards, towards the nose, like a sly smile.
            tilt = (0.10 if index == 0 else -0.10) * squint * (1.0 - forced)
            poses.append(Lid(upper, lower, tilt))
        return poses[0], poses[1]

    def squint(self) -> None:
        """C4: a short squint; only when interactive clicks can reach us."""
        if (self.config.reactive and not self.config.reduced_motion
                and not self.forced_closed and self.privacy <= 0.0):
            self.squint_level = 1.0
            self.spark()

    def spark(self, now: float | None = None) -> None:
        """Light up for a moment: waking, or being clicked (R5)."""
        if self.config.reduced_motion:
            return
        moment = time.monotonic() if now is None else now
        self._glow_hold_until = max(self._glow_hold_until,
                                    moment + self.GLOW_HOLD)

    # -- state ------------------------------------------------------------- #

    def _origin(self) -> tuple[float, float]:
        """Global coordinate of the design origin (0,0) for gaze math.

        The surface rectangle is global, but in fullscreen the design is the
        whole output and the surface is a cut centred on it, drawn translated
        by ``-self.origin``; subtract that cut offset so shape coordinates
        (which stay in the design space) land at their real desktop point.
        """
        if self.tracker.rect:
            return (self.tracker.rect[0] - self.origin[0],
                    self.tracker.rect[1] - self.origin[1])
        return 0.0, 0.0

    @property
    def pointer(self) -> tuple[float, float] | None:
        return self._pointer

    @property
    def blinking(self) -> bool:
        return self._blink_start >= 0.0

    @property
    def slow_pose(self) -> bool:
        """True while only eyelids move. Such frames need far fewer of them."""
        # A breath is deliberately not a slow pose: while the pointer moves
        # the gaze must keep its full rate, and a breath is already drawn in
        # a handful of steps, so it needs no throttle of its own (R5).
        return (self._blink_start >= 0.0 or self.openness < 0.995
                or self.lid > 0.01 or self.squint_level > 0.01
                or self.pupil_scale < 0.99 or self.privacy > 0.0)

    @property
    def idle(self) -> float:
        return time.monotonic() - self._last_move

    @property
    def drifting(self) -> bool:
        """True while the eyes look around on their own, no pointer to follow.

        A glance is slow, so 30 Hz is indistinguishable from 60 Hz here and
        costs half: this keeps an idle overlay near the N1 budget.
        """
        return (self.config.wander and not self.sleeping
                and not self.forced_closed and self.privacy <= 0.0
                and self.idle > self.IDLE_AFTER)

    def _gaze_to(self, point: tuple[float, float] | None,
                 cx: float, cy: float, ry: float) -> tuple[float, float]:
        if point is None:
            return 0.0, 0.0
        origin_x, origin_y = self._origin()
        dx = point[0] - (origin_x + cx)
        dy = point[1] - (origin_y + cy)
        distance = math.hypot(dx, dy)
        if distance < 0.5:
            return 0.0, 0.0
        reach = gaze_reach(ry) * distance / (distance + 160.0)
        return dx / distance * reach, dy / distance * reach

    def _gaze(self, cx: float, cy: float, ry: float) -> tuple[float, float]:
        return self._gaze_to(self._pointer, cx, cy, ry)

    def _bar_target(self) -> tuple[float, float] | None:
        """The point on the bar closest to the eyes, on their own output."""
        if not self.bar_rects:
            return None
        origin_x, origin_y = self._origin()
        eye_x = origin_x + self.width / 2.0
        eye_y = origin_y + self.height / 2.0
        spanning = [rect for rect in self.bar_rects
                    if rect[0] <= eye_x <= rect[0] + rect[2]]
        pool = spanning or self.bar_rects
        rect = min(
            pool,
            key=lambda item: math.hypot(
                item[0] + item[2] / 2.0 - eye_x,
                item[1] + item[3] / 2.0 - eye_y,
            ),
        )
        x = min(max(eye_x, rect[0]), rect[0] + rect[2])
        return x, rect[1] + rect[3] / 2.0

    def _smart_targets(self) -> list[tuple[str, tuple[float, float]]]:
        targets: list[tuple[str, tuple[float, float]]] = []
        if self.config.follow_window and self.focus_target is not None:
            targets.append(("window", self.focus_target))
        if self.config.follow_bar:
            bar = self._bar_target()
            if bar is not None:
                targets.append(("bar", bar))
        return targets

    def set_privacy(self, closed: bool, reason: str,
                    now: float) -> None:
        """Force the eyes shut (or release them) for the privacy shield."""
        reason = reason or ""
        if closed:
            self.privacy_reason = reason
            self._privacy_hold_until = 0.0
            if not self.forced_closed:
                self.forced_closed = True
                self._blink_start = -1.0
                self.openness_eyes = [1.0, 1.0]
                self.openness = 1.0
                self.squint_level = 0.0
                self._glance_point = None
                self._wander_until = 0.0
                self._wander_dir = (0.0, 0.0)
                self._glancing = False
                self._focus_glance_until = 0.0
        else:
            if self.forced_closed:
                self.forced_closed = False
                self._privacy_hold_until = now + self.PRIVACY_HOLD
                self._last_move = max(self._last_move, now)
                self._next_blink = max(self._next_blink, now + 2.0)
            self.privacy_reason = ""

    def notify_focus_changed(self, now: float,
                             point: tuple[float, float] | None) -> None:
        """Glance at a newly focused window's title bar for a moment."""
        if (point is None or self.forced_closed or self.privacy > 0.0
                or now < self._privacy_hold_until):
            return
        self._focus_glance_point = point
        self._focus_glance_until = now + self.FOCUS_GLANCE
        self._focus_glance_pointer = self._pointer
        self._saccade_until = now + self.SACCADE_TIME
        self._wander_until = 0.0
        self._wander_dir = (0.0, 0.0)
        self._glancing = False
        self._glance_point = None

    @staticmethod
    def _openness_at(elapsed: float, close: float,
                     reopen: float) -> float | None:
        """Lid openness at ``elapsed`` into a blink; None once it has ended."""
        if elapsed < 0.0:
            return 1.0
        if elapsed < close:
            return 1.0 - _smoothstep(elapsed / close)
        if elapsed < close + reopen:
            return _smoothstep((elapsed - close) / reopen)
        return None

    def _update_blink(self, now: float) -> float:
        privacy_held = (self.forced_closed or self.privacy > 0.0
                        or now < self._privacy_hold_until)
        if privacy_held:
            self.openness_eyes = [1.0, 1.0]
            self.openness = 1.0
            self._blink_start = -1.0
            self._next_blink = max(self._next_blink, now + 1.5)
            return self.openness
        if not self.config.blink or self.config.reduced_motion:
            self.openness_eyes = [1.0, 1.0]
            self.openness = 1.0
            return self.openness
        if self.sleeping and self._blink_start < 0.0:
            # A dozing eye holds still; this is also the idle floor for N1.
            self.openness_eyes = [1.0, 1.0]
            self.openness = 1.0
            self._next_blink = max(self._next_blink, now + 1.5)
            return self.openness
        if self._blink_start < 0.0:
            if now < self._next_blink:
                return self.openness
            self._blink_start = now
            # Every blink gets its own speed, within a narrow band.
            self._blink_close = random.uniform(0.068, 0.088)
            self._blink_open = random.uniform(0.115, 0.160)
        elapsed = now - self._blink_start
        left = self._openness_at(elapsed, self._blink_close, self._blink_open)
        right = self._openness_at(elapsed - self.BLINK_LAG,
                                  self._blink_close, self._blink_open)
        if left is None and right is None:
            self.openness_eyes = [1.0, 1.0]
            self.openness = 1.0
            self._blink_start = -1.0
            if random.random() < 0.18:
                self._next_blink = now + 0.16      # an occasional double blink
            else:
                self._next_blink = now + random.uniform(2.5, 6.5)
            return self.openness
        self.openness_eyes = [1.0 if left is None else left,
                              1.0 if right is None else right]
        self.openness = min(self.openness_eyes)
        return self.openness

    def _poll_pointer(self, now: float) -> None:
        if self.demo:
            origin_x, origin_y = self._origin()
            self._pointer = (
                origin_x + self.width / 2 + math.cos(now * 0.9) * 620,
                origin_y + self.height / 2 + math.sin(now * 1.3) * 380,
            )
            self._last_move = now
            return
        idle = now - self._last_move > self.IDLE_AFTER
        interval = 1.0 / self.config.fps if not idle else 0.1
        if now - self._last_poll < interval:
            return
        self._last_poll = now
        position = self.cursor.pos()
        if position is None:
            return
        if self._pointer is None or (
            abs(position[0] - self._pointer[0]) > 0.5
            or abs(position[1] - self._pointer[1]) > 0.5
        ):
            self._last_move = now
        self._pointer = position

    def tick(self, now: float, dt: float) -> bool:
        """Advance the animation. Returns True when a redraw is needed."""
        self._poll_pointer(now)
        before = (self.openness, self.look[0], self.look[1],
                  self.lid, self.pupil_scale, self.squint_level,
                  self.breath, self.glow, self.privacy)
        self._update_privacy(now, dt)
        self._update_blink(now)
        self._update_mood(now, dt)
        self._update_breath(now)
        self._update_glow(now, dt)
        self.squint_level *= math.exp(-dt * 9.0)
        if self.squint_level < 0.01:
            self.squint_level = 0.0

        eyes = self.shapes()
        idle = now - self._last_move > self.IDLE_AFTER
        if self.forced_closed or self.privacy > 0.001:
            # Shut by the privacy shield: hold the gaze still and draw no
            # frames once the lids have met.
            targets = [tuple(self.look[0]), tuple(self.look[1])]
        else:
            focus_glance = (
                self.config.follow_window
                and self._focus_glance_until > now
                and self._focus_glance_point is not None
            )
            if focus_glance:
                pointer = self._pointer
                previous = self._focus_glance_pointer
                if pointer is None or previous is None:
                    moved_pointer = pointer != previous
                else:
                    moved_pointer = (abs(pointer[0] - previous[0]) > 1.0
                                     or abs(pointer[1] - previous[1]) > 1.0)
                if moved_pointer:
                    self._focus_glance_until = 0.0
                    self._focus_glance_point = None
                    self._focus_glance_pointer = None
                    focus_glance = False
            if focus_glance:
                self._wander_until = 0.0
                self._wander_dir = (0.0, 0.0)
                self._glancing = False
                self._glance_point = None
                point = self._focus_glance_point
                targets = [self._gaze_to(point, shape.cx, shape.cy, shape.ry)
                           for shape in eyes]
            elif (idle and not self.sleeping
                  and (self.config.wander or self._smart_targets())):
                targets = self._glance(eyes, now)
            else:
                # The pointer owns the gaze: drop any glance and start a
                # fresh one as soon as it falls still again.
                self._wander_until = 0.0
                self._wander_dir = (0.0, 0.0)
                self._glancing = False
                self._glance_point = None
                targets = [self._gaze(shape.cx, shape.cy, shape.ry)
                           for shape in eyes]

        # A jump bigger than a quarter of the surface is a saccade (B4).
        if len(self._last_targets) == len(targets):
            for (old_x, old_y), (new_x, new_y) in zip(self._last_targets, targets):
                if math.hypot(new_x - old_x, new_y - old_y) > self.width * 0.25:
                    self._saccade_until = now + self.SACCADE_TIME
                    break
        self._last_targets = list(targets)
        rate = 45.0 if now < self._saccade_until else self.LOOK_EASE

        ease = 1.0 - math.exp(-dt * rate)
        moved = False
        for index, target in enumerate(targets):
            old_x, old_y = self.look[index]
            new_x = old_x + (target[0] - old_x) * ease
            new_y = old_y + (target[1] - old_y) * ease
            if abs(new_x - old_x) > 0.05 or abs(new_y - old_y) > 0.05:
                moved = True
            self.look[index] = (new_x, new_y)

        for current, previous in zip(
            (self.openness, self.lid, self.pupil_scale, self.squint_level,
             self.breath, self.glow, self.privacy),
            (before[0], before[3], before[4], before[5], before[6], before[7],
             before[8]),
        ):
            if abs(current - previous) > 0.002:
                moved = True
        return moved

    def _update_privacy(self, now: float, dt: float) -> None:
        """Ease the forced closure; stay fully shut for a short release lag."""
        target = 1.0 if (self.forced_closed
                         or now < self._privacy_hold_until) else 0.0
        if target == self.privacy:
            return
        rate = self.PRIVACY_CLOSE if target > self.privacy else self.PRIVACY_OPEN
        self.privacy += (target - self.privacy) * (1.0 - math.exp(-dt * rate))
        if abs(target - self.privacy) < 0.004:
            self.privacy = target
        elif target == 1.0 and self.privacy > 0.995:
            self.privacy = 1.0
        elif target == 0.0 and self.privacy < 0.005:
            self.privacy = 0.0

    def _update_mood(self, now: float, dt: float) -> None:
        """Doze off after sleep_after seconds of stillness, wake up quickly."""
        if (self.forced_closed or self.privacy > 0.0
                or now < self._privacy_hold_until):
            # Hold the mood pose still while the shield is shut.
            return
        was_sleeping = self.sleeping
        self.sleeping = (
            self.config.sleep_after > 0
            and now - self._last_move > self.config.sleep_after
        )
        if was_sleeping and not self.sleeping:
            self.spark(now)
        target_lid = self.SLEEP_LID if self.sleeping else 0.0
        target_pupil = self.SLEEP_PUPIL if self.sleeping else 1.0
        waking = target_lid < self.lid or target_pupil > self.pupil_scale
        ease = 1.0 - math.exp(-dt * (self.WAKE_RATE if waking else self.DOZE_RATE))
        self.lid += (target_lid - self.lid) * ease
        self.pupil_scale += (target_pupil - self.pupil_scale) * ease
        if self.lid < 0.002:
            self.lid = 0.0
        if abs(self.pupil_scale - 1.0) < 0.002:
            self.pupil_scale = 1.0

    # -- life -------------------------------------------------------------- #

    def _glance(self, eyes, now: float) -> list[tuple[float, float]]:
        """Look around on its own: a glance, then the gaze settles.

        One glance is a quick look at some point held for a moment; between
        glances the eyes rest at centre, so the creature reads as curious
        rather than restless. Every revisit is a small random draw, which is
        what keeps the rhythm from looking mechanical.
        """
        if now >= self._wander_until:
            if self._glancing:
                # The look ends: settle back to centre and rest for a while.
                self._wander_dir = (0.0, 0.0)
                self._glance_point = None
                self._wander_until = now + random.uniform(2.5, 4.5)
                self._glancing = False
            else:
                smart = self._smart_targets()
                if smart:
                    _kind, point = smart[self._smart_turn % len(smart)]
                    self._smart_turn += 1
                    self._glance_point = point
                    self._wander_dir = (0.0, 0.0)
                else:
                    self._glance_point = None
                    angle = random.uniform(0.0, math.tau)
                    reach = random.uniform(0.45, 1.0)
                    self._wander_dir = (math.cos(angle) * reach,
                                        math.sin(angle) * reach)
                self._wander_until = now + random.uniform(0.8, 1.4)
                self._glancing = True
            # A glance is a saccade, not a sweep: it snaps over a few frames,
            # which is both what an eye does and what keeps the idle cheap.
            self._saccade_until = now + self.SACCADE_TIME
        if self._glance_point is not None:
            point = self._glance_point
            return [self._gaze_to(point, shape.cx, shape.cy, shape.ry)
                    for shape in eyes]
        targets = []
        for shape in eyes:
            limit = gaze_reach(shape.ry)
            targets.append((self._wander_dir[0] * limit,
                            self._wander_dir[1] * limit))
        return targets

    def _update_breath(self, now: float) -> None:
        """One slow breath every 8-15 s: the pupil swells, then relaxes.

        A breath is what makes a still creature look alive, so it is paced: a
        couple of slow seconds, then the eye is still again and draws nothing.
        A dozing creature holds its breath pose flat instead, which is what
        keeps the dozing floor at zero frames.
        """
        if (self.config.reduced_motion or self.sleeping
                or self.forced_closed or self.privacy > 0.0
                or now < self._privacy_hold_until):
            self.breath = 0.0
            self._breath_start = -1.0
            return
        if self._breath_start < 0.0:
            if now < self._next_breath:
                return
            self._breath_start = now
        phase = (now - self._breath_start) / self.BREATH_TIME
        if phase >= 1.0:
            self.breath = 0.0
            self._breath_start = -1.0
            self._next_breath = now + random.uniform(8.0, 15.0)
            return
        # The pupil sprite and the bloom are cached in a few steps, so the
        # breath is drawn in a few steps too: nothing is repainted between
        # them, which is what lets a breath cost a handful of frames.
        level = math.sin(math.pi * phase)
        self.breath = round(level * self.BREATH_LEVELS) / self.BREATH_LEVELS

    def _update_glow(self, now: float, dt: float) -> None:
        """The bloom around the eye: up quickly, a short hold, then a settle."""
        if (self.config.reduced_motion or self.forced_closed
                or self.privacy > 0.0):
            self.glow = 0.0
            self._glow_value = 0.0
            return
        target = 1.0 if now < self._glow_hold_until else 0.0
        # The bloom eases on its own continuous value; ``glow`` is only the
        # visible, stepped part of it. Quantising the eased value itself
        # would stall the decay on a rounding fixed point (R5).
        rate = self.GLOW_RISE if target > self._glow_value else self.GLOW_FALL
        self._glow_value += ((target - self._glow_value)
                             * (1.0 - math.exp(-dt * rate)))
        if target == 0.0 and self._glow_value < 1.0 / self.GLOW_LEVELS:
            self._glow_value = 0.0
        # Only a step in the bloom needs a frame; a smooth decay would draw
        # sixty frames for a change nobody can see.
        self.glow = (round(self._glow_value * self.GLOW_LEVELS)
                     / self.GLOW_LEVELS)
