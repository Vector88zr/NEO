"""Autostart for Hyprland/Omarchy and Windows.

    python3 neo_eyes.py autostart [status|install|remove]
                                   [hook|hyprland|all]      # Linux
    python neo_eyes.py autostart [status|install|remove]
                                  [startup|all]             # Windows

Two independent hooks are supported on Linux:

* the Omarchy post-boot hook,
  ``~/.config/omarchy/hooks/post-boot.d/neo-eyes``, which starts the app
  detached after the desktop is up;
* the Hyprland/Omarchy autostart line in ``~/.config/hypr/autostart.lua``,
  ``o.launch_on_start(...)``, run at Hyprland start. When that file is
  absent but a classic ``hyprland.conf`` exists, an ``exec-once = ...`` line
  is added there instead.

On Windows the installer writes a marked ``neo-eyes.cmd`` launcher into the
current user's Startup folder
(``%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup``), preferring
``pythonw.exe`` so no console window appears at login.

Every hook is idempotent: the installer replaces its own marker blocks and
never touches a file it did not write. ``neo-eyes`` is single-instance, so if
both Linux hooks run at login the second launch exits by itself.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from . import APP_NAME
from .platform import IS_WINDOWS, windowed_python

HOOK_MARKER = "# neo-eyes autostart"
HYPR_MARKER = "-- neo-eyes autostart"          # Lua comment
HYPR_CONF_MARKER = "# neo-eyes autostart"      # classic Hyprland comment
HYPR_MARKERS = (HYPR_MARKER, HYPR_CONF_MARKER)
TARGETS = ("all", "hook", "hyprland")


def _config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME")
                or Path.home() / ".config")


def hook_path() -> Path:
    return (_config_home() / "omarchy" / "hooks" / "post-boot.d"
            / "neo-eyes")


def hypr_path() -> Path:
    """Omarchy's Lua autostart file, the modern Hyprland config."""
    return _config_home() / "hypr" / "autostart.lua"


def hypr_conf_path() -> Path:
    """The classic hyprland.conf, used when the Lua file is absent."""
    return _config_home() / "hypr" / "hyprland.conf"


def entry_script() -> Path:
    return Path(__file__).resolve().parent.parent / "neo_eyes.py"


def launch_command() -> str:
    """The shell command that starts the app from this checkout."""
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(entry_script()))}"


def hook_script() -> str:
    command = launch_command()
    return (
        "#!/bin/sh\n"
        f"{HOOK_MARKER}: start the eyes after Omarchy has started.\n"
        "# Installed by: python3 neo_eyes.py autostart install\n"
        "# Removed by:   python3 neo_eyes.py autostart remove\n"
        "if command -v setsid >/dev/null 2>&1; then\n"
        f"  setsid -f {command} >/dev/null 2>&1\n"
        "else\n"
        f"  nohup {command} >/dev/null 2>&1 &\n"
        "fi\n"
    )


def hypr_block() -> str:
    command = launch_command()
    return f"{HYPR_MARKER}\no.launch_on_start({json.dumps(command)})\n"


def hypr_conf_block() -> str:
    command = launch_command()
    return f"{HYPR_CONF_MARKER}\nexec-once = {command}\n"


HYPR_LAUNCH_PREFIXES = ("o.launch_on_start(", "exec-once =")


def _strip_hypr_block(text: str) -> str:
    """Remove our marker block and leave every other line untouched."""
    lines = text.splitlines()
    kept: list[str] = []
    index = 0
    while index < len(lines):
        if lines[index].strip() in HYPR_MARKERS:
            if (index + 1 < len(lines)
                    and lines[index + 1].strip().startswith(
                        HYPR_LAUNCH_PREFIXES)):
                index += 2
                continue
            index += 1
            continue
        kept.append(lines[index])
        index += 1
    return "\n".join(kept) + ("\n" if kept else "")


