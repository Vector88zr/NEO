# Performance notes (v0.2, M3)

Measured on 2026-12-13, Hyprland on a single 1536×864 logical output (HDMI-A-1,
26 px bar), Python 3.13, GTK 4, `GSK_RENDERER=cairo`, 4-core CPU. "CPU" is the
share of **one** core, read from `/proc/<pid>/stat` over a window of 10–40 s
after a 2 s warm-up; "PSS" is the proportional set size, which is the number
that matters for a GTK app because RSS counts shared libraries once per
mapping.

The `frames` counter and the two internal timers are visible at runtime:

```sh
python3 neo_eyes.py ctl status | grep frames
# frames    49 (draw 0.05 ms, tick 0.31 ms)
```

`draw` covers our cairo calls only; GTK's compositing happens outside it, so
the honest per-frame cost is the CPU column divided by the frame count.

## Results

| Case | Surface | CPU | Frames | Per frame | PSS |
|------|---------|-----|--------|-----------|-----|
| idle, `blink = true` | 360×170 overlay | 0.3–0.5 % | 1.6 /s | 2.9–3.7 ms | 83–85 MiB |
| idle, `blink = false` | 360×170 overlay | 0.13 % | 0 | — | 73 MiB |
| idle, `fullscreen` | 798×296 | 1.25 % | 2.6 /s | 4.7 ms | 91 MiB |
| tracking, overlay (worst case) | 360×170 | 6.5–6.9 % | 45 /s | 1.5 ms | 90 MiB |
| tracking, fullscreen (worst case) | 798×296 | 12.8 % | 49 /s | 2.6 ms | 94 MiB |
| start to first mapped frame | — | — | — | 0.50–0.63 s | — |

"Tracking" uses `--demo`, which moves the gaze on **every** frame; a real
pointer produces bursts followed by a settle, where the eyes fall back to the
idle numbers within ~200 ms.

## What the numbers cost, and what was changed for them

- **Idle.** Frames come only from blinks. A blink used to repaint both eyes
  with gradients and clips at 60 Hz; it now reuses the cached eye under a
  vertical squash, and eyelid animation is paced at 24 Hz. Together with a
  dozing eye that no longer blinks, idle dropped from 0.73 % to 0.3–0.5 % with
  `blink = true`, and to 0.13 % with it off.
- **Surface area.** GTK composites the whole window, not just the changed
  pixels, so the cost is proportional to the surface, not to the eyes. A
  fullscreen surface used to be the entire 1536×838 work area: 13 ms per frame
  and 59 % CPU while tracking. The fullscreen surface is now cut to the eye
  pair (`fit_to_area`), 798×296, and the compositor centres it: 2.6 ms per
  frame and 12.8 %. This also made the cached backdrop smaller (0.7 MiB
  instead of 5.1 MiB).
- **Dozing** after `sleep_after` seconds of stillness removes blinking
  altogether, so a desktop left alone settles at the 0.1 % floor.

## Limits

- The client is area-bound: roughly 11 µs per 1000 px per frame. On a 4K
  output the fullscreen pair is ~1.1 MP, so 60 Hz tracking would need ~70 % of
  a core. Set `fps = 30` there if that matters; the eyes still look smooth.
- Startup is dominated by `python3` plus `import gi` and GTK initialisation
  (~0.5 s); the application's own work before the first frame is under 60 ms.
- No 4K panel was available, so the 4K figures above are projections from the
  measured area scaling, not measurements.
