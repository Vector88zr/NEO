"""Native Windows helpers for the pointer, window rectangle and DPI.

The renderer stays pure GTK 4 + cairo.  Only this module talks to Win32,
through ctypes from the standard library, so Windows needs no extra Python
packages beyond GTK 4 and cairo.  It replaces Hyprland's IPC socket with two
cheap user32 calls (GetCursorPos and the window's client rectangle) and keeps
coordinates in GTK's logical pixels by applying the window/monitor DPI.
"""

from __future__ import annotations

import ctypes
import sys

_IS_WINDOWS = sys.platform.startswith("win")

if _IS_WINDOWS:
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        _shcore = ctypes.WinDLL("shcore", use_last_error=True)
    except OSError:
        _shcore = None

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    _user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    _user32.FindWindowW.restype = wintypes.HWND
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    _user32.GetClientRect.restype = wintypes.BOOL
    _user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(_POINT)]
    _user32.ClientToScreen.restype = wintypes.BOOL
    _user32.MonitorFromPoint.argtypes = [_POINT, wintypes.DWORD]
    _user32.MonitorFromPoint.restype = ctypes.c_void_p
    _get_dpi_for_window = getattr(_user32, "GetDpiForWindow", None)
    if _get_dpi_for_window is not None:
        _get_dpi_for_window.argtypes = [wintypes.HWND]
        _get_dpi_for_window.restype = wintypes.UINT
    if _shcore is not None:
        _shcore.GetDpiForMonitor.argtypes = [
            ctypes.c_void_p, ctypes.c_int,
            ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT),
        ]
        _shcore.GetDpiForMonitor.restype = ctypes.c_long


def _dpi_for_window(hwnd) -> float:
    if not _IS_WINDOWS or not hwnd:
        return 1.0
    get_dpi = getattr(_user32, "GetDpiForWindow", None)
    if get_dpi is None:
        return 1.0
    try:
        dpi = int(get_dpi(hwnd))
        if dpi > 0:
            return dpi / 96.0
    except (AttributeError, OSError, ValueError):
        pass
    return 1.0


def _dpi_for_point(x: int, y: int) -> float:
    if not _IS_WINDOWS:
        return 1.0
    try:
        point = _POINT(int(x), int(y))
        monitor = _user32.MonitorFromPoint(point, 2)  # MONITOR_DEFAULTTONEAREST
        if monitor and _shcore is not None:
            dpi_x = wintypes.UINT()
            dpi_y = wintypes.UINT()
            result = _shcore.GetDpiForMonitor(
                monitor, 0, ctypes.byref(dpi_x),
                ctypes.byref(dpi_y))  # MDT_EFFECTIVE_DPI
            if result == 0 and dpi_x.value > 0:
                return dpi_x.value / 96.0
    except (AttributeError, OSError, ValueError):
        pass
    return 1.0


class Win32Cursor:
    """Reads the global pointer with GetCursorPos (no subprocess per poll)."""

    def __init__(self) -> None:
        self._last_error = ""

    def pos(self) -> tuple[float, float] | None:
        if not _IS_WINDOWS:
            return None
        point = _POINT()
        if not _user32.GetCursorPos(ctypes.byref(point)):
            self._last_error = f"GetCursorPos failed ({ctypes.get_last_error()})"
            return None
        scale = _dpi_for_point(point.x, point.y)
        return point.x / scale, point.y / scale

    @property
    def error(self) -> str:
        return self._last_error


class Win32WindowTracker:
    """Finds the app window by title and reads its client rectangle."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.rect: tuple[float, float, float, float] | None = None

    def refresh(self) -> None:
        if not _IS_WINDOWS:
            return
        hwnd = _user32.FindWindowW(None, self.namespace)
        if not hwnd:
            self.rect = None
            return
        rect = _RECT()
        origin = _POINT(0, 0)
        if not (_user32.GetClientRect(hwnd, ctypes.byref(rect))
                and _user32.ClientToScreen(hwnd, ctypes.byref(origin))):
            return
        scale = _dpi_for_window(hwnd)
        width = max(0, rect.right - rect.left)
        height = max(0, rect.bottom - rect.top)
        self.rect = (origin.x / scale, origin.y / scale,
                     width / scale, height / scale)
