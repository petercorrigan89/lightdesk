"""The output tick (outputs.py): one steady clock sends every light its final frame, through the one flash limit.

23 Nov: with every WLED light on one shared non-blocking UDP socket, a light that was gone (its packets stuck while
the network looked for it) filled the shared send buffer, and every other light's send failed with EAGAIN, quietly:
all the lights stuttered and fell back to their own state. Here a fake network keeps that failure: each socket has
a small send buffer, and packets to a host that's gone stay in it. A light that's gone must cost no other light a
frame, and a light that's known to be gone is sent nothing at all.

The real desk in a temporary folder, a fake clock, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_outputs
"""
import asyncio
import errno
import math
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from lightdesk import outputs as outputs_mod
from lightdesk.drivers import Output, WledDriver, WledE131SunBulb
from lightdesk.colourprofile import LED_NAMES, WHITE_RANGE
from lightdesk.profiles import FPS_RANGE, WISP_RATE, WLED_RATE, build
from tests.helpers import real_desk

START = 1000.0


class FakeNet:
    """Hosts that answer or are gone. Each socket holds BUFFER packets: one to a gone host stays there (waiting for
    the network to find it), and a full socket refuses every send with EAGAIN, whichever host it's for."""
    BUFFER = 8

    def __init__(self):
        self.gone: set[str] = set()
        self.sent: dict[str, list[float]] = {}      # host: the clock at each packet that got out
        self.now = START

    def socket(self):
        return FakeSock(self)


class FakeSock:
    def __init__(self, net: FakeNet):
        self.net, self.stuck = net, 0

    def sendto(self, data, addr):
        if self.stuck >= FakeNet.BUFFER:
            raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")
        host = addr[0]
        if host in self.net.gone:
            self.stuck += 1
        else:
            times = self.net.sent.setdefault(host, [])
            if not times or times[-1] != self.net.now:   # (a frame in several packets counts once)
                times.append(self.net.now)
        return len(data)

    def close(self):
        pass


