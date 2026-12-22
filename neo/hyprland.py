"""The desktop: the pointer and the focused window, via Hyprland."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

from .paths import XDG_RUNTIME_DIR
from .platform import IS_WINDOWS


# --------------------------------------------------------------------------- #
#  Pointer + window position
# --------------------------------------------------------------------------- #


class HyprCursor:
    """Reads the global pointer position over the Hyprland IPC socket."""

    def __init__(self) -> None:
        self._path: Path | None = None
        self._cli_ok = shutil.which("hyprctl") is not None
        self._cli_cooldown = 0.0
        self._last_error = ""

    def _socket_path(self) -> Path | None:
        signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not signature:
            return None
        path = XDG_RUNTIME_DIR / "hypr" / signature / ".socket.sock"
        return path if path.exists() else None

    def pos(self) -> tuple[float, float] | None:
        if IS_WINDOWS:
            return None
        path = self._socket_path()
        if path is not None:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.settimeout(0.15)
                    sock.connect(str(path))
                    sock.sendall(b"cursorpos")
                    reply = sock.recv(64).decode("ascii", "replace")
                x, y = reply.strip().split(",")
                return float(x), float(y)
            except (OSError, ValueError) as error:
                self._last_error = str(error)
        if self._cli_ok and time.monotonic() >= self._cli_cooldown:
            self._cli_cooldown = time.monotonic() + 5.0
            try:
                result = subprocess.run(
                    ["hyprctl", "cursorpos"],
                    capture_output=True, text=True, timeout=1.0,
                )
                x, y = result.stdout.strip().split(",")
                return float(x), float(y)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                self._last_error = str(error)
        return None

    @property
    def error(self) -> str:
        return self._last_error


class WindowTracker:
    """Finds the layer surface's global rectangle via Hyprland."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.rect: tuple[float, float, float, float] | None = None
        self._hyprctl = shutil.which("hyprctl")

    def refresh(self) -> None:
        if IS_WINDOWS or not self._hyprctl:
            return
        try:
            result = subprocess.run(
                [self._hyprctl, "layers", "-j"],
                capture_output=True, text=True, timeout=1.0,
            )
            data = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            data = {}
        for monitor in data.values():
            for items in monitor.get("levels", {}).values():
                for item in items:
                    if item.get("namespace") == self.namespace:
                        self.rect = (
                            float(item["x"]), float(item["y"]),
                            float(item["w"]), float(item["h"]),
                        )
                        return
        # Window mode is a normal client, which `layers` never lists: fall
        # back to the client list, matched by title.
        try:
            result = subprocess.run(
                [self._hyprctl, "clients", "-j"],
                capture_output=True, text=True, timeout=1.0,
            )
            clients = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return
        for client in clients:
            if client.get("title") == self.namespace:
                x, y = client.get("at", [0, 0])
                w, h = client.get("size", [0, 0])
                self.rect = (float(x), float(y), float(w), float(h))
                return


def make_cursor():
    """The best pointer source for this platform."""
    if IS_WINDOWS:
        from .windows import Win32Cursor
        return Win32Cursor()
    return HyprCursor()


def make_window_tracker(namespace: str):
    """The best surface-rectangle tracker for this platform."""
    if IS_WINDOWS:
        from .windows import Win32WindowTracker
        return Win32WindowTracker(namespace)
    return WindowTracker(namespace)