def hypr_target() -> tuple[Path, bool] | None:
    """The active Hyprland config and whether it uses the Lua format."""
    lua = hypr_path()
    if lua.is_file():
        return lua, True
    conf = hypr_conf_path()
    if conf.is_file():
        return conf, False
    return None


def hook_installed() -> bool:
    path = hook_path()
    try:
        return path.is_file() and HOOK_MARKER in path.read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return False


def _has_hypr_marker(text: str) -> bool:
    return any(marker in text for marker in HYPR_MARKERS)


def hypr_installed() -> bool:
    for path in (hypr_path(), hypr_conf_path()):
        try:
            if path.is_file() and _has_hypr_marker(path.read_text(
                    encoding="utf-8", errors="replace")):
                return True
        except OSError:
            continue
    return False


def install_hook() -> None:
    path = hook_path()
    if path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
        if HOOK_MARKER not in text:
            raise ValueError(
                f"refusing to overwrite {path}: not written by {APP_NAME}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(hook_script(), encoding="utf-8")
    path.chmod(0o755)
    print(f"installed omarchy hook: {path}")


def remove_hook() -> None:
    path = hook_path()
    if not path.exists():
        print(f"omarchy hook not installed: {path}")
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    if HOOK_MARKER not in text:
        raise ValueError(f"refusing to remove {path}: not written by {APP_NAME}")
    path.unlink()
    print(f"removed omarchy hook: {path}")


def install_hyprland() -> None:
    target = hypr_target()
    if target is None:
        raise ValueError(
            f"{hypr_path()} not found (nor {hypr_conf_path()}); add manually: "
            f"exec-once = {launch_command()}")
    path, lua = target
    text = path.read_text(encoding="utf-8", errors="replace")
    cleaned = _strip_hypr_block(text).rstrip("\n")
    block = hypr_block() if lua else hypr_conf_block()
    body = (cleaned + "\n\n" if cleaned else "") + block
    path.write_text(body, encoding="utf-8")
    print(f"installed hyprland autostart: {path}")


def remove_hyprland() -> None:
    removed = False
    for path in (hypr_path(), hypr_conf_path()):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if not _has_hypr_marker(text):
            continue
        cleaned = _strip_hypr_block(text).rstrip("\n")
        path.write_text(cleaned + ("\n" if cleaned else ""),
                        encoding="utf-8")
        print(f"removed hyprland autostart: {path}")
        removed = True
    if not removed:
        print(f"hyprland autostart not installed: {hypr_path()}")


USAGE = """usage: neo_eyes.py autostart [status|install|remove] [hook|hyprland|all]

  status                  show which autostart hooks are installed
  install [target]        install the Omarchy hook and/or Hyprland line
  remove [target]         remove them again (target defaults to all)"""


# --------------------------------------------------------------------------- #
#  Windows Startup folder
# --------------------------------------------------------------------------- #

WIN_MARKER = "rem neo-eyes autostart"
WINDOWS_TARGETS = ("all", "startup")


def _windows_appdata() -> Path:
    return Path(os.environ.get("APPDATA")
                or Path.home() / "AppData" / "Roaming")


def startup_path() -> Path:
    return (_windows_appdata() / "Microsoft" / "Windows" / "Start Menu"
            / "Programs" / "Startup" / f"{APP_NAME}.cmd")


def windows_launch_command() -> str:
    return subprocess.list2cmdline([windowed_python(), str(entry_script())])


def startup_script() -> str:
    lines = (
        "@echo off",
        WIN_MARKER,
        "rem Installed by: python neo_eyes.py autostart install",
        "rem Removed by:   python neo_eyes.py autostart remove",
        f'start "" {windows_launch_command()}',
    )
    return "\r\n".join(lines) + "\r\n"


def startup_installed() -> bool:
    path = startup_path()
    try:
        return path.is_file() and WIN_MARKER in path.read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return False


def install_startup() -> None:
    path = startup_path()
    if path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
        if WIN_MARKER not in text:
            raise ValueError(
                f"refusing to overwrite {path}: not written by {APP_NAME}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(startup_script(), encoding="utf-8", newline="")
    print(f"installed startup entry: {path}")


def remove_startup() -> None:
    path = startup_path()
    if not path.exists():
        print(f"startup entry not installed: {path}")
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    if WIN_MARKER not in text:
        raise ValueError(f"refusing to remove {path}: not written by {APP_NAME}")
    path.unlink()
    print(f"removed startup entry: {path}")


USAGE_WINDOWS = """usage: neo_eyes.py autostart [status|install|remove] [startup|all]

  status                  show whether the Startup entry is installed
  install [target]        install the Windows Startup launcher (pythonw)
  remove [target]         remove it again (target defaults to all)"""


def _run_windows_autostart(arguments: list[str]) -> int:
    if arguments and arguments[0].lower() in ("help", "-h", "--help"):
        print(USAGE_WINDOWS)
        return 0
    if not arguments or arguments[0].lower() in ("status", "show"):
        if len(arguments) > 1:
            print(USAGE_WINDOWS, file=sys.stderr)
            return 2
        path = startup_path()
        state = "installed" if startup_installed() else (
            "not installed" if path.exists() else "missing")
        print(f"startup       {state:<13} {path}")
        return 0
    action = arguments[0].lower()
    if action not in ("install", "remove"):
        print(USAGE_WINDOWS, file=sys.stderr)
        return 2
    target = arguments[1].lower() if len(arguments) == 2 else "all"
    if target not in WINDOWS_TARGETS:
        print(f"error: target must be one of {', '.join(WINDOWS_TARGETS)}",
              file=sys.stderr)
        return 2
    if len(arguments) > 2:
        print(USAGE_WINDOWS, file=sys.stderr)
        return 2
    try:
        if action == "install":
            install_startup()
            print("takes effect at the next login; "
                  "start it now with: python neo_eyes.py")
        else:
            remove_startup()
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def _status() -> int:
    hook = hook_path()
    hook_state = "installed" if hook_installed() else (
        "not installed" if hook.exists() else "missing")
    target = hypr_target()
    if target is None:
        hypr = hypr_path()
        hypr_state = "missing"
    else:
        hypr = target[0]
        hypr_state = "installed" if hypr_installed() else "not installed"
    print(f"omarchy hook  {hook_state:<13} {hook}")
    print(f"hyprland      {hypr_state:<13} {hypr}")
    return 0


def run_autostart(arguments: list[str]) -> int:
    if IS_WINDOWS:
        return _run_windows_autostart(arguments)
    if arguments and arguments[0].lower() in ("help", "-h", "--help"):
        print(USAGE)
        return 0
    if not arguments or arguments[0].lower() in ("status", "show"):
        if len(arguments) > 1:
            print(USAGE, file=sys.stderr)
            return 2
        return _status()
    action = arguments[0].lower()
    if action not in ("install", "remove"):
        print(USAGE, file=sys.stderr)
        return 2
    target = arguments[1].lower() if len(arguments) == 2 else "all"
    if target not in TARGETS:
        print(f"error: target must be one of {', '.join(TARGETS)}",
              file=sys.stderr)
        return 2
    if len(arguments) > 2:
        print(USAGE, file=sys.stderr)
        return 2

    try:
        if action == "install":
            if target in ("all", "hook"):
                install_hook()
            if target in ("all", "hyprland"):
                if target == "all" and hypr_target() is None:
                    print(f"hyprland autostart skipped: "
                          f"{hypr_path()} not found")
                else:
                    install_hyprland()
            print("takes effect at the next login; "
                  "start it now with: python3 neo_eyes.py")
        else:
            if target in ("all", "hook"):
                remove_hook()
            if target in ("all", "hyprland"):
                remove_hyprland()
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
