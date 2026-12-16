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

    def __init__(self, config: Config, palette: Palette, cursor: HyprCursor,
                 tracker: WindowTracker, demo: bool = False) -> None:
        self.config = config
        self.palette = palette
        self.cursor = cursor
        self.tracker = tracker
        self.demo = demo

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
        self.sleeping = False
        self._saccade_until = 0.0
        self._last_targets: list[tuple[float, float]] = []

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
        self._wander_until = 0.0
        self._wander_dir = (0.0, 0.0)

    # -- geometry ---------------------------------------------------------- #

    def _max_eye(self) -> float:
        """Eye height cap. Zero means: no mode caps it, only max_eye."""
        if self.config.max_eye > 0:
            return float(self.config.max_eye)
        mode = getattr(self.config, "mode", "overlay")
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
            pupil=self.config.pupil * self.pupil_scale,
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
        poses = []
        for index, openness in enumerate(self.openness_eyes):
            blink = 1.0 - openness
            # The upper lid does most of the work, as a real blink does; the
            # lower one only follows late. A doze and a squint close both.
            upper = min(1.0, blink ** 0.80 + 1.00 * droop + 0.58 * squint)
            lower = min(1.0, blink ** 2.40 + 0.70 * droop + 0.34 * squint)
            # A squint slopes inwards, towards the nose, like a sly smile.
            tilt = (0.10 if index == 0 else -0.10) * squint
            poses.append(Lid(upper, lower, tilt))
        return poses[0], poses[1]

    def squint(self) -> None:
        """C4: a short squint; only when interactive clicks can reach us."""
        if self.config.reactive and not self.config.reduced_motion:
            self.squint_level = 1.0

    # -- state ------------------------------------------------------------- #

    def _origin(self) -> tuple[float, float]:
        if self.tracker.rect:
            return self.tracker.rect[0], self.tracker.rect[1]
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
        return (self._blink_start >= 0.0 or self.openness < 0.995
                or self.lid > 0.01 or self.squint_level > 0.01
                or self.pupil_scale < 0.99)

    @property
    def idle(self) -> float:
        return time.monotonic() - self._last_move

    @property
    def drifting(self) -> bool:
        """True when the eyes wander on their own, with no pointer to follow.

        A drift is slow, so 30 Hz is indistinguishable from 60 Hz here and
        costs half: this keeps an idle overlay near the N1 budget.
        """
        return (self.config.wander and not self.sleeping
                and self.idle > self.IDLE_AFTER)

    def _gaze(self, cx: float, cy: float, ry: float) -> tuple[float, float]:
        if self._pointer is None:
            return 0.0, 0.0
        origin_x, origin_y = self._origin()
        dx = self._pointer[0] - (origin_x + cx)
        dy = self._pointer[1] - (origin_y + cy)
        distance = math.hypot(dx, dy)
        if distance < 0.5:
            return 0.0, 0.0
        reach = gaze_reach(ry) * distance / (distance + 160.0)
        return dx / distance * reach, dy / distance * reach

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
                  self.lid, self.pupil_scale, self.squint_level)
        self._update_blink(now)
        self._update_mood(now, dt)
        self.squint_level *= math.exp(-dt * 9.0)
        if self.squint_level < 0.01:
            self.squint_level = 0.0

        eyes = self.shapes()
        idle = now - self._last_move > self.IDLE_AFTER
        targets = []
        if self.config.wander and idle and not self.sleeping:
            if now >= self._wander_until:
                angle = random.uniform(0.0, math.tau)
                reach = random.uniform(0.35, 0.95)
                self._wander_dir = (math.cos(angle) * reach, math.sin(angle) * reach)
                self._wander_until = now + random.uniform(1.2, 3.5)
            for shape in eyes:
                limit = gaze_reach(shape.ry)
                targets.append((self._wander_dir[0] * limit,
                                self._wander_dir[1] * limit))
        else:
            targets = [self._gaze(shape.cx, shape.cy, shape.ry) for shape in eyes]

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
            (self.openness, self.lid, self.pupil_scale, self.squint_level),
            (before[0], before[3], before[4], before[5]),
        ):
            if abs(current - previous) > 0.002:
                moved = True
        return moved

    def _update_mood(self, now: float, dt: float) -> None:
        """Doze off after sleep_after seconds of stillness, wake up quickly."""
        self.sleeping = (
            self.config.sleep_after > 0
            and now - self._last_move > self.config.sleep_after
        )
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
