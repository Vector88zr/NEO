"""Pause rendering while the session is locked or the output is off (F2).

Hyprland exposes no IPC events for the session lock or output DPMS, so this
polls its command socket at a low rate.  Both are read in one poll:
``j/locked`` for the session lock and ``j/monitors`` for per-output
``dpmsStatus`` (plus the ``LOCK`` entry in ``solitaryBlockedBy`` that Omarchy
uses to spot a stranded lock-screen client).
"""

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
from .util import log

POLL_MS = 500
REASON_LOCKED = "session locked"
REASON_OUTPUT_OFF = "output off (DPMS)"


def parse_locked(text: str | None) -> bool | None:
    """Read ``j/locked`` (or a plain ``locked`` reply); None if unknown."""
    if text is None:
        return None
    stripped = text.strip()
    if stripped.lower() in ("true", "false"):
        return stripped.lower() == "true"
    try:
        data = json.loads(stripped)
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get("locked"), bool):
        return data["locked"]
    return None


def parse_monitors(text: str | None) -> list[dict] | None:
    """Parse ``j/monitors`` into a list of monitor dicts; None if unknown."""
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    return [monitor for monitor in data if isinstance(monitor, dict)]


def _has_lock_blocker(monitor: dict) -> bool:
    blockers = monitor.get("solitaryBlockedBy")
    return isinstance(blockers, list) and "LOCK" in blockers


def monitor_is_off(monitor: dict) -> bool:
    """An output is off when it is disabled or its DPMS power is off."""
    return bool(monitor.get("disabled", False)) or monitor.get(
        "dpmsStatus", True) is False


def output_is_off(monitors: list[dict], monitor: str | None = None) -> bool:
    """Whether the watched output (or every output) is off."""
    if not monitors:
        return False
    if monitor:
        matched = [item for item in monitors if item.get("name") == monitor]
        if matched:
            return all(monitor_is_off(item) for item in matched)
        # A configured output that disappeared must not freeze rendering on
        # the output the surface actually moved to: only a total blackout
        # pauses in that case.
    return all(monitor_is_off(item) for item in monitors)


def pause_reason(locked_text: str | None, monitors_text: str | None,
                 monitor: str | None = None) -> str | None:
    """Return the reason rendering should pause, or None to keep drawing."""
    monitors = parse_monitors(monitors_text) or []
    if any(_has_lock_blocker(item) for item in monitors):
        return REASON_LOCKED
    if parse_locked(locked_text):
        return REASON_LOCKED
    if output_is_off(monitors, monitor):
        return REASON_OUTPUT_OFF
    return None


class PauseMonitor:
    """Read session-lock and DPMS state from Hyprland's command socket."""

    def __init__(self) -> None:
        self._hyprctl = shutil.which("hyprctl")
        self._warned = False
        self._next_cli = 0.0

    def _socket_path(self) -> Path | None:
        signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not signature:
            return None
        path = XDG_RUNTIME_DIR / "hypr" / signature / ".socket.sock"
        return path if path.exists() else None

    def _request(self, command: str) -> str | None:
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

    def _cli(self, *arguments: str) -> str | None:
        if not self._hyprctl:
            return None
        try:
            result = subprocess.run(
                [self._hyprctl, *arguments],
                capture_output=True, text=True, timeout=1.0,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout if result.returncode == 0 else None

    def poll(self, monitor: str | None = None) -> str | None:
        if IS_WINDOWS:
            # Lock/DPMS polling is Hyprland-specific; Windows keeps rendering.
            return None
        locked = self._request("j/locked")
        monitors = self._request("j/monitors")
        if locked is None or monitors is None:
            # The socket can be missing during a compositor restart; fall
            # back to hyprctl slowly instead of spawning it every poll.
            now = time.monotonic()
            if self._hyprctl and now >= self._next_cli:
                self._next_cli = now + 5.0
                if locked is None:
                    locked = self._cli("-j", "locked")
                if monitors is None:
                    monitors = self._cli("-j", "monitors")
        if locked is None and monitors is None:
            if not self._warned:
                self._warned = True
                log("session lock and DPMS state unavailable; "
                    "rendering stays on")
            return None
        return pause_reason(locked, monitors, monitor)
