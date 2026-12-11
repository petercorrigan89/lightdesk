"""How smooth were the bulbs? Reads a command recording made by the running desk and reports, per bulb, the commands a
second, how often the colour changed and how big the steps were. Reads a file only: no lights contacted.

Only frames that changed are sent (and an unchanged one each keep-alive, about 1 s), so "colour every" is timed while
the colour is moving: a hold isn't a gap.

To record: create logs/bulb_capture.on, wait, delete it. Then:

Run:  .venv/Scripts/python.exe tools/bulb_smoothness.py logs/bulb_commands.jsonl
"""
import collections
import colorsys
import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # (the repo, for lightdesk)
from lightdesk import housefiles  # noqa: E402
from smoothness_holds import describe  # noqa: E402

# Names come from lights.json as it is now: a recording from before a bulb swap is labelled by today's names, so the
# last part of each address is shown too (on 18 Oct .105 moved from the right sconce to ceiling3).
with open(housefiles.path("lights.json"), encoding="utf-8") as file:
    names = {light["ip"]: light["id"] for light in json.load(file)["lights"] if "ip" in light}
with open(sys.argv[1], encoding="utf-8") as file:
    rows = [json.loads(line) for line in file]
by_ip = collections.defaultdict(list)
for row in rows:
    if "ip" in row:                     # (the desk's room-pattern rows have none)
        by_ip[row["ip"]].append(row)
old = sum("rgbw" in row.get("cmd", {}) for row in rows if "ip" in row)
if old:
    print(f"Warning: {old} rows are old DDP bulb frames ({{\"rgbw\": ...}}, before 25 Nov); they're counted as posts "
          f"below, not frames, so those bulbs' figures are wrong.")


def pairs(items):
    """Each item with the one after it."""
    return zip(items, items[1:])


for ip, commands in sorted(by_ip.items(), key=lambda x: names.get(x[0], x[0])):
    span = commands[-1]["t"] - commands[0]["t"]
    # A frame is an E1.31 {"e131": [dim, r, g, b, w]} row; anything else is a post
    frames = [(row["t"], tuple(row["cmd"]["e131"][1:])) for row in commands if "e131" in row["cmd"]]
    kinds = collections.Counter("frame" if "e131" in r["cmd"] else "post" for r in commands)
    # Each frame as (time, r, g, b): the colour LEDs of the pixel the desk streamed (the white LED left out)
    colours = [(t, *rgbw[:3]) for t, rgbw in frames]
    # The waits between frames while it's moving: the frame after a wait differs, and so did the one before it
    sent = frames
    changed = [b[1] != a[1] for a, b in pairs(sent)]
    gaps = [b[0] - a[0] for k, (a, b) in enumerate(pairs(sent))
            if changed[k] and (k == 0 or changed[k - 1])]
    line = f"{names.get(ip, ip):9s} {ip.split('.')[-1]:>3s} {len(commands) / span:5.1f} cmd/s  {dict(kinds)}"
    if gaps:
        line += (f"  colour every {1000 * st.median(gaps):.0f} ms (p90 {1000 * sorted(gaps)[int(.9 * len(gaps))]:.0f}, "
                 f"max {1000 * max(gaps):.0f})")
    if sent:
        line += "  " + describe([t for t, _ in sent], changed)
    print(line)
    if colours and len(colours[0]) == 4:
        brightest = [max(c[1:]) for c in colours]
        steps = [abs(b - a) for a, b in pairs(brightest)]
        low = [m for m in brightest if m < 30]
        relative = [abs(b - a) / max(a, 1) for a, b in pairs(brightest) if 0 < a < 30 and b != a]
        hue_jumps = []
        for (_, *c1), (_, *c2) in pairs(colours):
            if min(max(c1), max(c2)) >= 4:
                h1 = colorsys.rgb_to_hsv(*[x / 255 for x in c1])[0]
                h2 = colorsys.rgb_to_hsv(*[x / 255 for x in c2])[0]
                d = abs(h1 - h2) * 360
                hue_jumps.append(min(d, 360 - d))
        print(f"           brightest channel: median {st.median(brightest):.0f}, under 30 in "
              f"{100 * len(low) / len(brightest):.0f}% of commands; step median {st.median(steps):.0f}; "
              f"low-end step median {100 * st.median(relative) if relative else 0:.0f}% ; "
              f"hue jumps >10deg between commands: {sum(h > 10 for h in hue_jumps)}")
    elif colours:
        dims = [c[1] for c in colours]
        print(f"           dimming: min {min(dims)} median {st.median(dims):.0f}; at the 10 floor in "
              f"{100 * sum(d <= 10 for d in dims) / len(dims):.0f}%; off commands {kinds.get('setPilot', 0) - len(colours)}")