class Tick(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.desk = d = real_desk(self.addCleanup, tmp.name)
        self.net = FakeNet()
        self.wled = [l for l in d.lights.values() if isinstance(l.driver, WledDriver)]
        self.assertGreaterEqual(len(self.wled), 4)
        for light in self.wled:
            light.driver.sock.close()
            light.driver.sock = self.net.socket()       # each light its own, as the desk gives them
            light.driver.online = True
            light.driver.keep_alive = 0.0               # every frame goes: the beat under test is the tick's
        for light in d.lights.values():
            if not isinstance(light.driver, WledDriver):
                light.driver.online = False             # (the wisp: no serial port here)

    def run_for(self, seconds: float, at=None) -> None:
        """Drive the tick as its loop does, on the fake clock: each turn at the next frame. at: {time: action}."""
        o, net = self.desk.outputs, self.net
        end = net.now + seconds
        pending = sorted((at or {}).items())

        async def go():
            while net.now < end:
                while pending and pending[0][0] <= net.now:
                    pending.pop(0)[1]()
                o.tick(net.now)
                net.now = o.frames.next_at(net.now)

        with mock.patch.object(WledE131SunBulb, "_want_state"):      # (the bulbs' JSON state: no HTTP here)
            asyncio.run(go())

    def gaps_ok(self, light, since=START) -> None:
        """Every frame on its slot: never a gap over two of its frames, and as many frames as the time allows."""
        rate = light.profile.rate
        times = [t for t in self.net.sent.get(light.driver.ip, []) if t >= since]
        self.assertGreater(len(times), 2, light.name)
        worst = max(b - a for a, b in zip(times, times[1:]))
        self.assertLessEqual(worst, 2 / rate + 1e-9, f"{light.name}: a {worst * 1000:.0f} ms gap")
        self.assertGreaterEqual(len(times), int((times[-1] - times[0]) * rate * 0.95), light.name)

    def test_every_light_gets_a_frame_every_tick(self):
        self.run_for(1.0)
        for light in self.wled:
            self.gaps_ok(light)

    def test_a_gone_host_never_costs_another_light_a_frame(self):
        """One light goes (its packets stick, then its socket refuses everything with EAGAIN) while its check
        hasn't noticed yet: every other light keeps its steady beat, and the failing one is logged once."""
        dead, live = self.wled[0], self.wled[1:]
        self.net.gone.add(dead.driver.ip)
        with mock.patch.object(outputs_mod.log, "warning") as warned:
            self.run_for(2.0)
        for light in live:
            self.gaps_ok(light)
        self.assertEqual(dead.driver.sock.stuck, FakeNet.BUFFER)       # its own buffer filled, nobody else's
        self.assertEqual(warned.call_count, 1)
        self.assertIn(dead.name, warned.call_args.args[1])
        self.assertIn(dead.id, self.desk.outputs._failing)

    def test_one_shared_socket_is_what_broke(self):
        """The fake network keeps the old failure: put every light on one socket and one gone host stops them all.
        (So the test above passing means the separate sockets fixed it, not a forgiving fake.)"""
        shared = self.net.socket()
        for light in self.wled:
            light.driver.sock = shared
        self.net.gone.add(self.wled[0].driver.ip)
        with mock.patch.object(outputs_mod.log, "warning"):
            self.run_for(1.0)
        late = [t for t in self.net.sent.get(self.wled[1].driver.ip, []) if t > START + 0.5]
        self.assertEqual(late, [])

    def test_killing_lights_leaves_the_rest_on_their_beat(self):
        """Three lights cut at once mid-show: for a moment their sends fail (EAGAIN), then their checks mark them
        gone and they're sent nothing (never queued). The rest never miss a slot."""
        killed, live = self.wled[:3], self.wled[3:]

        def cut():
            for light in killed:
                self.net.gone.add(light.driver.ip)

        def noticed():
            for light in killed:
                light.driver.online = False
                self.stuck_then = {l.id: l.driver.sock.stuck for l in killed}

        with mock.patch.object(outputs_mod.log, "warning") as warned:
            self.run_for(3.0, at={START + 1.0: cut, START + 2.0: noticed})
        for light in live:
            self.gaps_ok(light)
        self.assertEqual({l.id: l.driver.sock.stuck for l in killed}, self.stuck_then)   # nothing after: not queued
        self.assertEqual(warned.call_count, len(killed))                                  # once each

    def test_the_gate_sees_what_is_sent_outside_a_show(self):
        """Manual control, no show: a light flashed on and off every frame is held back by the one flash limit, on
        the output it really gets."""
        d = self.desk
        self.assertIsNone(d.run)
        light = self.wled[0]
        got = []
        light.driver.apply = lambda out, lap: got.append(out)
        light.driver.send_pixels = lambda frame: got.append(Output(True, int(frame.max() / 2.55)))
        for other in self.wled[1:]:
            other.driver.online = False
        flip = iter(range(10 ** 6))

        def output(lt, now=None):
            if lt is not light:
                return Output(False, 0)
            return Output(True, 100, rgb=(255, 255, 255)) if next(flip) % 2 else Output(False, 0)

        with mock.patch.object(d.boss, "output", side_effect=output), mock.patch.object(d.boss, "faded_frame",
                                                                                   return_value=None):
            self.run_for(1.0)
        lit = [o.on and o.brightness > 50 for o in got]
        rises = sum(1 for a, b in zip(lit, lit[1:]) if b and not a)
        self.assertGreater(len(got), 20)
        self.assertLessEqual(rises, 3)                   # never more than 3 flashes a second


class Profiles(unittest.TestCase):
    def test_each_kind(self):
        strip = build({"name": "Bar", "colour_profile": "ws2812-bar", "driver": "wled", "ip": "x", "pixels": 108, "fps": 60})
        self.assertEqual((strip.kind, strip.channels, strip.pixels, strip.rate), ("strip", ("red", "green", "blue"), 108, 60))
        self.assertTrue(strip.fine and strip.deep and not strip.slow)
        bulb = build({"name": "B", "colour_profile": "athom-rgbcct", "driver": "wled", "ip": "x"})
        self.assertEqual((bulb.kind, bulb.channels, bulb.rate, bulb.white), ("bulb", LED_NAMES, WLED_RATE, WHITE_RANGE))
        self.assertTrue(bulb.deep and not bulb.fine)
        lamps = build({"name": "L", "driver": "wisp"})
        self.assertEqual((lamps.kind, lamps.rate), ("lamps", WISP_RATE))
        self.assertTrue(lamps.slow and not lamps.deep)

    def test_strip_fps_is_kept_in_range(self):
        for fps, want in ((5, FPS_RANGE[0]), (500, FPS_RANGE[1]), ("x", WLED_RATE), (float("nan"), WLED_RATE)):
            p = build({"name": "Bar", "colour_profile": "ws2812-bar", "driver": "wled", "ip": "x", "pixels": 10, "fps": fps})
            self.assertEqual(p.rate, want, fps)


class SlotsAtTheProfilesRate(unittest.TestCase):
    """Audit, 25 Nov: Driver.rate (a driver asking for more frames for a while) had no user left once the DDP bulb
    (WledBulb) went with the DDP path, so it's gone: every light's slot is its profile's rate, one rule in one place."""

    def test_no_driver_sets_its_own_rate(self):
        for cls in WledE131SunBulb.__mro__:
            self.assertNotIn("rate", vars(cls), cls.__name__)

    def test_the_next_frame_is_one_frame_of_the_fastest_profiles_rate_on(self):
        light = SimpleNamespace(id="a", name="A", driver=SimpleNamespace(online=False), profile=SimpleNamespace(rate=20))
        o = outputs_mod.Outputs(fake_desk({"a": light}))
        o.tick(10.0)
        self.assertAlmostEqual(o.frames.next_at(10.0), 10.05)

    def test_with_no_lights_the_frames_still_run_at_the_idle_rate(self):
        """No lights at all: the frame (the world read, the house on its turn) still comes round, IDLE_RATE a second."""
        begun = []
        o = outputs_mod.Outputs(fake_desk({}, begun))
        o.tick(10.0)
        self.assertAlmostEqual(o.frames.next_at(10.0), 10.0 + 1 / outputs_mod.IDLE_RATE)
        self.assertEqual(len(begun), 1)


def fake_desk(lights, begun=None):
    """A desk with just these lights: its frames begin (Desk.begin_frame) and do nothing else; begun, if given, gets
    each (now, house)."""
    return SimpleNamespace(lights=lights,
                           begin_frame=lambda now, house, lap: begun is not None and begun.append((now, house)),
                           end_frame=lambda: None)


class TickStatsShowLag(unittest.TestCase):
    """Restructure step 1, 4 Dec: the catch-up (a tick far behind takes its next slot from now, not from when it was
    due) kept the lights from rushing, but it also hid lag: nothing said frames were being dropped. The tick counts
    what it really sent, how long its work took, frames that began late, and frames skipped. Step 3 (the frame clock,
    frames.py): the frames sit on fixed boundaries, so a slow one skips to the next boundary and the frames passed by
    count as skipped."""

    def setUp(self):
        self.light = SimpleNamespace(id="a", name="A", driver=SimpleNamespace(online=True),
                                     profile=SimpleNamespace(rate=20))
        self.work = [0.0]
        self.o = outputs_mod.Outputs(fake_desk({"a": self.light}), timer=self._timer)
        self.o.send = lambda light, now: None
        self.now = START

    def _timer(self):
        self.work[0] += 0.001                      # every reading 1 ms on: each tick's work is 1 ms
        return self.work[0]

    def at(self, t):
        """One tick at t. The clock only moves forward, as the real one does."""
        self.assertGreaterEqual(t, self.now)
        self.now = t
        self.o.tick(t)

    def run_ticks(self, seconds):
        """Ticks as Outputs.run makes them for seconds from now: each at the next frame boundary."""
        end = self.now + seconds
        while self.now < end:
            self.at(self.o.frames.next_at(self.now) if self.o.frames.start is not None else self.now)

    def test_a_tick_keeping_up_reports_its_rate_and_nothing_late(self):
        self.run_ticks(outputs_mod.WINDOW + 1)
        w = self.o.stats.report()["window"]
        self.assertEqual(w["sendsPerSecond"], 20)          # the first tick only begins the window: not over target
        self.assertEqual(w["targetPerSecond"], 20)
        self.assertEqual(w["lights"]["a"]["fps"], w["sendsPerSecond"])
        self.assertEqual((w["late"], w["skipped"], w["failed"]), (0, 0, 0))
        self.assertEqual(w["tickMs"]["p50"], 1.0)

    def test_a_stall_shows_as_late_and_dropped_once(self):
        self.at(START)
        self.at(START + 0.48)                     # frames 1-8 passed by; frame 9 (+0.45) begins 0.6 of a frame late
        self.assertEqual(self.o.stats.totals["late"], 1)
        self.assertEqual(self.o.stats.totals["skipped"], 8)
        self.assertAlmostEqual(self.o.frames.next_at(self.now), START + 0.5)   # back on the boundaries: no burst
        self.run_ticks(1.0)
        self.assertEqual((self.o.stats.totals["late"], self.o.stats.totals["skipped"]), (1, 8))

    def test_a_stall_sends_once_not_a_burst(self):
        """The frame after a stall sends each light once; the frames it passed by are not made up."""
        self.at(START)
        self.at(START + 0.48)
        self.assertEqual(self.o.stats.totals["sends"], 2)

    def test_a_small_wobble_is_not_late(self):
        self.at(START)
        self.at(START + 0.06)                     # 10 ms behind, a fifth of a slot
        self.assertEqual(self.o.stats.totals, {"ticks": 2, "sends": 2, "late": 0, "skipped": 0, "failed": 0})

    def test_an_offline_light_is_not_counted(self):
        self.light.driver.online = False
        self.run_ticks(1.0)
        self.assertEqual(self.o.stats.totals["sends"], 0)
        self.assertEqual(self.o.stats.totals["skipped"], 0)

    def test_a_light_whose_sends_fail_still_counts_toward_the_target(self):
        def fail(light, now):
            raise OSError("no route")
        self.o.send = fail
        with self.assertLogs("lightdesk", "WARNING"):
            self.run_ticks(outputs_mod.WINDOW + 1)
        w = self.o.stats.report()["window"]
        self.assertEqual((w["sendsPerSecond"], w["targetPerSecond"]), (0, 20))
        self.assertEqual(w["lights"]["a"], {"fps": 0.0, "rate": 20})
        self.assertEqual(w["failed"], round(w["seconds"] * 20))   # every slot in the window
        self.assertEqual(self.o.stats.totals["sends"], 0)

    def test_a_measured_run_is_one_window_ended_by_hand(self):
        """The Pi bench measures a run of set length: window=inf, then end_window gives exactly that run."""
        self.o.stats = outputs_mod.TickStats(self._timer, window=math.inf)
        self.run_ticks(25.0)
        self.assertIsNone(self.o.stats.last)
        w = self.o.stats.end_window(self.now)
        self.assertEqual(w["sendsPerSecond"], 20.0)
        self.assertEqual((w["late"], w["skipped"], w["failed"]), (0, 0, 0))
        self.assertIsNone(self.o.stats.end_window(self.now))     # nothing since: no window

    def test_the_tick_is_counted_even_when_something_raises(self):
        def boom(now, house, lap):
            raise RuntimeError("the frame's work fails")
        self.o.desk.begin_frame = boom
        with self.assertRaises(RuntimeError):
            self.at(START)
        self.assertEqual(self.o.stats.totals["ticks"], 1)

    def test_dropped_slots_put_a_warning_in_the_log(self):
        self.run_ticks(outputs_mod.WINDOW + 1)
        self.at(self.o.frames.next_at(self.now) + 0.43)   # 8 frames passed by, the next 0.6 of a frame late
        with self.assertLogs("lightdesk", "WARNING") as logs:
            self.run_ticks(outputs_mod.LOG_EVERY)
        self.assertIn("1 late, 8 dropped, 0 failed", logs.output[0])

    def test_the_health_report_carries_them(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)              # after the desk's own cleanups, which still use the folder
        d = real_desk(self.addCleanup, tmp.name)
        self.assertEqual(set(d.health_report()["output"]), {"window", "totals"})


class TickStages(unittest.TestCase):
    """The slow spells of 5-7 Dec (the plan of 7 Dec): the tick's work jumped from ~3.5 ms to 10-45 ms and nothing said
    which part. Each tick's work is split into stages by laps on TickStats, the one thing that times the tick, and
    "other" is the rest, so the stages always add up; a window gives each stage's p50 and mean, and what the desk was
    doing."""

    def setUp(self):
        self.t = 0.0
        self.stats = outputs_mod.TickStats(timer=lambda: self.t)

    def tick(self, now, ms):
        """One tick at now: ms gives each stage's milliseconds (None for a gap no stage covers), in order."""
        started = self.t
        self.stats.begin(started)
        for stage, m in ms:
            if stage is not None:
                self.stats.lap(None)
            self.t += m / 1000
            if stage is not None:
                self.stats.lap(stage)
        self.stats.ticked(now, self.t - started)

    def run_window(self, each):
        """A window's ticks (20 a second) from START; each(i) gives tick i's stages. Returns the window."""
        for i in range(int(outputs_mod.WINDOW * 20) + 1):
            self.tick(START + i / 20, each(i))
        return self.stats.report()["window"]

    def test_each_stage_and_the_rest_add_up(self):
        w = self.run_window(lambda i: [("decide", 2.0), (None, 0.5), ("wire", 1.0), ("send", 0.25), ("decide", 1.0)])
        st = w["stageMs"]
        self.assertEqual(st["decide"], {"p50": 3.0, "mean": 3.0})     # two laps in a tick add up
        self.assertEqual((st["wire"]["p50"], st["send"]["p50"], st["house"]["p50"]), (1.0, 0.25, 0.0))
        self.assertEqual(st["other"]["p50"], 0.5)                       # the work no stage covers
        self.assertEqual(w["tickMs"]["p50"], 4.75)
        self.assertAlmostEqual(sum(v["p50"] for v in st.values()), w["tickMs"]["p50"])

    def test_a_stage_on_some_frames_shows_in_its_mean(self):
        w = self.run_window(lambda i: [("house", 8.0)] if i % 4 == 0 else [("decide", 1.0)])
        self.assertEqual(w["stageMs"]["house"]["p50"], 0.0)
        self.assertAlmostEqual(w["stageMs"]["house"]["mean"], 2.0, delta=0.05)

    def test_the_window_says_what_the_desk_was_doing(self):
        self.stats.context = lambda: {"mode": "living", "colourTest": False, "sunTest": True}
        self.tick(START, [])                                            # the window starts (and clears)
        self.stats.served("a", 20)
        self.stats.served("b", 2)
        w = self.run_window(lambda i: [("music", 1.0)] if i % 2 else [])
        self.assertEqual(w["context"], {"mode": "living", "colourTest": False, "sunTest": True, "musicShare": 0.5,
                                        "lightsLive": 2})

    def test_a_context_that_fails_is_logged_and_the_window_still_ends(self):
        def broken():
            raise KeyError("mode")
        self.stats.context = broken
        with self.assertLogs("lightdesk", "ERROR"):
            w = self.run_window(lambda i: [("send", 1.0)])
        self.assertEqual(w["stageMs"]["send"]["p50"], 1.0)
        self.assertEqual(w["context"]["lightsLive"], 0)

    def test_the_log_line_names_the_two_largest_stages(self):
        self.run_window(lambda i: [("decide", 8.1), ("send", 2.0), ("wire", 1.0)])
        with self.assertLogs("lightdesk", "INFO") as logs:
            i = 0
            while not logs.output:
                i += 1
                self.tick(START + outputs_mod.WINDOW + i / 20, [("decide", 8.1), ("send", 2.0), ("wire", 1.0)])
        self.assertIn("p95 (decide 8.10, send 2.00);", logs.output[0])

    def test_the_watch_sees_each_window(self):
        seen = []
        self.stats.watch = SimpleNamespace(window=lambda w, now: seen.append((w, now)))
        w = self.run_window(lambda i: [("send", 1.0)])
        self.assertEqual(seen, [(w, START + outputs_mod.WINDOW)])

    def test_a_watch_that_fails_is_logged_and_the_tick_goes_on(self):
        def broken(w, now):
            raise RuntimeError("broken")
        self.stats.watch = SimpleNamespace(window=broken)
        with self.assertLogs("lightdesk", "ERROR") as logged:
            w = self.run_window(lambda i: [("send", 1.0)])
        self.assertIn("slow tick watch failed", logged.output[0])
        self.assertEqual(w["stageMs"]["send"]["p50"], 1.0)

    def test_the_tick_laps_the_frame_and_each_send(self):
        """Through Outputs: begin_frame is given the lap, and a send's decide and driver are its stages, a one-colour
        bulb's translation (inside apply) its wire (every reading of this timer is 1 ms on)."""
        reads = [0.0]

        def timer():
            reads[0] += 0.001
            return reads[0]
        applied = []

        def apply(out, lap):
            applied.append(out)
            lap("wire")
        light = SimpleNamespace(id="a", name="A", profile=SimpleNamespace(rate=20),
                                driver=SimpleNamespace(online=True, apply=apply))

        def begin_frame(now, house, lap):
            lap(None)
            lap("music")
        desk = SimpleNamespace(lights={"a": light}, begin_frame=begin_frame, end_frame=lambda: None,
                               boss=SimpleNamespace(decide=lambda light, now: ("out", None, False)))
        o = outputs_mod.Outputs(desk, timer=timer)
        now = START
        while o.stats.last is None:
            o.tick(now)
            now = o.frames.next_at(now)
        st = o.stats.last["stageMs"]
        self.assertEqual((st["music"]["p50"], st["decide"]["p50"], st["send"]["p50"], st["wire"]["p50"]),
                         (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(o.stats.last["context"]["musicShare"], 1.0)
        self.assertEqual(applied[-1], "out")

    def test_the_desk_laps_the_house_and_the_music(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = real_desk(self.addCleanup, tmp.name)
        laps = []
        d.begin_frame(START, True, laps.append)
        d.end_frame()
        self.assertEqual(laps[:2], [None, "house"])
        self.assertEqual(set(d.tick_context()), {"mode", "colourTest", "sunTest"})


if __name__ == "__main__":
    unittest.main()
