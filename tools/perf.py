"""Measure a running neo-eyes on Linux/Wayland: CPU, frames, memory, startup.

    perf.py LABEL SECONDS -- <neo-eyes args>

Environment:
    SETTLE=2      seconds to let the app settle before sampling
    PERF_TRACK=1  drive the pointer in a loop so the eyes follow it
    PERF_ROOT=DIR which checkout to run (default: this repository)

Without PERF_TRACK the pointer is left alone: the child runs with
HYPRLAND_INSTANCE_SIGNATURE unset, so nothing nudges it and the eyes can
doze off on their own.
"""
import math
import os
import signal
import subprocess
import sys
import threading
import time

ROOT = os.environ.get(
    "PERF_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TICK = 60  # USER_HZ on every normal Linux build


def hypr_layers() -> str:
    try:
        return subprocess.run(["hyprctl", "layers", "-j"], capture_output=True,
                              text=True, timeout=2).stdout
    except Exception:
        return ""


def cpu_seconds(pid: int) -> float:
    with open(f"/proc/{pid}/stat") as handle:
        fields = handle.read().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / TICK


def pss_kib(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/smaps_rollup") as handle:
            for line in handle:
                if line.startswith("Pss:"):
                    return int(line.split()[1])
    except (FileNotFoundError, ProcessLookupError):
        pass
    return 0


def frames(pid: int) -> int | None:
    """Frames drawn, read from the app's own counter over ctl."""
    try:
        reply = subprocess.run(
            [sys.executable, f"{ROOT}/neo_eyes.py", "ctl", "status"],
            capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return None
    for line in reply.splitlines():
        if line.startswith("frames"):
            parts = line.replace("(", " ").split()
            if len(parts) > 1 and parts[1].isdigit():
                return int(parts[1])
    return None


class Sweeper(threading.Thread):
    """Drag the real pointer in a circle: the eyes must chase every step."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.stop = threading.Event()

    def run(self) -> None:
        step = 0
        while not self.stop.is_set():
            angle = step * math.tau / 90.0
            x = int(768 + 520 * math.cos(angle))
            y = int(430 + 260 * math.sin(angle))
            subprocess.run(
                ["hyprctl", "dispatch",
                 f"hl.dsp.cursor.move({{x={x}, y={y}}})"],
                capture_output=True, timeout=2)
            step += 1
            time.sleep(0.016)


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    label, seconds = sys.argv[1], float(sys.argv[2])
    extra = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    settle = float(os.environ.get("SETTLE", "1.5"))
    tracking = os.environ.get("PERF_TRACK") == "1"

    env = dict(os.environ)
    if not tracking:
        env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
    started = time.monotonic()
    proc = subprocess.Popen([sys.executable, f"{ROOT}/neo_eyes.py", *extra],
                            cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sweeper = None
    try:
        # Startup: the wall clock until the eyes own a layer surface.
        deadline = started + 15.0
        while time.monotonic() < deadline:
            if "neo-eyes" in hypr_layers():
                break
            time.sleep(0.02)
        up = time.monotonic() - started

        if tracking:
            sweeper = Sweeper()
            sweeper.start()
        time.sleep(settle)

        before_cpu = cpu_seconds(proc.pid)
        before_frames = frames(proc.pid)
        start = time.monotonic()
        time.sleep(seconds)
        wall = time.monotonic() - start
        cpu = 100.0 * (cpu_seconds(proc.pid) - before_cpu) / wall
        after_frames = frames(proc.pid)
        drawn = (None if before_frames is None or after_frames is None
                 else max(0, after_frames - before_frames))
        rate = "" if drawn is None else f", {drawn / wall:5.1f} frames/s"

        detail = ""
        try:
            status = subprocess.run(
                [sys.executable, f"{ROOT}/neo_eyes.py", "ctl", "status"],
                capture_output=True, text=True, timeout=3).stdout
            for line in status.splitlines():
                if line.startswith("frames"):
                    detail = "  " + line
        except Exception:
            pass
        print(f"{label:22s} cpu {cpu:5.2f} %{rate}, "
              f"pss {pss_kib(proc.pid) / 1024:5.1f} MiB, "
              f"startup {up * 1000:4.0f} ms{detail}")
    finally:
        if sweeper is not None:
            sweeper.stop.set()
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
