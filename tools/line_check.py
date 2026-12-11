"""Setup check for the line input (receiver TAPE OUT -> USB adapter -> this computer). Listens only; never
touches the lights. Run with music playing through the receiver:

    .venv/Scripts/python.exe tools/line_check.py [seconds]

Reports: whether the adapter is found, whether music is arriving, the level (and any distortion),
left/right balance, how the sound splits into bass / mids / highs, and whether the music's loud and quiet
moments survive (its loudness range).

With music paused, check the line is quiet enough for the desk to know the music has stopped:

    .venv/Scripts/python.exe tools/line_check.py --silence
"""
import math
import sys
from pathlib import Path
import warnings

import numpy as np
import soundcard as sc

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # (the repo, wherever it is run from)
from lightdesk.audio import RATE, SILENCE_DB, find_line_input  # noqa: E402

if hasattr(sc, "SoundcardRuntimeWarning"):      # Windows only
    warnings.filterwarnings("ignore", category=sc.SoundcardRuntimeWarning)
silence = "--silence" in sys.argv
args = [a for a in sys.argv[1:] if not a.startswith("--")]
seconds = float(args[0]) if args else (5.0 if silence else 10.0)

print("Recording devices Windows offers:")
for m in sc.all_microphones(include_loopback=False):
    print("   ", m.name)
line = find_line_input(sc)
if line is None:
    print("\nNOT FOUND: no USB line input. Check the adapter is plugged into the laptop (try another USB port).")
    sys.exit(1)
print(f"\nFound the line input: {line.name}")

with line.recorder(samplerate=RATE, channels=2, blocksize=1024) as rec:
    rec.record(numframes=RATE // 4)                      # let it settle
    x = rec.record(numframes=int(RATE * seconds))
if x.ndim == 1:
    x = np.stack([x, x], axis=1)
left, right = x[:, 0], x[:, 1]
db = lambda v: 20 * math.log10(v + 1e-12)
if silence:
    # The desk measures level the same way it listens (1024-sample blocks, whole band).
    blocks = x.mean(axis=1)[: len(x) // 1024 * 1024].reshape(-1, 1024)
    worst = max(db(float(np.sqrt(np.mean(b ** 2)))) for b in blocks)
    print(f"\nWith music paused, the line's loudest moment was {worst:.1f} dBFS.")
    if worst < SILENCE_DB:
        print(f"Verdict: GOOD. Quiet enough (below {SILENCE_DB:.0f}): the desk will know the music has stopped.")
    else:
        print(f"Verdict: HUM OR HISS on the line (above {SILENCE_DB:.0f}). The desk learns its own noise floor over "
              "a few minutes, so it will still work; a ground-loop hum usually means the adapter and the "
              "receiver are on different power sockets.")
    sys.exit(0)
rms_l, rms_r = float(np.sqrt(np.mean(left ** 2))), float(np.sqrt(np.mean(right ** 2)))
peak = float(np.max(np.abs(x)))
clipped = float(np.mean(np.abs(x) > 0.98)) * 100
mono = x.mean(axis=1)
spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono)))) ** 2
f = np.fft.rfftfreq(len(mono), 1 / RATE)
whole = spec[(f >= 20) & (f < 8000)].sum() + 1e-12
bass_share = db(math.sqrt(spec[(f >= 30) & (f < 150)].sum() / whole))
bands = {name: spec[(f >= lo) & (f < hi)].sum() / whole * 100
         for name, (lo, hi) in {"bass": (20, 150), "mids": (150, 2000), "highs": (2000, 8000)}.items()}
q = RATE // 4                                            # loudness in quarter seconds: do beats and dynamics survive?
steps = [db(float(np.sqrt(np.mean(mono[i:i + q] ** 2)))) for i in range(0, len(mono) - q + 1, q)]

print(f"\nOver {seconds:.0f} s:")
print(f"  Average level   left {db(rms_l):6.1f} dBFS   right {db(rms_r):6.1f} dBFS")
print(f"  Loudest moment  {db(peak):6.1f} dBFS   (0 = the limit; distortion above about -1)")
print(f"  Distorted       {clipped:.2f}% of the time")
print(f"  Left/right      {'balanced' if abs(db(rms_l) - db(rms_r)) < 3 else 'one side much louder: check both plugs'}")
print(f"  Bass            {bass_share:6.1f} dB of the whole (around -10 to -3 is typical with kick and bass)")
print("  Energy split    " + "   ".join(f"{name} {share:4.1f}%" for name, share in bands.items()))
if steps:
    print(f"  Loudness range  {min(steps):.1f} to {max(steps):.1f} dBFS (spread {max(steps) - min(steps):.1f} dB)")

verdict = []
if max(rms_l, rms_r) < 3e-4:
    verdict.append("NO MUSIC ARRIVING: check the cable is in TAPE OUT (not TAPE IN), music is playing, "
                   "and the receiver is on the source that's playing.")
elif clipped > 0.05 or peak > 0.98:
    verdict.append("TOO HOT: the signal is distorting. Lower the adapter's level in Windows "
                   "(Sound settings > Recording > USB Audio CODEC > Levels), to about 70%.")
elif db(peak) < -30:
    verdict.append("QUIET but usable: raise the adapter's recording level in Windows if you can.")
else:
    verdict.append("GOOD: clean music, plenty of level, no distortion.")
if min(rms_l, rms_r) < 0.1 * max(rms_l, rms_r) and max(rms_l, rms_r) >= 3e-4:
    verdict.append("Only one side is arriving: push both RCA plugs in fully (red R, white L).")
print("\nVerdict: " + " ".join(verdict))
