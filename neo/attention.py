"""Attention: the focused window, the bar and the privacy shield (Linux).

On Hyprland the command socket answers ``j/activewindow``, ``j/layers`` and
``j/monitors``.  A small poller reads them at a low rate and produces:

* the active window's class/title/rectangle, so the gaze can glance at its
  title bar when focus changes and while the pointer rests;
* the bar rectangles (``omarchy-bar``, Waybar, Polybar, ...) so the eyes can
  look at the bar; a monitor's ``reserved`` top/bottom/left/right area is the
  fallback when no bar layer is listed;
* the privacy match: sensitive applications by window class and private
  browser windows by a title marker.  The eyes close completely while a match
  is focused.

Windows has no implementation yet: ``NullAttention`` keeps the pointer gaze
working and ``privacy_force`` remains the manual shut-eyes switch everywhere.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from . import APP_NAME
from .paths import XDG_RUNTIME_DIR
from .platform import IS_WINDOWS
from .util import log

ACTIVE_POLL = 0.25      # s between active-window checks
LAYERS_POLL = 5.0       # s between bar-geometry checks
BAR_HINTS = ("bar", "waybar", "polybar", "swaybar")


@dataclass(frozen=True, slots=True)
class ActiveWindow:
    """The focused client in Hyprland's logical desktop coordinates."""

    address: str = ""
    app: str = ""
    initial_class: str = ""
    title: str = ""
    rect: tuple[float, float, float, float] | None = None
    monitor: int = -1


