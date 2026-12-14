"""Where neo-eyes keeps its config, its runtime state and its socket."""

from __future__ import annotations

import os
from pathlib import Path

from . import APP_NAME

XDG_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
XDG_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/{os.getuid()}")
CONFIG_DIR = XDG_CONFIG_HOME / APP_NAME
CONFIG_PATH = CONFIG_DIR / "config.toml"
RUNTIME_DIR = XDG_RUNTIME_DIR / APP_NAME
CONTROL_SOCKET = RUNTIME_DIR / "control.sock"
