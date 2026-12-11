"""Can this computer run the whole desk? (Fake lights only: nothing is sent to any real light.)

    python tools/pi_bench.py              # about 3 minutes: Music 2 min, then Theatre and Living
    python tools/pi_bench.py --quick      # about 1 minute
    python tools/pi_bench.py --bar-fps 60 # the bar at 60 frames a second instead of lights.json's (40)

Runs the real desk (every light in lights.json, the 108-LED bar at its frame rate, 40 unless --bar-fps, the bulbs at their own
rates, the lamps, fixtures, the house deciding, a TV that's "on", and two phones getting updates), with
synthetic stereo music fed through the real listener at real-time pace (in its own process, as the desk runs it;
LIGHTDESK_LISTENER=thread for the old way, a thread inside the desk). Every light's driver
talks to a fake socket or fake USB port, and their addresses are changed to 192.0.2.x (an address range reserved
for examples, which goes nowhere) as well, so even a missed patch can't reach a real light.

Budgets: the listener has 21.3 ms per block of sound; the bar has 25 ms per frame. Python runs one thread at a time
for most of the work, so the desk itself has about one core, and the listener (in its own process) another: each
should stay well under 100% of one core (under 50% leaves good room).
"""
import argparse
import asyncio
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import psutil

REPO = Path(__file__).absolute().parent.parent
sys.path.insert(0, str(REPO))
from lightdesk import audio, desk as desk_mod, housefiles, outputs as outputs_mod, space, tv as tv_mod  # noqa: E402
from lightdesk.drivers import WispDriver, WledDriver  # noqa: E402
from lightdesk.outputs import _percentile  # noqa: E402
from tools.synth_music import make_music  # noqa: E402

RATE, BLOCK = audio.RATE, audio.BLOCK
BLOCK_S = BLOCK / RATE


# --- fake network and USB -----------------------------------------------------------------------

class FakeSock:
    """Stands in for the desk's UDP socket: remembers when each packet went where, sends nothing."""
    def __init__(self):
        self.sent: dict[tuple, list[float]] = {}

    def sendto(self, data, addr):
        assert addr[0].startswith("192.0.2."), f"refusing to send to {addr}"
        self.sent.setdefault(tuple(addr), []).append(time.monotonic())
        return len(data)

    def setblocking(self, flag): pass
    def close(self): pass


class FakeSerial:
    port = "fake-usb"

    def __init__(self):
        self.writes = 0

    def write(self, data):
        time.sleep(len(data) * 10 / 115200)        # as long as 115200 baud would take
        self.writes += 1

    def close(self): pass


def patch_everything():
    async def wled_alive(self):
        self.online = True
        while True:
            await asyncio.sleep(10)

    async def wisp_connected(self):
        self.ser, self.online = FakeSerial(), True
        self.on_reconnect()

    async def tv_run(self):
        self.state.update(found=True, name="TV", on=True, kind="music", app="Spotify", playing=True)
        while True:
            await asyncio.sleep(3)

    desk_mod.find_wled = lambda *a, **k: {}
    WledDriver._check_alive = wled_alive
    WispDriver._keep_connected = wisp_connected
    tv_mod.Tv.run = tv_run


def fake_config(tmp: Path, bar_fps: float | None = None, planned: bool = False) -> None:
    """lights.json and friends copied to a scratch folder, every address changed to 192.0.2.x (and the bar's frame
    rate set, if asked). planned: lights not installed yet (the vine) are put in too, as if they were."""
    cfg = json.loads(housefiles.path("lights.json").read_text(encoding="utf-8"))
    if planned:
        space.with_planned(cfg)
    for n, lc in enumerate(cfg["lights"], start=10):
        if planned:
            lc.pop("planned", None)
        if "ip" in lc:
            lc["ip"] = f"192.0.2.{n}"
        if lc["driver"] == "wisp":
            lc["port"] = "fake-usb"
        if lc["id"] == "bar" and bar_fps:
            lc["fps"] = bar_fps
    cfg.pop("tv", None)
    (tmp / "lights.json").write_text(json.dumps(cfg), encoding="utf-8")
    housefiles.copy_to(tmp, ("room.json", "looks.json"))


# --- synthetic music, fed at real-time pace -------------------------------------------------------

