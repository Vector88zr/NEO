"""Offscreen checks: geometry, scaling and config bounds."""

from __future__ import annotations

import contextlib
import io
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

import cairo

from . import APP_NAME, autostart, control as control_module
from . import platform as platform_module
from .attention import (ActiveWindow, bar_rects_from_monitors,
                        is_own_window, parse_activewindow, parse_bar_rects,
                        privacy_match, window_title_point)
from .colour import parse_hex
from .config import (CONFIG_TEMPLATE, MODES, POSITIONS, PRESETS, Config,
                     _coerce, load_config, parse_size, preset_values)
from .geometry import GAZE_MARGIN, eye_shapes, gaze_reach, iris_radius
from .hyprland import (HyprCursor, WindowTracker, make_cursor,
                       make_window_tracker)
from .monitors import (connector, follows_pointer, geometry_contains,
                       monitor_at_point, monitor_by_name, same_monitor)
from .palette import BUILTIN_THEMES, THEME_NAMES, build_palette
from .power import (REASON_LOCKED, REASON_OUTPUT_OFF, pause_reason,
                    parse_locked)
from .runtime import AppBase
from .view import EyesView

# --------------------------------------------------------------------------- #
#  Self-check
# --------------------------------------------------------------------------- #

CHECK_SIZES = (
    (80, 60), (120, 70), (360, 170), (900, 420),
    (1280, 800), (1920, 1080), (2560, 1440), (3840, 2160),
)
CHECK_SHAPES = (
    (1.28, 0.08, 0.44, 0),
    (1.00, 0.00, 0.44, 0),
    (2.40, 0.30, 0.70, 0),
    (0.60, 0.60, 0.20, 0),
    (1.28, 0.08, 0.44, 220),
    (3.00, 0.45, 0.90, 90),
)


