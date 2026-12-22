"""Where neo-eyes keeps its config, its runtime state and its socket.

On Linux these follow the XDG layout (``$XDG_CONFIG_HOME`` and
``$XDG_RUNTIME_DIR``).  On Windows they follow the native per-user folders:
``%APPDATA%\\neo-eyes\\config.toml`` for settings and
``%LOCALAPPDATA%\\neo-eyes\\run`` for the runtime endpoint.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from . import APP_NAME
from .platform import IS_WINDOWS

if IS_WINDOWS:
    _APPDATA = Path(os.environ.get("APPDATA")
                    or Path.home() / "AppData" / "Roaming")
    _LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA")
                         or Path.home() / "AppData" / "Local")
    XDG_CONFIG_HOME = _APPDATA
    XDG_RUNTIME_DIR = _LOCALAPPDATA / APP_NAME
    RUNTIME_DIR = XDG_RUNTIME_DIR / "run"
else:
    XDG_CONFIG_HOME = Path(
        os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    )
    _runtime_base = os.environ.get("XDG_RUNTIME_DIR")
    if not _runtime_base:
        _runtime_base = str(Path(tempfile.gettempdir()) / str(os.getuid()))
    XDG_RUNTIME_DIR = Path(_runtime_base)
    RUNTIME_DIR = XDG_RUNTIME_DIR / APP_NAME

CONFIG_DIR = XDG_CONFIG_HOME / APP_NAME
CONFIG_PATH = CONFIG_DIR / "config.toml"
CONTROL_SOCKET = RUNTIME_DIR / "control.sock"
# Windows cannot rely on AF_UNIX everywhere, so the server binds a loopback
# TCP port and publishes it here for ctl/panel.
CONTROL_PORT = RUNTIME_DIR / "control.port"
