"""The toolkit-independent core of the running app.

Both window backends share this: ``neo.app.App`` (GTK 4 on Linux/Wayland and
as the Windows fallback) and ``neo.qt_app.QtApp`` (Qt on Windows).  The core
owns everything that does not depend on a toolkit - the eyes view, the
control server and its commands, live config reload, and the animation/fade
step - and asks the backend for the window through a few small hooks such as
``_request_redraw``, ``_set_opacity`` and ``_window_size``.
"""

from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path

from . import APP_NAME, VERSION
from .attention import (is_own_window, make_attention, privacy_match,
                        window_title_point)
from .config import (Config, _coerce, apply_overrides, load_config,
                     preset_values, update_config_file)
from .control import (HELP, listen_control, probe_control,
                      remove_control_endpoint)
from .hyprland import make_cursor, make_window_tracker
from .palette import build_palette, omarchy_signature
from .platform import effective_mode, platform_name
from .power import PauseMonitor
from .util import _smoothstep, log
from .view import EyesView


class AppBase:
    """Settings, control channel, live reload and frame timing."""

    FADE_TIME = 0.25   # s, fade after a mode switch (E5)
    MOOD_STEP = 1.0 / 30.0   # s, lid frames (S3): 30 Hz is smooth for them

    def __init__(self, config: Config, config_path: Path, overrides: dict,
                 demo: bool = False, duration: float = 0.0) -> None:
        self.config = config
        self.config_path = config_path
        self.overrides = overrides
        self.palette = build_palette(config)
        self.cursor = self._make_cursor()
        self.tracker = self._make_window_tracker()
        self.attention = make_attention(APP_NAME)
        self._attention_serial: int | None = None
        self._privacy_kind = ""
        self.view = EyesView(config, self.palette, self.cursor, self.tracker,
                             demo)
        self.duration = duration

        self._server: socket.socket | None = None
        self._control_watch: int | None = None
        self._control_poll: int | None = None
        self._layer_shell = False
        self._sync_view_mode()
        self._quitting = False
        self._mtime = self._stat_config()
        self._next_stat = 0.0
        self._next_track = 0.0
        self._last_update = 0.0
        self._theme_sig = omarchy_signature()
        self._fullscreen_monitor = None
        self._home_monitor = None
        self._window_fullscreen = False
        self._fade_start: float | None = None
        self._input_key: tuple | None = None
        self._tick_source: int | None = None
        self._idle_poll: int | None = None
        self.tick_ms = 0.0
        self.power = PauseMonitor()
        self._paused_reason: str | None = None
        self._monitors = None
        self._last_monitor_check = 0.0

    # -- backend hooks ----------------------------------------------------- #

    def _make_cursor(self):
        return make_cursor()

    def _make_window_tracker(self):
        return make_window_tracker("neo-eyes")

    def _request_redraw(self) -> None:
        raise NotImplementedError

    def _set_opacity(self, value: float) -> None:
        raise NotImplementedError

    def _window_size(self) -> tuple[int, int]:
        raise NotImplementedError

    def _window_is_fullscreen(self) -> bool:
        return self._window_fullscreen

    def _stop_loop(self) -> None:
        raise NotImplementedError

    def _request_quit(self) -> None:
        self.quit()

    def _apply_mode(self) -> None:
        raise NotImplementedError

    def _apply_size(self) -> None:
        raise NotImplementedError

    def _apply_input_region(self) -> None:
        pass

    def _refresh_input_region(self) -> None:
        pass

    def _follow_pointer_monitor(self, now: float) -> bool:
        return False

    def _apply_backend_config(self, old: Config, config: Config) -> None:
        pass

    def _schedule_track(self, delay_ms: int) -> None:
        raise NotImplementedError

    def _start_control_accept(self) -> None:
        raise NotImplementedError

    def _stop_control_accept(self) -> None:
        pass

    def _watched_monitor(self) -> str | None:
        if self._mode != "window" and self.config.monitor:
            return self.config.monitor
        return None

    # -- mode -------------------------------------------------------------- #

    @property
    def _mode(self) -> str:
        """The mode actually in use on this platform.

        overlay/fullscreen need gtk4-layer-shell, which exists on Wayland but
        not on Windows (or on a compositor without support).  In that case the
        renderer still runs as a normal window instead of refusing to start.
        """
        return effective_mode(
            self.config.mode, getattr(self, "_layer_shell", False))

    def _mode_key(self) -> tuple:
        mode = self._mode
        interactive = self.config.interactive if mode == "fullscreen" else False
        return (mode, interactive)

    def _sync_view_mode(self) -> None:
        """Tell the shared view which effective mode to paint and size for."""
        self.view.mode = self._mode

    # -- lifecycle --------------------------------------------------------- #

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._stop_loop()

    # -- attention / privacy ----------------------------------------------- #

    def _update_attention(self, now: float, poll: bool = True) -> bool:
        """Feed the view with the focused window, bar and privacy state."""
        changed = self.attention.poll(now) if poll else False
        active = self.attention.active
        own = is_own_window(active, APP_NAME)
        visible = None if own else active
        target = window_title_point(visible) if visible is not None else None
        if self.view.focus_target != target:
            self.view.focus_target = target
            changed = True
        bars = list(self.attention.bars)
        if self.view.bar_rects != bars:
            self.view.bar_rects = bars
            changed = True
        kind = privacy_match(visible, self.config)
        if (kind or "") != self._privacy_kind:
            self._privacy_kind = kind or ""
            self.view.set_privacy(kind is not None, kind or "", now)
            changed = True
        serial = self.attention.serial
        if serial != self._attention_serial:
            first = self._attention_serial is None
            self._attention_serial = serial
            if (not first and target is not None
                    and self.config.follow_window):
                self.view.notify_focus_changed(now, target)
                changed = True
        return changed

    # -- animation --------------------------------------------------------- #

    def _advance(self, now: float) -> bool:
        """One animation step. Returns True while frames are still needed."""
        interval = 1.0 / self.config.fps
        if self.view.slow_pose or self.view.drifting:
            # Lids and the idle drift move slowly, so 60 Hz is wasted work:
            # they run at 30 Hz (S3/N1), while the gaze follows the pointer
            # at the configured rate.
            interval = max(interval, self.MOOD_STEP)
        if now - self._last_update < interval * 0.9 and self._fade_start is None:
            return True
        dt = 0.0 if self._last_update == 0.0 else min(0.12, now - self._last_update)
        self._last_update = now
        tick_start = time.perf_counter()
        attention_changed = self._update_attention(now)
        active = self.view.tick(now, dt)
        tick_cost = (time.perf_counter() - tick_start) * 1000.0
        self.tick_ms = (tick_cost if not self.tick_ms
                        else self.tick_ms * 0.9 + tick_cost * 0.1)
        if attention_changed or self.view.blinking:
            # Keep the clock alive: an unchanged instant at the start of a
            # blink must not drop us back to the 100 ms idle poll, and a
            # focus change or privacy match must paint immediately.
            active = True
        if self._follow_pointer_monitor(now):
            active = True
        if active:
            self._request_redraw()
        if self._drive_fade(now):
            active = True
        self._refresh_input_region()
        return active

    def _drive_fade(self, now: float) -> bool:
        """Fade in after a mode switch (E5), unless reduced_motion is set.

        Returns True while the fade is still running.
        """
        if self._fade_start is None:
            return False
        elapsed = now - self._fade_start
        if self.config.reduced_motion or elapsed >= self.FADE_TIME:
            self._fade_start = None
            self._set_opacity(self.config.opacity)
            return False
        self._set_opacity(self.config.opacity
                          * _smoothstep(elapsed / self.FADE_TIME))
        return True

    # -- settings ---------------------------------------------------------- #

    def _stat_config(self) -> int | None:
        try:
            return self.config_path.stat().st_mtime_ns
        except OSError:
            return None

    def _watch_config(self) -> bool:
        now = time.monotonic()
        if now < self._next_stat:
            return True
        self._next_stat = now + 1.0
        mtime = self._stat_config()
        if mtime is not None and mtime != self._mtime:
            self._mtime = mtime
            self.reload()
        if self.config.theme in ("auto", "omarchy") and "theme" not in self.overrides:
            signature = omarchy_signature()
            if signature != self._theme_sig:
                self._theme_sig = signature
                self.palette = build_palette(self.config)
                self.view.palette = self.palette
                self._request_redraw()
        return True

    def reload(self) -> None:
        config = apply_overrides(load_config(self.config_path), self.overrides)
        self.apply(config)

    def apply(self, config: Config) -> None:
        old = self.config
        self.config = config
        self.view.config = config
        self._sync_view_mode()
        if self._update_attention(time.monotonic(), poll=False):
            try:
                self._request_redraw()
            except (AttributeError, NotImplementedError):
                pass

        if (config.theme, config.accent, config.sclera, config.outline) != (
            old.theme, old.accent, old.sclera, old.outline
        ):
            self.palette = build_palette(config)
            self.view.palette = self.palette
            self._request_redraw()

        self._apply_backend_config(old, config)

        if config.opacity != old.opacity and self._fade_start is None:
            self._set_opacity(config.opacity)
        if config.click_through != old.click_through:
            self._apply_input_region()
        if config.blink != old.blink and not config.blink:
            self.view.openness = 1.0
            self._request_redraw()
        if (config.size, config.position, config.margin) != (
            old.size, old.position, old.margin
        ):
            self._schedule_track(600)

    # -- window tracking --------------------------------------------------- #

    def _track_window(self) -> bool:
        self.tracker.refresh()
        return False

    def _track_window_periodic(self) -> bool:
        if self._paused_reason is None:
            self.tracker.refresh()
        return True

    # -- control socket ---------------------------------------------------- #

    def _acquire_control_socket(self) -> bool:
        if probe_control(0.4):
            print(f"{APP_NAME} is already running", file=sys.stderr)
            return False
        try:
            self._server = listen_control()
        except OSError as error:
            log(f"cannot create control socket: {error}")
            return False
        self._start_control_accept()
        return True

    def _release_control_socket(self) -> None:
        self._stop_control_accept()
        if self._control_watch is not None:
            try:
                self._control_watch = None
            except Exception:
                pass
        if self._control_poll is not None:
            self._control_poll = None
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
        remove_control_endpoint()

    def _serve_connection(self, connection) -> None:
        try:
            connection.settimeout(0.3)
            request = connection.recv(4096).decode("utf-8", "replace").strip()
            reply = self.handle(request)
            connection.sendall((reply + "\n").encode())
        except OSError:
            pass
        finally:
            connection.close()

    def _poll_control(self) -> bool:
        if self._server is None:
            self._control_poll = None
            return False
        try:
            connection, _ = self._server.accept()
        except (BlockingIOError, InterruptedError, OSError):
            return True
        self._serve_connection(connection)
        return True

    def _on_connection(self, _fd: int, _condition) -> bool:
        try:
            connection, _ = self._server.accept()
        except OSError:
            return True
        self._serve_connection(connection)
        return True

    def _mode_reply(self, requested: str) -> str:
        mode = self._mode
        if mode != requested:
            return (f"mode = {mode} (configured {requested}; "
                    "layer-shell unavailable)")
        return f"mode = {mode}"

    def handle(self, request: str) -> str:
        parts = request.split()
        if not parts:
            return HELP
        command = parts[0].lower()
        arguments = parts[1:]

        if command in ("help", "?"):
            return HELP
        if command == "ping":
            return "pong"
        if command == "status":
            return self._status()
        if command == "quit":
            self._request_quit()
            return "bye"
        if command == "reload":
            self.reload()
            return "reloaded"
        if command in ("fullscreen", "overlay", "window"):
            self._set("mode", command)
            return self._mode_reply(command)
        if command == "preset":
            if not arguments:
                return "error: preset needs a name"
            try:
                values = preset_values(arguments[0])
            except ValueError as error:
                return f"error: {error}"
            self._set_many(values)
            return f"preset = {arguments[0].lower()} ({len(values)} settings)"
        if command == "privacy":
            if not arguments:
                state = ("forced closed" if self.config.privacy_force
                         else "auto")
                return f"privacy = {state}"
            word = arguments[0].strip().lower()
            if word in ("on", "force", "forced", "closed", "close"):
                self._set("privacy_force", True)
                return "privacy = forced closed"
            if word in ("off", "auto", "release", "open"):
                self._set("privacy_force", False)
                return "privacy = auto"
            return "error: privacy must be on, off or auto"

        if command in ("theme", "accent", "sclera", "outline", "size",
                       "eye_ratio", "spread", "pupil", "max_eye",
                       "position", "margin", "fps", "opacity", "blink",
                       "wander", "shadow", "click_through", "mode",
                       "backdrop", "interactive", "reduced_motion",
                       "sleep_after", "reactive", "monitor",
                       "follow_window", "follow_bar", "privacy_shield",
                       "privacy_force", "privacy_apps", "privacy_titles"):
            if not arguments:
                return f"error: {command} needs a value"
            raw = " ".join(arguments)
            try:
                value = _coerce(command, raw)
            except (TypeError, ValueError) as error:
                return f"error: {error}"
            self._set(command, value)
            if command == "mode":
                return self._mode_reply(str(value))
            if isinstance(value, bool):
                shown = "on" if value else "off"
            elif isinstance(value, (list, tuple)):
                shown = ", ".join(value) if value else "none"
            else:
                shown = value
            return f"{command} = {shown if shown != '' else 'auto'}"

        return f"error: unknown command {command!r} (try 'help')"

    def _set(self, key: str, value) -> None:
        self._set_many({key: value})

    def _set_many(self, values: dict) -> None:
        """Save and apply a bundle of values in one pass (presets)."""
        try:
            update_config_file(self.config_path, values)
            self._mtime = self._stat_config()
        except OSError as error:
            log(f"cannot save config: {error}")
        config = apply_overrides(load_config(self.config_path), self.overrides)
        for key, value in values.items():
            setattr(config, key, value)
        self.apply(config)

    def _status(self) -> str:
        config = self.config
        rect = self.tracker.rect
        pointer = self.view.pointer
        render = (f"paused ({self._paused_reason})"
                  if self._paused_reason else "active")
        privacy_labels = {
            "manual": "closed (manual)",
            "app": "closed (sensitive app)",
            "title": "closed (private window)",
        }
        if self._privacy_kind:
            privacy = privacy_labels.get(self._privacy_kind, "closed")
        else:
            privacy = "open" if config.privacy_shield else "disabled"
        watched = self._watched_monitor()
        mode = self._mode
        mode_note = (f" (configured {config.mode}; layer-shell unavailable)"
                     if mode != config.mode else "")
        width, height = self._window_size()
        fullscreen = (" [fullscreen]"
                      if mode == "window" and self._window_is_fullscreen()
                      else "")
        lines = [
            f"{APP_NAME} {VERSION}  (pid {os.getpid()})",
            f"platform  {platform_name()}",
            f"theme     {self.palette.name}",
            f"accent    {config.accent or 'auto'}",
            f"sclera    {config.sclera or 'auto'}",
            f"outline   {config.outline or 'auto'}",
            f"size      {config.size}",
            f"mode      {mode} (interactive {'on' if config.interactive else 'off'}"
            f", surface {width}x{height})" + fullscreen + mode_note,
            f"render    {render}",
            f"gaze      follow_window {'on' if config.follow_window else 'off'}, "
            f"follow_bar {'on' if config.follow_bar else 'off'}",
            f"privacy   {privacy}",
            f"backdrop  {config.backdrop}",
            f"shape     eye_ratio {config.eye_ratio:g}  spread {config.spread:g}  "
            f"pupil {config.pupil:g}  max_eye {config.max_eye or 'none'}",
            f"position  {config.position} (margin {config.margin})",
            f"fps       {config.fps}",
            f"opacity   {config.opacity:g}",
            f"blink     {'on' if config.blink else 'off'}",
            f"mood      {'sleeping' if self.view.sleeping else 'awake'} "
            f"(idle {self.view.idle:.0f}s)",
            f"wander    {'on' if config.wander else 'off'}",
            f"shadow    {'on' if config.shadow else 'off'}",
            f"clickthru {'on' if config.click_through else 'off'}",
            f"monitor   {config.monitor or 'auto'} "
            f"(on {watched or 'unknown'})",
            f"rect      {rect}",
            f"frames    {self.view.frames} "
            f"(draw {self.view.draw_ms:.2f} ms, tick {self.tick_ms:.2f} ms)",
            f"cursor    {pointer if pointer else 'unknown'}",
        ]
        if pointer is None and self.cursor.error:
            lines.append(f"cursor error: {self.cursor.error}")
        return "\n".join(lines)
