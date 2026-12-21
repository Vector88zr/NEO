"""Choosing the output the eyes live on (multi-monitor)."""

from __future__ import annotations


def connector(monitor) -> str | None:
    """The output connector name (e.g. ``HDMI-A-1``), if any."""
    if monitor is None:
        return None
    try:
        return monitor.get_connector() or None
    except AttributeError:
        return None


def same_monitor(first, second) -> bool:
    """Compare outputs by connector so a rebuilt GdkMonitor still matches."""
    if first is second:
        return True
    first_name = connector(first)
    second_name = connector(second)
    return first_name is not None and first_name == second_name


def monitor_by_name(monitors, name: str | None):
    if not name:
        return None
    for monitor in monitors:
        if connector(monitor) == name:
            return monitor
    return None


def monitor_list(display) -> list:
    """Snapshot of a GdkDisplay's current monitors."""
    if display is None:
        return []
    model = display.get_monitors()
    return [model.get_item(index) for index in range(model.get_n_items())]


def geometry_contains(geometry, point) -> bool:
    """Whether a Gdk.Rectangle covers a global point (right/bottom exclusive)."""
    if geometry is None or point is None:
        return False
    try:
        x, y = float(point[0]), float(point[1])
        left = float(geometry.x)
        top = float(geometry.y)
        width = float(geometry.width)
        height = float(geometry.height)
    except (AttributeError, TypeError, ValueError):
        return False
    return left <= x < left + width and top <= y < top + height


def monitor_at_point(monitors, point):
    """The output whose logical geometry contains a global point."""
    if point is None:
        return None
    for monitor in monitors:
        try:
            geometry = monitor.get_geometry()
        except AttributeError:
            continue
        if geometry_contains(geometry, point):
            return monitor
    return None


def follows_pointer(mode: str, pinned: str | None) -> bool:
    """Overlay and fullscreen follow the pointer unless a monitor is pinned."""
    return mode in ("overlay", "fullscreen") and not pinned
