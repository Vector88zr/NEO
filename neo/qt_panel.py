"""The Qt settings panel used on Windows.

    python neo_eyes.py panel

The same window as ``neo/panel.py`` (GTK 4 on Linux) but built with PySide6,
so the Windows install needs no GTK runtime.  It edits the same config file
and talks to the running instance over the same control channel; the preview
is the real cairo renderer drawn into a QImage.
"""

from __future__ import annotations

import subprocess
import sys
from functools import partial
from pathlib import Path

import cairo
from PySide6.QtCore import QLocale, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox,
                               QColorDialog, QComboBox, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QSlider, QSpinBox, QTabWidget, QVBoxLayout,
                               QWidget)

from . import APP_NAME
from .config import (BACKDROPS, MODES, POSITIONS, _coerce, load_config,
                     update_config_file)
from .control import send_control
from .hyprland import make_window_tracker
from .palette import THEME_NAMES, build_palette
from .paths import CONFIG_PATH
from .platform import IS_WINDOWS, windowed_python
from .view import EyesView

STYLE = """
QWidget { background-color: #0a0e10; color: #d3e7dd; font-size: 12px; }
QTabWidget::pane { border: 1px solid #1c2a25; top: -1px; }
QTabBar::tab { background: #101815; color: #9db8ac; padding: 6px 16px;
               border: 1px solid #1c2a25; border-bottom: none; }
QTabBar::tab:selected { background: #16231e; color: #9fe6c0; }
QComboBox, QSpinBox, QPushButton { background: #121c18;
    border: 1px solid #24362e; border-radius: 4px; padding: 3px 6px;
    color: #d3e7dd; }
QComboBox QAbstractItemView { background: #121c18; color: #d3e7dd;
    selection-background-color: #24463a; }
QPushButton:hover { border-color: #3d6656; }
QSlider::groove:horizontal { height: 4px; background: #1c2a25;
    border-radius: 2px; }
QSlider::sub-page:horizontal { background: #4f9a7c; border-radius: 2px; }
QSlider::handle:horizontal { width: 12px; margin: -5px 0;
    background: #8fe3bd; border-radius: 6px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #355246;
    border-radius: 3px; background: #121c18; }
QCheckBox::indicator:checked { background: #8fe3bd; }
"""


class _StillCursor:
    """A pointer that never moves, so the preview looks straight ahead."""

    def pos(self):
        return None

    @property
    def error(self):
        return ""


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


def _colour_hex(colour) -> str:
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, round(channel * 255))) for channel in colour)


