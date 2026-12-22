"""What does one composited frame cost in GTK4 on a Linux layer surface here?

A minimal overlay: 360x170 transparent layer surface, a tick callback that
paints a solid eye-sized ellipse at 30 Hz, no cairo gradients, no irises.
Measures its own CPU with os.times and prints CPU-per-paint.
"""
import os
import sys
import time

os.environ.setdefault("GSK_RENDERER", "cairo")
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import GLib, Gtk, Gtk4LayerShell


def main() -> int:
    width, height = os.environ.get("FLOOR_SIZE", "360x170").split("x")
    W, H = int(width), int(height)
    step = {"paints": 0, "last": 0.0}
    app = Gtk.Application(application_id="dev.neo.eyefloor")

    def on_activate(_app):
        win = Gtk.ApplicationWindow(application=app)
        win.set_default_size(W, H)
        Gtk4LayerShell.init_for_window(win)
        Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.LEFT, True)
        Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_namespace(win, "neo-eyes-floor")
        area = Gtk.DrawingArea()

        def draw(_area, cr, w, h):
            step["paints"] += 1
            cr.set_source_rgba(0.1, 0.6, 0.4, 0.9)
            cr.arc(w / 2, h / 2, min(w, h) * 0.38, 0, 6.2832)
            cr.fill()

        area.set_draw_func(draw)
        win.set_child(area)

        def tick(_w, _clock):
            now = time.monotonic()
            if now - step["last"] < 1 / 30.0:
                return True
            step["last"] = now
            area.queue_draw()
            return True

        area.add_tick_callback(tick)
        win.present()

        def finish():
            t = os.times()
            cpu = t.user + t.system
            n = max(1, step["paints"])
            print(f"floor: {W}x{H} {n} paints, cpu {cpu:.1f} s, "
                  f"{cpu / n * 1000:.2f} ms/paint, {n / 20.0:.1f} paints/s",
                  flush=True)
            app.quit()
            return False

        GLib.timeout_add(20000, finish)

    app.connect("activate", on_activate)
    return app.run([])


if __name__ == "__main__":
    sys.exit(main())
