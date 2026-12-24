"""Platform facts shared by the rest of the package.

neo-eyes is primarily a Wayland/Hyprland overlay, but the same renderer and
settings work as a normal Qt 6 window on Windows (with GTK 4 as an optional
fallback).  Keeping the platform checks here means the paint path never has to
ask what OS it is on: only the desktop integration (paths, cursor, window
tracking, autostart and IPC) does.
"""

from __future__ import annotations

import sys
from pathlib import Path

IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")
IS_MACOS = sys.platform == "darwin"

# Windows has no layer-shell, so a normal window is the working default there.
# On Wayland/Hyprland the small overlay stays the default.
DEFAULT_MODE = "window" if IS_WINDOWS else "overlay"


def platform_name() -> str:
    if IS_WINDOWS:
        return "windows"
    if IS_LINUX:
        return "linux"
    if IS_MACOS:
        return "macos"
    return sys.platform or "unknown"


def supports_omarchy() -> bool:
    """Omarchy (and its theme files) only exists on Linux."""
    return IS_LINUX


def effective_mode(requested: str, has_layer_shell: bool) -> str:
    """The mode actually usable here.

    overlay and fullscreen need gtk4-layer-shell; without it (Windows, or a
    Wayland compositor without layer-shell) the same creature runs in a
    normal window instead of refusing to start.
    """
    if not has_layer_shell:
        return "window"
    return requested


def windowed_python() -> str:
    """The interpreter to use for background launches, without a console."""
    executable = Path(sys.executable)
    if IS_WINDOWS:
        pythonw = executable.with_name("pythonw.exe")
        if pythonw.exists():
            return str(pythonw)
    return str(executable) or "python"
