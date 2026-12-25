"""neo-eyes - a lightweight, theme-aware pair of eyes for Wayland and Windows.

On Linux/Wayland the eyes live in a transparent, always-on-top layer-shell
surface; on Windows the same renderer runs in a normal Qt 6 window whose
pointer and window geometry come from Qt's logical desktop coordinates, with
GTK 4 as an optional fallback.  The package is split by concern:

    bootstrap   preload gtk4-layer-shell before Gtk (Linux); Windows DLL paths
    cli         the command line, backend selection and startup
    runtime     toolkit-independent core: control server, reload, animation
    app         the GTK 4 backend: window and layer surface
    qt_app      the Qt 6 (PySide6) backend used on Windows
    config      settings, the TOML file, live updates and overrides
    palette     themes and their eye material
    geometry    the layout: one pure function from a size to two eyes
    monitors    output matching and pointer-to-monitor lookup
    platform    platform facts: default mode, paths, launcher, capabilities
    windows     Win32 pointer/window/DPI and cairo/GTK runtime discovery (ctypes)
    power       pause rendering while the session is locked or output is off
    attention   focused window, bar geometry and privacy shield (Linux)
    view        state, gaze, blinking and the frame tick
    render      the painting, the sprite caches and the lids
    scene       the window-mode stage
    panel       the GTK 4 settings window (Linux)
    qt_panel    the Qt 6 settings window (Windows)
    selfcheck   the offscreen invariants, checked on every commit

The entry point is ``neo_eyes.py`` in the repository root;
``python3 tools/contact_sheet.py`` renders the review sheets offscreen."""

from __future__ import annotations

APP_NAME = "neo-eyes"
VERSION = "0.3.0"
