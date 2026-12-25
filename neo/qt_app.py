"""QtApp: the Windows window backend (PySide6) around the shared core.

The eyes are still painted by the cairo renderer; Qt only owns the top-level
window, display scaling, input events, timers and the application loop.
Each frame is painted by cairo into a QImage's backing buffer, which is then
blitted once by Qt.  Pointer and window coordinates both come from Qt's
logical coordinate space, so the gaze stays aligned with the eyes at any
Windows display scaling.
"""

from __future__ import annotations

import signal
import sys
import time

import cairo
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import (QColor, QCursor, QGuiApplication, QImage,
                           QKeyEvent, QPainter)
from PySide6.QtWidgets import QApplication, QWidget

from . import APP_NAME
from .config import Config, parse_size
from .runtime import AppBase
from .util import log


class _QtCursor:
    """The global pointer in Qt's logical virtual-desktop coordinates."""

    def __init__(self) -> None:
        self._last_error = ""

    def pos(self) -> tuple[float, float] | None:
        point = QCursor.pos()
        return float(point.x()), float(point.y())

    @property
    def error(self) -> str:
        return self._last_error


class _QtWindowTracker:
    """The top-level widget's global rectangle in logical pixels."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.rect: tuple[float, float, float, float] | None = None
        self._window = None

    def bind_window(self, window) -> None:
        self._window = window

    def refresh(self) -> None:
        window = self._window
        if window is None or not window.isVisible():
            return
        origin = window.mapToGlobal(QPoint(0, 0))
        self.rect = (float(origin.x()), float(origin.y()),
                     float(window.width()), float(window.height()))


class _EyesWidget(QWidget):
    """The top-level window: paints the cairo frame and forwards input."""

    def __init__(self, app: "QtApp") -> None:
        super().__init__()
        self._app = app
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(120, 80)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._image: QImage | None = None
        self._surface: cairo.ImageSurface | None = None
        self._buffer = None
        self._buffer_key: tuple | None = None

    def _ensure_buffer(self, width: int, height: int):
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
        # Keep the memoryview and the QImage alive as long as the surface
        # points at their pixels.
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
        cr = cairo.Context(self._surface)
        cr.save()
        cr.scale(dpr, dpr)
        self._app.view.draw(None, cr, width, height)
        cr.restore()
        self._surface.flush()
        painter = QPainter(self)
        # The stage fills the whole window in window mode; outside it the
        # surface is transparent, so paint the window black like the GTK
        # backend's .scene CSS does.
        painter.fillRect(0, 0, width, height, QColor(0, 0, 0))
        painter.drawImage(0, 0, image)
        painter.end()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._app._on_widget_resized()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._app._on_window_state_changed(self.isFullScreen())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._app._handle_key(event.key()):
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._app.view.squint()
            self._app._request_redraw()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._app.view.squint()
            self._app._toggle_window_fullscreen()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def closeEvent(self, event) -> None:
        self._app.quit()
        event.accept()


class QtApp(AppBase):
    """The Qt window shell used on Windows."""

    def __init__(self, config: Config, config_path, overrides: dict,
                 demo: bool = False, duration: float = 0.0) -> None:
        super().__init__(config, config_path, overrides, demo, duration)
        self.app: QApplication | None = None
        self.window: _EyesWidget | None = None
        self._frame_timer: QTimer | None = None
        self._idle_timer: QTimer | None = None
        self._control_timer: QTimer | None = None
        self._track_timer: QTimer | None = None
        self._config_timer: QTimer | None = None

    # -- backend hooks ----------------------------------------------------- #

    def _make_cursor(self):
        return _QtCursor()

    def _make_window_tracker(self):
        return _QtWindowTracker(APP_NAME)

    def _request_redraw(self) -> None:
        if self.window is not None:
            self.window.update()

    def _set_opacity(self, value: float) -> None:
        if self.window is not None:
            self.window.setWindowOpacity(max(0.0, min(1.0, float(value))))

    def _window_size(self) -> tuple[int, int]:
        if self.window is None:
            return parse_size(self.config.size)
        return self.window.width(), self.window.height()

    def _stop_loop(self) -> None:
        if self.app is not None:
            self.app.quit()

    def _request_quit(self) -> None:
        QTimer.singleShot(0, self.quit)

    def _schedule_track(self, delay_ms: int) -> None:
        QTimer.singleShot(delay_ms, self._track_window)

    def _start_control_accept(self) -> None:
        try:
            self._server.setblocking(False)
        except OSError:
            pass
        timer = QTimer(self.app)
        timer.setInterval(50)
        timer.timeout.connect(self._poll_control)
        timer.start()
        self._control_timer = timer

    def _stop_control_accept(self) -> None:
        if self._control_timer is not None:
            self._control_timer.stop()
            self._control_timer = None

    # -- lifecycle --------------------------------------------------------- #

    def run(self) -> int:
        self._layer_shell = False
        self._sync_view_mode()
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        app = QApplication.instance()
        if app is None:
            app = QApplication([sys.argv[0]])
        self.app = app
        app.setApplicationName(APP_NAME)
        app.setQuitOnLastWindowClosed(True)

        if not self._acquire_control_socket():
            return 1

        if self.config.mode != "window":
            log("windows: overlay/fullscreen need layer-shell; "
                "running in window mode")

        self._build_window()
        self._home_monitor = None
        self._set_opacity(self.config.opacity)
        self.window.show()

        QTimer.singleShot(400, self._track_window)
        self._track_timer = QTimer(app)
        self._track_timer.setInterval(1000)
        self._track_timer.timeout.connect(self._track_window_periodic)
        self._track_timer.start()
        self._config_timer = QTimer(app)
        self._config_timer.setInterval(500)
        self._config_timer.timeout.connect(self._watch_config)
        self._config_timer.start()
        if self.duration > 0:
            QTimer.singleShot(int(self.duration * 1000), self.quit)

        for name in ("SIGINT", "SIGTERM"):
            signum = getattr(signal, name, None)
            if signum is not None:
                try:
                    signal.signal(signum, lambda *_args: self._request_quit())
                except (OSError, ValueError):
                    pass

        self._start_tick()
        try:
            app.exec()
        finally:
            self._shutdown()
        return 0

    def _shutdown(self) -> None:
        for timer in (self._frame_timer, self._idle_timer,
                      self._control_timer, self._track_timer,
                      self._config_timer):
            if timer is not None:
                timer.stop()
        self._release_control_socket()
        if self.window is not None:
            self.window.close()

    def _build_window(self) -> None:
        self.window = _EyesWidget(self)
        self.tracker.bind_window(self.window)
        self._window_fullscreen = False
        self._apply_size()
        self._apply_input_region()
        self._start_tick()

    # -- animation --------------------------------------------------------- #

    def _frame_interval_ms(self) -> int:
        return max(4, int(1000 / max(10, min(240, self.config.fps))))

    def _start_tick(self) -> None:
        if self._paused_reason is not None or self.app is None:
            return
        if self._frame_timer is None:
            timer = QTimer(self.app)
            timer.setTimerType(Qt.TimerType.CoarseTimer)
            timer.timeout.connect(self._on_frame)
            self._frame_timer = timer
        self._frame_timer.setInterval(self._frame_interval_ms())
        if not self._frame_timer.isActive():
            self._frame_timer.start()

    def _stop_frame(self) -> None:
        if self._frame_timer is not None:
            self._frame_timer.stop()

    def _start_idle_poll(self) -> None:
        if self._idle_timer is None and self.app is not None:
            timer = QTimer(self.app)
            timer.setInterval(100)
            timer.timeout.connect(self._on_idle_poll)
            self._idle_timer = timer
        if self._idle_timer is not None and not self._idle_timer.isActive():
            self._idle_timer.start()

    def _stop_idle_poll(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.stop()

    def _on_frame(self) -> None:
        if self._advance(time.monotonic()):
            return
        self._stop_frame()
        self._start_idle_poll()

    def _on_idle_poll(self) -> None:
        if self._paused_reason is not None:
            self._stop_idle_poll()
            return
        if self._advance(time.monotonic()):
            self._stop_idle_poll()
            self._start_tick()

    # -- window state ------------------------------------------------------ #

    def _apply_backend_config(self, old: Config, config: Config) -> None:
        if config.size != old.size or config.mode != old.mode:
            self._apply_mode()
        elif config.backdrop != old.backdrop:
            self._request_redraw()
        if config.fps != old.fps and self._frame_timer is not None \
                and self._frame_timer.isActive():
            self._frame_timer.setInterval(self._frame_interval_ms())

    def _apply_mode(self) -> None:
        self._fullscreen_monitor = None
        self.view.clear_design()
        self._apply_size()
        self._apply_input_region()

    def _apply_size(self) -> None:
        if self.window is None:
            return
        width, height = parse_size(self.config.size)
        self.window.setMinimumSize(120, 80)
        self.window.resize(width, height)
        if self.window.isVisible():
            QTimer.singleShot(0, self._track_window)
            QTimer.singleShot(150, self._track_window)
            QTimer.singleShot(500, self._track_window)
        self._request_redraw()

    def _on_widget_resized(self) -> None:
        QTimer.singleShot(0, self._track_window)
        self._request_redraw()

    def _on_window_state_changed(self, fullscreen: bool) -> None:
        self._window_fullscreen = bool(fullscreen)
        self._schedule_track(50)
        self._request_redraw()

    def _toggle_window_fullscreen(self) -> None:
        if self._mode != "window" or self.window is None:
            return
        if self._window_fullscreen:
            self.window.showNormal()
        else:
            self.window.showFullScreen()

    def _handle_key(self, key) -> bool:
        if self._mode == "window":
            if key == Qt.Key.Key_F11:
                self._toggle_window_fullscreen()
                return True
            if key == Qt.Key.Key_Escape and self._window_fullscreen:
                self.window.showNormal()
                return True
            return False
        if key == Qt.Key.Key_Escape and self._mode == "fullscreen":
            self._set("mode", "overlay")
            return True
        return False
