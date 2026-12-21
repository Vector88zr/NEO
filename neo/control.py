"""The control socket client and its help text."""

from __future__ import annotations

import socket
import sys

from . import APP_NAME
from .palette import THEME_NAMES
from .paths import CONTROL_SOCKET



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
  fullscreen | overlay | window  shortcuts for mode
  backdrop <glow|black>   window mode stage (iris-derived glow, or black)
  interactive <on|off>    in fullscreen, accept clicks on the eyes
  reduced_motion <on|off> no fade, no breath, no bloom
  margin <px>             distance from the top/bottom edge
  fps <hz>                pointer sampling rate (10-240)
  opacity <0..1>
  blink <on|off>
  wander <on|off>         look around while the pointer is still
  shadow <on|off>
  sleep_after <seconds|0>  fall drowsy after this much stillness (0 = never)
  reactive <on|off>       squint when the eyes are clicked
  click_through <on|off>
  monitor <name|auto>
  reload                  re-read the config file
  quit                    stop neo-eyes

  (The same settings are in a GTK window: python3 neo_eyes.py panel)"""


# --------------------------------------------------------------------------- #
#  Control socket
# --------------------------------------------------------------------------- #


def run_ctl(arguments: list[str]) -> int:
    command = " ".join(arguments).strip() or "status"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(2.0)
            sock.connect(str(CONTROL_SOCKET))
            sock.sendall(command.encode())
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
    except OSError:
        print(f"{APP_NAME} is not running", file=sys.stderr)
        return 1
    reply = b"".join(chunks).decode("utf-8", "replace").rstrip()
    if reply:
        print(reply)
    return 2 if reply.startswith("error") else 0
