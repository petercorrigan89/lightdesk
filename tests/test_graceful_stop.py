"""A graceful stop of the desk (the service stopped, a deploy's restart) changes nothing a bulb shows: one post each
(WledE131SunBulb.stop, through the light's _ask lock) that leaves realtime and keeps what it shows. With the house on,
its last frame as its JSON state (hold_body), so it doesn't fall back to warm white while the desk is away; with the
house off, {"live": false, "on": false}, so it stays off.

No lights contacted: every post goes to a recorder.

Run: .venv/Scripts/python.exe -m unittest tests.test_graceful_stop
"""
import asyncio
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import lightdesk.__main__ as lightdesk_main
from lightdesk import desk as desk_mod, drivers, files
import numpy as np

from lightdesk.drivers import Output, WledE131SunBulb, WledStrip
from tests.helpers import real_desk
from tests.test_e131 import Sock, direct

WHITE = Output(on=True, brightness=60, kelvin=5000)
DARK = Output(on=True, brightness=0, rgb=(255, 0, 0))       # on, but the stream's last frame is dark
OFF = Output(on=False, brightness=0)
KINDS = ("mode5",)


def make(kind):
    cfg = {"id": "b", "name": "Bulb", "ip": "192.0.2.20", "driver": "wled"}
    return WledE131SunBulb({**cfg, "protocol": "e131", "dmx_mode": 5}, Sock())


def heard(b):
    """It has answered (a check) and is answering."""
    b.online = True
    return b


