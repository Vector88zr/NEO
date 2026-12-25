"""A small settings panel for neo-eyes.

    python3 neo_eyes.py panel

A GTK 4 window (no new dependencies) that edits the same config the app
reads. When the app is running every change goes through the control socket,
so the creature updates while you drag; when it is not running the change is
still written to the config and applied on the next start.

The preview is the real renderer: it builds an ``EyesView`` from the current
config and draws it straight into a ``Gtk.DrawingArea``, so theme, shape,
opacity and colour changes are visible before you look away from the panel.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_NAME  # noqa: E402
from .config import (BACKDROPS, MODES, POSITIONS, _coerce,  # noqa: E402
                     load_config, update_config_file)
from .control import send_control  # noqa: E402
from .hyprland import make_window_tracker  # noqa: E402
from .palette import THEME_NAMES, build_palette  # noqa: E402
from .paths import CONFIG_PATH  # noqa: E402, F401  (documented default)
from .platform import IS_WINDOWS, windowed_python  # noqa: E402
from .view import EyesView  # noqa: E402

CSS = """
window.panel { background-color: #0a0e10; color: #d3e7dd; }
.preview { background-color: #0a0e10; }
.row-label { color: #9db8ac; }
.group-title { color: #8fe3bd; font-size: 11px; font-weight: 600; }
.value { color: #9fe6c0; font-family: monospace; font-size: 11px; }
.status { color: #7f9a8e; font-size: 11px; }
.status-warn { color: #d9b36c; font-size: 11px; }
.note { color: #62786f; font-size: 11px; }
button.flat-reset { padding: 2px 8px; }
"""


class _StillCursor:
    """A pointer that never moves, so the preview looks straight ahead."""

    def pos(self):
        return None


def _send(command: str) -> str | None:
    """Send one control command; None when the app is not running."""
    return send_control(command, timeout=1.5)


def _ctl_text(value) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:g}"
    if value == "":
        return "none"
    return str(value)


def _hex_to_rgba(value: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    rgba.parse(value)
    return rgba


def _rgba_to_hex(rgba: Gdk.RGBA) -> str:
    return "#%02x%02x%02x" % (
        max(0, min(255, round(rgba.red * 255))),
        max(0, min(255, round(rgba.green * 255))),
        max(0, min(255, round(rgba.blue * 255))),
    )


def _colour_hex(colour) -> str:
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, round(channel * 255))) for channel in colour)


def _install_css() -> None:
    display = Gdk.Display.get_default()
    if display is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_string(CSS)
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class Panel:
    """The settings window: widgets bound to the config keys they edit."""

    def __init__(self, app: Gtk.Application, config_path: Path) -> None:
        self.app = app
        self.config_path = config_path
        self.config = load_config(config_path)
        # Key commands go to the socket only when the panel edits the config
        # the running app reads; another config file is written directly (the
        # app's own watcher still picks that up while it runs).
        self._live = config_path.resolve() == CONFIG_PATH.resolve()
        self.running = False
        self._loading = True
        self._pending: dict[str, object] = {}
        self._flush_id = 0
        self._message_id = 0
        self._poll_id = 0
        self._quit_poll_id = 0
        self._start_poll_id = 0
        self.widgets: dict[str, object] = {}

        _install_css()
        self.window = Gtk.ApplicationWindow(application=app)
        self.window.set_title(f"{APP_NAME} settings")
        self.window.set_default_size(476, 630)
        # A normal, resizable window: it tiles like any other app window and
        # grows with the tile (float it with the compositor when you want).
        self.window.add_css_class("panel")
        self.window.connect("destroy", self._on_destroy)
        self._build()
        self._refresh()
        self._loading = False
        self._poll()
        self._poll_id = GLib.timeout_add(2000, self._poll)
        self.window.present()

    # -- construction ------------------------------------------------------ #

    def _build(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.window.set_child(root)

        preview = Gtk.Box()
        preview.add_css_class("preview")
        preview.set_size_request(-1, 176)
        preview.set_vexpand(True)
        self.area = Gtk.DrawingArea()
        self.area.set_hexpand(True)
        self.area.set_vexpand(True)
        self.area.set_draw_func(self._draw_preview)
        preview.append(self.area)
        root.append(preview)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)
        self.stack.set_margin_top(14)
        switcher = Gtk.StackSwitcher()
        switcher.set_stack(self.stack)
        switcher.set_halign(Gtk.Align.CENTER)
        root.append(switcher)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(400)
        scroller.set_vexpand(True)
        scroller.set_child(self.stack)
        root.append(scroller)

        self._build_look(self._page("look", "Look"))
        self._build_place(self._page("place", "Place"))
        self._build_behaviour(self._page("behaviour", "Life"))

        self.action_label = Gtk.Label(xalign=0.0)
        self.action_label.add_css_class("status")
        self.action_label.set_margin_top(6)
        self.action_label.set_margin_start(20)
        self.action_label.set_margin_end(20)
        root.append(self.action_label)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.set_margin_top(8)
        footer.set_margin_bottom(10)
        footer.set_margin_start(16)
        footer.set_margin_end(16)
        self.state_label = Gtk.Label(xalign=0.0)
        self.state_label.add_css_class("status")
        self.state_label.set_hexpand(True)
        footer.append(self.state_label)
        refresh = Gtk.Button(label="Refresh")
        refresh.set_tooltip_text("Re-read the config file")
        refresh.connect("clicked", self._on_refresh)
        footer.append(refresh)
        self.power_button = Gtk.Button(label="Start eyes")
        self.power_button.set_tooltip_text("Start neo-eyes in the background")
        self.power_button.connect("clicked", self._on_power)
        footer.append(self.power_button)
        root.append(footer)

    def _page(self, name: str, title: str) -> Gtk.Grid:
        grid = Gtk.Grid(column_spacing=14, row_spacing=5)
        grid.set_margin_top(12)
        grid.set_margin_bottom(8)
        grid.set_margin_start(20)
        grid.set_margin_end(20)
        self.stack.add_titled(grid, name, title)
        return grid

    def _row(self, grid: Gtk.Grid, row: int, label: str, widget: Gtk.Widget) -> None:
        name = Gtk.Label(label=label, xalign=0.0)
        name.add_css_class("row-label")
        name.set_hexpand(False)
        grid.attach(name, 0, row, 1, 1)
        widget.set_hexpand(True)
        widget.set_halign(Gtk.Align.FILL)
        grid.attach(widget, 1, row, 1, 1)

    def _group(self, grid: Gtk.Grid, row: int, title: str) -> int:
        label = Gtk.Label(label=title.upper(), xalign=0.0)
        label.add_css_class("group-title")
        if row:
            label.set_margin_top(6)
        grid.attach(label, 0, row, 2, 1)
        return row + 1

    def _drop_down(self, grid, row, label, key, names) -> int:
        widget = Gtk.DropDown.new_from_strings(list(names))
        widget.connect("notify::selected", self._on_drop_down, key, names)
        self._row(grid, row, label, widget)
        self.widgets[key] = widget
        return row + 1

    def _colour_row(self, grid, row, label, key, title, reset_tip) -> int:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        dialog = Gtk.ColorDialog(title=title)
        try:
            dialog.set_with_alpha(False)
        except AttributeError:
            pass
        button = Gtk.ColorDialogButton.new(dialog)
        button.set_valign(Gtk.Align.CENTER)
        button.connect("notify::rgba", self._on_colour, key)
        reset = Gtk.Button(label="auto")
        reset.add_css_class("flat-reset")
        reset.set_tooltip_text(reset_tip)
        reset.connect("clicked", self._on_colour_reset, key)
        box.append(button)
        box.append(reset)
        self._row(grid, row, label, box)
        self.widgets[key] = button
        return row + 1

    def _slider(self, grid, row, label, key, low, high, step,
                digits, fmt) -> int:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, low, high, step)
        scale.set_digits(digits)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        value_label = Gtk.Label(xalign=1.0)
        value_label.add_css_class("value")
        value_label.set_size_request(52, -1)
        scale.connect("value-changed", self._on_slider, key, value_label, fmt)
        box.append(scale)
        box.append(value_label)
        self._row(grid, row, label, box)
        self.widgets[key] = scale
        self.widgets[f"{key}:label"] = value_label
        return row + 1

    def _build_look(self, grid: Gtk.Grid) -> None:
        row = self._group(grid, 0, "Colour")
        row = self._drop_down(grid, row, "Theme", "theme", THEME_NAMES)
        row = self._colour_row(
            grid, row, "Accent", "accent", "Iris accent",
            "Use the theme's own accent")
        row = self._colour_row(
            grid, row, "Sclera", "sclera", "Sclera colour",
            "Use the iris-derived mint sclera")
        row = self._colour_row(
            grid, row, "Outline", "outline", "Outline colour",
            "Use the iris-derived forest outline")
        row = self._group(grid, row + 1, "Shape")
        size_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.width_spin = Gtk.SpinButton.new_with_range(120, 4000, 10)
        self.height_spin = Gtk.SpinButton.new_with_range(80, 2400, 10)
        self.width_spin.connect("value-changed", self._on_size)
        self.height_spin.connect("value-changed", self._on_size)
        size_box.append(self.width_spin)
        size_box.append(Gtk.Label(label="×"))
        size_box.append(self.height_spin)
        self._row(grid, row, "Size (px)", size_box)
        row += 1
        row = self._slider(grid, row, "Eye ratio", "eye_ratio",
                           0.6, 3.0, 0.01, 2, "{:.2f}")
        row = self._slider(grid, row, "Spread", "spread",
                           0.0, 0.6, 0.01, 2, "{:.2f}")
        row = self._slider(grid, row, "Pupil", "pupil",
                           0.2, 0.9, 0.01, 2, "{:.2f}")

    def _build_place(self, grid: Gtk.Grid) -> None:
        row = self._group(grid, 0, "Where it lives")
        row = self._drop_down(grid, row, "Mode", "mode", MODES)
        row = self._drop_down(grid, row, "Position", "position", POSITIONS)
        row = self._slider(grid, row, "Margin", "margin", 0, 400, 1, 0, "{:.0f}")
        row = self._drop_down(grid, row, "Backdrop", "backdrop", BACKDROPS)
        note = Gtk.Label(
            label="In fullscreen the pair is centred on the output, so "
                  "position and margin only apply to overlay. Backdrop "
                  "picks the stage in window mode: a soft iris-coloured "
                  "glow, or plain black.",
            xalign=0.0, wrap=True, max_width_chars=42)
        note.add_css_class("note")
        grid.attach(note, 0, row, 2, 1)
        row += 1

    def _build_behaviour(self, grid: Gtk.Grid) -> None:
        row = self._group(grid, 0, "Motion")
        row = self._slider(grid, row, "Frame rate", "fps", 10, 240, 1, 0, "{:.0f}")
        row = self._slider(grid, row, "Opacity", "opacity", 0.05, 1.0, 0.01, 2, "{:.2f}")
        row = self._slider(grid, row, "Doze after", "sleep_after", 0, 600, 5, 0, "{:.0f}s")
        row = self._group(grid, row + 1, "Toggles")
        toggles = Gtk.Grid(column_spacing=22, row_spacing=5)
        toggles.set_column_homogeneous(True)
        toggles.set_hexpand(True)
        pairs = (
            ("Blink", "blink"),
            ("Glance while still", "wander"),
            ("Look at active window", "follow_window"),
            ("Look at bar", "follow_bar"),
            ("Privacy shield", "privacy_shield"),
            ("Force eyes shut", "privacy_force"),
            ("Squint on click", "reactive"),
            ("Shadow", "shadow"),
            ("Click-through", "click_through"),
            ("Interactive in fullscreen", "interactive"),
            ("Reduced motion", "reduced_motion"),
        )
        for index, (label, key) in enumerate(pairs):
            cell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            cell.set_hexpand(True)
            name = Gtk.Label(label=label, xalign=0.0)
            name.add_css_class("row-label")
            name.set_hexpand(True)
            switch = Gtk.Switch()
            switch.set_halign(Gtk.Align.END)
            switch.connect("notify::active", self._on_switch, key)
            cell.append(name)
            cell.append(switch)
            toggles.attach(cell, index % 2, index // 2, 1, 1)
            self.widgets[key] = switch
        grid.attach(toggles, 0, row, 2, 1)
        row += 1
        privacy_note = Gtk.Label(
            label="Smart gaze and privacy detection read the focused Hyprland "
                  "window. Edit privacy_apps and privacy_titles in "
                  "config.toml or with ctl.",
            xalign=0.0, wrap=True, max_width_chars=42)
        privacy_note.add_css_class("note")
        grid.attach(privacy_note, 0, row, 2, 1)
        row += 1

    # -- state -> widgets -------------------------------------------------- #

    def _refresh(self) -> None:
        """Fill every widget from the current config (without echoing back)."""
        was_loading, self._loading = self._loading, True
        try:
            config = self.config
            defaults = self._palette_colours()
            for key, widget in self.widgets.items():
                if ":" in key:
                    continue
                value = getattr(config, key, None)
                if isinstance(widget, Gtk.DropDown):
                    names = {
                        "theme": THEME_NAMES, "mode": MODES,
                        "position": POSITIONS, "backdrop": BACKDROPS,
                    }[key]
                    if value in names:
                        widget.set_selected(names.index(value))
                elif isinstance(widget, Gtk.Scale):
                    widget.set_value(float(value))
                    self._set_scale_label(key, float(value))
                elif isinstance(widget, Gtk.Switch):
                    widget.set_active(bool(value))
                elif isinstance(widget, Gtk.ColorDialogButton):
                    colour = getattr(config, key, "") or defaults[key]
                    widget.set_rgba(_hex_to_rgba(colour))
            width, height = self._parse_size(config.size)
            self.width_spin.set_value(width)
            self.height_spin.set_value(height)
            self.area.queue_draw()
        finally:
            self._loading = was_loading

    def _palette_colours(self) -> dict[str, str]:
        try:
            palette = build_palette(self.config)
        except Exception:
            return {"accent": "#4aa3ff", "sclera": "#e8f6ef",
                    "outline": "#0a2418"}
        return {
            "accent": _colour_hex(palette.accent),
            "sclera": _colour_hex(palette.sclera_hi),
            "outline": _colour_hex(palette.outline),
        }

    def _set_scale_label(self, key: str, value: float) -> None:
        label = self.widgets.get(f"{key}:label")
        if isinstance(label, Gtk.Label):
            if key == "sleep_after":
                label.set_text(f"{value:.0f}s")
            elif key in ("margin", "fps"):
                label.set_text(f"{value:.0f}")
            else:
                label.set_text(f"{value:.2f}")

    @staticmethod
    def _parse_size(text: str) -> tuple[int, int]:
        try:
            width, height = (int(part) for part in str(text).lower().split("x", 1))
        except ValueError:
            return 360, 170
        return width, height

    # -- widgets -> config ------------------------------------------------- #

    def _change(self, key: str, value) -> None:
        if self._loading:
            return
        try:
            coerced = _coerce(key, value)
        except (TypeError, ValueError) as error:
            self._flash(f"{key}: {error}", warn=True)
            return
        if getattr(self.config, key, None) == coerced:
            # An echo from a widget we just filled in: nothing changed.
            return
        setattr(self.config, key, coerced)
        self.area.queue_draw()
        text = _ctl_text(coerced)
        reply = _send(f"{key} {text}") if self._live else None
        if reply is None:
            try:
                update_config_file(self.config_path, {key: coerced})
            except OSError as error:
                self._flash(f"cannot save: {error}", warn=True)
                return
            if not self.running:
                self._set_state("○ not running — saved to config", warn=True)
            self._flash(f"{key} = {text}")
        elif reply.startswith("error"):
            self._flash(reply, warn=True)
        else:
            self._flash(f"{key} = {text}")

    def _queue(self, key: str, value, delay: int = 200) -> None:
        if self._loading:
            return
        self._pending[key] = value
        if not self._flush_id:
            self._flush_id = GLib.timeout_add(delay, self._flush)

    def _flush(self) -> bool:
        self._flush_id = 0
        pending, self._pending = self._pending, {}
        for key, value in pending.items():
            self._change(key, value)
        return False

    def _on_drop_down(self, widget, _pspec, key, names) -> None:
        if self._loading:
            return
        index = widget.get_selected()
        if 0 <= index < len(names):
            self._change(key, names[index])
            if key == "theme":
                for colour_key in ("accent", "sclera", "outline"):
                    if not getattr(self.config, colour_key, ""):
                        self._refresh_colour_swatch(colour_key)

    def _on_slider(self, widget, key, label, fmt) -> None:
        if self._loading:
            return
        raw = widget.get_value()
        if key in ("sleep_after", "margin", "fps"):
            value = int(round(raw))
            label.set_text(f"{value:.0f}" + ("s" if key == "sleep_after" else ""))
        else:
            value = round(float(raw), 2)
            label.set_text(fmt.format(value))
        self._queue(key, value)

    def _on_switch(self, widget, _pspec, key) -> None:
        if self._loading:
            return
        self._change(key, bool(widget.get_active()))

    def _on_size(self, _widget) -> None:
        if self._loading:
            return
        width = int(self.width_spin.get_value())
        height = int(self.height_spin.get_value())
        self._queue("size", f"{width}x{height}", delay=350)

    def _on_colour(self, widget, _pspec, key) -> None:
        if self._loading:
            return
        self._change(key, _rgba_to_hex(widget.get_rgba()))

    def _on_colour_reset(self, _button, key) -> None:
        self._change(key, "none")
        self._refresh_colour_swatch(key)

    def _refresh_colour_swatch(self, key: str) -> None:
        widget = self.widgets.get(key)
        if not isinstance(widget, Gtk.ColorDialogButton):
            return
        was_loading, self._loading = self._loading, True
        colour = getattr(self.config, key, "") or self._palette_colours()[key]
        widget.set_rgba(_hex_to_rgba(colour))
        self._loading = was_loading

    # -- preview ----------------------------------------------------------- #

    def _draw_preview(self, _area, cr, width: int, height: int) -> None:
        view = EyesView(self.config, build_palette(self.config),
                        _StillCursor(),
                        make_window_tracker("neo-eyes-panel"))
        view.width, view.height = float(width), float(height)
        view.look = [(0.0, 0.0), (0.0, 0.0)]
        view.draw(None, cr, width, height)

    # -- app status -------------------------------------------------------- #

    def _poll(self) -> bool:
        reply = _send("status")
        self.running = reply is not None
        if reply is None:
            self.power_button.set_label("Start eyes")
            self.power_button.set_tooltip_text("Start neo-eyes in the background")
            self._set_state(f"○ {APP_NAME} is not running — changes go to the config")
        else:
            self.power_button.set_label("Quit eyes")
            self.power_button.set_tooltip_text("Stop the running neo-eyes")
            pid = ""
            mood = ""
            for line in reply.splitlines():
                if "(pid " in line:
                    pid = line.split("(pid ", 1)[1].rstrip(")")
                if line.startswith("mood"):
                    mood = line.split(None, 1)[1].split("(")[0].strip()
            detail = f" · {mood}" if mood else ""
            self._set_state(f"● {APP_NAME} is running (pid {pid}){detail}")
        return True

    def _set_state(self, text: str, warn: bool = False) -> None:
        self.state_label.set_text(text)
        self.state_label.remove_css_class("status")
        self.state_label.remove_css_class("status-warn")
        self.state_label.add_css_class("status-warn" if warn else "status")

    def _flash(self, text: str, warn: bool = False) -> None:
        self.action_label.set_text(text)
        self.action_label.remove_css_class("status")
        self.action_label.remove_css_class("status-warn")
        self.action_label.add_css_class("status-warn" if warn else "status")
        if self._message_id:
            GLib.source_remove(self._message_id)
        self._message_id = GLib.timeout_add(2600, self._clear_flash)

    def _clear_flash(self) -> bool:
        self._message_id = 0
        self.action_label.set_text("")
        return False

    # -- buttons ----------------------------------------------------------- #

    def _on_refresh(self, _button) -> None:
        self.config = load_config(self.config_path)
        self._refresh()
        self._flash("reloaded from config")

    def _on_power(self, _button) -> None:
        if self.running:
            self._stop_eyes()
        else:
            self._start_eyes()

    def _stop_eyes(self) -> None:
        reply = _send("quit")
        if reply is None:
            self._flash("neo-eyes is not running", warn=True)
        else:
            self._flash("neo-eyes stopped")
        if self._quit_poll_id:
            GLib.source_remove(self._quit_poll_id)
        self._quit_poll_id = GLib.timeout_add(160, self._poll_after_quit)

    def _start_eyes(self) -> None:
        """Launch the app detached, like nohup, but without a shell."""
        script = Path(__file__).resolve().parent.parent / "neo_eyes.py"
        arguments = [windowed_python(), str(script), "--config",
                     str(self.config_path)]
        options = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
            "cwd": str(script.parent),
        }
        if IS_WINDOWS:
            options["creationflags"] = (subprocess.DETACHED_PROCESS
                                        | subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            options["start_new_session"] = True
        try:
            process = subprocess.Popen(arguments, **options)
        except OSError as error:
            self._flash(f"cannot start: {error}", warn=True)
            return
        self._flash("starting neo-eyes…")
        if self._start_poll_id:
            GLib.source_remove(self._start_poll_id)
        self._start_poll_id = GLib.timeout_add(700, self._check_started,
                                               process)

    def _check_started(self, process) -> bool:
        self._start_poll_id = 0
        self._poll()
        code = process.poll()
        if code is None:
            self._flash("neo-eyes started in the background")
        else:
            self._flash(f"neo-eyes exited with code {code}", warn=True)
        return False

    def _poll_after_quit(self) -> bool:
        self._quit_poll_id = 0
        self._poll()
        return False

    def _on_destroy(self, _window) -> None:
        for source in (self._flush_id, self._message_id, self._poll_id,
                       self._quit_poll_id, self._start_poll_id):
            if source:
                GLib.source_remove(source)
        self._flush_id = self._message_id = self._poll_id = 0
        self._quit_poll_id = self._start_poll_id = 0
        self.app.quit()


def run_panel(arguments: list[str]) -> int:
    config_path = CONFIG_PATH
    if arguments:
        if len(arguments) == 2 and arguments[0] == "--config":
            config_path = Path(arguments[1])
        else:
            print("usage: neo_eyes.py panel [--config PATH]", flush=True)
            return 2

    app = Gtk.Application(application_id="dev.neo.eyes.panel")
    app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)

    def on_activate(application):
        Panel(application, config_path)

    app.connect("activate", on_activate)
    return app.run(None)
