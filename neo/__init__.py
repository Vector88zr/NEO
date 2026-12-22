"""neo-eyes - a lightweight, theme-aware pair of eyes for Wayland and Windows.

On Linux/Wayland the eyes live in a transparent, always-on-top layer-shell
surface and follow the pointer; on Windows the same renderer runs as a normal
GTK 4 window (or fullscreen) and reads the pointer through Win32.  The
package is split by concern:

    bootstrap   preload gtk4-layer-shell before Gtk (Linux link order)
    cli, app    the command line, the window and the layer surface
    config      settings, the TOML file, live updates and overrides
    palette     themes and their eye material
    geometry    the layout: one pure function from a size to two eyes
    monitors    output matching and pointer-to-monitor lookup
    platform    platform facts: default mode, paths, launcher, capabilities
    windows     Win32 pointer, window rectangle and DPI helpers (ctypes)
    power       pause rendering while the session is locked or output is off
    view        state, gaze, blinking and the frame tick
    render      the painting, the sprite caches and the lids
    selfcheck   the offscreen invariants, checked on every commit

The entry point is ``neo_eyes.py`` in the repository root;
``python3 tools/contact_sheet.py`` renders the review sheets offscreen."""

from __future__ import annotations

APP_NAME = "neo-eyes"
VERSION = "0.3.0"