class FakeInput:
    def __init__(self, seconds_of_music: float):
        self.seconds = seconds_of_music
        self.music = make_music(seconds_of_music)
        self.costs: list[float] = []      # seconds per _analyse, after warm-up
        self.late = 0                      # blocks more than one block behind real time
        self.measuring = False

    # In a listener process the input runs there: the bench starts and reads its measuring over a pipe.
    def begin(self):
        if getattr(self, "ctrl", None) is not None:
            self.ctrl.send("begin")
        self.costs.clear()
        self.late = 0
        self.measuring = True

    def end(self):
        self.measuring = False
        if getattr(self, "ctrl", None) is not None:
            self.ctrl.send("end")
            self.costs, self.late = self.ctrl.recv()

    def __getstate__(self):                # what goes to the listener process: no music (it makes its own)
        return {"seconds": self.seconds, "ctrl": self.child_ctrl}

    def __setstate__(self, d):
        self.__init__(d["seconds"])
        self.child_ctrl = d["ctrl"]

    def __call__(self, lst):               # in the listener process
        self.run(lst, self.child_ctrl)

    def run(self, lst, ctrl=None):
        """Replaces Listener._run: one block every 21.3 ms, like a sound card would hand them over."""
        pos, due = 0, time.monotonic()
        while not lst._stop.is_set():
            while ctrl is not None and ctrl.poll():
                if ctrl.recv() == "begin":
                    self.costs, self.late, self.measuring = [], 0, True
                else:
                    self.measuring = False
                    ctrl.send((self.costs, self.late))
            due += BLOCK_S
            wait = due - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            elif -wait > BLOCK_S and self.measuring:
                self.late += 1
            if pos + BLOCK > len(self.music):
                pos = 0
            x = self.music[pos:pos + BLOCK]
            pos += BLOCK
            t0 = time.perf_counter()
            lst._analyse(x.mean(axis=1), "line in", x)
            if self.measuring:
                self.costs.append(time.perf_counter() - t0)


# --- summaries -------------------------------------------------------------------------------------
# One percentile definition (the desk's own, nearest rank) and one frames-a-second measure (the output tick's
# TickStats). A per-stage breakdown of the show's work is in `python -m tests.reference show --bench`.

def pct(xs, q):
    """The q-th percentile (0-100) of xs, by the desk's own definition."""
    return _percentile(sorted(float(x) for x in xs), q / 100)


