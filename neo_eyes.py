#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""neo-eyes - a lightweight, theme-aware xeyes for Linux/Wayland and Windows.

This file is only the entry point; the program lives in the ``neo`` package
(see ``neo/__init__.py`` for the map).  Run it directly:

    python3 neo_eyes.py              # the overlay
    python3 neo_eyes.py --selfcheck  # offscreen invariants
    python3 neo_eyes.py ctl status   # talk to the running instance
"""

from __future__ import annotations

import sys


def main() -> int:
    # gtk4-layer-shell has to be preloaded before anything imports Gtk, which
    # is why the imports are inside the entry point and not at module level.
    from neo.bootstrap import preload

    preload(sys.argv, __file__)
    try:
        from neo.cli import main as run
        return run(sys.argv[1:])
    except (ImportError, OSError, ValueError) as error:
        if not sys.platform.startswith("win") or "neo.gtk" in sys.modules:
            raise
        print("neo-eyes: could not load its window backend with this Python.",
              file=sys.stderr)
        print(f"  Python: {sys.executable}", file=sys.stderr)
        print(f"  Error:  {error}", file=sys.stderr)
        print("  Run install_windows.cmd once, then start with neo_eyes.cmd "
              "(prefix with .\\ in PowerShell).", file=sys.stderr)
        print("  Qt needs PySide6-Essentials + cairo; the GTK 4 fallback "
              "needs PyGObject.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