class OnTheWayOut(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(drivers, "http", direct), mock.patch.object(drivers, "record_bulb")):
            p.start()
            self.addCleanup(p.stop)

    def stop(self, b, *outputs):
        """Each output applied (its background jobs stubbed), then the stop: the posts it made."""
        posts = []
        b._json = lambda path, body=None: posts.append((path, body)) or {}
        with mock.patch.object(b, "_run"):
            for out in outputs:
                b.apply(out)
        asyncio.run(b.stop())
        return posts

    def test_with_the_house_on_it_holds_its_last_frame(self):
        """The 26 Nov restart (32 s) showed the warm fallback the whole time: the stop now leaves realtime straight
        into the last frame as its JSON state, with no transition, so the room doesn't change."""
        for kind in KINDS:
            with self.subTest(kind):
                b = heard(make(kind))
                dim, (r, g, b_, warm, cool) = b.frame(WHITE)
                self.assertGreater(dim, 0)
                self.assertEqual(self.stop(b, OFF, WHITE), [("json/state", {
                    "live": False, "on": True, "bri": dim, "tt": 0,
                    "seg": [{"id": 0, "start": 0, "stop": 1, "fx": 0, "col": [[r, g, b_]]},
                            {"id": 1, "start": 1, "stop": 2, "fx": 0, "col": [[warm] * 3]},
                            {"id": 2, "start": 2, "stop": 3, "fx": 0, "col": [[cool] * 3]}]})])

    def test_the_hold_shows_what_the_stream_showed(self):
        """Its JSON state lights the LEDs as the stream's slots did: the dimmer as the brightness, the colour LEDs
        as sent, and each white LED (a one-channel segment) at its slot's level."""
        b = make("mode5")
        for out in (WHITE, Output(True, 35, rgb=(255, 80, 0)), Output(True, 100, kelvin=2700)):
            with self.subTest(out=out):
                dim, leds = b.frame(out)
                slots = b.slots(dim, leds)
                body = b.hold_body(dim, leds)
                self.assertEqual(body["bri"], slots[0])
                segs = {s["id"]: s["col"][0] for s in body["seg"]}
                self.assertEqual(tuple(segs[0]), tuple(slots[1:4]))
                self.assertEqual((max(segs[1]), max(segs[2])), (slots[4], slots[7]))

    def test_with_the_house_on_a_dark_last_frame_stays_dark(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.assertEqual(self.stop(heard(make(kind)), WHITE, DARK),
                                 [("json/state", {"live": False, "on": False})])

    def test_with_the_house_off_it_stays_off(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.assertEqual(self.stop(heard(make(kind)), WHITE, OFF),
                                 [("json/state", {"live": False, "on": False})])

    def test_nothing_is_posted_before_the_desk_had_it_or_unless_it_has_answered_and_is_answering(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.assertEqual(self.stop(heard(make(kind))), [])           # no frame yet: nothing to say
                b = heard(make(kind))
                b.online = False
                self.assertEqual(self.stop(b, OFF), [])                      # not answering
                b = make(kind)                                               # never answered since the desk started
                self.assertTrue(b.online)                                    # (taken as answering till a check says)
                self.assertFalse(b.answering)
                self.assertEqual(self.stop(b, OFF), [])

    def test_a_post_that_fails_or_hangs_doesnt_hold_up_the_stop_and_says_why(self):
        b = heard(make("mode5"))

        def fails(path, body=None):
            raise OSError("no route to host")
        b._json = fails
        with mock.patch.object(b, "_run"):
            b.apply(OFF)
        with self.assertLogs(drivers.log, "WARNING") as logs:
            asyncio.run(b.stop())                                # no raise
        self.assertIn("no route to host", logs.output[0])
        self.assertRegex(logs.output[0], r"Bulb: couldn't leave it off on the way out, \d+ ms after the stop began "
                                         r"\(failed: no route to host\)")

        async def hangs(fn, *args):
            await asyncio.sleep(60)
        b.STOP_TIMEOUT = 0.05
        with mock.patch.object(drivers, "http", hangs), mock.patch.object(b, "post_timeout", lambda: 0.05), \
                self.assertLogs(drivers.log, "WARNING") as logs:
            t0 = time.monotonic()
            asyncio.run(asyncio.wait_for(b.stop(), 5))           # let go after STOP_TIMEOUT
        self.assertLess(time.monotonic() - t0, 1)
        self.assertIn("TimeoutError", logs.output[0])            # a timeout's empty str says its type instead
        self.assertNotIn("()", logs.output[0])

    def test_each_bulb_logs_when_its_post_was_over(self):
        """One info line a bulb that posts: what it did, ms after its stop began, ok (the 26 Nov hunt for which bulb
        held late). A bulb with nothing to post says nothing."""
        for out, did in ((WHITE, "held it as it was"), (OFF, "left it off")):
            with self.subTest(did), self.assertLogs(drivers.log, "INFO") as logs:
                self.stop(heard(make("mode5")), OFF, out)
            self.assertEqual(len(logs.output), 1)
            self.assertRegex(logs.output[0], r"^INFO:.*Bulb: %s on the way out, \d+ ms after the stop began \(ok\)$"
                             % did)
        with self.assertNoLogs(drivers.log, "INFO"):
            self.stop(make("mode5"), WHITE)                      # never answered: no post, no line

    def test_its_jobs_end_before_the_post(self):
        b = heard(make("mode5"))
        at_post = []

        async def run():
            with mock.patch.object(b, "_run"):
                b.apply(OFF)
            job = asyncio.get_running_loop().create_task(asyncio.sleep(60))
            b._tasks["state"] = job
            b._json = lambda path, body=None: at_post.append(job.done())
            await b.stop()
        asyncio.run(run())
        self.assertEqual(at_post, [True])                        # a queued state post can't land after it

    def test_a_request_already_on_its_way_lands_before_the_post(self):
        """A power-on save cancelled mid-request (its thread runs on) still holds the light's lock till it's
        done, so the stop's off post can't be overtaken by it and the bulb isn't turned back on."""
        b = heard(make("mode5"))
        sent = []

        async def slow_http(fn, *args):
            await asyncio.to_thread(fn, *args)

        def psave(path, body=None):
            time.sleep(0.2)                                       # the save in flight
            sent.append("psave")
        b._json = lambda path, body=None: sent.append(body)

        async def run():
            with mock.patch.object(b, "_run"):
                b.apply(OFF)
            boot = asyncio.get_running_loop().create_task(b._ask(psave, "json/state", {"psave": 1}))
            b._tasks["boot"] = boot
            await asyncio.sleep(0.05)                             # the save is on its way
            await b.stop()                                        # cancels it, then posts
        with mock.patch.object(drivers, "http", slow_http):
            asyncio.run(run())
        self.assertEqual(sent, ["psave", {"live": False, "on": False}])

    def test_the_post_waits_out_a_save_slower_than_the_jobs_time(self):
        """A power-on save (its read, then its save: up to two requests' time) outlasting STOP_TIMEOUT still lands
        first, and the off post still goes after it on its own time, so the bulb isn't left on."""
        b = heard(make("mode5"))
        sent = []
        b.STOP_TIMEOUT = 0.05

        async def slow_http(fn, *args):
            return await asyncio.to_thread(fn, *args)

        def psave(path, body=None):
            time.sleep(0.3)                                       # longer than the jobs get
            sent.append("psave")
        b._json = lambda path, body=None: sent.append(body)

        async def run():
            with mock.patch.object(b, "_run"):
                b.apply(OFF)
            b._tasks["boot"] = asyncio.get_running_loop().create_task(b._ask(psave, "json/state", {"psave": 1}))
            await asyncio.sleep(0.02)
            await b.stop()
        with mock.patch.object(drivers, "http", slow_http):
            asyncio.run(run())
        self.assertEqual(sent, ["psave", {"live": False, "on": False}])
        self.assertGreater(b.post_timeout(), b.ASKS_AT_MOST * b.CHECK_TIMEOUT)   # outlasts the longest one in flight

    def test_a_request_holds_the_lock_through_any_number_of_cancels(self):
        b = heard(make("mode5"))
        order = []

        def slow(name):
            time.sleep(0.3)
            order.append(name)

        async def run():
            first = asyncio.get_running_loop().create_task(b._ask(slow, "first"))
            await asyncio.sleep(0.02)
            first.cancel()
            await asyncio.sleep(0.02)
            first.cancel()                                        # cancelled again while it waits for its request
            await asyncio.sleep(0.02)
            held = b._asking.locked()
            await b._ask(order.append, "second")
            with self.assertRaises(asyncio.CancelledError):
                await first
            return held
        with mock.patch.object(drivers, "http", lambda fn, *a: asyncio.to_thread(fn, *a)):
            held = asyncio.run(run())
        self.assertTrue(held)                                     # still held after the second cancel
        self.assertEqual(order, ["first", "second"])              # the next request only after it ended


class LetGo(unittest.TestCase):
    """What a stop lets go of really goes: a request that trickles its answer past every timeout is left running
    unheard on its daemon thread, and no task waits for it, so asyncio.run and the process both end on time."""

    def setUp(self):
        self.gate = threading.Event()             # the trickling request's answer, which comes only after 3 s
        self.addCleanup(self.gate.set)
        threading.Timer(3, self.gate.set).start()

    def trickles(self, path, body=None):
        self.gate.wait()
        return {}

    def bulb(self):
        b = heard(make("mode5"))
        b.STOP_TIMEOUT = 0.05
        b.post_timeout = lambda: 0.05
        with mock.patch.object(b, "_run"):
            b.apply(OFF)
        b._json = self.trickles
        return b

    def test_a_post_let_go_leaves_nothing_running(self):
        b = self.bulb()

        async def run():
            with self.assertLogs(drivers.log, "WARNING"):
                await b.stop()                    # the post (on the real pool) is let go after post_timeout
            await asyncio.sleep(0.01)
            return [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        t0 = time.monotonic()
        left = asyncio.run(run())                 # its teardown would wait for anything left
        self.assertLess(time.monotonic() - t0, 1)
        self.assertEqual(left, [])
        self.assertFalse(self.gate.is_set())      # the request is still trickling, unheard

    def test_a_stop_the_desk_lets_go_of_takes_its_post_with_it(self):
        b = self.bulb()
        b.post_timeout = lambda: 60

        async def run():
            stop = asyncio.ensure_future(b.stop())
            await asyncio.sleep(0.1)              # its post is waiting on the trickling request
            stop.cancel()                         # the desk's deadline (Desk.stop)
            with self.assertRaises(asyncio.CancelledError):
                await stop
            await asyncio.sleep(0.01)
            return [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        t0 = time.monotonic()
        self.assertEqual(asyncio.run(run()), [])
        self.assertLess(time.monotonic() - t0, 1)
        self.assertTrue(b._let_go_of)

    def test_a_job_still_waiting_on_its_request_ends_with_the_stop(self):
        b = self.bulb()
        b.online = False                          # not answering: no post, the stop just ends

        async def run():
            b._tasks["boot"] = asyncio.get_running_loop().create_task(b._ask(self.trickles, "json/state"))
            await asyncio.sleep(0.02)
            await b.stop()                        # its jobs get STOP_TIMEOUT, then it lets go
            await asyncio.sleep(0.01)
            return b._tasks["boot"].cancelled(), b._asking.locked()
        t0 = time.monotonic()
        self.assertEqual(asyncio.run(run()), (True, False))
        self.assertLess(time.monotonic() - t0, 1)

    def test_no_job_starts_once_let_go(self):
        b = self.bulb()
        b.online = False
        started = []

        async def run():
            await b.stop()
            b._run("state", lambda: started.append(1) or asyncio.sleep(0))
        asyncio.run(run())
        self.assertEqual((started, b._tasks), ([], {}))

    def test_the_pools_threads_are_daemons(self):
        for pool in (drivers._http_pool, drivers._check_pool):
            thread = pool.submit(threading.current_thread).result(5)
            self.assertTrue(thread.daemon, thread.name)
            self.assertTrue(thread.name.startswith(("wled-http", "wled-check")))
        self.assertEqual(drivers._http_pool.submit(divmod, 7, 2).result(5), (3, 1))
        with self.assertRaises(ZeroDivisionError):
            drivers._check_pool.submit(divmod, 1, 0).result(5)


LIT = [[200.0, 90.0, 20.0], [10.0, 40.0, 160.0], [0.0, 0.0, 0.0]]


def bar(gamma=None):
    """A 3-pixel bar that has answered; gamma: what WLED puts on JSON colours but not the stream (None: the same)."""
    d = WledStrip({"id": "bar", "name": "Light bar", "ip": "192.0.2.1", "pixels": 3}, mock.Mock())
    d.online = True
    d._json_gamma = gamma
    return d


class BarOnTheWayOut(unittest.TestCase):
    """The bar keeps its last frame through a graceful stop too (WledStrip.hold_body): before, it went dark once its
    realtime timeout ran out, and stayed dark till the new desk streamed. Never a black or off frame on the way out
    while the house is lit."""

    def setUp(self):
        for p in (mock.patch.object(drivers, "http", direct), mock.patch.object(drivers, "record_bulb")):
            p.start()
            self.addCleanup(p.stop)

    def stop(self, d, *frames, raw=False, on=True):
        posts, sent = [], []
        d._json = lambda path, body=None: posts.append((path, body)) or {}
        d._send = lambda frame, *_: sent.append(np.asarray(frame, dtype=float).copy())
        for f in frames:
            d.send_frame(f, raw=raw, on=on)
        sent.clear()
        with mock.patch.object(d, "STREAM_TICK", 0.001):
            asyncio.run(d.stop())
        return posts, sent

    def test_lit_it_holds_its_last_frame_led_by_led(self):
        d = bar()
        posts, _ = self.stop(d, np.zeros((3, 3)), LIT)
        shown = d.last_frame.astype(int)
        self.assertTrue(shown.any())
        self.assertEqual(posts, [("json/state", {
            "live": False, "on": True, "bri": 255, "tt": 0,
            "seg": [{"id": 0, "start": 0, "stop": 3, "fx": 0, "frz": True, "n": WledStrip.HOLD_NAME,
                     "i": ["%02X%02X%02X" % tuple(px) for px in shown]}]})])

    def test_the_frames_kept_going_while_it_posts_are_the_last_frame_never_black(self):
        d = bar()

        async def slow_post(fn, *args, **kw):
            await asyncio.sleep(0.05)
            return True
        with mock.patch.object(d, "_ask", slow_post):
            _, sent = self.stop(d, LIT)
        self.assertGreater(len(sent), 1)
        for frame in sent:
            np.testing.assert_array_equal(frame, d.last_frame)

    def test_dark_or_off_it_stays_dark(self):
        posts, sent = self.stop(bar(), LIT, np.zeros((3, 3)), on=False)   # the desk has it off
        self.assertEqual(sent, [])
        self.assertEqual(posts, [("json/state", {
            "live": False, "tt": 0, "on": True, "bri": 255,
            "seg": [{"id": 0, "start": 0, "stop": 3, "fx": 0, "frz": False, "n": "", "col": [[0, 0, 0]]}]})])

    def test_nothing_after_a_colour_tests_frame_or_before_a_frame_or_unless_answering(self):
        self.assertEqual(self.stop(bar(), LIT, raw=True), ([], []))
        self.assertEqual(self.stop(bar()), ([], []))
        d = bar()
        d.online = False
        self.assertEqual(self.stop(d, LIT), ([], []))

    def test_the_hold_undoes_wleds_json_gamma(self):
        """With WLED's gamma on JSON colours but not the stream, each LED is posted through the inverse of its
        table, so it shows the bytes the stream showed (the nearest the table can)."""
        d = bar(2.8)
        table = np.floor((np.arange(256) / 255) ** 2.8 * 255 + 0.5)
        levels = np.arange(256)
        back = table[d._for_json(levels)]
        nearest = np.abs(table[None, :] - levels[:, None]).min(axis=1)
        np.testing.assert_array_equal(np.abs(back - levels), nearest)
        self.assertEqual(d._for_json([[255, 0, 128]]).tolist()[0][:2], [255, 0])
        np.testing.assert_array_equal(bar(None)._for_json([[3, 4, 5]]), [[3, 4, 5]])

    def test_its_settings_say_which_gamma(self):
        d = bar(2.8)
        for cfg, want in (({"light": {"gc": {"col": 2.2}}, "if": {"live": {"no-gc": True}}}, 2.2),
                          ({"light": {"gc": {"col": 2.2}}, "if": {"live": {"no-gc": False}}}, None),
                          ({"light": {"gc": {"col": 1}}, "if": {"live": {"no-gc": True}}}, None),
                          ({}, None)):                                    # (not given: the last kept)
            with self.subTest(cfg=cfg):
                d._note_gamma(cfg)
                self.assertEqual(d._json_gamma, want)

    def test_its_fallback_is_low_warm_white_unfrozen(self):
        """A crash or a watchdog kill: no stop, so once the stream stops WLED shows its JSON state, which the desk
        keeps at low warm white while the bar is lit (never a hold left frozen from an earlier stop)."""
        d = bar()
        on, off = d.state_body(True), d.state_body(False)
        (r, g, b), = on["seg"][0]["col"]
        self.assertTrue(r > g > b >= 0 and r < 128, (r, g, b))
        self.assertEqual((on["on"], on["seg"][0]["frz"], on["seg"][0]["n"]), (True, False, ""))
        self.assertEqual((off["on"], off["seg"][0]["col"]), (True, [[0, 0, 0]]))
        wants = []
        with mock.patch.object(d, "_want_state", wants.append), mock.patch.object(d, "send_pixels"):
            d.send_frame(LIT, on=True)
            d.send_frame(np.zeros((3, 3)), on=True)        # a black beat in a lit show: the fallback stays lit
            d.send_frame(np.zeros((3, 3)), on=False)       # the desk has it off: the fallback is dark
            d.send_frame(LIT, raw=True, on=True)           # a colour test's frame follows the desk's on too
            d.send_frame(LIT)                              # no say: left as it was
        self.assertEqual(wants, [True, True, False, True])

    def test_the_next_desk_reads_the_hold_and_glides_on(self):
        d = bar()
        saved, frame = Output(True, 50, rgb=(255, 120, 30)), np.ones((3, 3))
        held = d.hold_body(np.asarray(LIT))
        state = {"on": True, "bri": 255, "seg": held["seg"]}
        got = d.reading(state, {"live": False}, saved, frame)
        self.assertIs(got.shown, saved)
        self.assertIsNone(d.reading(state, {"live": False}, None, None).shown)
        dark = d.reading(d.state_body(False), {"live": False}, saved, frame)
        self.assertEqual(dark.shown, Output(False, 0))


class OnTheDesk(unittest.TestCase):
    """The desk stops its lights all at once, so one slow bulb doesn't hold the others back, and one that fails
    doesn't stop the rest."""

    def test_every_light_stops_together(self):
        with tempfile.TemporaryDirectory() as d:
            desk = real_desk(self.addCleanup, d)
            lights = list(desk.lights.values())
            self.assertGreater(len(lights), 1)
            started, done, seen = [], [], []

            def stopper(light, fail):
                async def stop():
                    started.append(light.id)
                    await asyncio.sleep(0)
                    seen.append(len(started))                     # how many had started by the time this one went on
                    if fail:
                        raise RuntimeError("boom")
                    done.append(light.id)
                return stop

            for i, light in enumerate(lights):
                light.driver.stop = stopper(light, i == 0)

            async def run():
                with self.assertLogs("lightdesk", "WARNING") as logs:
                    await desk.stop()
                    return logs.output
            out = asyncio.run(run())
            self.assertEqual(len(started), len(lights))
            self.assertEqual(len(done), len(lights) - 1)          # the one that failed didn't stop the rest
            self.assertEqual(seen, [len(lights)] * len(lights))   # together: every stop began before any finished
            self.assertTrue(any("didn't stop cleanly" in o for o in out))

    def test_a_stop_that_hangs_is_let_go_at_the_deadline(self):
        """One deadline for the whole stop: a bulb whose stop hangs (and a save that won't finish) is let go and
        logged when the bulbs' share runs out, and the listener still closes, all inside STOP_SECONDS."""
        with tempfile.TemporaryDirectory() as d:
            desk = real_desk(self.addCleanup, d)
            lights = list(desk.lights.values())
            closed = []

            async def hangs():
                await asyncio.sleep(60)
            lights[0].driver.stop = hangs
            listener = mock.Mock(close=lambda: closed.append(True))

            async def run():
                with self.assertLogs("lightdesk", "WARNING") as logs:
                    t0 = asyncio.get_running_loop().time()
                    await desk.stop()
                    return asyncio.get_running_loop().time() - t0, logs.output
            with mock.patch.object(desk_mod, "STOP_SECONDS", 0.4), \
                    mock.patch.object(desk_mod, "LISTENER_STOP_SECONDS", 0.2), \
                    mock.patch.object(desk_mod, "wait_saved", lambda t: time.sleep(t) or False), \
                    mock.patch.object(desk_mod, "listener", listener):
                took, out = asyncio.run(run())
            self.assertLess(took, 0.4 + 0.15)
            self.assertEqual(closed, [True])                      # the listener's close still had its time
            self.assertTrue(any("didn't stop in time" in o for o in out))
            self.assertTrue(any("hadn't reached the disk" in o for o in out))


class ShutdownFitsSystemd(unittest.TestCase):
    """The shutdown's one deadline fits inside the time systemd gives the service before it kills it."""

    def test_the_whole_stop_fits_inside_timeoutstopsec(self):
        unit = (Path(__file__).resolve().parent.parent / "scripts" / "pi" / "lightdesk.service").read_text()
        limit = float(re.search(r"^TimeoutStopSec=(\d+)\s*$", unit, re.M).group(1))
        python_close = 10.0     # Python closing, after the log's last lines (audit, 26 Nov: 1 s left no margin)
        self.assertGreaterEqual(limit, lightdesk_main.SERVER_STOP_SECONDS + desk_mod.STOP_SECONDS
                                + files.EXIT_SAVE_SECONDS + lightdesk_main.LOG_STOP_SECONDS + python_close)

    def test_a_bulbs_stop_fits_inside_the_desks_share(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                b = make(kind)
                self.assertLessEqual(b.STOP_TIMEOUT + b.post_timeout(),
                                     desk_mod.STOP_SECONDS - desk_mod.LISTENER_STOP_SECONDS)


if __name__ == "__main__":
    unittest.main()
