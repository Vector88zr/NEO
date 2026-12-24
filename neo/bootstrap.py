"""Pre-import startup: Linux layer-shell link order, Windows DLL paths.

On Linux/Wayland, gtk4-layer-shell must be linked before libwayland-client,
or the layer-shell symbols resolve against the wrong client.  The supported
trick is to re-exec the interpreter once with the library preloaded, so this
module has to stay importable without Gtk and has to run before anything
imports it.

On Windows this module instead puts the minimal cairo runtime
(``%LOCALAPPDATA%\\neo-eyes\\cairo`` or ``NEO_EYES_CAIRO_ROOT``) and, when
present, the optional GTK 4 DLLs/typelibs of the active Python environment
(conda/pixi, MSYS2 UCRT64, ``NEO_EYES_GTK_ROOT`` or the per-user default) on
the DLL search path before cairo or Gtk is imported, so native cmd/PowerShell
and the ``neo_eyes.cmd`` launcher work without activating an MSYS2 shell.
Other platforms are a no-op.
"""

from __future__ import annotations

import os
import sys

LIBRARY_DIRS = ("/usr/lib", "/usr/lib64", "/usr/local/lib", "/lib", "/lib64")
LIBRARY_NAMES = ("libgtk4-layer-shell.so", "libgtk4-layer-shell.so.0")


def find_library() -> str | None:
    """Locate libgtk4-layer-shell, preferring the linker's own answer."""
    if not sys.platform.startswith("linux"):
        return None
    override = os.environ.get("NEO_EYES_LAYER_SHELL_LIB")
    if override and os.path.exists(override):
        return override
    try:
        import ctypes.util

        found = ctypes.util.find_library("gtk4-layer-shell")
        if found:
            if os.path.isabs(found) and os.path.exists(found):
                return found
            for directory in LIBRARY_DIRS:
                candidate = os.path.join(directory, found)
                if os.path.exists(candidate):
                    return candidate
    except Exception:
        pass
    for directory in LIBRARY_DIRS:
        for name in LIBRARY_NAMES:
            candidate = os.path.join(directory, name)
            if os.path.exists(candidate):
                return candidate
    return None


def preload(argv: list[str], entry: str) -> None:
    """Prepare the platform before Gtk loads (preload on Linux, paths on Win)."""
    if sys.platform.startswith("win"):
        from .windows import configure_runtime
        configure_runtime()
        return
    if not sys.platform.startswith("linux"):
        return
    if os.environ.get("NEO_EYES_PRELOADED") == "1":
        return
    if os.environ.get("NEO_EYES_NO_PRELOAD") == "1":
        return
    library = find_library()
    if not library:
        return
    preload = os.environ.get("LD_PRELOAD", "").split()
    if any("gtk4-layer-shell" in item for item in preload):
        os.environ["NEO_EYES_PRELOADED"] = "1"
        return
    env = dict(os.environ)
    env["LD_PRELOAD"] = " ".join([library, *preload])
    env["NEO_EYES_PRELOADED"] = "1"
    try:
        os.execve(sys.executable, [sys.executable, os.path.abspath(entry), *argv[1:]], env)
    except OSError:
        pass  # fall through; gtk4-layer-shell will warn but may still work
