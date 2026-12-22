"""The command line: argument parsing and startup."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import APP_NAME, VERSION
from .config import (BACKDROPS, CONFIG_TEMPLATE, MODES, POSITIONS, _coerce,
                     apply_overrides, load_config)
from .palette import BUILTIN_THEMES, THEME_NAMES, _omarchy_colors
from .paths import CONFIG_PATH
from .platform import platform_name
from .util import log


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=Path(sys.argv[0]).name or "neo_eyes.py",
        description="A lightweight xeyes for Linux/Wayland and Windows.",
        epilog="Run 'neo_eyes.py ctl help' to change settings of a running instance.",
    )
    parser.add_argument("--config", type=Path, default=CONFIG_PATH,
                        help="config file (default: %(default)s)")
    parser.add_argument("--theme", choices=THEME_NAMES, help="colour theme")
    parser.add_argument("--accent", help="iris colour, e.g. #7dd3fc")
    parser.add_argument("--sclera", help="sclera colour override, e.g. #f4d7e8")
    parser.add_argument("--outline", help="outline colour override, e.g. #301a24")
    parser.add_argument("--size", help="window size, e.g. 360x170")
    parser.add_argument("--eye-ratio", dest="eye_ratio",
                        help="width/height of one eye (0.6 - 3.0)")
    parser.add_argument("--spread", help="gap between the eyes, fraction of the width")
    parser.add_argument("--pupil", help="pupil radius / iris radius (0.2 - 0.9)")
    parser.add_argument("--max-eye", dest="max_eye",
                        help="cap on the eye height in pixels (0 = no limit)")
    parser.add_argument("--position", choices=POSITIONS)
    parser.add_argument("--mode", choices=MODES,
                        help="overlay, fullscreen or window")
    parser.add_argument("--backdrop", choices=BACKDROPS,
                        help="window mode stage: glow or black")
    parser.add_argument("--interactive", action=argparse.BooleanOptionalAction,
                        default=None,
                        help="in fullscreen, let the eyes take clicks and Escape")
    parser.add_argument("--reduced-motion", dest="reduced_motion",
                        action=argparse.BooleanOptionalAction, default=None,
                        help="no fade when the mode changes")
    parser.add_argument("--margin", type=int, help="edge distance in pixels")
    parser.add_argument("--fps", type=int, help="pointer sampling rate (10-240)")
    parser.add_argument("--opacity", type=float)
    parser.add_argument("--monitor", help="monitor connector name")
    parser.add_argument("--blink", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--wander", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--shadow", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--sleep-after", dest="sleep_after", type=int,
                        help="seconds of stillness before dozing (0 = never)")
    parser.add_argument("--reactive", action=argparse.BooleanOptionalAction,
                        default=None, help="squint when the eyes are clicked")
    parser.add_argument("--click-through", action=argparse.BooleanOptionalAction,
                        default=None, dest="click_through")
    parser.add_argument("--init-config", action="store_true",
                        help="write the default config file and exit")
    parser.add_argument("--list-themes", action="store_true")
    parser.add_argument("--selfcheck", action="store_true",
                        help="check geometry and config handling offscreen, then exit")
    parser.add_argument("--demo", action="store_true",
                        help="ignore the pointer and orbit a virtual one")
    parser.add_argument("--duration", type=float, default=0.0, metavar="SECONDS",
                        help="quit after SECONDS (for demos and screenshots)")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    return parser


def main(argv: list[str]) -> int:
    if argv and argv[0] == "ctl":
        from .control import run_ctl
        return run_ctl(argv[1:])
    if argv and argv[0] == "panel":
        from .panel import run_panel
        return run_panel(argv[1:])
    if argv and argv[0] == "autostart":
        from .autostart import run_autostart
        return run_autostart(argv[1:])

    # A tiny cairo surface is cheaper through the cairo renderer than through
    # the GL/Vulkan ones; keep an explicit choice if the user made one.
    os.environ.setdefault("GSK_RENDERER", "cairo")

    parser = build_parser()
    arguments = parser.parse_args(argv)

    if arguments.list_themes:
        print("built-in:", ", ".join(BUILTIN_THEMES))
        print("special:  auto, omarchy")
        print(f"platform: {platform_name()}")
        colors = _omarchy_colors()
        print("omarchy:  detected" if colors else "omarchy:  not found")
        return 0

    if arguments.selfcheck:
        from .selfcheck import selfcheck
        return selfcheck()

    if arguments.init_config:
        arguments.config.parent.mkdir(parents=True, exist_ok=True)
        if arguments.config.exists():
            print(f"already exists: {arguments.config}", file=sys.stderr)
            return 1
        arguments.config.write_text(CONFIG_TEMPLATE, encoding="utf-8")
        print(f"wrote {arguments.config}")
        return 0

    if not arguments.config.exists() and arguments.config == CONFIG_PATH:
        try:
            arguments.config.parent.mkdir(parents=True, exist_ok=True)
            arguments.config.write_text(CONFIG_TEMPLATE, encoding="utf-8")
        except OSError as error:
            log(f"cannot create config: {error}")

    overrides: dict = {}
    for key in ("theme", "accent", "sclera", "outline", "size", "eye_ratio",
                "spread", "pupil", "max_eye", "position", "margin", "fps",
                "opacity", "monitor", "blink", "wander", "shadow",
                "click_through", "mode", "backdrop", "interactive",
                "reduced_motion", "sleep_after", "reactive"):
        value = getattr(arguments, key)
        if value is None:
            continue
        try:
            overrides[key] = _coerce(key, value)
        except (TypeError, ValueError) as error:
            parser.error(str(error))

    config = apply_overrides(load_config(arguments.config), overrides)
    # GTK is only needed when the eyes, panel or an offscreen pixel check
    # actually starts, not for ctl/version/--list-themes/autostart commands.
    from .app import App
    app = App(config, arguments.config, overrides,
              demo=arguments.demo, duration=arguments.duration)
    return app.run()