def _number(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_activewindow(text: str | None) -> ActiveWindow | None:
    """Parse ``j/activewindow``; None for an empty or unreadable reply."""
    if text is None:
        return None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not data:
        return None
    if data.get("mapped") is False or data.get("hidden") is True:
        return None
    at = data.get("at")
    size = data.get("size")
    rect = None
    if (isinstance(at, (list, tuple)) and len(at) >= 2
            and isinstance(size, (list, tuple)) and len(size) >= 2):
        x, y = _number(at[0]), _number(at[1])
        width, height = _number(size[0]), _number(size[1])
        if width > 0.0 and height > 0.0:
            rect = (x, y, width, height)
    monitor = data.get("monitor")
    monitor_index = int(monitor) if isinstance(monitor, (int, float)) else -1
    return ActiveWindow(
        address=str(data.get("address", "") or ""),
        app=str(data.get("class", "") or data.get("initialClass", "") or ""),
        initial_class=str(data.get("initialClass", "") or ""),
        title=str(data.get("title", "") or ""),
        rect=rect,
        monitor=monitor_index,
    )


def _read_activewindow(text: str | None) -> tuple[bool, ActiveWindow | None]:
    """Like parse_activewindow, but says whether the reply was readable."""
    if text is None:
        return False, None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return False, None
    if not isinstance(data, dict):
        return False, None
    if not data:
        return True, None
    return True, parse_activewindow(text)


def window_title_point(window: ActiveWindow) -> tuple[float, float] | None:
    """The point on the active window's title bar the eyes glance towards."""
    if window is None or window.rect is None:
        return None
    x, y, width, height = window.rect
    offset = min(28.0, max(8.0, height * 0.06))
    return (x + width / 2.0, y + offset)


def parse_bar_rects(
        text: str | None,
        monitors: list[dict] | None = None,
) -> list[tuple[float, float, float, float]]:
    """Bar rectangles from ``j/layers``, in logical desktop coordinates.

    Hyprland reports a layer's x/y relative to its output; pass ``monitors``
    (from :func:`parse_monitors`) to add each output's desktop origin.
    """
    if text is None:
        return []
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    origins: dict[str, tuple[float, float]] = {}
    for monitor in monitors or []:
        name = str(monitor.get("name", "") or "")
        if name:
            origins[name] = (_number(monitor.get("x")),
                             _number(monitor.get("y")))
    rects: list[tuple[float, float, float, float]] = []
    for monitor_name, monitor in data.items():
        if not isinstance(monitor, dict):
            continue
        offset_x, offset_y = origins.get(str(monitor_name), (0.0, 0.0))
        levels = monitor.get("levels")
        if not isinstance(levels, dict):
            continue
        for items in levels.values():
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                namespace = str(item.get("namespace", "") or "").casefold()
                if not any(hint in namespace for hint in BAR_HINTS):
                    continue
                x = _number(item.get("x")) + offset_x
                y = _number(item.get("y")) + offset_y
                width, height = (_number(item.get("w")),
                                 _number(item.get("h")))
                if width > 0.0 and height > 0.0:
                    rect = (x, y, width, height)
                    if rect not in rects:
                        rects.append(rect)
    return rects


def parse_monitors(text: str | None) -> list[dict]:
    if text is None:
        return []
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def bar_rects_from_monitors(
        text: str | None) -> list[tuple[float, float, float, float]]:
    """Fallback bar rectangles from each monitor's ``reserved`` margins."""
    rects: list[tuple[float, float, float, float]] = []
    for monitor in parse_monitors(text):
        reserved = monitor.get("reserved")
        if not isinstance(reserved, (list, tuple)) or len(reserved) < 4:
            continue
        left, top, right, bottom = (_number(value) for value in reserved[:4])
        scale = _number(monitor.get("scale"), 1.0) or 1.0
        width = _number(monitor.get("width")) / scale
        height = _number(monitor.get("height")) / scale
        x = _number(monitor.get("x"))
        y = _number(monitor.get("y"))
        if width <= 0.0 or height <= 0.0:
            continue
        rect = None
        if top > 0.0:
            rect = (x, y, width, top)
        elif bottom > 0.0:
            rect = (x, y + height - bottom, width, bottom)
        elif left > 0.0:
            rect = (x, y, left, height)
        elif right > 0.0:
            rect = (x + width - right, y, right, height)
        if rect is not None and rect not in rects:
            rects.append(rect)
    return rects


def is_own_window(window: ActiveWindow | None,
                  namespace: str = APP_NAME) -> bool:
    if window is None:
        return False
    title = window.title.strip().casefold()
    app = window.app.strip().casefold()
    wanted = namespace.casefold()
    return (title == wanted or title.startswith(wanted + " ")
            or app == wanted or app.startswith(wanted + " "))


def privacy_match(window: ActiveWindow | None, config) -> str | None:
    """Why the privacy shield should close the eyes, or None to stay open.

    The return is only a category (``manual``, ``app`` or ``title``), never
    the matched title: status output must not leak the sensitive window.
    """
    if getattr(config, "privacy_force", False):
        return "manual"
    if not getattr(config, "privacy_shield", True):
        return None
    if window is None:
        return None
    apps = (window.app, window.initial_class)
    for pattern in getattr(config, "privacy_apps", ()) or ():
        needle = str(pattern).strip().casefold()
        if needle and any(needle in value.casefold() for value in apps):
            return "app"
    title = window.title.casefold()
    if title:
        for pattern in getattr(config, "privacy_titles", ()) or ():
            needle = str(pattern).strip().casefold()
            if needle and needle in title:
                return "title"
    return None


def _window_key(window: ActiveWindow | None) -> tuple:
    if window is None:
        return ()
    if window.address:
        return ("address", window.address)
    return ("window", window.app, window.initial_class, window.title)


class HyprAttention:
    """Polls Hyprland for the focused window and the bar geometry."""

    def __init__(self, namespace: str = APP_NAME) -> None:
        self.namespace = namespace
        self.active: ActiveWindow | None = None
        self.bars: list[tuple[float, float, float, float]] = []
        self.serial = 0
        self._last_key: tuple = ()
        self._last_active_poll = -1e9
        self._last_layers_poll = -1e9
        self._hyprctl = shutil.which("hyprctl")
        self._next_cli: dict[str, float] = {}
        self._warned = False

    def _socket_path(self) -> Path | None:
        signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not signature:
            return None
        path = XDG_RUNTIME_DIR / "hypr" / signature / ".socket.sock"
        return path if path.exists() else None

    def _socket_request(self, command: str) -> str | None:
        path = self._socket_path()
        if path is None:
            return None
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.25)
                sock.connect(str(path))
                sock.sendall(command.encode())
                chunks: list[bytes] = []
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
            return b"".join(chunks).decode("utf-8", "replace")
        except OSError:
            return None

    def _request(self, command: str, now: float) -> str | None:
        reply = self._socket_request(command)
        if reply is not None:
            return reply
        # Each query has its own hyprctl cooldown, so a slow active-window
        # fallback never starves the less frequent monitor/layer queries.
        next_cli = self._next_cli.get(command, -1e9)
        if not self._hyprctl or now < next_cli:
            return None
        self._next_cli[command] = now + 5.0
        name = command[2:] if command.startswith("j/") else command
        try:
            result = subprocess.run(
                [self._hyprctl, "-j", name],
                capture_output=True, text=True, timeout=1.0,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout if result.returncode == 0 else None

    def poll(self, now: float, force: bool = False) -> bool:
        """Refresh cached state; True when something the eyes use changed."""
        if IS_WINDOWS:
            return False
        changed = False
        raw = monitor_text = layers_text = None
        attempted = False
        replied = False
        if force or now - self._last_active_poll >= ACTIVE_POLL:
            self._last_active_poll = now
            attempted = True
            raw = self._request("j/activewindow", now)
            if raw is not None:
                replied = True
            readable, active = _read_activewindow(raw)
            if readable:
                if active is None:
                    if self.active is not None or self._last_key:
                        self.serial += 1
                        changed = True
                    self.active = None
                    self._last_key = ()
                else:
                    key = _window_key(active)
                    if key != self._last_key:
                        self._last_key = key
                        self.serial += 1
                        changed = True
                    if active != self.active:
                        changed = True
                    self.active = active
        if force or now - self._last_layers_poll >= LAYERS_POLL:
            self._last_layers_poll = now
            attempted = True
            # Monitor ``reserved`` margins are global logical coordinates and
            # cover the usual exclusive-zone bar; fall back to layer geometry
            # when a bar does not reserve space.
            monitor_text = self._request("j/monitors", now)
            if monitor_text is not None:
                replied = True
            bars = None
            monitors: list[dict] = []
            if monitor_text is not None:
                monitors = parse_monitors(monitor_text)
                bars = bar_rects_from_monitors(monitor_text)
            if not bars:
                layers_text = self._request("j/layers", now)
                if layers_text is not None:
                    replied = True
                    bars = parse_bar_rects(layers_text, monitors)
                elif monitor_text is not None:
                    bars = None
            # A transient IPC failure keeps the last known bars instead of
            # dropping the bar target.
            if bars is not None and bars != self.bars:
                self.bars = bars
                changed = True
        if not self._warned and attempted and not replied:
            self._warned = True
            log("Hyprland window IPC unavailable; smart gaze and privacy "
                "stay off")
        return changed


class NullAttention:
    """Inert attention source for platforms without a desktop integration."""

    def __init__(self, namespace: str = APP_NAME) -> None:
        self.namespace = namespace
        self.active: ActiveWindow | None = None
        self.bars: list[tuple[float, float, float, float]] = []
        self.serial = 0

    def poll(self, now: float, force: bool = False) -> bool:
        return False


def make_attention(namespace: str = APP_NAME):
    """The attention source for this platform (Hyprland on Linux)."""
    if IS_WINDOWS:
        return NullAttention(namespace)
    return HyprAttention(namespace)
