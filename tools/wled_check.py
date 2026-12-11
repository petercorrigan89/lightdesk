"""First-light check for the WLED light bar: direction, sections and colour order. It changes what
the room shows, so run it with someone watching. For a new or replaced bar, before it is switched over in lights.json.

    .venv/Scripts/python.exe tools/wled_check.py --ip <address> [--part 1|2|3]

  Part 1, direction: one white dot travels from LED 1 to LED 108, three times (about 15 s).
  Part 2, sections:  the whole bar dim, with a bright LED at the start of each section (8 s).
  Part 3, colours:   the bar and the left sconce show the same colour together, three times (12 s);
                     the watcher says "same" or "different" for each. The sconce goes back to how it was.
"""
import argparse
import asyncio
import json
import socket
import sys
from pathlib import Path
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # (the repo, wherever it is run from)
from lightdesk.drivers import ddp_packets  # noqa: E402

N = 108
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
seq = [0]


def show(ip, frame):
    seq[0] = seq[0] % 15 + 1
    data = bytes(int(max(0, min(255, c))) for px in frame for c in px)
    for p in ddp_packets(data, seq[0]):
        sock.sendto(p, (ip, 4048))


def hold(ip, frame, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        show(ip, frame)
        time.sleep(0.05)


def part1(ip):
    print("Part 1: a white dot travels from LED 1 to LED 108, three times")
    for _ in range(3):
        for i in range(N):
            frame = [(0, 0, 0)] * N
            frame[i] = (160, 160, 160)
            show(ip, frame)
            time.sleep(4.5 / N)
        hold(ip, [(0, 0, 0)] * N, 0.6)


def part2(ip):
    print("Part 2: whole bar dim, a bright LED at the start of each section")
    frame = [(14, 14, 14)] * N
    for i in (0, 36, 72):
        frame[i] = (200, 200, 200)
    hold(ip, frame, 8)
    hold(ip, [(0, 0, 0)] * N, 0.5)


async def part3(ip, sconce="sconceL"):
    import websockets
    print(f"Part 3: the bar and {sconce} show the same colour together (red, green, blue)")
    async with websockets.connect("ws://localhost:8000/ws") as ws:
        state = None
        while state is None:
            m = json.loads(await ws.recv())
            if m.get("type") == "state":
                state = m
        before = next(l for l in state["lights"] if l["id"] == sconce)
        master = state["master"]
        await ws.send(json.dumps({"type": "master", "value": 100, "by": "test"}))      # full for the test; put back after
        for name, hue, rgb in (("red", 0, (200, 0, 0)), ("green", 120, (0, 200, 0)), ("blue", 240, (0, 0, 200))):
            print("  ", name)
            await ws.send(json.dumps({"type": "set", "ids": [sconce], "on": True, "hue": hue, "sat": 100, "brightness": 100}))
            end = time.monotonic() + 6.0
            while time.monotonic() < end:
                show(ip, [rgb] * N)
                await asyncio.sleep(0.05)
        show(ip, [(0, 0, 0)] * N)
        restore = {"type": "set", "ids": [sconce], "on": before["on"], "brightness": before["brightness"]}
        if before["mode"] == "white":
            restore["kelvin"] = before["kelvin"]
        else:
            restore.update(hue=before["hue"], sat=before["sat"])
        await ws.send(json.dumps(restore))
        await ws.send(json.dumps({"type": "master", "value": master, "by": "test"}))
        await asyncio.sleep(0.5)


ap = argparse.ArgumentParser()
ap.add_argument("--ip", required=True)
ap.add_argument("--part", type=int, choices=[1, 2, 3])
ap.add_argument("--sconce", default="sconceL", choices=["sconceL", "sconceR"])
a = ap.parse_args()
if a.part in (None, 1):
    part1(a.ip)
if a.part in (None, 2):
    part2(a.ip)
if a.part in (None, 3):
    asyncio.run(part3(a.ip, a.sconce))
print("Done")
