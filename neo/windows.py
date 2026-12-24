"""Native Windows helpers: runtime discovery, pointer, window and DPI.

The Windows backend is Qt (PySide6) with the same cairo renderer used on
Linux; GTK 4 remains a fallback.  cairo needs only nine small DLLs, which the
installer extracts to ``%LOCALAPPDATA%\\neo-eyes\\cairo``.  Before anything
imports cairo or Gtk, ``configure_runtime`` puts that minimal cairo folder on
the DLL search path and, when a GTK runtime is present (the fallback, or a
conda/pixi/MSYS2 Python), adds its DLL/typelib folders and GI environment
variables too.  A plain ``python neo_eyes.py`` or ``neo_eyes.cmd`` therefore
works from native cmd/PowerShell without activating MSYS2.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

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
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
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


def resize_window(title: str, width: float, height: float) -> bool:
    """Resize a GTK top-level's Win32 client area to a logical size.

    GTK 4 has no way to shrink an already mapped window (set_size_request
    only raises the minimum), so a live size change that makes the window
    smaller is applied directly on the native window.
    """
    if not _IS_WINDOWS or width <= 0 or height <= 0:
        return False
    hwnd = _user32.FindWindowW(None, title)
    if not hwnd:
        return False
    try:
        scale = _dpi_for_window(hwnd)
        physical_w = max(1, int(round(width * scale)))
        physical_h = max(1, int(round(height * scale)))
        return bool(_user32.SetWindowPos(
            hwnd, None, 0, 0, physical_w, physical_h,
            0x0002 | 0x0004 | 0x0010,  # NOMOVE | NOZORDER | NOACTIVATE
        ))
    except (AttributeError, OSError, ValueError):
        return False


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
        self._window = None
        self._area = None

    def bind_widgets(self, window, area=None) -> None:
        """Attach the GTK window/drawing area so the rect covers the eyes.

        On Windows GTK 4 draws its client-side titlebar and CSD shadow
        margins inside the Win32 client area, so GetClientRect is larger
        than the DrawingArea the eyes are painted into.  The widget geometry
        tells us the real content rectangle.
        """
        self._window = window
        self._area = area

    def _widget_rect(self) -> tuple[float, float, float, float] | None:
        """Content rect in logical surface coordinates, or None."""
        window, area = self._window, self._area
        if window is None or area is None:
            return None
        try:
            surface = window.get_surface()
            if surface is None:
                return None
            window_w = float(window.get_width())
            window_h = float(window.get_height())
            surface_w = float(surface.get_width())
            surface_h = float(surface.get_height())
            ok, bounds = area.compute_bounds(window)
            if ok and bounds.get_width() > 0 and bounds.get_height() > 0:
                ax, ay = bounds.get_x(), bounds.get_y()
                aw, ah = bounds.get_width(), bounds.get_height()
            else:
                ax, ay = 0.0, 0.0
                aw, ah = float(area.get_width()), float(area.get_height())
            if aw <= 0 or ah <= 0:
                return None
            # CSD shadow margins sit around the window widget inside the
            # GDK surface (14 px per side on the current Windows theme).
            margin_x = max(0.0, (surface_w - window_w) / 2.0)
            margin_y = max(0.0, (surface_h - window_h) / 2.0)
            return margin_x + ax, margin_y + ay, aw, ah
        except (AttributeError, TypeError, ValueError):
            return None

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
        origin_x = origin.x / scale
        origin_y = origin.y / scale
        content = self._widget_rect()
        if content is not None:
            dx, dy, width, height = content
            self.rect = (origin_x + dx, origin_y + dy, width, height)
            return
        width = max(0, rect.right - rect.left) / scale
        height = max(0, rect.bottom - rect.top) / scale
        self.rect = (origin_x, origin_y, width, height)

# --------------------------------------------------------------------------- #
#  GTK runtime discovery for native cmd / PowerShell
# --------------------------------------------------------------------------- #

_DLL_ROOTS = (("bin",), ("Library", "bin"))
_TYPELIB_ROOTS = (
    ("lib", "girepository-1.0"),
    ("lib64", "girepository-1.0"),
    ("Library", "lib", "girepository-1.0"),
    ("share", "girepository-1.0"),
)
_DLL_DIR_HANDLES: list = []
_ADDED_DLL_DIRS: set[str] = set()


def _dedupe_existing(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for path in paths:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        key = str(resolved).lower() if _IS_WINDOWS else str(resolved)
        if key in seen or not resolved.is_dir():
            continue
        seen.add(key)
        result.append(resolved)
    return result


def _local_app_data() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local)
    return Path.home() / "AppData" / "Local"


def default_runtime_root() -> Path:
    """The optional GTK runtime for the Windows fallback backend.

    It lives beside the per-user runtime state, outside the checkout, so the
    launcher, the Startup entry and a plain ``.venv\\Scripts\\python.exe`` run
    all find it without ``NEO_EYES_GTK_ROOT`` being set.
    """
    return _local_app_data() / "neo-eyes" / "gtk4"


def default_cairo_root() -> Path:
    """The minimal cairo runtime (bin/ DLLs + wheel) for the Qt backend."""
    return _local_app_data() / "neo-eyes" / "cairo"


def runtime_dirs(prefix: Path, override: Path | None = None,
                 executable: Path | None = None,
                 extras: list[Path] | None = None) -> tuple[list[Path], list[Path]]:
    """Find GTK DLL and typelib directories for a Python environment.

    ``prefix`` is usually ``sys.prefix``: an MSYS2 UCRT64 root, a conda/pixi
    environment (``Library/bin`` + ``Library/lib/girepository-1.0``), or a
    normal Python install.  ``override`` is ``NEO_EYES_GTK_ROOT`` for a
    separately installed GTK runtime and ``extras`` lists fallback roots such
    as the gvsbuild runtime installed in ``%LOCALAPPDATA%``.  Only existing
    directories are returned, so callers never put junk on PATH.
    """
    roots: list[Path] = []
    if override is not None:
        roots.append(Path(override))
    for extra in extras or ():
        roots.append(Path(extra))
    roots.append(Path(prefix))
    dll_candidates: list[Path] = []
    typelib_candidates: list[Path] = []
    if executable is not None:
        dll_candidates.append(Path(executable).parent)
    for root in roots:
        for parts in _DLL_ROOTS:
            dll_candidates.append(root.joinpath(*parts))
        for parts in _TYPELIB_ROOTS:
            typelib_candidates.append(root.joinpath(*parts))
    return (_dedupe_existing(dll_candidates),
            _dedupe_existing(typelib_candidates))


def _prepend_env(name: str, directories: list[Path]) -> None:
    if not directories:
        return
    current = [part for part in os.environ.get(name, "").split(os.pathsep)
               if part]
    existing = set(current)
    fresh = [str(path) for path in directories if str(path) not in existing]
    if fresh:
        os.environ[name] = os.pathsep.join(fresh + current)


def _activate_dll_dirs(directories: list[Path]) -> None:
    _prepend_env("PATH", directories)
    for directory in directories:
        key = str(directory).lower()
        if key in _ADDED_DLL_DIRS:
            continue
        try:
            handle = os.add_dll_directory(str(directory))
        except (AttributeError, OSError):
            continue
        _DLL_DIR_HANDLES.append(handle)
        _ADDED_DLL_DIRS.add(key)


def configure_runtime() -> None:
    """Make cairo (and, if present, GTK 4/PyGObject) importable on Windows.

    Called from ``neo.bootstrap.preload`` before cairo or Gtk is imported.
    On other platforms this is a no-op.  The minimal cairo runtime lives in
    ``%LOCALAPPDATA%\\neo-eyes\\cairo`` (override: ``NEO_EYES_CAIRO_ROOT``);
    setting ``NEO_EYES_GTK_ROOT`` points the optional GTK lookup at a runtime
    installed outside the Python prefix (for example ``C:\\gtk4``) and stops
    the default ``gtk4`` folder from being searched.
    """
    if not _IS_WINDOWS:
        return

    cairo_text = os.environ.get("NEO_EYES_CAIRO_ROOT", "").strip()
    cairo_root = (Path(cairo_text).expanduser() if cairo_text
                  else default_cairo_root())
    cairo_dirs = _dedupe_existing([cairo_root / "bin"])
    _activate_dll_dirs(cairo_dirs)

    prefix = Path(sys.prefix)
    override_text = os.environ.get("NEO_EYES_GTK_ROOT", "").strip()
    override = Path(override_text).expanduser() if override_text else None
    default = default_runtime_root()
    extras = [] if override is not None else [default]
    dll_dirs, typelib_dirs = runtime_dirs(
        prefix, override=override, executable=Path(sys.executable),
        extras=extras)
    dll_dirs = [directory for directory in dll_dirs
                if directory not in cairo_dirs]

    _activate_dll_dirs(dll_dirs)

    # PyGObject 3.56+ looks up typelibs and dependent DLLs through these.
    _prepend_env("GI_TYPELIB_PATH", typelib_dirs)
    _prepend_env("PYGI_DLL_PATH", dll_dirs)

    roots = ([override] if override is not None else []) + extras + [prefix]
    for root in roots:
        for schema in (root / "Library" / "share" / "glib-2.0" / "schemas",
                       root / "share" / "glib-2.0" / "schemas"):
            if schema.is_dir():
                os.environ.setdefault("GSETTINGS_SCHEMA_DIR", str(schema))
                break
        for pattern in ("Library/lib/gdk-pixbuf-2.0/*/loaders.cache",
                        "lib/gdk-pixbuf-2.0/*/loaders.cache"):
            matches = sorted(root.glob(pattern))
            if matches:
                os.environ.setdefault("GDK_PIXBUF_MODULE_FILE", str(matches[0]))
                break
