# Capability probes (M0.6)

The probe (`player/probe.html`) plays every scene of the hand-built gift ("The Chennai Mail Promise") at each
quality level on the device it runs on: 2 s warm-up, then 6 s measured, camera moves and effects running. It
records frames per second, the 1% low (the slowest 1% of frames), the 95th-percentile frame time, draw calls,
triangles, bytes loaded and the device (GPU, screen, cores, memory). A measurement starts again if the page is
hidden (browsers throttle hidden pages to about 1 frame a second). Raw results: `var/probes/*.json` (not in git).

**How to run it on a phone:** on the computer, `cd player && npm run probe` (serves on the local network, port 5177),
then open `http://<the computer's address>:5177/probe.html?label=<phone-name>` on the phone, keep the screen on
and wait about 2 minutes. Results are saved on the computer automatically and shown on the phone.

## Results

### Laptop, 2026-11-28 (real GPU)
Brave on Linux, 1680×1050 screen at 1.3× pixel ratio, 6 cores, 16 GB; detected quality: medium.

| Scene | low fps (1% low) | medium fps (1% low) | high fps (1% low) | draw calls | triangles |
|---|---|---|---|---|---|
| train | 60 (58) | 60 (59) | 60 (55) | 50–97 | 1.3–2.8k |
| hospital | 60 (59) | 57 (53) | 57 (39) | 45 | 1.1k |
| balcony | 57 (54) | 57 (54) | 57 (52) | 114–133 | 6.4–6.7k |
| cliff | 58 (55) | 58 (54) | 58 (55) | 53–83 | 2.3–4.3k |

Every scene runs at the screen's refresh rate (60 Hz) on every quality level; the budget is 60 fps on desktop.
One soft spot: the hospital scene's 1% low drops to 39 fps on high (its point light lights everything around the
lamp). Scenes are ready to play 100–400 ms after they start loading.

### Headless, software GPU (SwiftShader), 2026-11-27: a floor, not a device
Low quality only: 29–56 fps. Useful as a worst case (no GPU at all) and for catching regressions in CI.

### Phone: not measured yet
Needs a real phone (see above). The budget is ≥ 30 fps on a mid-range phone.

## Size
A gift downloads about **2 MB**: ~0.5 MB of compressed code (player, kit components, font) and the 1.4 MB music
track, which loads after the first tap. Budget: 3–5 MB, lock screen visible in under 2 s on 4G.

## What this tells the catalogue
On the laptop, the four built environments (train interior, corridor, balcony, cliff), the effects (dust, fireflies,
petals, glow), loaded CC0 models and the props are green with lots of room (≤ 133 draw calls, ≤ 7k triangles).
The catalogue's `verified` flags stay `false` until the phone numbers are in, because the phone is the constraint.
