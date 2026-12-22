"""App: the window, the layer surface, the idle loop and the socket."""

from __future__ import annotations

import os
import signal
import socket
import sys
import time
from pathlib import Path

import cairo

from . import APP_NAME, VERSION
from .config import (Config, _coerce, apply_overrides, load_config,
                     parse_size, preset_values, update_config_file)
from .control import (HELP, listen_control, probe_control,
                      remove_control_endpoint)
from .gtk import GLib, GLibUnix, Gdk, Gtk, Gtk4LayerShell
from .hyprland import make_cursor, make_window_tracker
from .monitors import (connector, follows_pointer, monitor_at_point,
                       monitor_by_name, monitor_list, same_monitor)
from .palette import build_palette, omarchy_signature
from .platform import IS_WINDOWS, effective_mode, platform_name
from .power import POLL_MS, PauseMonitor
from .util import _smoothstep, log
from .view import EyesView


# --------------------------------------------------------------------------- #
#  Application
# --------------------------------------------------------------------------- #


class App:
    FADE_TIME = 0.25   # s, fade after a mode switch (E5)
    MOOD_STEP = 1.0 / 30.0   # s, lid frames (S3): 30 Hz is smooth for them

    def __init__(self, config: Config, config_path: Path, overrides: dict,
                 demo: bool = False, duration: float = 0.0) -> None:
        self.config = config
        self.config_path = config_path
        self.overrides = overrides
        self.palette = build_palette(config)
        self.cursor = make_cursor()
        self.tracker = make_window_tracker("neo-eyes")
        self.view = EyesView(config, self.palette, self.cursor, self.tracker, demo)
        self.duration = duration

        self.window: Gtk.Window
        self.area: Gtk.DrawingArea
        self.loop = GLib.MainLoop()
        self._server: socket.socket | None = None
        self._control_watch: int | None = None
        self._control_poll: int | None = None
        self._layer_shell = False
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

    # -- lifecycle --------------------------------------------------------- #

    def run(self) -> int:
        Gtk.init()
        self._layer_shell = bool(
            Gtk4LayerShell is not None and Gtk4LayerShell.is_supported()
        )
        if not self._layer_shell and self.config.mode != "window":
            log(f"{platform_name()}: gtk4-layer-shell unavailable; "
                "running in window mode")
        if not self._acquire_control_socket():
            return 1

        self._build_window()
        self._home_monitor = self._pointer_monitor()
        self._apply_window_state()
        self._built_key = self._mode_key()
        self.area.set_opacity(self.config.opacity)
        self.window.present()
        self._apply_input_region()

        display = Gdk.Display.get_default()
        if display is not None:
            self._monitors = display.get_monitors()
            self._monitors.connect("items-changed", self._on_monitors_changed)

        GLib.timeout_add(400, self._track_window)
        GLib.timeout_add_seconds(1 if IS_WINDOWS else 5,
                                 self._track_window_periodic)
        GLib.timeout_add(500, self._watch_config)
        if not IS_WINDOWS:
            # The lock/DPMS watcher is Hyprland-specific; Windows keeps
            # rendering and needs no polling timer.
            GLib.timeout_add(POLL_MS, self._watch_power)
        if self.duration > 0:
            GLib.timeout_add(int(self.duration * 1000), self._on_duration)

        if GLibUnix is not None:
            handlers = (("SIGINT", self._on_quit_signal),
                        ("SIGTERM", self._on_quit_signal),
                        ("SIGHUP", self._on_reload_signal))
            for name, handler in handlers:
                signum = getattr(signal, name, None)
                if signum is not None:
                    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signum, handler)
        else:
            # Windows has no GLibUnix; keep Ctrl+C and termination working
            # when the process is launched from a console.
            for name, handler in (("SIGINT", self._on_quit_signal),
                                  ("SIGTERM", self._on_quit_signal)):
                signum = getattr(signal, name, None)
                if signum is not None:
                    try:
                        signal.signal(signum, lambda *_args, h=handler: h())
                    except (OSError, ValueError):
                        pass

        try:
            self.loop.run()
        finally:
            self._release_control_socket()
        return 0

    def _build_window(self) -> None:
        """Create the surface and its widgets; present() is the caller's job."""
        self.window = Gtk.Window()
        self.window.set_title(APP_NAME)
        window_mode = self._mode == "window"
        if window_mode:
            # A normal top-level app window: the compositor tiles, focuses and
            # fullscreens it like any other window (F11 / Super+F).
            self.window.add_css_class("scene")
            self.window.set_resizable(True)
            self.window.connect("close-request", self._on_close_request)
            self.window.connect("notify::fullscreened",
                                self._on_fullscreen_changed)
            self._window_fullscreen = False
        else:
            Gtk4LayerShell.init_for_window(self.window)
            Gtk4LayerShell.set_namespace(self.window, "neo-eyes")
            Gtk4LayerShell.set_layer(self.window, Gtk4LayerShell.Layer.OVERLAY)

        self.area = Gtk.DrawingArea()
        self.area.set_draw_func(self.view.draw)
        self.window.set_child(self.area)
        bind_tracker = getattr(self.tracker, "bind_widgets", None)
        if bind_tracker is not None:
            bind_tracker(self.window, self.area)
        self.window.connect("realize", lambda *_: self._apply_input_region())
        self.window.connect("map", lambda *_: self._apply_input_region())

        key_controller = Gtk.EventControllerKey()
        key_controller.connect("key-pressed", self._on_key)
        self.window.add_controller(key_controller)

        click_controller = Gtk.GestureClick()
        click_controller.connect("pressed", self._on_click)
        self.area.add_controller(click_controller)

        provider = Gtk.CssProvider()
        provider.load_from_data(
            b"window { background: transparent; }"
            b"window.scene { background: #000000; }"
        )
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self._tick_source = None
        self._stop_idle_poll()
        self._start_tick()

    def _start_tick(self) -> None:
        """Drive animation from the frame clock only while something moves."""
        if self._paused_reason is not None:
            return
        if self._tick_source is None:
            self._tick_source = self.area.add_tick_callback(self._on_tick)

    def _start_idle_poll(self) -> None:
        if self._idle_poll is None:
            self._idle_poll = GLib.timeout_add(100, self._on_idle_poll)

    def _stop_idle_poll(self) -> None:
        if self._idle_poll is not None:
            GLib.source_remove(self._idle_poll)
            self._idle_poll = None

    def _apply_window_state(self) -> None:
        """Anchors, layer-shell zone, keyboard mode, size and monitor."""
        if self._mode == "window":
            self._fullscreen_monitor = None
            self.view.clear_design()
            self._apply_size()
            self._input_key = None
            return
        fullscreen = self._mode == "fullscreen"
        self._apply_placement()
        # Zone 0 puts a fullscreen surface inside the area the panels reserved,
        # so the bar and other panels stay visible (A2).
        Gtk4LayerShell.set_exclusive_zone(self.window, 0 if fullscreen else -1)
        keyboard = Gtk4LayerShell.KeyboardMode.NONE
        if fullscreen and self.config.interactive:
            keyboard = Gtk4LayerShell.KeyboardMode.ON_DEMAND
        Gtk4LayerShell.set_keyboard_mode(self.window, keyboard)

        if fullscreen:
            if self.config.monitor:
                configured = monitor_by_name(
                    monitor_list(Gdk.Display.get_default()),
                    self.config.monitor,
                )
                if configured is not None:
                    self._fullscreen_monitor = configured
                    self._home_monitor = configured
                elif self._fullscreen_monitor is None:
                    log(f"monitor {self.config.monitor!r} not found")
            if self._fullscreen_monitor is None:
                self._fullscreen_monitor = self._pointer_monitor()
            monitor = self._fullscreen_monitor or self._home_monitor
            width = height = -1
            if monitor is not None:
                Gtk4LayerShell.set_monitor(self.window, monitor)
                geometry = monitor.get_geometry()
                width, height = self.view.fit_to_area(
                    float(geometry.width), float(geometry.height)
                )
            else:
                log("no monitor to fill; keeping the configured size")
            self.window.set_default_size(width, height)
            self.area.set_size_request(width, height)
        else:
            self._fullscreen_monitor = None
            self.view.clear_design()
            self._apply_monitor()
            self._apply_size()
        self._input_key = None

    def _apply_mode(self) -> None:
        """Switch between overlay, fullscreen and the normal window.

        The keyboard mode of a layer surface cannot change after it is mapped,
        so a switch that changes it rebuilds the surface instead (A5/A6).
        """
        key = self._mode_key()
        if key == getattr(self, "_built_key", None):
            # The effective mode did not change (for example a Windows or
            # no-layer-shell fallback where overlay/fullscreen/window all
            # resolve to window), but the configured size or backdrop may
            # have: re-apply the window state without rebuilding the surface.
            self._apply_window_state()
            self._apply_input_region()
            return
        old = self.window
        self._build_window()
        self._apply_window_state()
        self._built_key = key
        if self.config.reduced_motion:
            self._fade_start = None
            self.area.set_opacity(self.config.opacity)
        else:
            self._fade_start = time.monotonic()
            self.area.set_opacity(0.0)
        self.window.present()
        self._apply_input_region()
        if old is not None:
            old.destroy()

    def _monitor_at(self, point: tuple[float, float] | None):
        """The output whose logical geometry contains a global pointer point."""
        if point is None:
            return None
        display = Gdk.Display.get_default()
        if display is None:
            return None
        return monitor_at_point(monitor_list(display), point)

    def _pointer_monitor(self):
        """The monitor under the pointer, else the first one (Q4)."""
        display = Gdk.Display.get_default()
        monitors = monitor_list(display)
        pointer = None if getattr(self.view, "demo", False) else self.view.pointer
        pointer = pointer or self.cursor.pos()
        monitor = self._monitor_at(pointer)
        if monitor is not None:
            return monitor
        return monitors[0] if monitors else None

    def _follow_pointer_monitor(self, now: float) -> bool:
        """Auto modes move the eyes to the output the pointer enters."""
        if getattr(self.view, "demo", False):
            return False
        if not follows_pointer(self._mode, self.config.monitor):
            return False
        if now - self._last_monitor_check < 0.1:
            return False
        self._last_monitor_check = now
        monitor = self._monitor_at(self.view.pointer)
        if monitor is None:
            return False
        if self._mode == "fullscreen":
            if same_monitor(monitor, self._fullscreen_monitor):
                return False
            self._fullscreen_monitor = monitor
            self._home_monitor = monitor
            self._apply_window_state()
        else:
            if same_monitor(monitor, self._home_monitor):
                return False
            self._home_monitor = monitor
            self._apply_monitor()
        self._track_soon()
        log(f"monitor: followed pointer to "
            f"{connector(monitor) or 'output'}")
        return True

    def _track_soon(self) -> None:
        """Refresh the surface rect after a monitor hop/remap."""
        GLib.timeout_add(150, self._track_window)
        GLib.timeout_add(500, self._track_window)

    def _on_monitors_changed(self, *_args) -> None:
        GLib.idle_add(self._sync_monitors)

    def _sync_monitors(self) -> bool:
        """Re-resolve the monitor after a hotplug or an output change."""
        if self._paused_reason is not None:
            return False
        display = Gdk.Display.get_default()
        if display is None or self._mode == "window":
            return False
        monitors = monitor_list(display)
        if not monitors:
            return False
        if self.config.monitor:
            monitor = monitor_by_name(monitors, self.config.monitor)
            if monitor is None:
                return False
        else:
            monitor = self._pointer_monitor()
        if monitor is None:
            return False
        if self._mode == "fullscreen":
            if monitor is self._fullscreen_monitor:
                return False
            self._fullscreen_monitor = monitor
            self._home_monitor = monitor
            self._apply_window_state()
        else:
            if monitor is self._home_monitor:
                return False
            self._home_monitor = monitor
            self._apply_monitor()
        self._track_soon()
        return False

    def _on_quit_signal(self) -> bool:
        self.quit()
        return False

    def _on_close_request(self, *_args) -> bool:
        self.quit()
        return True

    def _on_fullscreen_changed(self, window, _pspec) -> None:
        if self._mode == "window":
            self._window_fullscreen = bool(window.get_property("fullscreened"))

    def _toggle_window_fullscreen(self) -> None:
        if self._mode != "window":
            return
        if self._window_fullscreen:
            self.window.unfullscreen()
        else:
            self.window.fullscreen()

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        if self._mode == "window":
            if keyval == Gdk.KEY_F11:
                self._toggle_window_fullscreen()
                return True
            if keyval == Gdk.KEY_Escape and self._window_fullscreen:
                self.window.unfullscreen()
                return True
            return False
        if keyval == Gdk.KEY_Escape and self._mode == "fullscreen":
            self._set("mode", "overlay")
            return True
        return False

    def _on_click(self, gesture, presses: int, _x: float, _y: float) -> None:
        if gesture.get_current_button() != 1:
            return
        self.view.squint()
        if presses >= 2:
            if self._mode == "window":
                self._toggle_window_fullscreen()
            elif self._mode == "fullscreen":
                self._set("mode", "overlay")

    def _on_duration(self) -> bool:
        self.quit()
        return False

    def _on_reload_signal(self) -> bool:
        self.reload()
        return False

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self.loop.quit()

    def _on_tick(self, _widget, _clock) -> bool:
        if self._advance(time.monotonic()):
            return True
        self._tick_source = None      # returning False stops the frame clock
        self._start_idle_poll()
        return False

    def _on_idle_poll(self) -> bool:
        self._idle_poll = None
        if self._advance(time.monotonic()):
            self._start_tick()
            return False
        return True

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
        active = self.view.tick(now, dt)
        tick_cost = (time.perf_counter() - tick_start) * 1000.0
        self.tick_ms = (tick_cost if not self.tick_ms
                        else self.tick_ms * 0.9 + tick_cost * 0.1)
        if self.view.blinking:
            # Keep the clock alive: an unchanged instant at the start of a
            # blink must not drop us back to the 100 ms idle poll.
            active = True
        if self._follow_pointer_monitor(now):
            active = True
        if active:
            self.area.queue_draw()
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
            self.area.set_opacity(self.config.opacity)
            return False
        self.area.set_opacity(self.config.opacity * _smoothstep(elapsed / self.FADE_TIME))
        return True

    def _refresh_input_region(self) -> None:
        """Keep the interactive hit area glued to the eyes as the window resizes."""
        if not (self._mode == "fullscreen" and self.config.interactive):
            return
        key = (self._mode, self.config.click_through,
               self.config.interactive, self.view.width, self.view.height,
               self.view.origin,
               self.window.get_width(), self.window.get_height())
        if key != self._input_key:
            self._apply_input_region()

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
                self.area.queue_draw()
        return True

    def reload(self) -> None:
        config = apply_overrides(load_config(self.config_path), self.overrides)
        self.apply(config)

    def apply(self, config: Config) -> None:
        old = self.config
        self.config = config
        self.view.config = config

        if (config.theme, config.accent, config.sclera, config.outline) != (
            old.theme, old.accent, old.sclera, old.outline
        ):
            self.palette = build_palette(config)
            self.view.palette = self.palette
            self.area.queue_draw()

        mode = self._mode
        mode_changed = (config.mode, config.interactive) != (
            old.mode, old.interactive
        )
        if mode_changed:
            self._apply_mode()
        elif mode == "fullscreen":
            monitor_changed = config.monitor != old.monitor
            if monitor_changed:
                self._fullscreen_monitor = None
            if monitor_changed or (
                config.eye_ratio, config.spread, config.max_eye, config.pupil
            ) != (
                old.eye_ratio, old.spread, old.max_eye, old.pupil
            ):
                # The surface is cut to the eyes, so a new shape is a new size.
                self._apply_window_state()
            elif config.click_through != old.click_through:
                self._apply_input_region()
        elif mode == "window":
            if config.size != old.size:
                self._apply_size()
            if config.backdrop != old.backdrop:
                self.area.queue_draw()
        else:
            if config.size != old.size:
                self._apply_size()
            if (config.position, config.margin) != (old.position, old.margin):
                self._apply_placement()
            if config.monitor != old.monitor:
                self._apply_monitor()

        if config.opacity != old.opacity and self._fade_start is None:
            self.area.set_opacity(config.opacity)
        if config.click_through != old.click_through:
            self._apply_input_region()
        if config.blink != old.blink and not config.blink:
            self.view.openness = 1.0
            self.area.queue_draw()
        if (config.size, config.position, config.margin) != (
            old.size, old.position, old.margin
        ):
            GLib.timeout_add(600, self._track_window)

    def _apply_size(self) -> None:
        if self._mode == "fullscreen":
            return
        width, height = parse_size(self.config.size)
        if self._mode == "window":
            # A resizable window: the configured size is the starting size,
            # not a minimum, so the user can drag it smaller.
            self.area.set_size_request(120, 80)
            self.window.set_size_request(120, 80)
            self.window.set_default_size(width, height)
            if self.window.get_visible():
                self._resize_window(width, height)
            GLib.idle_add(self._apply_input_region)
            return
        self.area.set_size_request(width, height)
        self.window.set_default_size(width, height)
        GLib.idle_add(self._apply_input_region)

    def _resize_window(self, width: int, height: int) -> None:
        """Apply a new configured size to an already-mapped normal window."""
        if self.window.get_width() == width and self.window.get_height() == height:
            return
        if IS_WINDOWS and not self._window_fullscreen and self._resize_win32(width, height):
            return
        self.window.set_size_request(width, height)

        def relax() -> bool:
            self.window.set_size_request(120, 80)
            return False

        GLib.idle_add(relax)

    def _resize_win32(self, width: int, height: int) -> bool:
        """Shrink or grow a mapped window through the Win32 client area."""
        surface = self.window.get_surface()
        if surface is None:
            return False
        # Keep GTK's CSD shadow margins around the window widget.
        extra_w = max(0, surface.get_width() - self.window.get_width())
        extra_h = max(0, surface.get_height() - self.window.get_height())
        from .windows import resize_window
        return resize_window(APP_NAME, width + extra_w, height + extra_h)

    def _apply_input_region(self) -> None:
        """Empty by default: the eyes are click-through.

        In fullscreen with ``interactive`` on, only the eyes themselves take
        input, so a double click or Escape can leave the mode (A5/A6).
        """
        if self._mode == "window":
            # A normal window keeps the default full input region so it can be
            # focused, moved and fullscreened; click_through is for the
            # layer-surface modes.
            return
        surface = self.window.get_surface()
        if surface is None:
            return
        width, height = surface.get_width(), surface.get_height()
        region = cairo.Region()
        if not self.config.click_through:
            region = cairo.Region(cairo.RectangleInt(0, 0, width, height))
        elif self._mode == "fullscreen" and self.config.interactive:
            for shape in self.view.shapes():
                x1, y1, x2, y2 = shape.bounds()
                pad = max(6.0, shape.ry * 0.08)
                region.union(cairo.RectangleInt(
                    int(x1 - pad - self.view.origin[0]),
                    int(y1 - pad - self.view.origin[1]),
                    int(x2 - x1 + 2 * pad), int(y2 - y1 + 2 * pad),
                ))
        self._input_key = (self._mode, self.config.click_through,
                           self.config.interactive,
                           self.view.width, self.view.height,
                           self.window.get_width(), self.window.get_height())
        surface.set_input_region(region)

    def _apply_placement(self) -> None:
        if self._mode == "window":
            return
        window = self.window
        edges = (
            Gtk4LayerShell.Edge.TOP, Gtk4LayerShell.Edge.BOTTOM,
            Gtk4LayerShell.Edge.LEFT, Gtk4LayerShell.Edge.RIGHT,
        )
        for edge in edges:
            Gtk4LayerShell.set_anchor(window, edge, False)
            Gtk4LayerShell.set_margin(window, edge, 0)
        if self._mode == "fullscreen":
            # Anchoring nothing centres the surface on the output, and it is
            # only as large as the eyes, so nothing else is covered (N7).
            return
        top = Gtk4LayerShell.Edge.TOP
        bottom = Gtk4LayerShell.Edge.BOTTOM
        left = Gtk4LayerShell.Edge.LEFT
        right = Gtk4LayerShell.Edge.RIGHT
        # Each placement is the set of edges the pair is pinned to; the
        # corners pin two of them, so the same margin reads as an inset from
        # both sides.
        anchors = {
            "top": (top,),
            "bottom": (bottom,),
            "top-left": (top, left),
            "top-right": (top, right),
            "bottom-left": (bottom, left),
            "bottom-right": (bottom, right),
            "center": (),
        }.get(self.config.position, (top,))
        for edge in anchors:
            Gtk4LayerShell.set_anchor(window, edge, True)
            Gtk4LayerShell.set_margin(window, edge, self.config.margin)

    def _apply_monitor(self) -> None:
        if self._mode == "window":
            return
        if self._mode == "fullscreen":
            return
        if self.config.monitor:
            monitor = monitor_by_name(
                monitor_list(Gdk.Display.get_default()),
                self.config.monitor,
            )
            if monitor is None:
                log(f"monitor {self.config.monitor!r} not found")
                monitor = self._home_monitor
            else:
                self._home_monitor = monitor
        else:
            monitor = self._pointer_monitor() or self._home_monitor
            if monitor is not None:
                self._home_monitor = monitor
        if monitor is not None:
            Gtk4LayerShell.set_monitor(self.window, monitor)

    def _track_window(self) -> bool:
        self.tracker.refresh()
        return False

    def _track_window_periodic(self) -> bool:
        if self._paused_reason is None:
            self.tracker.refresh()
        return True

    # -- lock / DPMS pause (F2) -------------------------------------------- #

    def _watched_monitor(self) -> str | None:
        """The connector the eyes are on, for per-output DPMS state."""
        display = Gdk.Display.get_default()
        window = getattr(self, "window", None)
        surface = window.get_surface() if window is not None else None
        if display is not None and surface is not None:
            try:
                monitor = display.get_monitor_at_surface(surface)
            except (TypeError, AttributeError):
                monitor = None
            if monitor is not None:
                name = connector(monitor)
                if name:
                    return name
        if self._mode != "window" and self.config.monitor:
            return self.config.monitor
        monitor = self._fullscreen_monitor or self._home_monitor
        if monitor is not None:
            return connector(monitor)
        return None

    def _watch_power(self) -> bool:
        reason = self.power.poll(self._watched_monitor())
        if reason != self._paused_reason:
            self._paused_reason = reason
            if reason is None:
                self._resume_rendering()
            else:
                self._pause_rendering()
        return True

    def _pause_rendering(self) -> None:
        if self._tick_source is not None:
            self.area.remove_tick_callback(self._tick_source)
            self._tick_source = None
        self._stop_idle_poll()
        if self._fade_start is not None:
            self._fade_start = None
            self.area.set_opacity(self.config.opacity)
        log(f"rendering paused: {self._paused_reason}")

    def _resume_rendering(self) -> None:
        self._last_update = 0.0
        self.area.queue_draw()
        self._start_tick()
        GLib.idle_add(self._sync_monitors)
        log("rendering resumed")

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
        if IS_WINDOWS:
            # Windows' GLib main loop does not watch Python's SOCKET handle
            # through io_add_watch; a non-blocking accept poll is portable and
            # only one tiny callback runs every 50 ms.
            try:
                self._server.setblocking(False)
            except OSError:
                pass
            self._control_poll = GLib.timeout_add(50, self._poll_control)
        else:
            self._control_watch = GLib.io_add_watch(
                self._server.fileno(), GLib.IOCondition.IN,
                self._on_connection,
            )
        return True

    def _release_control_socket(self) -> None:
        if self._control_watch is not None:
            try:
                GLib.source_remove(self._control_watch)
            except Exception:
                pass
            self._control_watch = None
        if self._control_poll is not None:
            try:
                GLib.source_remove(self._control_poll)
            except Exception:
                pass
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
            GLib.idle_add(self.quit)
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

        if command in ("theme", "accent", "sclera", "outline", "size",
                       "eye_ratio", "spread", "pupil", "max_eye",
                       "position", "margin", "fps", "opacity", "blink",
                       "wander", "shadow", "click_through", "mode",
                       "backdrop", "interactive", "reduced_motion",
                       "sleep_after", "reactive", "monitor"):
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
            shown = ("on" if value else "off") if isinstance(value, bool) else value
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
        watched = self._watched_monitor()
        mode = self._mode
        mode_note = (f" (configured {config.mode}; layer-shell unavailable)"
                     if mode != config.mode else "")
        lines = [
            f"{APP_NAME} {VERSION}  (pid {os.getpid()})",
            f"platform  {platform_name()}",
            f"theme     {self.palette.name}",
            f"accent    {config.accent or 'auto'}",
            f"sclera    {config.sclera or 'auto'}",
            f"outline   {config.outline or 'auto'}",
            f"size      {config.size}",
            f"mode      {mode} (interactive {'on' if config.interactive else 'off'}"
            f", surface {self.window.get_width()}x{self.window.get_height()})"
            + (" [fullscreen]" if mode == "window" and self._window_fullscreen
               else "") + mode_note,
            f"render    {render}",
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