class _Preview(QWidget):
    """The live eyes preview, painted by the real cairo renderer."""

    def __init__(self, panel: "Panel") -> None:
        super().__init__()
        self._panel = panel
        self.setMinimumHeight(176)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self._image: QImage | None = None
        self._surface: cairo.ImageSurface | None = None
        self._buffer = None
        self._buffer_key: tuple | None = None

    def _ensure_buffer(self, width: int, height: int) -> QImage:
        dpr = float(self.devicePixelRatioF()) or 1.0
        key = (width, height, round(dpr, 4))
        if key == self._buffer_key and self._image is not None:
            return self._image
        pixel_width = max(1, int(round(width * dpr)))
        pixel_height = max(1, int(round(height * dpr)))
        image = QImage(pixel_width, pixel_height,
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(dpr)
        image.fill(Qt.GlobalColor.transparent)
        buffer = image.bits()
        surface = cairo.ImageSurface.create_for_data(
            buffer, cairo.FORMAT_ARGB32, pixel_width, pixel_height,
            image.bytesPerLine())
        self._image = image
        self._buffer = buffer
        self._surface = surface
        self._buffer_key = key
        return image

    def paintEvent(self, _event) -> None:
        width = max(1, self.width())
        height = max(1, self.height())
        image = self._ensure_buffer(width, height)
        dpr = float(self.devicePixelRatioF()) or 1.0
        config = self._panel.config
        view = EyesView(config, build_palette(config), _StillCursor(),
                        make_window_tracker("neo-eyes-panel"))
        view.width, view.height = float(width), float(height)
        view.look = [(0.0, 0.0), (0.0, 0.0)]
        cr = cairo.Context(self._surface)
        cr.save()
        cr.scale(dpr, dpr)
        view.draw(None, cr, width, height)
        cr.restore()
        self._surface.flush()
        painter = QPainter(self)
        painter.fillRect(0, 0, width, height, QColor("#0a0e10"))
        painter.drawImage(0, 0, image)
        painter.end()


class Panel(QWidget):
    """The settings window: widgets bound to the config keys they edit."""

    def __init__(self, config_path: Path) -> None:
        super().__init__()
        self.config_path = config_path
        self.config = load_config(config_path)
        self._live = config_path.resolve() == CONFIG_PATH.resolve()
        self.running = False
        self._loading = True
        self._pending: dict[str, object] = {}
        self._factors: dict[str, float] = {}
        self._names: dict[str, tuple[str, ...]] = {}
        self.widgets: dict[str, object] = {}

        self.setWindowTitle(f"{APP_NAME} settings")
        self.resize(476, 630)
        self.setStyleSheet(STYLE)

        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.timeout.connect(self._flush)
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._clear_flash)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(2000)
        self._poll_timer.timeout.connect(self._poll)

        self._build()
        self._refresh()
        self._loading = False
        self._poll()
        self._poll_timer.start()

    # -- construction ------------------------------------------------------ #

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.preview = _Preview(self)
        root.addWidget(self.preview, 1)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 2)

        self.action_label = QLabel("")
        self.action_label.setContentsMargins(20, 4, 20, 0)
        root.addWidget(self.action_label)

        footer = QHBoxLayout()
        footer.setContentsMargins(16, 8, 16, 10)
        footer.setSpacing(8)
        self.state_label = QLabel("")
        footer.addWidget(self.state_label, 1)
        refresh = QPushButton("Refresh")
        refresh.setToolTip("Re-read the config file")
        refresh.clicked.connect(self._on_refresh)
        footer.addWidget(refresh)
        self.power_button = QPushButton("Start eyes")
        self.power_button.setToolTip("Start neo-eyes in the background")
        self.power_button.clicked.connect(self._on_power)
        footer.addWidget(self.power_button)
        root.addLayout(footer)

        self._build_look(self._page("Look"))
        self._build_place(self._page("Place"))
        self._build_behaviour(self._page("Life"))

    def _page(self, title: str) -> QGridLayout:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 12, 20, 8)
        layout.setSpacing(0)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addStretch(1)
        self.tabs.addTab(page, title)
        return grid

    def _row(self, grid: QGridLayout, row: int, label: str, widget) -> None:
        name = QLabel(label)
        name.setStyleSheet("color: #9db8ac;")
        grid.addWidget(name, row, 0)
        grid.addWidget(widget, row, 1)

    def _group(self, grid: QGridLayout, row: int, title: str) -> int:
        label = QLabel(title.upper())
        label.setStyleSheet(
            "color: #8fe3bd; font-size: 11px; font-weight: 600;")
        if row:
            label.setContentsMargins(0, 6, 0, 0)
        grid.addWidget(label, row, 0, 1, 2)
        return row + 1

    def _drop_down(self, grid, row, label, key, names) -> int:
        names = tuple(names)
        self._names[key] = names
        widget = QComboBox()
        widget.addItems(list(names))
        widget.currentIndexChanged.connect(
            partial(self._on_drop_down, key=key))
        self._row(grid, row, label, widget)
        self.widgets[key] = widget
        return row + 1

    def _colour_row(self, grid, row, label, key, title, reset_tip) -> int:
        box = QWidget()
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        button = QPushButton()
        button.setMinimumWidth(72)
        button.setToolTip(title)
        button.clicked.connect(partial(self._on_colour, key=key, title=title))
        reset = QPushButton("auto")
        reset.setToolTip(reset_tip)
        reset.clicked.connect(partial(self._on_colour_reset, key=key))
        layout.addWidget(button)
        layout.addWidget(reset)
        layout.addStretch(1)
        self._row(grid, row, label, box)
        self.widgets[key] = button
        return row + 1

    def _slider(self, grid, row, label, key, low, high, step,
                digits, fmt, factor) -> int:
        box = QWidget()
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(int(round(low * factor)), int(round(high * factor)))
        slider.setSingleStep(max(1, int(round(step * factor))))
        slider.setPageStep(max(1, int(round(step * factor * 10))))
        value_label = QLabel("")
        value_label.setMinimumWidth(44)
        value_label.setAlignment(Qt.AlignmentFlag.AlignRight
                                 | Qt.AlignmentFlag.AlignVCenter)
        value_label.setStyleSheet("color: #9fe6c0; font-family: monospace;")
        slider.valueChanged.connect(partial(self._on_slider, key=key))
        layout.addWidget(slider, 1)
        layout.addWidget(value_label)
        self._row(grid, row, label, box)
        self._factors[key] = factor
        self.widgets[key] = slider
        self.widgets[f"{key}:label"] = value_label
        return row + 1

    def _build_look(self, grid: QGridLayout) -> None:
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
        size_box = QWidget()
        size_layout = QHBoxLayout(size_box)
        size_layout.setContentsMargins(0, 0, 0, 0)
        size_layout.setSpacing(6)
        self.width_spin = QSpinBox()
        self.width_spin.setRange(120, 4000)
        self.width_spin.setSingleStep(10)
        self.height_spin = QSpinBox()
        self.height_spin.setRange(80, 2400)
        self.height_spin.setSingleStep(10)
        for spin in (self.width_spin, self.height_spin):
            # Keep the English UI's digits in ASCII on localised Windows.
            spin.setLocale(QLocale(QLocale.Language.C))
            spin.setAlignment(Qt.AlignmentFlag.AlignRight
                              | Qt.AlignmentFlag.AlignVCenter)
            spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            spin.setToolTip("Type a value or scroll the mouse wheel")
            spin.setMinimumWidth(112)
        self.width_spin.valueChanged.connect(self._on_size)
        self.height_spin.valueChanged.connect(self._on_size)
        size_layout.addWidget(self.width_spin)
        size_layout.addWidget(QLabel("×"))
        size_layout.addWidget(self.height_spin)
        size_layout.addStretch(1)
        self._row(grid, row, "Size (px)", size_box)
        row += 1
        row = self._slider(grid, row, "Eye ratio", "eye_ratio",
                           0.6, 3.0, 0.01, 2, "{:.2f}", 100.0)
        row = self._slider(grid, row, "Spread", "spread",
                           0.0, 0.6, 0.01, 2, "{:.2f}", 100.0)
        row = self._slider(grid, row, "Pupil", "pupil",
                           0.2, 0.9, 0.01, 2, "{:.2f}", 100.0)

    def _build_place(self, grid: QGridLayout) -> None:
        row = self._group(grid, 0, "Where it lives")
        row = self._drop_down(grid, row, "Mode", "mode", MODES)
        row = self._drop_down(grid, row, "Position", "position", POSITIONS)
        row = self._slider(grid, row, "Margin", "margin", 0, 400, 1, 0,
                           "{:.0f}", 1.0)
        row = self._drop_down(grid, row, "Backdrop", "backdrop", BACKDROPS)
        note = QLabel(
            "In fullscreen the pair is centred on the output, so position and "
            "margin only apply to overlay. Backdrop picks the stage in window "
            "mode: a soft iris-coloured glow, or plain black.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #62786f; font-size: 11px;")
        grid.addWidget(note, row, 0, 1, 2)
        row += 1

    def _build_behaviour(self, grid: QGridLayout) -> None:
        row = self._group(grid, 0, "Motion")
        row = self._slider(grid, row, "Frame rate", "fps", 10, 240, 1, 0,
                           "{:.0f}", 1.0)
        row = self._slider(grid, row, "Opacity", "opacity", 0.05, 1.0,
                           0.01, 2, "{:.2f}", 100.0)
        row = self._slider(grid, row, "Doze after", "sleep_after",
                           0, 600, 5, 0, "{:.0f}s", 1.0)
        row = self._group(grid, row + 1, "Toggles")
        toggles = QGridLayout()
        toggles.setHorizontalSpacing(22)
        toggles.setVerticalSpacing(5)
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
            checkbox = QCheckBox(label)
            checkbox.toggled.connect(partial(self._on_switch, key=key))
            toggles.addWidget(checkbox, index // 2, index % 2)
            self.widgets[key] = checkbox
        holder = QWidget()
        holder.setLayout(toggles)
        grid.addWidget(holder, row, 0, 1, 2)
        row += 1
        privacy_note = QLabel(
            "Smart gaze reads the focused window on Linux/Hyprland; "
            "privacy_apps and privacy_titles live in config.toml or ctl.")
        privacy_note.setWordWrap(True)
        privacy_note.setStyleSheet("color: #62786f; font-size: 11px;")
        grid.addWidget(privacy_note, row, 0, 1, 2)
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
                if isinstance(widget, QComboBox):
                    names = self._names[key]
                    if value in names:
                        widget.setCurrentIndex(names.index(value))
                elif isinstance(widget, QSlider):
                    factor = self._factors[key]
                    widget.setValue(int(round(float(value) * factor)))
                    self._set_scale_label(key)
                elif isinstance(widget, QCheckBox):
                    widget.setChecked(bool(value))
                elif isinstance(widget, QPushButton):
                    colour = getattr(config, key, "") or defaults[key]
                    self._paint_swatch(key, colour)
            width, height = self._parse_size(config.size)
            self.width_spin.setValue(width)
            self.height_spin.setValue(height)
            self.preview.update()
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

    def _paint_swatch(self, key: str, colour: str) -> None:
        widget = self.widgets.get(key)
        if not isinstance(widget, QPushButton):
            return
        qcolor = QColor(colour)
        luminance = (0.2126 * qcolor.redF() + 0.7152 * qcolor.greenF()
                     + 0.0722 * qcolor.blueF())
        text = "#ffffff" if luminance < 0.55 else "#0a0e10"
        widget.setText(colour)
        widget.setStyleSheet(
            f"QPushButton {{ background-color: {colour}; color: {text}; "
            "border: 1px solid #24362e; border-radius: 4px; padding: 3px 6px; "
            "font-family: monospace; }")

    def _set_scale_label(self, key: str) -> None:
        slider = self.widgets.get(key)
        label = self.widgets.get(f"{key}:label")
        if not isinstance(slider, QSlider) or not isinstance(label, QLabel):
            return
        factor = self._factors[key]
        value = slider.value() / factor
        if key == "sleep_after":
            label.setText(f"{value:.0f}s")
        elif factor == 1.0:
            label.setText(f"{value:.0f}")
        else:
            label.setText(f"{value:.2f}")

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
            return
        setattr(self.config, key, coerced)
        self.preview.update()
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
        self._flush_timer.start(delay)

    def _flush(self) -> None:
        pending, self._pending = self._pending, {}
        for key, value in pending.items():
            self._change(key, value)

    def _slider_value(self, key: str, raw: int):
        factor = self._factors[key]
        if factor == 1.0:
            return int(round(raw))
        return round(raw / factor, 2)

    def _on_drop_down(self, index: int, key: str) -> None:
        if self._loading:
            return
        names = self._names[key]
        if 0 <= index < len(names):
            self._change(key, names[index])
            if key == "theme":
                defaults = self._palette_colours()
                for colour_key in ("accent", "sclera", "outline"):
                    if not getattr(self.config, colour_key, ""):
                        self._paint_swatch(colour_key, defaults[colour_key])

    def _on_slider(self, raw: int, key: str) -> None:
        if self._loading:
            return
        self._set_scale_label(key)
        self._queue(key, self._slider_value(key, raw))

    def _on_switch(self, checked: bool, key: str) -> None:
        if self._loading:
            return
        self._change(key, bool(checked))

    def _on_size(self, _value: int) -> None:
        if self._loading:
            return
        width = int(self.width_spin.value())
        height = int(self.height_spin.value())
        self._queue("size", f"{width}x{height}", delay=350)

    def _on_colour(self, _checked: bool = False, key: str = "",
                   title: str = "") -> None:
        if self._loading:
            return
        defaults = self._palette_colours()
        current = getattr(self.config, key, "") or defaults[key]
        chosen = QColorDialog.getColor(QColor(current), self, title)
        if not chosen.isValid():
            return
        colour = chosen.name().lower()
        self._change(key, colour)
        self._paint_swatch(key, colour)

    def _on_colour_reset(self, _checked: bool = False, key: str = "") -> None:
        self._change(key, "none")
        self._paint_swatch(key, self._palette_colours()[key])

    # -- app status -------------------------------------------------------- #

    def _poll(self) -> None:
        reply = _send("status")
        self.running = reply is not None
        if reply is None:
            self.power_button.setText("Start eyes")
            self.power_button.setToolTip("Start neo-eyes in the background")
            self._set_state(f"○ {APP_NAME} is not running — changes go to the config")
        else:
            self.power_button.setText("Quit eyes")
            self.power_button.setToolTip("Stop the running neo-eyes")
            pid = ""
            mood = ""
            for line in reply.splitlines():
                if "(pid " in line:
                    pid = line.split("(pid ", 1)[1].rstrip(")")
                if line.startswith("mood"):
                    mood = line.split(None, 1)[1].split("(")[0].strip()
            detail = f" · {mood}" if mood else ""
            self._set_state(f"● {APP_NAME} is running (pid {pid}){detail}")

    def _set_state(self, text: str, warn: bool = False) -> None:
        self.state_label.setText(text)
        colour = "#d9b36c" if warn else "#7f9a8e"
        self.state_label.setStyleSheet(f"color: {colour}; font-size: 11px;")

    def _flash(self, text: str, warn: bool = False) -> None:
        colour = "#d9b36c" if warn else "#7f9a8e"
        self.action_label.setText(text)
        self.action_label.setStyleSheet(f"color: {colour}; font-size: 11px;")
        self._flash_timer.start(2600)

    def _clear_flash(self) -> None:
        self.action_label.setText("")

    # -- buttons ----------------------------------------------------------- #

    def _on_refresh(self) -> None:
        self.config = load_config(self.config_path)
        self._refresh()
        self._flash("reloaded from config")

    def _on_power(self) -> None:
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
        QTimer.singleShot(160, self._poll)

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
        QTimer.singleShot(700, partial(self._check_started, process))

    def _check_started(self, process) -> None:
        self._poll()
        code = process.poll()
        if code is None:
            self._flash("neo-eyes started in the background")
        else:
            self._flash(f"neo-eyes exited with code {code}", warn=True)

    def closeEvent(self, event) -> None:
        self._poll_timer.stop()
        self._flush_timer.stop()
        self._flash_timer.stop()
        event.accept()


def run_panel(arguments: list[str]) -> int:
    config_path = CONFIG_PATH
    if arguments:
        if len(arguments) == 2 and arguments[0] == "--config":
            config_path = Path(arguments[1])
        else:
            print("usage: neo_eyes.py panel [--config PATH]", flush=True)
            return 2

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance()
    if app is None:
        app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(True)
    panel = Panel(config_path)
    panel.show()
    panel.raise_()
    panel.activateWindow()
    return app.exec()
