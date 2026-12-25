"""The control channel: a small local client, server helpers and help text.

On Linux the server is an ``AF_UNIX`` socket under ``$XDG_RUNTIME_DIR``.
Windows uses the same command protocol over a loopback TCP socket and writes
the chosen port to ``%LOCALAPPDATA%\\neo-eyes\\run\\control.port``; this keeps
ctl and the panel working without depending on Unix-domain sockets.
"""

from __future__ import annotations

import socket
import sys

from . import APP_NAME
from .palette import THEME_NAMES
from .paths import CONTROL_PORT, CONTROL_SOCKET, RUNTIME_DIR
from .platform import IS_WINDOWS


THEME_LIST = " | ".join(THEME_NAMES)

HELP = f"""commands:
  status                  show the current settings and state
  preset <cute|minimal|kaiju>  a coherent bundle of look and life values
  theme <name>            {THEME_LIST}
  accent <#rrggbb|none>   override the iris colour
  sclera <#rrggbb|none>   override the sclera colour
  outline <#rrggbb|none>  override the outline colour
  size <WxH>              window size in logical pixels
  eye_ratio <0.6-3>       width/height of one eye
  spread <0-0.6>          gap between the eyes, fraction of the width
  pupil <0.2-0.9>         pupil radius / iris radius
  max_eye <px|none>       cap on the eye height (none = no limit)
  position <top|center|bottom|top-left|top-right|bottom-left|bottom-right>
  mode <overlay|fullscreen|window>  an edge pair, the output, or a real window
                            (Windows and no-layer-shell sessions use window)
  fullscreen | overlay | window  shortcuts for mode
  backdrop <glow|black>   window mode stage (iris-derived glow, or black)
  interactive <on|off>    in fullscreen, accept clicks on the eyes
  reduced_motion <on|off> no fade, no breath, no bloom
  margin <px>             distance from the top/bottom edge
  fps <hz>                pointer sampling rate (10-240)
  opacity <0..1>
  blink <on|off>
  wander <on|off>         look around while the pointer is still
  follow_window <on|off>  glance at the active window's title bar (Linux)
  follow_bar <on|off>     glance at the top bar when the pointer rests (Linux)
  privacy_shield <on|off> close the eyes for sensitive/private windows (Linux)
  privacy_apps <list|none|auto>  window classes that close the eyes
                            (comma-separated; none clears, auto = defaults)
  privacy_titles <list|none|auto>  private-window title markers
                            (comma-separated; none clears, auto = defaults)
  privacy_force <on|off>  manually force the eyes shut
  privacy <on|off|auto>   shortcut for privacy_force (auto = window-based)
  shadow <on|off>
  sleep_after <seconds|0>  fall drowsy after this much stillness (0 = never)
  reactive <on|off>       squint when the eyes are clicked
  click_through <on|off>
  monitor <name|auto>
  reload                  re-read the config file
  quit                    stop neo-eyes

  (The same settings are in a GTK window: python3 neo_eyes.py panel)"""


# --------------------------------------------------------------------------- #
#  Control channel
# --------------------------------------------------------------------------- #


def control_connect(timeout: float = 2.0) -> socket.socket:
    """Open a connected client socket to the running instance's endpoint."""
    if IS_WINDOWS:
        port = int(CONTROL_PORT.read_text(encoding="utf-8").strip())
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(("127.0.0.1", port))
        except BaseException:
            sock.close()
            raise
        return sock
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(CONTROL_SOCKET))
    except BaseException:
        sock.close()
        raise
    return sock


def send_control(command: str, timeout: float = 2.0) -> str | None:
    """Send one command and return the reply, or None if nobody is listening."""
    try:
        with control_connect(timeout) as sock:
            sock.sendall(command.encode())
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
    except (OSError, ValueError):
        return None
    return b"".join(chunks).decode("utf-8", "replace").rstrip()


def probe_control(timeout: float = 0.4) -> bool:
    """Whether a live neo-eyes already answers on the control endpoint."""
    return send_control("ping", timeout) == "pong"


def listen_control() -> socket.socket:
    """Bind and listen on this platform's control endpoint."""
    RUNTIME_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if IS_WINDOWS:
        if CONTROL_PORT.exists():
            try:
                CONTROL_PORT.unlink()
            except OSError:
                pass
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # A loopback port chosen by the OS; only this user's runtime file
            # names it, and the app is single-instance per runtime dir.
            server.bind(("127.0.0.1", 0))
            server.listen(4)
            port = server.getsockname()[1]
            CONTROL_PORT.write_text(f"{port}\n", encoding="utf-8")
        except OSError:
            server.close()
            raise
        return server
    if CONTROL_SOCKET.exists():
        try:
            CONTROL_SOCKET.unlink()
        except OSError:
            pass
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(CONTROL_SOCKET))
        server.listen(4)
    except OSError:
        server.close()
        raise
    return server


def remove_control_endpoint() -> None:
    """Remove the runtime endpoint file owned by this process."""
    if IS_WINDOWS:
        try:
            CONTROL_PORT.unlink()
        except OSError:
            pass
        return
    try:
        CONTROL_SOCKET.unlink()
    except OSError:
        pass


def run_ctl(arguments: list[str]) -> int:
    command = " ".join(arguments).strip() or "status"
    reply = send_control(command, 2.0)
    if reply is None:
        print(f"{APP_NAME} is not running", file=sys.stderr)
        return 1
    if reply:
        print(reply)
    return 2 if reply.startswith("error") else 0
