"""GTK 4 and gtk4-layer-shell, version-pinned in one place."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import (  # noqa: E402
    Gdk,
    GLib,
    GLibUnix,
    Gtk,
    Gtk4LayerShell,
)
