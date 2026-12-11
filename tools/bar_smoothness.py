"""How smooth was the light bar? Reads a frame recording made by the running desk and reports the frame rate, gaps,
the size of the steps between frames and any flicker. Reads a file only: no lights contacted.

Only frames that changed are sent (and an unchanged one each keep-alive, about 1 s), so a hold shows as a long wait
between frames; the frame rate and gaps are counted while the colour is moving, where a gap is a real stall.

To record: create logs/bar_capture.on, wait, delete it. Then:

Run:  .venv/Scripts/python.exe tools/bar_smoothness.py logs/bar_frames.bin
"""
import struct
import sys

import numpy as np

from smoothness_holds import describe

with open(sys.argv[1], "rb") as file:
    raw = file.read()
offset = 0
times, frames = [], []
while offset < len(raw):                     # each frame: a double (when), an unsigned short (size), then RGB bytes
    when, size = struct.unpack_from("<dH", raw, offset)
    offset += 10
    frames.append(np.frombuffer(raw[offset:offset + size], np.uint8).reshape(-1, 3).astype(float))
    times.append(when)
    offset += size
times = np.array(times)
frames = np.stack(frames)
span = times[-1] - times[0]
gaps = np.diff(times) * 1000
changed = np.any(frames[1:] != frames[:-1], axis=(1, 2))      # each wait: the frame after it differs
moving = changed & np.concatenate(([True], changed[:-1]))   # ... and the one before it was a change too
print(f"{len(times)} frames sent over {span:.1f}s; {describe(times, changed)}")
if moving.any():
    m = gaps[moving]
    print("while moving: %.1f fps; interval ms median %.1f p10 %.1f p90 %.1f max %.1f; gaps>60ms: %d, dupes(<3ms): %d"
          % (1000 / np.median(m), np.median(m), *np.percentile(m, [10, 90]), m.max(), (m > 60).sum(), (m < 3).sum()))
else:
    print("never moving: nothing to time")

levels = frames.mean(axis=2)                 # each LED's level
steps = np.diff(levels, axis=0)              # each LED's change per frame
print("per-LED step: median %.2f p99 %.1f max %.1f" % (
    np.median(abs(steps)), np.percentile(abs(steps), 99), abs(steps).max()))
bar_level = levels.mean(axis=1)
print("bar mean level: min %.1f max %.1f" % (bar_level.min(), bar_level.max()))
bar_steps = abs(np.diff(bar_level))
print("bar-level steps >8: %d, biggest %.1f" % ((bar_steps > 8).sum(), bar_steps.max()))

# Flicker: an LED reversing direction with sizeable steps in consecutive frames
reversals = (np.sign(steps[1:]) * np.sign(steps[:-1]) < 0) & (abs(steps[1:]) > 6) & (abs(steps[:-1]) > 6)
print("flicker reversals (>6 up then down) per second per LED: %.2f" % (reversals.sum() / frames.shape[1] / span))
print("frames with reversals in >10 LEDs:", (reversals.sum(axis=1) > 10).sum())

neighbours = abs(np.diff(levels, axis=1))    # jaggedness along the bar
print("neighbour diff: median %.1f p99 %.1f" % (np.median(neighbours), np.percentile(neighbours, 99)))
low = (levels[:-1] < 12) & (levels[:-1] > 0)  # low levels are where the 8-bit steps show
print("share of LED-frames in 1..12 level range: %.2f" % low.mean())

for k in range(0, len(times), len(times) // 12):
    print(f"t+{times[k] - times[0]:5.1f} mean {bar_level[k]:5.1f} step {abs(steps[min(k, len(steps) - 1)]).mean():4.1f} "
          f"first8 {levels[k, :8].round().astype(int).tolist()}")