def selfcheck(stream=sys.stdout) -> int:
    """Check geometry, scaling and config coercion without a display."""
    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    def close(first: float, second: float, tolerance: float = 0.51) -> bool:
        return abs(first - second) <= tolerance

    for width, height in CHECK_SIZES:
        for eye_ratio, spread, pupil, max_eye in CHECK_SHAPES:
            left, right = eye_shapes(
                width, height, eye_ratio=eye_ratio,
                spread=spread, max_eye=max_eye,
            )
            label = (f"{width}x{height} ratio={eye_ratio} spread={spread} "
                     f"pupil={pupil} max_eye={max_eye}")
            for index, shape in enumerate((left, right)):
                left_x, top, right_x, bottom = shape.bounds()
                check(shape.rx > 0 and shape.ry > 0, f"{label}: eye {index} empty")
                check(left_x >= -0.01, f"{label}: eye {index} overflows the left edge")
                check(top >= -0.01, f"{label}: eye {index} overflows the top edge")
                check(right_x <= width + 0.01,
                      f"{label}: eye {index} overflows the right edge")
                check(bottom <= height + 0.01,
                      f"{label}: eye {index} overflows the bottom edge")
                check(close(shape.ry, shape.rx / max(eye_ratio, 0.01)),
                      f"{label}: eye {index} breaks the eye_ratio")
                if max_eye > 0:
                    check(shape.ry * 2 <= max_eye + 0.01,
                          f"{label}: eye {index} ignores max_eye")
                # The iris must leave a clear ring of sclera at full deflection.
                reach = gaze_reach(shape.ry)
                clearance = shape.ry - reach - iris_radius(shape.ry)
                check(clearance >= 2.0 * GAZE_MARGIN * shape.ry - 0.01,
                      f"{label}: eye {index} lacks the {GAZE_MARGIN:.0%} gaze margin")
                check(iris_radius(shape.ry) * pupil < shape.ry,
                      f"{label}: eye {index} pupil does not fit")

            check(left.cy == right.cy == height / 2.0, f"{label}: eyes are not level")
            check(close(left.cy - left.ry, right.cy - right.ry, 0.01),
                  f"{label}: eyes are not the same size")
            # Symmetry about the surface centre.
            check(close((left.cx + right.cx) / 2.0, width / 2.0),
                  f"{label}: the pair is not centred")
            # Pair separation follows spread, unless space ran out.
            gap = right.cx - right.rx - (left.cx + left.rx)
            check(gap >= -0.01, f"{label}: the eyes overlap")
            check(gap <= spread * width + 0.01,
                  f"{label}: the gap exceeds spread")

    # Scaling: doubling the surface doubles the geometry (HiDPI, D1/D6).
    base = eye_shapes(360, 170)
    doubled = eye_shapes(720, 340)
    for first, second in zip(base, doubled):
        check(close(first.cx * 2.0, second.cx, 0.02)
              and close(first.cy * 2.0, second.cy, 0.02)
              and close(first.rx * 2.0, second.rx, 0.02)
              and close(first.ry * 2.0, second.ry, 0.02),
              "geometry does not scale linearly with the surface")

    # Config handling: bounds are enforced, nonsense is rejected (E2).
    good = {"eye_ratio": "1.5", "spread": "0.12", "pupil": "0.5", "max_eye": "300"}
    for key, value in good.items():
        try:
            check(_coerce(key, value) == float(value) if key != "max_eye"
                  else _coerce(key, value) == int(value),
                  f"config: {key} = {value!r} did not coerce")
        except (TypeError, ValueError) as error:
            check(False, f"config: {key} = {value!r} raised {error}")
    for key, value in (("eye_ratio", "0.1"), ("eye_ratio", "9"),
                       ("spread", "-1"), ("spread", "2"),
                       ("pupil", "0"), ("pupil", "1"),
                       ("mode", "full"), ("mode", "wallpaper")):
        try:
            _coerce(key, value)
            check(False, f"config: {key} = {value!r} was accepted")
        except ValueError:
            pass
    check(_coerce("mode", "fullscreen") == "fullscreen"
          and _coerce("mode", "OVERLAY") == "overlay"
          and _coerce("mode", "window") == "window",
          "config: mode did not coerce")
    check(_coerce("backdrop", "glow") == "glow"
          and _coerce("backdrop", "BLACK") == "black",
          "config: backdrop did not coerce")
    try:
        _coerce("backdrop", "stars")
        check(False, "config: backdrop = 'stars' was accepted")
    except ValueError:
        pass
    check(all(_coerce("theme", name) == name for name in THEME_NAMES)
          and _coerce("theme", "MEHR") == "mehr",
          "config: a theme name did not coerce")
    try:
        _coerce("theme", "unknown-theme")
        check(False, "config: theme = 'unknown-theme' was accepted")
    except ValueError:
        pass
    # Colour overrides share one path: hex colours are kept, none/auto reset
    # to the derived material, and nonsense is rejected.
    for key in ("accent", "sclera", "outline"):
        check(_coerce(key, "#f4d7e8") == "#f4d7e8"
              and _coerce(key, "#abc") == "#abc"
              and _coerce(key, "none") == ""
              and _coerce(key, "AUTO") == ""
              and _coerce(key, "  ") == "",
              f"config: {key} colour override did not coerce")
        try:
            _coerce(key, "pinkish")
            check(False, f"config: {key} = 'pinkish' was accepted")
        except ValueError:
            pass
    # Every placement coerces, the four corners included (R6).
    check(all(_coerce("position", name) == name for name in POSITIONS)
          and _coerce("position", "TOP-RIGHT") == "top-right",
          "config: a placement did not coerce")
    try:
        _coerce("position", "left")
        check(False, "config: position = 'left' was accepted")
    except ValueError:
        pass

    # Windows editors often save a UTF-8 BOM; it must not hide the settings.
    with tempfile.TemporaryDirectory(prefix="neo-eyes-bom-") as tmp:
        bom_path = Path(tmp) / "config.toml"
        bom_path.write_text('theme = "mono"\nopacity = 0.4\n',
                            encoding="utf-8-sig")
        bom_config = load_config(bom_path)
        check(bom_config.theme == "mono"
              and abs(bom_config.opacity - 0.4) < 1e-6,
              "config: a UTF-8 BOM made the config unreadable")

    # E4: every preset is a valid, coherent bundle, and bad names are refused.
    for name, values in PRESETS.items():
        try:
            bundle = preset_values(name)
        except ValueError as error:
            check(False, f"preset {name!r} rejected: {error}")
            continue
        check(bundle == values, f"preset {name!r} changed while copying")
        for key, value in bundle.items():
            try:
                coerced = _coerce(key, value)
            except (TypeError, ValueError) as error:
                check(False, f"preset {name}: {key} = {value!r}: {error}")
            else:
                check(coerced == value,
                      f"preset {name}: {key} = {value!r} coerced to {coerced!r}")
        check(bundle.get("mode") in MODES,
              f"preset {name}: mode {bundle.get('mode')!r} is invalid")
        check(parse_size(bundle["size"]) == tuple(
            int(part) for part in bundle["size"].split("x")),
              f"preset {name}: size {bundle['size']!r} is invalid")
    try:
        preset_values("nope")
        check(False, "preset 'nope' was accepted")
    except ValueError:
        pass
    check(preset_values(" CUTE ") == PRESETS["cute"],
          "preset names are not case-insensitive")

    # Smart gaze and privacy shield settings: booleans and string lists.
    check(_coerce("follow_window", "off") is False
          and _coerce("follow_bar", "yes") is True
          and _coerce("privacy_shield", "off") is False
          and _coerce("privacy_force", "on") is True,
          "config: smart-gaze/privacy booleans did not coerce")
    check(_coerce("privacy_apps", ["KeepassXC", "bitwarden", "keepassxc"])
          == ("KeepassXC", "bitwarden")
          and _coerce("privacy_titles", "incognito, Private Window; incognito")
          == ("incognito", "Private Window")
          and _coerce("privacy_titles", '["private tab", "inprivate"]')
          == ("private tab", "inprivate")
          and _coerce("privacy_apps", "none") == ()
          and _coerce("privacy_titles", "") == ()
          and _coerce("privacy_apps", "auto") == Config().privacy_apps
          and _coerce("privacy_titles", "default") == Config().privacy_titles,
          "config: privacy string lists did not coerce")
    for key, value in (("privacy_apps", ["ok", {"bad": 1}]),
                       ("privacy_titles", 12),
                       ("privacy_apps", '["ok", 3]')):
        try:
            _coerce(key, value)
            check(False, f"config: {key} = {value!r} was accepted")
        except ValueError:
            pass
    check("follow_window = true" in CONFIG_TEMPLATE
          and "follow_bar = true" in CONFIG_TEMPLATE
          and "privacy_shield = true" in CONFIG_TEMPLATE
          and "privacy_force = false" in CONFIG_TEMPLATE
          and 'privacy_apps = ["keepassxc"' in CONFIG_TEMPLATE
          and 'privacy_titles = ["incognito"' in CONFIG_TEMPLATE,
          "config: the template is missing the smart-gaze/privacy keys")

    # F1: on Linux autostart installs both hooks, leaves other lines
    # alone, is idempotent, and removes cleanly again -- entirely inside
    # a temp home. Windows has its own Startup-folder checks below.
    if platform_module.IS_LINUX and not autostart.IS_WINDOWS:
        # F1: autostart installs both hooks, leaves other lines alone, is
        # idempotent, and removes cleanly again -- entirely inside a temp home.
        with tempfile.TemporaryDirectory(prefix="neo-eyes-autostart-") as tmp:
            home = Path(tmp)
            hypr = home / "hypr"
            hypr.mkdir(parents=True)
            lua = hypr / "autostart.lua"
            original_lua = '-- Extra autostart processes.\no.launch_on_start("other")\n'
            lua.write_text(original_lua, encoding="utf-8")
            conf = hypr / "hyprland.conf"
            original_conf = "monitor = , preferred, auto, 1\n"
            conf.write_text(original_conf, encoding="utf-8")
            conf.unlink()
            hook = (home / "omarchy" / "hooks" / "post-boot.d" / "neo-eyes")
            original_home = autostart._config_home
            autostart._config_home = lambda: home
            quiet = contextlib.redirect_stdout(io.StringIO())
            try:
                with quiet:
                    check(autostart.run_autostart(["install"]) == 0,
                          "F1: autostart install failed")
                hook_text = hook.read_text(encoding="utf-8")
                lua_text = lua.read_text(encoding="utf-8")
                check(autostart.HOOK_MARKER in hook_text
                      and "neo_eyes.py" in hook_text,
                      "F1: the Omarchy hook was not written")
                check(bool(hook.stat().st_mode & 0o111),
                      "F1: the Omarchy hook is not executable")
                check(autostart.HYPR_MARKER in lua_text
                      and 'o.launch_on_start(' in lua_text
                      and 'o.launch_on_start("other")' in lua_text,
                      "F1: the Hyprland line broke the existing Lua config")
                with quiet:
                    check(autostart.run_autostart(["install"]) == 0,
                          "F1: second autostart install failed")
                check(lua.read_text(encoding="utf-8") == lua_text,
                      "F1: autostart install is not idempotent")
                with quiet:
                    check(autostart.run_autostart(["remove"]) == 0,
                          "F1: autostart remove failed")
                check(not hook.exists(), "F1: autostart remove left the hook behind")
                check(lua.read_text(encoding="utf-8") == original_lua,
                      "F1: autostart remove did not restore the Lua config")

                # Classic hyprland.conf gets an exec-once line instead.
                lua.unlink()
                conf.write_text(original_conf, encoding="utf-8")
                with quiet:
                    check(autostart.run_autostart(["install", "hyprland"]) == 0,
                          "F1: classic Hyprland install failed")
                conf_text = conf.read_text(encoding="utf-8")
                check(autostart.HYPR_CONF_MARKER in conf_text
                      and "exec-once = " in conf_text
                      and original_conf in conf_text
                      and autostart.HYPR_MARKER not in conf_text,
                      "F1: no classic exec-once block was written to hyprland.conf")
                with quiet:
                    autostart.run_autostart(["remove", "hyprland"])
                check(conf.read_text(encoding="utf-8") == original_conf,
                      "F1: classic autostart remove did not restore the file")
            finally:
                autostart._config_home = original_home

    # Multi-monitor: outputs compare by connector, a global point is matched
    # against logical monitor geometries, a pinned monitor wins over the
    # pointer, and only auto overlay/fullscreen follow the pointer.
    class FakeGeometry:
        def __init__(self, x, y, width, height):
            self.x, self.y = x, y
            self.width, self.height = width, height

    class FakeMonitor:
        def __init__(self, name, x=0, y=0, width=1920, height=1080):
            self.name = name
            self.geometry = FakeGeometry(x, y, width, height)

        def get_connector(self):
            return self.name

        def get_geometry(self):
            return self.geometry

    first = FakeMonitor("HDMI-A-1", 0, 0, 1536, 864)     # 1920x1080 @ 1.25
    second = FakeMonitor("DP-1", 1536, 0, 1920, 1080)
    check(connector(first) == "HDMI-A-1"
          and connector(None) is None
          and same_monitor(first, FakeMonitor("HDMI-A-1"))
          and not same_monitor(first, second)
          and monitor_by_name([first, second], "DP-1") is second
          and monitor_by_name([first, second], "") is None,
          "multi-monitor: connector matching is wrong")
    check(geometry_contains(first.geometry, (782, 452))
          and geometry_contains(first.geometry, (1535.5, 863.5))
          and not geometry_contains(first.geometry, (1536, 500))
          and not geometry_contains(first.geometry, (-1, 0))
          and not geometry_contains(None, (0, 0))
          and monitor_at_point([first, second], (782, 452)) is first
          and monitor_at_point([first, second], (1536, 0)) is second
          and monitor_at_point([first, second], (4000, 0)) is None
          and monitor_at_point([first, second], None) is None,
          "multi-monitor: pointer-to-output geometry matching is wrong")
    check(follows_pointer("overlay", "")
          and follows_pointer("fullscreen", "")
          and not follows_pointer("window", "")
          and not follows_pointer("overlay", "HDMI-A-1")
          and not follows_pointer("fullscreen", "DP-1"),
          "multi-monitor: follow/pin rules are wrong")

    # F2: lock and DPMS state parsing pauses for the watched output only,
    # recognises a stranded lock, and fails open (keeps rendering) on junk.
    check(parse_locked("false") is False
          and parse_locked("true") is True
          and parse_locked('{"locked": true}') is True
          and parse_locked('{"locked": false}') is False
          and parse_locked("nonsense") is None
          and parse_locked(None) is None,
          "F2: locked replies were not parsed correctly")
    unlocked = json.dumps({"locked": False})
    one_on = [{"name": "HDMI-A-1", "dpmsStatus": True, "disabled": False,
               "solitaryBlockedBy": None}]
    one_off = [{"name": "HDMI-A-1", "dpmsStatus": False, "disabled": False,
                "solitaryBlockedBy": None}]
    two = [
        {"name": "HDMI-A-1", "dpmsStatus": True, "disabled": False,
         "solitaryBlockedBy": None},
        {"name": "DP-1", "dpmsStatus": False, "disabled": False,
         "solitaryBlockedBy": None},
    ]
    check(pause_reason(unlocked, json.dumps(one_on), "HDMI-A-1") is None,
          "F2: an awake locked-off session paused")
    check(pause_reason(unlocked, json.dumps(one_off), "HDMI-A-1")
          == REASON_OUTPUT_OFF,
          "F2: DPMS off on the watched output did not pause")
    check(pause_reason(unlocked, json.dumps(one_off), None)
          == REASON_OUTPUT_OFF,
          "F2: a single output with DPMS off did not pause")
    check(pause_reason(unlocked, json.dumps(two), "HDMI-A-1") is None
          and pause_reason(unlocked, json.dumps(two), "DP-1")
          == REASON_OUTPUT_OFF
          and pause_reason(unlocked, json.dumps(two), None) is None,
          "F2: multi-monitor DPMS ignored the watched output")
    check(pause_reason(unlocked, "[]", None) is None
          and pause_reason("garbage", "garbage", None) is None,
          "F2: unknown compositor state paused rendering")
    check(pause_reason('{"locked": true}', json.dumps(one_on), "HDMI-A-1")
          == REASON_LOCKED,
          "F2: a locked session did not pause")
    stranded = [{"name": "HDMI-A-1", "dpmsStatus": True, "disabled": False,
                 "solitaryBlockedBy": ["LOCK"]}]
    check(pause_reason(unlocked, json.dumps(stranded), "HDMI-A-1")
          == REASON_LOCKED,
          "F2: a stranded session lock was not detected")
    disabled = [{"name": "HDMI-A-1", "dpmsStatus": True, "disabled": True,
                 "solitaryBlockedBy": None}]
    check(pause_reason(unlocked, json.dumps(disabled), "HDMI-A-1")
          == REASON_OUTPUT_OFF,
          "F2: a disabled output did not pause")

    # Smart gaze and privacy shield: Hyprland replies parse into the focused
    # window, a title-bar target, bar rectangles, and a privacy match that
    # never carries the sensitive title.
    active_reply = json.dumps({
        "address": "0xabc", "mapped": True, "hidden": False,
        "at": [100, 200], "size": [800, 600], "monitor": 0,
        "class": "org.keepassxc.KeePassXC", "initialClass": "org.keepassxc.KeePassXC",
        "title": "Passwords — KeePassXC",
    })
    parsed = parse_activewindow(active_reply)
    check(parsed is not None
          and parsed.address == "0xabc"
          and parsed.app == "org.keepassxc.KeePassXC"
          and parsed.rect == (100.0, 200.0, 800.0, 600.0)
          and parsed.monitor == 0
          and window_title_point(parsed) == (500.0, 228.0),
          "attention: active window did not parse into a title-bar target")
    check(parse_activewindow("{}") is None
          and parse_activewindow("not json") is None
          and parse_activewindow(None) is None,
          "attention: empty or garbage activewindow was not ignored")
    layers_reply = json.dumps({
        "HDMI-A-1": {"levels": {
            "0": [{"namespace": "omarchy-background", "x": 0, "y": 0,
                   "w": 1536, "h": 864}],
            "2": [{"namespace": "omarchy-bar", "x": 0, "y": 0,
                   "w": 1536, "h": 26}],
        }},
        "DP-1": {"levels": {
            "2": [{"namespace": "waybar", "x": 1536, "y": 0,
                   "w": 1920, "h": 32}],
        }},
    })
    bars = parse_bar_rects(layers_reply)
    check((0.0, 0.0, 1536.0, 26.0) in bars
          and (1536.0, 0.0, 1920.0, 32.0) in bars
          and len(bars) == 2,
          f"attention: bar layers did not parse: {bars}")
    shifted = parse_bar_rects(layers_reply, [
        {"name": "HDMI-A-1", "x": 0, "y": 0},
        {"name": "DP-1", "x": 1536, "y": 0},
    ])
    check((0.0, 0.0, 1536.0, 26.0) in shifted
          and (3072.0, 0.0, 1920.0, 32.0) in shifted,
          f"attention: layer bars ignored monitor origins: {shifted}")
    reserved_reply = json.dumps([
        {"name": "HDMI-A-1", "x": 0, "y": 0, "width": 1920, "height": 1080,
         "scale": 1.25, "reserved": [0, 26, 0, 0]},
        {"name": "DP-1", "x": 1920, "y": 0, "width": 1920, "height": 1080,
         "scale": 1.0, "reserved": [0, 0, 40, 0]},
    ])
    reserved_bars = bar_rects_from_monitors(reserved_reply)
    check((0.0, 0.0, 1536.0, 26.0) in reserved_bars
          and any(abs(rect[0] - 3800.0) < 0.01 for rect in reserved_bars),
          f"attention: monitor reserved bars did not parse: {reserved_bars}")

    normal_window = ActiveWindow(app="firefox", title="Docs — Mozilla Firefox")
    sensitive_window = ActiveWindow(app="org.keepassxc.KeePassXC",
                                    title="Passwords — KeePassXC")
    private_window = ActiveWindow(app="firefox",
                                  title="New Private Window — Mozilla Firefox")
    check(privacy_match(sensitive_window, Config()) == "app"
          and privacy_match(private_window, Config()) == "title"
          and privacy_match(normal_window, Config()) is None
          and privacy_match(sensitive_window,
                            Config(privacy_apps=("KEEPASS",))) == "app"
          and privacy_match(sensitive_window,
                            Config(privacy_apps=("other",))) is None
          and privacy_match(normal_window, Config(privacy_force=True))
          == "manual"
          and privacy_match(sensitive_window,
                            Config(privacy_shield=False)) is None
          and privacy_match(sensitive_window,
                            Config(privacy_shield=False,
                                   privacy_force=True)) == "manual",
          "privacy: sensitive/private matching is wrong")
    check(is_own_window(ActiveWindow(title=APP_NAME))
          and is_own_window(ActiveWindow(title=APP_NAME + " settings"))
          and not is_own_window(normal_window),
          "privacy: neo-eyes' own windows were not ignored")

    # Runtime attention/privacy wiring: a sensitive window closes the view,
    # status reports only the category (never the title), and manual force
    # still works when automatic matching is off.
    class ProbeCursor:
        error = ""

        def pos(self):
            return (100.0, 100.0)

    class ProbeTracker:
        rect = (0.0, 300.0, 360.0, 170.0)

        def refresh(self):
            pass

    class ProbeApp(AppBase):
        def _make_cursor(self):
            return ProbeCursor()

        def _make_window_tracker(self):
            return ProbeTracker()

        def _request_redraw(self):
            pass

        def _set_opacity(self, value):
            pass

        def _window_size(self):
            return (360, 170)

        def _apply_mode(self):
            pass

        def _apply_size(self):
            pass

        def _schedule_track(self, delay_ms):
            pass

        def _start_control_accept(self):
            pass

    with tempfile.TemporaryDirectory() as tmp:
        probe_path = Path(tmp) / "config.toml"
        probe_path.write_text(CONFIG_TEMPLATE, encoding="utf-8")
        probe = ProbeApp(load_config(probe_path), probe_path, {})
        secret_title = "Passwords — KeePassXC — Super Secret"
        probe.attention.active = ActiveWindow(
            app="org.keepassxc.KeePassXC", title=secret_title,
            rect=(100.0, 100.0, 800.0, 600.0))
        probe._update_attention(10.0, poll=False)
        status = probe._status()
        check(probe.view.forced_closed and "closed (sensitive app)" in status
              and secret_title not in status,
              "privacy: runtime did not close or leaked the window title")
        probe.attention.active = ActiveWindow(app="firefox", title="Docs")
        probe._update_attention(11.0, poll=False)
        check(not probe.view.forced_closed and "privacy   open" in probe._status(),
              "privacy: leaving the sensitive window did not reopen")
        check(probe.handle("privacy") == "privacy = auto"
              and probe.handle("privacy on") == "privacy = forced closed"
              and probe.view.forced_closed
              and "closed (manual)" in probe._status()
              and probe.handle("privacy auto") == "privacy = auto"
              and not probe.view.forced_closed,
              "privacy: ctl privacy on/off/auto did not drive the shield")
        probe.handle("privacy_shield off")
        probe.attention.active = ActiveWindow(
            app="org.keepassxc.KeePassXC", title=secret_title)
        probe._update_attention(12.0, poll=False)
        check(not probe.view.forced_closed
              and "privacy   disabled" in probe._status(),
              "privacy: privacy_shield off did not disable matching")
        probe.handle("privacy_shield on")
        probe.handle("privacy_apps none")
        probe._update_attention(13.0, poll=False)
        check(not probe.view.forced_closed,
              "privacy: clearing privacy_apps did not stop app matching")

    # In fullscreen the eye height is capped at 28% of the surface (D3);
    # in window mode it is capped at 48% to leave room for the stage (R3);
    # in overlay it is not capped unless max_eye says so.
    for mode, size, expected in (("fullscreen", (2560, 1440), 0.28 * 1440),
                                 ("window", (640, 400), 0.48 * 400),
                                 ("overlay", (360, 170), 0.0)):
        config = Config(mode=mode)
        view = EyesView(config, build_palette(config), HyprCursor(),
                        WindowTracker("neo-eyes"))
        view.width, view.height = float(size[0]), float(size[1])
        cap = view._max_eye()
        check(abs(cap - expected) < 0.01,
              f"{mode} at {size[0]}x{size[1]}: eye cap is {cap}, want {expected}")
        for shape in view.shapes():
            check(shape.ry * 2 <= expected + 0.01 if expected else True,
                  f"{mode}: eye ignores the height cap")
    for text in ("80x60", "3840x2160", " 1920 × 1080 "):
        try:
            parse_size(text)
        except ValueError as error:
            check(False, f"size {text!r} rejected: {error}")
    for text in ("20x20", "9999x60", "wide"):
        try:
            parse_size(text)
            check(False, f"size {text!r} was accepted")
        except ValueError:
            pass

    # C3: doze off after sleep_after, wake within 200 ms of movement.
    config = Config(sleep_after=1)
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view._last_move = 0.0
    clock = 0.0
    for _ in range(400):          # 4 s of stillness in 10 ms steps
        clock += 0.01
        view._update_mood(clock, 0.01)
    check(view.sleeping, "C3: the eyes never dozed off")
    check(abs(view.lid - EyesView.SLEEP_LID) < 0.05,
          f"C3: the droop settled at {view.lid:.2f}")
    view._last_move = clock
    for _ in range(20):           # 200 ms of movement
        clock += 0.01
        view._update_mood(clock, 0.01)
    check(not view.sleeping and view.lid < 0.06,
          f"C3: waking took longer than 200 ms (lid {view.lid:.2f})")

    # C4: reduced_motion must keep the eyes still on a click.
    config = Config(reduced_motion=True)
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view.squint()
    check(view.squint_level == 0.0, "C4: squint ignored reduced_motion")

    # reduced_motion stops blinks as well as fades and squints (N10).
    config = Config(reduced_motion=True)
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view.width, view.height = 360.0, 170.0
    view._next_blink = 0.0
    for step in range(20):
        view.tick(1000.0 + step * 0.05, 0.05)
        check(view.openness == 1.0, "N10: reduced_motion still blinks")
        if view.openness != 1.0:
            break

    # S2: the lids are a mask, so a blink must never stretch the eye and the
    # iris must be hidden exactly when the lids meet.
    def rest_view() -> "EyesView":
        # Overlay explicitly: these pixel checks assume a transparent surface,
        # independent of the platform default (window on Windows paints an
        # opaque stage behind the eyes).
        config = Config(theme="mono", shadow=False, mode="overlay")
        view = EyesView(config, build_palette(config), HyprCursor(),
                        WindowTracker("neo-eyes"))
        view.width, view.height = 360.0, 170.0
        view.look = [(0.0, 0.0), (0.0, 0.0)]
        return view

    def render(view) -> cairo.ImageSurface:
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 360, 170)
        view.draw(None, cairo.Context(surface), 360, 170)
        surface.flush()
        return surface

    def pixels(surface) -> tuple:
        data = bytes(surface.get_data())
        return data, surface.get_stride()

    def alpha_box(surface) -> tuple[int, int, int, int]:
        """The bounding box of everything a surface actually painted."""
        data, stride = pixels(surface)
        width, height = surface.get_width(), surface.get_height()
        box = (width, height, -1, -1)
        for y in range(height):
            for x in range(width):
                if data[y * stride + 4 * x + 3] > 8:
                    box = (min(box[0], x), min(box[1], y),
                           max(box[2], x), max(box[3], y))
        return box

    def pupil_run(surface, cx: float, cy: float) -> int:
        data, stride = pixels(surface)
        row = data[int(cy) * stride:(int(cy) + 1) * stride]

        def dark(x: int) -> bool:
            blue, green, red, alpha = (row[4 * x], row[4 * x + 1],
                                       row[4 * x + 2], row[4 * x + 3])
            return (alpha > 200
                    and 0.2126 * red + 0.7152 * green + 0.0722 * blue < 26)

        centre = int(cx)
        if not dark(centre):
            return 0
        left = right = centre
        while left > 0 and dark(left - 1):
            left -= 1
        while right < 359 and dark(right + 1):
            right += 1
        return right - left + 1

    view = rest_view()
    resting = render(view)
    shapes = view.shapes()
    open_pupil = pupil_run(resting, shapes[0].cx, shapes[0].cy)
    view.openness_eyes = [0.5, 0.5]
    half = render(view)
    half_pupil = pupil_run(half, shapes[0].cx, shapes[0].cy)
    check(open_pupil > 4 and abs(half_pupil - open_pupil) <= 2,
          f"S2: a blink stretched the pupil ({open_pupil} -> {half_pupil} px)")

    # A closed eye: the lids meet, and nothing of the iris or pupil shows.
    # The lids are coloured material now, so "is it dark" no longer means
    # "the pupil is visible": instead the closed frame must not change when
    # the pupil does. Scale the pupil and move the gaze; if any of the iris
    # leaked through the shut lid, these frames would differ.
    view.openness_eyes = [0.0, 0.0]
    closed = render(view)
    view.pupil_scale = 1.0
    view.look = [(shapes[0].rx * 0.8, shapes[0].ry * 0.8),
                 (-shapes[1].rx * 0.8, -shapes[1].ry * 0.8)]
    drifted = render(view)
    view.pupil_scale = 0.72
    shrunk = render(view)
    view.pupil_scale = 1.0
    view.look = [(0.0, 0.0), (0.0, 0.0)]
    check(bytes(closed.get_data()) == bytes(drifted.get_data())
          and bytes(closed.get_data()) == bytes(shrunk.get_data()),
          "S2: the iris or pupil shows through a shut lid")

    # Small eyes have their own LODs; they still must not leak pixels.
    tiny = cairo.ImageSurface(cairo.FORMAT_ARGB32, 104, 76)
    tiny_view = rest_view()
    tiny_view.width, tiny_view.height = 104.0, 76.0
    tiny_view.openness_eyes = [0.6, 0.6]
    tiny_view.draw(None, cairo.Context(tiny), 104, 76)
    tiny.flush()

    # The margin has to be a visible line, not a hairline that vanishes:
    # across a shut eye it must be dark and span the width of the eye.
    data, stride = pixels(closed)
    dark_run = 0
    for shape in shapes:
        centre = int(shape.cy)
        thinnest = 1.0
        span = 0
        for y in range(centre - 4, centre + 5):
            row = data[y * stride:(y + 1) * stride]
            dark = 0
            for x in range(max(0, int(shape.cx - shape.rx)),
                           min(360, int(shape.cx + shape.rx)) + 1):
                blue, green, red, alpha = (row[4 * x + offset]
                                           for offset in range(4))
                if alpha < 200:
                    continue
                value = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255.0
                thinnest = min(thinnest, value)
                if value < 0.55:
                    dark += 1
            span = max(span, dark)
        check(thinnest < 0.62 and span >= shape.rx * 1.2,
              f"S2: the shut margin is not a line (min {thinnest:.2f}, "
              f"{span} px of {shape.rx * 2:.0f})")
        dark_run += span
    check(dark_run > 0, "S2: no margin was drawn at all")

    # Iris texture must switch off below the LOD, or tiny eyes look dirty.
    check(not view._iris_detail(12.0) and view._iris_detail(30.0),
          "S2: the iris detail LOD is wrong")

    # Nothing may be painted outside the eye itself (shadow off).
    for label, surface in (("rest", resting), ("half", half), ("shut", closed),
                           ("tiny", tiny)):
        box = alpha_box(surface)
        if label == "tiny":
            used = tiny_view.shapes()
            pad = 2.0
        else:
            used = shapes
            pad = 2.0
        limit = (min(shape.bounds()[0] for shape in used) - pad,
                 min(shape.bounds()[1] for shape in used) - pad,
                 max(shape.bounds()[2] for shape in used) + pad,
                 max(shape.bounds()[3] for shape in used) + pad)
        check(box[0] >= limit[0] and box[1] >= limit[1]
              and box[2] <= limit[2] and box[3] <= limit[3],
              f"S2: {label} paints outside the eyes: {box} vs {limit}")

    # A full blink must end exactly on the resting look (S2).
    view = rest_view()
    before = pixels(render(view))[0]
    view._next_blink = 0.0
    clock = 1000.0
    for _ in range(120):
        clock += 1.0 / 30.0
        view._update_blink(clock)      # no pointer polling: gaze stays put
        if not view.blinking and view.openness == 1.0:
            break
    check(not view.blinking, "S2: the blink never finished")
    after = pixels(render(view))[0]
    check(before == after, "S2: the eye does not return to its resting look")

    # A fullscreen surface holds the eyes, not the output (N7), and the
    # compositor centres it, so the cut must be symmetric.
    config = Config(theme="mono", mode="fullscreen")
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    surface_w, surface_h = view.fit_to_area(1536.0, 838.0)
    check(surface_w < 900 and surface_h < 360,
          f"N7: the fullscreen surface is still {surface_w}x{surface_h}")
    left, right = view.shapes()
    check(abs((left.cx + right.cx) / 2.0 - 768.0) < 1.0,
          "fullscreen: the pair is not centred on the output")
    check(abs(view.origin[0] - (1536.0 - view.origin[0] - surface_w)) <= 1.0,
          f"fullscreen: the cut {view.origin[0]}+{surface_w} is not symmetric")
    # The cut surface is drawn translated by -origin, so gaze coordinates
    # must subtract that offset from the global surface rectangle.
    view.tracker.rect = (
        (1536.0 - surface_w) / 2.0,
        26.0 + (838.0 - surface_h) / 2.0,
        surface_w, surface_h,
    )
    left_shape = view.shapes()[0]
    expected = (view.tracker.rect[0] - view.origin[0],
                view.tracker.rect[1] - view.origin[1])
    check(abs(view._origin()[0] - expected[0]) < 1e-6
          and abs(view._origin()[1] - expected[1]) < 1e-6,
          f"fullscreen: gaze origin {view._origin()} is not {expected}")
    # A pointer above the cut eyes must look up towards it, not down.
    view._pointer = (
        expected[0] + left_shape.cx,
        expected[1] + left_shape.cy - 200.0,
    )
    look_x, look_y = view._gaze(left_shape.cx, left_shape.cy, left_shape.ry)
    check(look_y < -1.0,
          f"fullscreen: gaze direction is inverted (look_y={look_y:.2f})")

    # N7: the cached backdrop is the eyes, not the output.
    config = Config(theme="mono", mode="fullscreen")
    view = EyesView(config, build_palette(config), HyprCursor(),
                    WindowTracker("neo-eyes"))
    view.width, view.height = 1536.0, 838.0
    view.draw(None, cairo.Context(
        cairo.ImageSurface(cairo.FORMAT_ARGB32, 16, 16)), 1536, 838)
    box = view._backdrop_box
    check(box[2] < 1000 and box[3] < 400,
          f"N7: the backdrop covers {box[2]}x{box[3]} of 1536x838")

    # R3: the window stage is opaque, dark, deterministic and keeps the
    # eyes clear; the black backdrop is genuinely black.
    def window_render(size, backdrop):
        config = Config(theme="mono", mode="window", backdrop=backdrop)
        view = EyesView(config, build_palette(config), HyprCursor(),
                        WindowTracker("neo-eyes"))
        view.width, view.height = float(size[0]), float(size[1])
        view.look = [(0.0, 0.0), (0.0, 0.0)]
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size[0], size[1])
        view.draw(None, cairo.Context(surface), size[0], size[1])
        surface.flush()
        return view, surface

    scene_view, glow_surface = window_render((640, 400), "glow")
    _, black_surface = window_render((640, 400), "black")
    _, glow_again = window_render((640, 400), "glow")
    glow_bytes = bytes(glow_surface.get_data())
    check(glow_bytes == bytes(glow_again.get_data()),
          "R3: the window stage is not deterministic")
    check(scene_view._scene is not None
          and scene_view._scene.get_width() == 640
          and scene_view._scene.get_height() == 400,
          "R3: the stage cache does not cover the window")
    check(scene_view._scene is not None and scene_view._backdrop_box[2] < 640,
          "R3: the eye shell was stretched to the whole window")

    def pixel(surface, x, y):
        data = bytes(surface.get_data())
        offset = y * surface.get_stride() + 4 * x
        blue, green, red, alpha = data[offset:offset + 4]
        return red / 255, green / 255, blue / 255, alpha / 255

    def lum(rgb):
        return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

    # Corners of the glow stage: opaque, dark, and still a little colour.
    for size, surface in (((640, 400), glow_surface),):
        for x, y in ((0, 0), (size[0] - 1, 0), (0, size[1] - 1),
                     (size[0] - 1, size[1] - 1)):
            red, green, blue, alpha = pixel(surface, x, y)
            check(alpha > 0.99 and lum((red, green, blue)) < 0.10,
                  f"R3: stage corner ({x},{y}) is not a dark opaque pixel")
    # The black backdrop's corners are pure black and opaque.
    for x, y in ((0, 0), (639, 0), (0, 399), (639, 399)):
        red, green, blue, alpha = pixel(black_surface, x, y)
        check(alpha > 0.99 and red + green + blue < 0.02,
              f"R3: black backdrop corner ({x},{y}) is not black")
    # The glow stage has a lit centre: brighter than the corners.
    centre = pixel(glow_surface, 320, 20)
    corner = pixel(glow_surface, 0, 0)
    check(lum(centre) > lum(corner),
          "R3: the glow stage has no lit centre")

    # A platform without layer-shell (Windows, or Wayland without the
    # protocol) runs in window mode even when config.mode asks for overlay:
    # the stage, eye cap and outline suppression must follow the effective
    # mode rather than the configured layer mode.
    layerless = Config(theme="mono", mode="overlay", backdrop="black")
    layerless_view = EyesView(layerless, build_palette(layerless),
                              HyprCursor(), WindowTracker("neo-eyes"))
    layerless_view.mode = "window"
    layerless_view.width, layerless_view.height = 640.0, 400.0
    layerless_view.look = [(0.0, 0.0), (0.0, 0.0)]
    layerless_surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 640, 400)
    layerless_view.draw(None, cairo.Context(layerless_surface), 640, 400)
    layerless_surface.flush()
    red, green, blue, alpha = pixel(layerless_surface, 0, 0)
    check(layerless_view._scene is not None
          and alpha > 0.99 and red + green + blue < 0.02
          and layerless_view._max_eye() <= 400 * EyesView.SCENE_EYE + 0.01,
          "platform: effective window mode did not drive the stage and eye cap")

    # R4: the creature pass. The iris fills the eye, the pupil fills the
    # iris, the sclera is mint and the hood is emerald; a resting eye is lit
    # from below. These are the proportions the look is tuned against.
    config = Config(theme="default")
    palette = build_palette(config)
    view = rest_view()
    left = view.shapes()[0]
    iris = iris_radius(left.ry)
    check(iris / left.ry >= 0.75,
          f"R4: the iris only fills {iris / left.ry:.2f} of the eye")
    check(0.54 <= config.pupil <= 0.68,
          f"R4: the pupil scale {config.pupil:.2f} left the creature range")

    # Material: a bright mint sclera, an emerald hood and a lit seam.
    check(min(palette.sclera_hi) > 0.72
          and palette.sclera_hi[1] >= palette.sclera_hi[0]
          and palette.sclera_hi[1] >= palette.sclera_hi[2],
          f"R4: the sclera is not bright mint: {palette.sclera_hi}")
    check(palette.lid_lo[1] > palette.lid_lo[0]
          and palette.lid_lo[1] > palette.lid_lo[2]
          and lum(palette.lid_lo) < 0.38,
          f"R4: the hood is not a dark emerald: {palette.lid_lo}")
    check(lum(palette.seam) > lum(palette.lid_hi),
          "R4: the shut seam is not the brightest part of the lid")
    check(palette.iris_base[1] > 0.45
          and palette.iris_base[1] > 2.0 * palette.iris_base[0],
          f"R4: the iris is not a saturated emerald: {palette.iris_base}")

    # V11: custom sclera and outline colours replace the derived material
    # independently, keep the pupil dark, and leave the default look intact.
    default_palette = build_palette(Config(theme="midnight"))
    custom_sclera = build_palette(Config(theme="midnight", sclera="#f4d7e8"))
    custom_outline = build_palette(Config(theme="midnight", outline="#3a1020"))
    check(custom_sclera.sclera_hi == parse_hex("#f4d7e8")
          and custom_sclera.sclera_lo != custom_sclera.sclera_hi
          and custom_sclera.outline == default_palette.outline,
          "V11: the custom sclera did not replace only the sclera")
    check(custom_outline.outline == parse_hex("#3a1020")
          and custom_outline.sclera_hi == default_palette.sclera_hi
          and sum(custom_outline.pupil) < 0.25,
          "V11: the custom outline did not replace only the edge")
    both = build_palette(Config(theme="midnight", sclera="#ffd2c2",
                                outline="#426b9b"))
    check(both.sclera_hi == parse_hex("#ffd2c2")
          and both.outline == parse_hex("#426b9b")
          and both.pupil == custom_outline.pupil,
          "V11: combining sclera and outline overrides is wrong")

    # V12: the theme redesign. Every built-in palette has its own coherent
    # material, the Iranian-deity themes are present, and the default keeps
    # NEO's emerald creature.
    deity_themes = ("mehr", "anahita", "tishtar", "azar", "bahram",
                    "sepandarmaz")
    check(all(name in BUILTIN_THEMES for name in deity_themes),
          "V12: the Iranian-deity themes are missing")
    seen_irises = set()
    for name in BUILTIN_THEMES:
        theme_palette = build_palette(Config(theme=name))
        seen_irises.add(tuple(round(channel, 4)
                              for channel in theme_palette.iris_base))
        check(theme_palette.name == name
              and lum(theme_palette.sclera_hi) > 0.70
              and lum(theme_palette.pupil) < 0.12
              and lum(theme_palette.seam) > lum(theme_palette.lid_hi)
              and lum(theme_palette.lid_lo) < 0.38,
              f"V12: theme {name!r} has an incoherent material")
    check(len(seen_irises) == len(BUILTIN_THEMES),
          "V12: two built-in themes share the same iris material")
    default_iris = build_palette(Config(theme="default")).iris_base
    check(default_iris[1] > 0.45
          and default_iris[1] > 2.0 * default_iris[0],
          f"V12: the default theme lost its emerald iris: {default_iris}")
    for name in deity_themes:
        theme_palette = build_palette(Config(theme=name))
        check(theme_palette.iris_base != default_iris,
              f"V12: deity theme {name!r} does not have its own iris")
    anahita = build_palette(Config(theme="anahita"))
    tinted = build_palette(Config(theme="anahita", accent="#ff2d95"))
    check(tinted.iris_base != anahita.iris_base
          and tinted.sclera_hi == anahita.sclera_hi
          and tinted.outline != anahita.outline,
          "V12: a custom accent did not tint a full theme's iris")

    # An open eye: the pupil is big, and the lower iris catches the light.
    view = rest_view()
    open_surface = render(view)
    width = pupil_run(open_surface, left.cx, left.cy)
    check(width >= iris * 2.0 * 0.54,
          f"R4: the pupil is {width} px in a {iris * 2.0:.0f} px iris")
    upper = lum(pixel(open_surface, int(left.cx), int(left.cy - iris * 0.76))[:3])
    lower = lum(pixel(open_surface, int(left.cx), int(left.cy + iris * 0.76))[:3])
    check(lower > upper + 0.01,
          f"R4: the lower iris is not the lit side ({upper:.2f} vs {lower:.2f})")
    edge = lum(pixel(open_surface, int(left.cx), int(left.cy + left.ry * 0.90))[:3])
    check(edge > 0.55,
          f"R4: the resting eye shows no mint sclera ({edge:.2f})")

    # V11 in pixels: a custom sclera actually reaches the eye's white.
    red_config = Config(theme="mono", shadow=False, sclera="#ff3b30",
                        mode="overlay")
    red_view = EyesView(red_config, build_palette(red_config), HyprCursor(),
                        WindowTracker("neo-eyes"))
    red_view.width, red_view.height = 360.0, 170.0
    red_view.look = [(0.0, 0.0), (0.0, 0.0)]
    red_surface = render(red_view)
    red_left = red_view.shapes()[0]
    red, green, blue, alpha = pixel(red_surface, int(red_left.cx),
                                    int(red_left.cy + red_left.ry * 0.90))
    check(alpha > 0.99 and red > green + 0.10 and red > blue + 0.10,
          f"V11: the custom sclera is not painted "
          f"({red:.2f}, {green:.2f}, {blue:.2f})")

    # A squint slopes the two lids inwards, mirrored, and never leaks.
    view = rest_view()
    view.squint_level = 1.0
    squint_left, squint_right = view.lids()
    check(abs(squint_left.tilt + squint_right.tilt) < 1e-6
          and squint_left.tilt * squint_right.tilt < 0.0,
          "R4: the squint tilt is not mirrored")

    # R5: life. A breath swells the pupil and settles back exactly, inside
    # the creature's proportions.
    view = rest_view()
    base_pupil = view.expression().pupil
    view.breath = 1.0
    peak_pupil = view.expression().pupil
    view.breath = 0.0
    check(0.54 <= base_pupil <= 0.68 and base_pupil < peak_pupil <= 0.68,
          f"R5: a breath left the creature range "
          f"({base_pupil:.3f} -> {peak_pupil:.3f})")

    # The breath is paced: nothing, then one slow swell, then stillness.
    view = rest_view()
    view._breath_start = -1.0
    view._next_breath = 100.0
    view._update_breath(99.0)
    check(view.breath == 0.0 and view._breath_start < 0.0,
          "R5: a breath began before it was due")
    view._update_breath(100.0)
    check(view._breath_start == 100.0 and view.breath == 0.0,
          "R5: the breath did not start at phase zero")
    view._update_breath(100.0 + view.BREATH_TIME * 0.5)
    check(0.98 < view.breath <= 1.0,
          f"R5: the breath does not peak ({view.breath:.2f})")
    done = 100.0 + view.BREATH_TIME + 0.01
    view._update_breath(done)
    check(view.breath == 0.0 and 8.0 <= view._next_breath - done <= 15.01,
          "R5: the breath did not settle, or did not pace the next one")

    # The bloom: rises quickly, holds briefly, settles to exactly zero.
    view = rest_view()
    view._glow_hold_until = 10.0
    for _ in range(40):
        view._update_glow(0.0, 1.0 / 60.0)
    check(0.95 < view.glow <= 1.0,
          f"R5: the bloom does not rise cleanly ({view.glow:.2f})")
    for _ in range(360):
        view._update_glow(20.0, 1.0 / 60.0)
    check(view.glow == 0.0, f"R5: the bloom never settled ({view.glow:.3f})")
    view.spark()
    check(view._glow_hold_until > time.monotonic(),
          "R5: sparking did not hold the bloom")

    # A glance looks somewhere within reach, then settles back to centre.
    view = rest_view()
    shapes = view.shapes()
    view._wander_until = 0.0
    view._glancing = False
    view._glance(shapes, 0.0)
    targets = view._glance(shapes, 0.0)
    limit = gaze_reach(shapes[0].ry)
    reach = math.hypot(*targets[0])
    check(view._glancing and 0.0 < reach <= limit * 1.0001,
          f"R5: a glance reached {reach:.2f} px of {limit:.2f} allowed")
    targets = view._glance(shapes, view._wander_until + 0.01)
    check(not view._glancing and targets == [(0.0, 0.0), (0.0, 0.0)],
          "R5: the gaze did not settle after a glance")
    check(Config().wander, "R5: glances are off by default")

    # Life is still inside the eye: a breath and a full bloom paint no
    # pixels of their own outside the silhouette.
    view = rest_view()
    view.breath = 1.0
    breathing = render(view)
    view.breath = 0.0
    view.glow = 1.0
    blooming = render(view)
    view.glow = 0.0
    limit = (min(shape.bounds()[0] for shape in view.shapes()) - 2.0,
             min(shape.bounds()[1] for shape in view.shapes()) - 2.0,
             max(shape.bounds()[2] for shape in view.shapes()) + 2.0,
             max(shape.bounds()[3] for shape in view.shapes()) + 2.0)
    for label, surface in (("breath", breathing), ("bloom", blooming)):
        box = alpha_box(surface)
        check(box[0] >= limit[0] and box[1] >= limit[1]
              and box[2] <= limit[2] and box[3] <= limit[3],
              f"R5: the {label} paints outside the eyes: {box} vs {limit}")

    # reduced_motion keeps the creature still.
    calm = Config(reduced_motion=True)
    calm_view = EyesView(calm, build_palette(calm), HyprCursor(),
                         WindowTracker("neo-eyes"))
    calm_view.width, calm_view.height = 360.0, 170.0
    calm_view._next_breath = 0.0
    calm_view._update_breath(time.monotonic())
    calm_view.spark()
    calm_view._update_glow(time.monotonic(), 0.016)
    check(calm_view.breath == 0.0 and calm_view.glow == 0.0
          and calm_view._glow_value == 0.0
          and calm_view._glow_hold_until == 0.0,
          "R5: reduced_motion still breathes or blooms")

    # The new keys bound their inputs.
    check(_coerce("sleep_after", "-5") == 0
          and _coerce("sleep_after", "99999") == 7200
          and _coerce("reactive", "off") is False,
          "config: sleep_after / reactive did not coerce")

    # Smart gaze: focus changes glance at the window title bar, the bar is a
    # resting target, and moving the pointer wins immediately.
    class StillCursor:
        error = ""

        def pos(self):
            return None

    smart = Config(theme="mono", mode="overlay", blink=False, wander=False,
                   sleep_after=0, follow_window=True, follow_bar=False)
    smart_view = EyesView(smart, build_palette(smart), StillCursor(),
                          WindowTracker("neo-eyes"))
    smart_view.width, smart_view.height = 360.0, 170.0
    smart_view.tracker.rect = (0.0, 300.0, 360.0, 170.0)
    smart_view._pointer = (180.0, 600.0)
    smart_view._last_move = 9.0
    smart_view.focus_target = (180.0, 100.0)
    smart_view.notify_focus_changed(9.5, smart_view.focus_target)
    check(smart_view.tick(9.5, 0.05)
          and smart_view.look[0][1] < -1.0,
          "smart gaze: a focus change did not glance at the title bar")
    smart_view._pointer = (250.0, 600.0)
    smart_view._last_move = 9.6
    smart_view.tick(9.6, 0.05)
    check(smart_view._focus_glance_until == 0.0,
          "smart gaze: pointer movement did not cancel the focus glance")
    missing_pointer = EyesView(smart, build_palette(smart), StillCursor(),
                               WindowTracker("neo-eyes"))
    missing_pointer.width, missing_pointer.height = 360.0, 170.0
    missing_pointer.tracker.rect = (0.0, 300.0, 360.0, 170.0)
    missing_pointer.focus_target = (180.0, 100.0)
    missing_pointer.notify_focus_changed(9.5, missing_pointer.focus_target)
    check(missing_pointer.tick(9.5, 0.05)
          and missing_pointer.look[0][1] < -1.0,
          "smart gaze: a missing cursor broke the focus glance")

    bar_config = Config(theme="mono", mode="overlay", blink=False, wander=False,
                        sleep_after=0, follow_window=False, follow_bar=True)
    bar_view = EyesView(bar_config, build_palette(bar_config), StillCursor(),
                        WindowTracker("neo-eyes"))
    bar_view.width, bar_view.height = 360.0, 170.0
    bar_view.tracker.rect = (0.0, 300.0, 360.0, 170.0)
    bar_view._pointer = (180.0, 385.0)
    bar_view._last_move = 0.0
    bar_view.bar_rects = [(0.0, 0.0, 1536.0, 26.0)]
    check(bar_view._bar_target() == (180.0, 13.0),
          f"smart gaze: bar target is {bar_view._bar_target()}")
    bar_view.tick(10.0, 0.05)
    check(bar_view._glancing and bar_view.look[0][1] < -1.0,
          "smart gaze: a resting pointer did not glance at the bar")
    check(privacy_match(normal_window, smart) is None
          and smart.follow_window,
          "smart gaze: the test config was mutated")

    # Privacy shield: forced closure reaches exactly shut lids, paints no
    # iris leak, settles to a still frame, holds briefly and reopens.
    private_config = Config(theme="mono", mode="overlay", shadow=False,
                            blink=True, wander=True, sleep_after=0)
    private_view = rest_view()
    private_view.config = private_config
    private_view.set_privacy(True, "app", 10.0)
    clock = 10.0
    for _ in range(5):           # 0.1 s: already mostly shut
        clock += 0.02
        private_view.tick(clock, 0.02)
    check(private_view.privacy > 0.9,
          f"privacy: closure is too slow ({private_view.privacy:.2f} at 0.1 s)")
    for _ in range(75):
        clock += 0.02
        private_view.tick(clock, 0.02)
    upper_left, upper_right = private_view.lids()
    check(private_view.privacy == 1.0 and private_view.forced_closed
          and upper_left.upper == 1.0 and upper_left.lower == 1.0
          and upper_right.upper == 1.0 and upper_right.lower == 1.0,
          "privacy: the eyes did not shut completely")
    settled = private_view.tick(clock + 0.02, 0.02)
    check(not settled,
          "privacy: a shut eye still requested frames")
    shut = render(private_view)
    private_view.pupil_scale = 0.72
    private_view.look = [(20.0, 10.0), (-20.0, -10.0)]
    leaked = render(private_view)
    check(bytes(shut.get_data()) == bytes(leaked.get_data()),
          "privacy: the iris leaked through the forced-shut lids")
    private_view.set_privacy(False, "", 20.0)
    release = 20.0
    for _ in range(15):          # 0.3 s: still inside the release hold
        release += 0.02
        private_view._update_privacy(release, 0.02)
    check(private_view.privacy == 1.0,
          "privacy: the release hold was shorter than 0.35 s")
    for _ in range(100):         # 2 s more: fully open again
        release += 0.02
        private_view._update_privacy(release, 0.02)
    check(not private_view.forced_closed and private_view.privacy == 0.0
          and private_view.lids()[0].idle,
          "privacy: the eyes did not reopen after the hold")
    sleepy = Config(theme="mono", mode="overlay", shadow=False,
                    sleep_after=1)
    sleepy_view = rest_view()
    sleepy_view.config = sleepy
    sleepy_view.set_privacy(True, "app", 0.0)
    sleepy_view._update_mood(100.0, 0.05)
    check(not sleepy_view.sleeping and sleepy_view.lid == 0.0,
          "privacy: dozing moved the lids while the shield was shut")

    # Windows/platform portability: defaults, helpers, paths, Startup folder
    # launcher and both control endpoint kinds, all offscreen and in temp dirs.
    check(bool(platform_module.platform_name()),
          "platform: platform_name() is empty")
    expected_default = "window" if platform_module.IS_WINDOWS else "overlay"
    check(platform_module.DEFAULT_MODE == expected_default,
          "platform: default mode does not match the platform")
    check(Config().mode == expected_default,
          "config: default mode is not platform-aware")
    check(f'mode = "{expected_default}"' in CONFIG_TEMPLATE,
          "config: template mode is not platform-aware")
    check(platform_module.supports_omarchy() == platform_module.IS_LINUX,
          "platform: Omarchy support is not Linux-only")

    from . import cli as cli_module
    original_win = cli_module.IS_WINDOWS
    original_qt = cli_module._qt_available
    try:
        cli_module._qt_available = lambda: True
        cli_module.IS_WINDOWS = True
        check(cli_module._select_backend("auto") == "qt"
              and cli_module._select_backend("qt") == "qt"
              and cli_module._select_backend("gtk") == "gtk",
              "platform: Windows backend selection did not prefer Qt")
        cli_module.IS_WINDOWS = False
        check(cli_module._select_backend("auto") == "gtk",
              "platform: Linux backend selection did not default to GTK")
        cli_module.IS_WINDOWS = True
        cli_module._qt_available = lambda: False
        check(cli_module._select_backend("auto") == "gtk",
              "platform: Windows auto did not fall back to GTK without PySide6")
    finally:
        cli_module.IS_WINDOWS = original_win
        cli_module._qt_available = original_qt
    check(platform_module.effective_mode("overlay", False) == "window"
          and platform_module.effective_mode("fullscreen", False) == "window"
          and platform_module.effective_mode("overlay", True) == "overlay"
          and platform_module.effective_mode("fullscreen", True) == "fullscreen"
          and platform_module.effective_mode("window", True) == "window",
          "platform: layer-shell fallback does not map to window mode")

    from .windows import (Win32Cursor, Win32WindowTracker,
                          default_runtime_root, runtime_dirs)
    win_cursor = Win32Cursor()
    win_tracker = Win32WindowTracker("neo-eyes")
    win_tracker.refresh()
    if not platform_module.IS_WINDOWS:
        check(win_cursor.pos() is None and win_tracker.rect is None,
              "platform: Win32 helpers are not inert off Windows")
    made_cursor = make_cursor()
    made_tracker = make_window_tracker("neo-eyes-selfcheck")
    if platform_module.IS_WINDOWS:
        check(type(made_cursor).__name__ == "Win32Cursor"
              and type(made_tracker).__name__ == "Win32WindowTracker",
              "platform: Windows did not select the Win32 desktop helpers")
    else:
        check(type(made_cursor).__name__ == "HyprCursor"
              and type(made_tracker).__name__ == "WindowTracker",
              "platform: POSIX did not select the Hyprland desktop helpers")
    made_tracker.refresh()

    # Native cmd/PowerShell runtime discovery: gvsbuild/MSYS2 layouts and the
    # per-user default folder installed by install_windows.cmd.
    with tempfile.TemporaryDirectory(prefix="neo-eyes-gtk-") as tmp:
        gtk_root = Path(tmp) / "gtk4"
        (gtk_root / "bin").mkdir(parents=True)
        (gtk_root / "lib" / "girepository-1.0").mkdir(parents=True)
        (gtk_root / "share" / "glib-2.0" / "schemas").mkdir(parents=True)
        dlls, typelibs = runtime_dirs(
            Path(tmp) / "python", extras=[gtk_root])
        check((gtk_root / "bin").resolve() in dlls
              and (gtk_root / "lib" / "girepository-1.0").resolve()
              in typelibs,
              "windows: gvsbuild GTK runtime folders were not discovered")
        msys_root = Path(tmp) / "ucrt64"
        (msys_root / "bin").mkdir(parents=True)
        (msys_root / "lib" / "girepository-1.0").mkdir(parents=True)
        dlls, typelibs = runtime_dirs(Path(tmp) / "python",
                                      override=msys_root)
        check((msys_root / "bin").resolve() in dlls
              and (msys_root / "lib" / "girepository-1.0").resolve()
              in typelibs,
              "windows: MSYS2/override GTK runtime folders were not discovered")
        original_local = os.environ.get("LOCALAPPDATA")
        try:
            os.environ["LOCALAPPDATA"] = str(Path(tmp) / "Local")
            check(default_runtime_root()
                  == Path(tmp) / "Local" / "neo-eyes" / "gtk4",
                  "windows: default GTK runtime root is wrong")
        finally:
            if original_local is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = original_local

    check(bool(platform_module.windowed_python()),
          "platform: no interpreter for background launches")
    with tempfile.TemporaryDirectory(prefix="neo-eyes-pythonw-") as tmp:
        fake_dir = Path(tmp)
        (fake_dir / "python.exe").write_text("", encoding="utf-8")
        pythonw = fake_dir / "pythonw.exe"
        pythonw.write_text("", encoding="utf-8")
        original_executable = sys.executable
        original_windows = platform_module.IS_WINDOWS
        try:
            sys.executable = str(fake_dir / "python.exe")
            platform_module.IS_WINDOWS = True
            check(platform_module.windowed_python() == str(pythonw),
                  "platform: Windows did not prefer pythonw.exe")
            pythonw.unlink()
            check(platform_module.windowed_python()
                  == str(fake_dir / "python.exe"),
                  "platform: Windows did not fall back to python.exe")
        finally:
            sys.executable = original_executable
            platform_module.IS_WINDOWS = original_windows

    from .paths import (CONFIG_DIR, CONFIG_PATH, CONTROL_PORT, CONTROL_SOCKET,
                        RUNTIME_DIR)
    check(CONFIG_PATH == CONFIG_DIR / "config.toml",
          "paths: config path is not inside the config directory")
    check(CONTROL_SOCKET == RUNTIME_DIR / "control.sock"
          and CONTROL_PORT == RUNTIME_DIR / "control.port",
          "paths: control endpoint paths are inconsistent")

    with tempfile.TemporaryDirectory(prefix="neo-eyes-startup-") as tmp:
        appdata = Path(tmp)
        original_appdata = autostart._windows_appdata
        original_autostart_windows = autostart.IS_WINDOWS
        try:
            autostart._windows_appdata = lambda: appdata
            startup = autostart.startup_path()
            check(startup.parent.name == "Startup"
                  and startup.name == f"{APP_NAME}.cmd",
                  "windows: Startup path is wrong")
            script = autostart.startup_script()
            check("@echo off" in script and autostart.WIN_MARKER in script
                  and "neo_eyes.py" in script and script.endswith("\r\n"),
                  "windows: startup script is incomplete")
            quiet = contextlib.redirect_stdout(io.StringIO())
            with quiet:
                autostart.install_startup()
                autostart.install_startup()
            check(autostart.startup_installed(),
                  "windows: startup launcher was not recorded")
            startup.parent.mkdir(parents=True, exist_ok=True)
            startup.write_text("echo keep\r\n", encoding="utf-8", newline="")
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    autostart.install_startup()
                check(False, "windows: overwrote a foreign Startup file")
            except ValueError:
                pass
            startup.unlink()
            with contextlib.redirect_stdout(io.StringIO()):
                autostart.install_startup()
                autostart.remove_startup()
            check(not startup.exists() and not autostart.startup_installed(),
                  "windows: startup launcher was not removed")
            autostart.IS_WINDOWS = True
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = autostart.run_autostart(["status"])
            check(code == 0 and "startup" in output.getvalue(),
                  "windows: autostart status failed")
            with contextlib.redirect_stdout(io.StringIO()):
                code = autostart.run_autostart(["install", "startup"])
            check(code == 0 and autostart.startup_installed(),
                  "windows: autostart install startup failed")
            with contextlib.redirect_stdout(io.StringIO()):
                code = autostart.run_autostart(["remove"])
            check(code == 0 and not autostart.startup_installed(),
                  "windows: autostart remove failed")
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                code = autostart.run_autostart(["install", "nope"])
            check(code == 2, "windows: autostart accepted a bad target")
        finally:
            autostart._windows_appdata = original_appdata
            autostart.IS_WINDOWS = original_autostart_windows

    with tempfile.TemporaryDirectory(prefix="neo-eyes-control-") as tmp:
        run_dir = Path(tmp)
        originals = (control_module.RUNTIME_DIR, control_module.CONTROL_SOCKET,
                     control_module.CONTROL_PORT, control_module.IS_WINDOWS)
        try:
            control_module.RUNTIME_DIR = run_dir
            control_module.CONTROL_SOCKET = run_dir / "control.sock"
            control_module.CONTROL_PORT = run_dir / "control.port"
            branches = (True,) if platform_module.IS_WINDOWS else (False, True)
            for windows_branch in branches:
                control_module.IS_WINDOWS = windows_branch
                server = control_module.listen_control()
                try:
                    if windows_branch:
                        port_file = run_dir / "control.port"
                        check(port_file.is_file()
                              and port_file.read_text(encoding="utf-8")
                              .strip().isdigit(),
                              "control: Windows port file was not written")
                    else:
                        check((run_dir / "control.sock").exists(),
                              "control: Unix socket was not bound")
                    client = control_module.control_connect(0.5)
                    try:
                        connection, _address = server.accept()
                        try:
                            client.sendall(b"ping")
                            check(connection.recv(64) == b"ping",
                                  "control: endpoint did not receive the command")
                            connection.sendall(b"pong\n")
                            check(client.recv(64).strip() == b"pong",
                                  "control: endpoint did not return the reply")
                        finally:
                            connection.close()
                    finally:
                        client.close()
                finally:
                    server.close()
                    control_module.remove_control_endpoint()
                check(not (run_dir / "control.port").exists()
                      and not (run_dir / "control.sock").exists(),
                      "control: endpoint files were not cleaned up")
            control_module.IS_WINDOWS = platform_module.IS_WINDOWS
            check(control_module.send_control("ping", 0.05) is None,
                  "control: a missing endpoint did not report not-running")
        finally:
            (control_module.RUNTIME_DIR, control_module.CONTROL_SOCKET,
             control_module.CONTROL_PORT,
             control_module.IS_WINDOWS) = originals

    total = len(failures)
    for message in failures:
        print(f"FAIL {message}", file=stream)
    if failures:
        print(f"{total} check(s) failed", file=stream)
        return 1
    print("selfcheck: geometry, scaling and config checks passed", file=stream)
    return 0
