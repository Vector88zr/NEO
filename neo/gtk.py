"""GTK 4, with optional Unix/Wayland-only modules.

gtk4-layer-shell and GLibUnix exist only on Unix/Wayland; on Windows GTK 4
runs as a normal window, so those modules are imported lazily and set to
``None`` when unavailable.  The rest of the package checks the capability at
runtime rather than failing at import time.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell  # noqa: E402
except (ImportError, ValueError):
    Gtk4LayerShell = None

try:
    from gi.repository import GLibUnix  # noqa: E402
except (ImportError, ValueError):
    GLibUnix = None