def vc(*args) -> str:
    try:
        return subprocess.run(["vcgencmd", *args], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


async def phase(desk, name, seconds, inp, phones, sock, probe, cpu_threads):
    """Run one mode for `seconds` (the first 8 s settle in, not counted) and report."""
    mode, _, scene = name.partition(":")
    desk.set_mode(mode, scene or None)
    await asyncio.sleep(8)
    proc = psutil.Process()
    child = psutil.Process(audio.listener.pid) if getattr(audio.listener, "pid", None) else None
    before = {t.id: t.user_time + t.system_time for t in proc.threads()}
    p0, w0 = proc.cpu_times(), time.monotonic()
    c0 = child.cpu_times() if child else None
    for v in sock.sent.values():
        v.clear()
    phones.clear()
    probe.clear()
    delays = getattr(audio.listener, "delays", None)
    if delays is not None:
        delays.clear()
    out = desk.outputs
    kept, out.stats = out.stats, outputs_mod.TickStats(out.stats.timer, window=math.inf)
    inp.begin()
    await asyncio.sleep(seconds)
    inp.end()
    tick = out.stats.end_window(out.clock()) or {}
    out.stats = kept
    wall = time.monotonic() - w0
    p1 = proc.cpu_times()
    c1 = child.cpu_times() if child else None
    hand = np.array(delays or []) * 1000
    after = {t.id: t.user_time + t.system_time for t in proc.threads()}
    used = {tid: after[tid] - before.get(tid, 0) for tid in after}
    desk_total = (p1.user + p1.system - p0.user - p0.system) / wall * 100
    main_cpu = used.get(cpu_threads["main"], 0) / wall * 100
    if child:
        lst_cpu = (c1.user + c1.system - c0.user - c0.system) / wall * 100
    else:
        lst_cpu = used.get(cpu_threads.get("listener"), 0) / wall * 100
    total = desk_total + (lst_cpu if child else 0.0)

    print(f"\n== {name.title()} ({wall:.0f} s measured; the desk was in {desk.mode}"
          f"{' / ' + desk.theatre_scene if desk.mode == 'theatre' else ''}) ==")
    c = np.array(inp.costs) * 1000
    print(f"Listener:  {c.mean():.2f} ms a block on average (with waiting its turn), {pct(c, 99):.2f} ms at the slow end (99%), "
          f"{c.max():.1f} ms worst, of {BLOCK_S * 1000:.1f} ms -> {100 * c.mean() / (BLOCK_S * 1000):.0f}% "
          f"of its budget; {inp.late} blocks fell behind" + (" (in its own process)" if child else ""))
    if len(hand):
        print(f"Hand-over: {hand.mean():.2f} ms from the listener process to the desk on average, {pct(hand, 99):.2f} ms "
              f"at the slow end, {hand.max():.1f} ms worst ({len(hand)} blocks)")
    if tick:                                            # the output tick's own TickStats, the desk's one fps measure
        ms = tick["tickMs"]
        print(f"Output:    {tick['sendsPerSecond']:.1f} of {tick['targetPerSecond']:.1f} frames a second sent; "
              f"tick {ms['p50']:.2f} ms p50, {ms['p95']:.2f} ms p95, {ms['max']:.1f} ms worst ({tick['ticks']} ticks); "
              f"{tick['late']} late, {tick['skipped']} dropped, {tick['failed']} failed")
        print("Lights:    " + ", ".join(f"{i} {v['fps']:.1f}/{v['rate']:g}" for i, v in tick["lights"].items())
              + " (sent/aim a second)")
    bar_ip = desk.lights["bar"].driver.ip if "bar" in desk.lights else None
    for addr, times in sorted(sock.sent.items()):       # how even the bar's frames are, as they left the desk
        if addr[0] == bar_ip and len(times) > 2:
            gaps = np.diff(times) * 1000
            print(f"Bar gaps:  {gaps.mean():.1f} ms average between frames, {pct(gaps, 99):.1f} ms at the slow end, "
                  f"{gaps.max():.0f} ms worst; {int((gaps > 50).sum())} gaps over 50 ms")
    lag = np.array(probe) * 1000
    if len(lag):
        print(f"Desk loop: answers {lag.mean():.1f} ms late on average, {pct(lag, 99):.1f} ms at the slow end, "
              f"{lag.max():.0f} ms worst (how long any light can be kept waiting)")
    snaps = np.array(phones) * 1000
    if len(snaps):
        print(f"Phones:    {snaps.mean():.1f} ms to build each update, {snaps.max():.0f} ms worst")
    if child:
        print(f"CPU:       whole desk {total:.0f}% of one core: desk process {desk_total:.0f}% (desk loop {main_cpu:.0f}%), "
              f"listener process {lst_cpu:.0f}% (each has its own core); {psutil.cpu_count()} cores")
    else:
        print(f"CPU:       whole desk {total:.0f}% of one core (listener thread {lst_cpu:.0f}%, desk loop {main_cpu:.0f}%); "
              f"{psutil.cpu_count()} cores")
    return {"name": name, "total_cpu": total, "listener_pct": 100 * c.mean() / (BLOCK_S * 1000)}


async def main(args):
    tmp = Path(tempfile.mkdtemp(prefix="pibench-"))
    os.chdir(tmp)                                   # capture flags and logs land here, never in the repo
    fake_config(tmp, args.bar_fps, args.planned)
    patch_everything()
    inp = FakeInput(62.0)
    if isinstance(audio.listener, audio.ListenerProcess):
        import multiprocessing
        inp.ctrl, inp.child_ctrl = multiprocessing.get_context("spawn").Pipe()
        audio.listener.capture = inp
    else:
        audio.listener._run = lambda: inp.run(audio.listener)

    # The listener on its own first, nothing else running (the 16 Oct test measured only this and the engine).
    alone, solo = [], audio.Listener()
    for i in range(0, 20 * RATE, BLOCK):
        x = inp.music[i:i + BLOCK]
        t0 = time.perf_counter()
        solo._analyse(x.mean(axis=1), "line in", x)
        alone.append(time.perf_counter() - t0)
    a = np.array(alone[50:]) * 1000
    print(f"Listener on its own: {a.mean():.2f} ms a block, {pct(a, 99):.2f} ms at the slow end, of "
          f"{BLOCK_S * 1000:.1f} ms -> {100 * a.mean() / (BLOCK_S * 1000):.0f}% of its budget")

    phones: list[float] = []                    # seconds to build each phone update, while measuring

    desk = desk_mod.Desk(tmp / "lights.json")
    sock = FakeSock()
    for light in desk.lights.values():          # (each WLED light has its own socket: all swapped for the counter)
        if hasattr(light.driver, "sock"):
            light.driver.sock.close()
            light.driver.sock = sock

    # Two phones open: the server's coalesced updates (at most ~12 a second) and the meter twice a second.
    pending = [False]

    def broadcast():
        if pending[0]:
            return
        pending[0] = True

        async def later():
            await asyncio.sleep(0.08)
            pending[0] = False
            t0 = time.perf_counter()
            msg = json.dumps(desk.snapshot(include_palettes=False))
            for _ in range(2):
                msg.encode()
            phones.append(time.perf_counter() - t0)
        asyncio.get_running_loop().create_task(later())
    desk.listeners.append(broadcast)

    async def meter():
        while True:
            await asyncio.sleep(0.5)
            if desk.run is not None:
                broadcast()

    probe: list[float] = []

    async def lag_probe():
        while True:
            t0 = time.monotonic()
            await asyncio.sleep(0.01)
            probe.append(max(0.0, time.monotonic() - t0 - 0.01))

    rss = [0]
    temps: list[float] = []
    clocks: list[int] = []

    async def watch_box():
        loop = asyncio.get_running_loop()
        n = 0
        while True:
            rss[0] = max(rss[0], psutil.Process().memory_info().rss)
            if n % 10 == 0 and shutil.which("vcgencmd"):
                t = await loop.run_in_executor(None, vc, "measure_temp")
                f = await loop.run_in_executor(None, vc, "measure_clock", "arm")
                try:
                    temps.append(float(t.split("=")[1].split("'")[0]))
                    clocks.append(int(f.split("=")[1]) // 1_000_000)
                except (IndexError, ValueError):
                    pass
            n += 1
            await asyncio.sleep(1)

    print(f"Python {sys.version.split()[0]} on {sys.platform}; {len(desk.lights)} lights: "
          + ", ".join(f"{l.id} ({type(l.driver).__name__[:-6].lower()})" for l in desk.lights.values()))
    print(f"Fixtures: {', '.join(f['id'] for f in desk.fixtures) or 'none'}; house on: {desk.house.on}")
    await desk.start()
    for coro in (meter(), lag_probe(), watch_box()):
        asyncio.create_task(coro)
    await asyncio.sleep(1)
    threads = {"main": threading.main_thread().native_id}
    for th in threading.enumerate():
        if th.name == "music-listener":
            threads["listener"] = th.native_id

    music_s = 40 if args.quick else 120
    other_s = 10 if args.quick else 30
    results = [await phase(desk, "music", music_s, inp, phones, sock, probe, threads)]
    for name in ("theatre:casual", "living"):
        results.append(await phase(desk, name, other_s, inp, phones, sock, probe, threads))

    print("\n== The box ==")
    print(f"Memory: {rss[0] / 2 ** 20:.0f} MB at most for the desk; "
          f"{psutil.virtual_memory().available / 2 ** 20:.0f} MB of {psutil.virtual_memory().total / 2 ** 20:.0f} MB "
          f"still free")
    if temps:
        print(f"Temperature: {min(temps):.1f} to {max(temps):.1f} °C; CPU clock {min(clocks)} to {max(clocks)} MHz")
        print(f"Throttling (vcgencmd get_throttled): {vc('get_throttled')}  (0x0 means never slowed or short of power)")
    print(f"Load average: {', '.join(f'{x:.2f}' for x in os.getloadavg())}" if hasattr(os, "getloadavg") else "")
    await desk.stop()
    audio.listener.stop()
    if hasattr(audio.listener, "close"):
        audio.listener.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--bar-fps", type=float, default=None, help="the bar's frame rate (lights.json's if not given)")
    ap.add_argument("--planned", action="store_true", help="put in the lights not installed yet (the vine) too")
    asyncio.run(main(ap.parse_args()))
