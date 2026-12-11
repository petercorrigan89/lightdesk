"""A restart picks the room up where it was, fast and without a jump (26 Nov audit of the restart fix).

- The show starts as soon as the saved state is loaded and the lights have said what they show: every light is
  asked at once, for at most READ_SECONDS; the search for lights at new addresses goes on alongside.
- What each light was last sent is saved at the stop, so the restart can tell a bulb still holds it; only what's
  whole and makes sense comes back (never a colour test's levels).
- While it runs, the same is kept in memory a few times a second, so a crash restarted at once is read the same way.
- A bulb's stop keeps its last frame going till its hold post is answered, and never holds a colour test's frame.

No lights contacted: reads and posts are stubbed.

Run: .venv/Scripts/python.exe -m unittest tests.test_restart_reads
"""
import asyncio
import json
import tempfile
import time
import unittest
from contextlib import ExitStack
from unittest import mock

import numpy as np

from lightdesk import desk as desk_mod, drivers, files
from lightdesk.output_stage import Hall
from lightdesk.colour import xyz_many
from lightdesk.drivers import Output, Reading, WledE131SunBulb
from tests.helpers import DeskCase, real_desk
from tests.test_bar_white import bar
from tests.test_e131 import direct
from tests.test_graceful_stop import heard, make

BLUE = Output(True, 30, rgb=(0.0, 0.0, 255.0))
WHITE = Output(True, 60, kelvin=5000)


async def nothing(*a, **k):
    return None


class ReadsAtStart(DeskCase):
    def reads(self, answers):
        """Each light's read answers as answers says (a coroutine function of the light's id); the rest unknown."""
        d = self.desk
        for i, l in d.lights.items():
            async def read(saved=None, frame=None, i=i):
                return await answers(i) if i in answers.ids else Reading(None)
            l.driver.read = read

    def test_every_light_is_asked_at_once_and_a_slow_one_isnt_waited_for(self):
        d = self.desk
        d.READ_SECONDS = 0.2

        async def answers(i):
            if i == "ceiling1":
                await asyncio.sleep(5)                    # still asking when the time is up
            return {"ceiling2": Reading(BLUE), "sconceL": None}.get(i)
        answers.ids = {"ceiling1", "ceiling2", "sconceL"}
        self.reads(answers)
        for i in answers.ids:
            d.lights[i].driver.online = True

        async def run():
            t = time.monotonic()
            got = await d._read_initial_states()
            took = time.monotonic() - t
            for task in d._loops:
                task.cancel()
            return got, took
        (shown, frames), took = asyncio.run(run())
        self.assertLess(took, 1.0)                        # one wait for all of them, not one each
        self.assertEqual(shown, {"ceiling2": BLUE})       # only a light that said what it shows
        self.assertEqual(frames, {})
        self.assertFalse(d.lights["ceiling1"].driver.online)  # late is taken as gone, for the first look to find
        self.assertFalse(d.lights["sconceL"].driver.online)   # no answer is too

    def test_any_light_the_desk_can_look_for_is_lost_when_its_read_fails(self):
        """The bar too, not only the bulbs (before 7 Dec only a bulb was marked): marked lost (lost_at set, the desk
        told), so the first look sweeps for it; a moved one (another light at its address) is marked moved. A light
        the desk can't look for (no MAC on the network) is left to its own check."""
        d = self.desk
        told = []
        d._look_soon = lambda: told.append(1)
        for l in d.lights.values():
            l.driver.on_lost = d._look_soon
        bar_ = d.lights["bar"].driver

        async def answers(i):
            if i == "bar":
                bar_.moved = True                        # (as read() does when another light answers there)
            return None
        answers.ids = {"bar"}
        self.reads(answers)
        asyncio.run(d._read_initial_states())
        self.assertEqual((bar_.online, bar_.moved), (False, True))
        self.assertIsNotNone(bar_.lost_at)
        self.assertEqual(len(told), 1)
        self.assertEqual(d._missing(), [d.lights["bar"]])

    def test_a_hall_bulb_is_read_in_the_rooms_terms(self):
        """The hall runs below the room (hall.py): what a hall bulb shows is undimmed, so its glide to the show
        (dimmed again on the way out) starts where it is."""
        d = self.desk
        room = Output(True, 60, kelvin=3000)

        async def answers(i):
            return Reading(Hall.dim(room, d.hall_dimmer))
        answers.ids = {"hall1"}
        self.reads(answers)
        shown, _ = asyncio.run(d._read_initial_states())
        self.assertAlmostEqual(shown["hall1"].exact, 60, delta=0.5)
        self.assertEqual(Hall.dim(shown["hall1"], d.hall_dimmer).brightness,
                         Hall.dim(room, d.hall_dimmer).brightness)

    def test_the_start_doesnt_wait_for_the_search(self):
        """26 Nov: the restart took ~34 s, the search for lights at new addresses first. Now it goes alongside."""
        d = self.desk
        self.addCleanup(d._let_go)          # (only its start is tested: never stopped, so its hold on live.py is let go)

        async def slow_search(at_start=False):
            await asyncio.sleep(30)

        async def run():
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(d, "_relocate", slow_search))
                stack.enter_context(mock.patch.object(d, "_read_initial_states",
                                                      mock.AsyncMock(return_value=({}, {}))))
                stack.enter_context(mock.patch.object(d.outputs, "start"))   # (no light is sent anything)
                stack.enter_context(mock.patch.object(d.tv, "run", nothing))
                for l in d.lights.values():
                    stack.enter_context(mock.patch.object(l.driver, "start", nothing))
                t = time.monotonic()
                await d.start()
                took = time.monotonic() - t
                for task in d._loops:
                    task.cancel()
                await asyncio.sleep(0)
                return took
        self.assertLess(asyncio.run(run()), 1.0)


class SavedAtTheStop(DeskCase):
    def save_and_load(self):
        d = self.desk
        d.state_path.write_text(json.dumps(d._state_dict(shown=True)), encoding="utf-8")
        d._load_state()
        return d

    def test_what_each_light_was_sent_comes_back_and_the_bars_pixels(self):
        d = self.desk
        d.lights["ceiling1"].last_sent = BLUE
        d.lights["ceiling2"].last_sent = Output(True, 40, rgb=(255.0, 90.0, 0.0), under=(2700.0, 0.4),
                                                fade_white=(2200.0, 0.25), flame=0.5)
        d.lights["sconceL"].last_sent = Output(True, 40, raw=(1, 2, 3, 4, 5))     # a calibration level: never
        b = d.lights["bar"]
        b.last_sent = Output(True, 50, rgb=(10.0, 20.0, 200.0))
        b.frame = xyz_many(np.tile([10.0, 20.0, 200.0], (b.profile.pixels, 1)))   # (desk colour, as the sender keeps it)
        self.save_and_load()
        self.assertEqual(d._saved_shown["ceiling1"], BLUE)
        self.assertEqual(d._saved_shown["ceiling2"], d.lights["ceiling2"].last_sent)
        self.assertNotIn("sconceL", d._saved_shown)
        np.testing.assert_allclose(d._saved_frames["bar"], b.frame, atol=1e-3)    # (saved as the bar's RGB, to 3 places)

    def test_a_colour_test_isnt_saved_as_shown(self):
        d = self.desk
        d.lights["ceiling1"].last_sent = BLUE
        with mock.patch.object(d.colour_test, "running", return_value=True):
            self.assertNotIn("shown", d._state_dict(shown=True))

    def test_only_whats_whole_and_makes_sense_comes_back(self):
        d = self.desk
        pixels = d.lights["bar"].profile.pixels
        good = {"on": True, "brightness": 30, "rgb": [0, 0, 255]}
        state = d._state_dict()
        state["shown"] = {"ceiling1": good, "nowhere": good,
                          "ceiling2": {**good, "brightness": 150},
                          "ceiling3": {**good, "raw": [1, 2, 3, 4, 5]},
                          "sconceL": {**good, "rgb": [0, float("nan"), 255]},
                          "sconceR": {**good, "under": [2700, 0.4, 9]},
                          "island": {**good, "colour": "blue"},
                          "hall1": {**good, "on": "yes"},
                          "bar": good}
        state["frames"] = {"bar": [[1, 2, 3]] * (pixels - 1), "ceiling1": [[1, 2, 3]]}
        d.state_path.write_text(json.dumps(state), encoding="utf-8")
        d._load_state()
        self.assertEqual(set(d._saved_shown), {"ceiling1", "bar"})
        self.assertEqual(d._saved_frames, {})            # wrong shape for the bar; a bulb has none

    def test_a_save_pending_at_the_stop_cant_replace_the_stops(self):
        """A change in the second before a stop leaves a save timed for a second later; the stop's save (with what
        each light was sent) is the last one, however long the bulbs' stops take."""
        with tempfile.TemporaryDirectory() as tmp:
            d = real_desk(self.addCleanup, tmp)
            light = next(iter(d.lights.values()))
            light.last_sent = BLUE

            async def slow():
                await asyncio.sleep(1.3)                 # past the pending save's second
            for l in d.lights.values():
                l.driver.stop = slow

            async def run():
                d._schedule_save()
                await d.stop()
                d._schedule_save()                       # (nor does one asked for after the stop)
                await asyncio.sleep(1.2)
            with mock.patch.object(desk_mod, "listener", mock.Mock(close=lambda: None)):
                asyncio.run(run())
            files.wait_saved(5)
            saved = json.loads(d.state_path.read_text(encoding="utf-8"))
            self.assertIn(light.id, saved.get("shown", {}))

    def test_a_hall_bulb_read_near_the_halls_peak_is_undimmed_on_the_rising_side(self):
        """With the cut at full far above the low one, the hall's level peaks a little below the room's 100 % and
        falls after: a level read near the peak is undimmed to the room level below the peak, not to 100 %."""
        settings = {"on": True, "full": 50.0, "low": 0.0}
        for room in (60.0, 85.0):
            with self.subTest(room=room):
                shown = Hall.dim(Output(True, round(room), exact=room), settings)
                self.assertAlmostEqual(Hall.undim(shown, settings).exact, room, delta=0.1)


class KeptInMemory(DeskCase):
    """While the desk runs, what each light was last sent is kept in memory (never the SD card), so a restart after a
    crash reads a bulb still on the desk's stream as that, as it does after a stop."""

    def remember(self, at, light="ceiling1", out=BLUE):
        d = self.desk
        record = d._shown_record(at, {light: out}, {})
        d.live_path.write_text(json.dumps(record), encoding="utf-8")
        return d

    def test_its_kept_in_memory_a_few_times_a_second(self):
        d = self.desk
        self.assertNotEqual(d.live_path.parent, d.state_path.parent)          # not beside state.json on the card
        d.lights["ceiling1"].last_sent = BLUE
        b = d.lights["bar"]
        b.last_sent = Output(True, 50, rgb=(10.0, 20.0, 200.0))
        b.frame = xyz_many(np.tile([10.0, 20.0, 200.0], (b.profile.pixels, 1)))   # (desk colour, as the sender keeps it)

        async def run():
            task = asyncio.create_task(d._keep_shown())
            await asyncio.sleep(desk_mod.SHOWN_EVERY * 2.5)
            task.cancel()
        asyncio.run(run())
        files.wait_saved_to_memory(5)
        record = json.loads(d.live_path.read_text(encoding="utf-8"))
        self.assertLess(time.time() - record["shown_at"], 2)
        self.assertEqual(Output(**{**record["shown"]["ceiling1"], "rgb": tuple(record["shown"]["ceiling1"]["rgb"])}),
                         BLUE)
        self.assertEqual(len(record["frames"]["bar"]), b.profile.pixels)
        self.assertFalse(d.live_path.with_suffix(".tmp").exists())          # (replaced whole, never half written)

    def test_a_crash_restarted_at_once_reads_it(self):
        d = self.remember(time.time() - 1)
        d._load_state()
        self.assertEqual(d._saved_shown, {"ceiling1": BLUE})

    def test_one_from_the_future_isnt_trusted(self):
        d = self.remember(time.time() + 60)
        d._load_state()
        self.assertEqual(d._saved_shown, {})

    def stale(self):
        """A crash the restart took a minute to come back from: the record is loaded whatever its age."""
        d = self.remember(time.time() - 60)
        d._load_state()
        self.assertEqual(d._saved_shown, {"ceiling1": BLUE})
        return d._saved_shown["ceiling1"]

    def test_stale_but_still_on_the_desks_stream_and_matching_it_glides_on(self):
        saved, b = self.stale(), make("mode5")
        ours = {"live": True, "lip": "192.0.2.1", "ours": "192.0.2.1"}
        self.assertEqual(b.reading({"on": True, "bri": 7}, ours, saved, None).shown, BLUE)

    def test_stale_and_not_matching_falls_back(self):
        saved, b = self.stale(), make("mode5")
        ours = {"live": True, "lip": "192.0.2.1", "ours": "192.0.2.1"}
        self.assertIsNone(b.reading({"on": False, "bri": 7}, ours, saved, None).shown)   # off: not the record
        fallback = {"on": True, "bri": 128, **b.state_body(True)}                       # timed out to its fallback
        shown = b.reading(fallback, {"live": False}, saved, None).shown
        self.assertIsNone(shown.rgb)                                                    # read from its LEDs
        self.assertIsNotNone(shown.kelvin)

    def test_stale_and_the_bulb_unreachable_is_unknown(self):
        saved, b = self.stale(), make("mode5")

        def gone():
            raise OSError("no answer")
        with mock.patch.object(b, "_si", gone):
            self.assertIsNone(asyncio.run(b.read(saved)))

    def test_the_newer_of_the_stops_and_the_one_in_memory_wins(self):
        d = self.desk
        d.lights["ceiling2"].last_sent = WHITE
        stop = {**d._state_dict(shown=True), "shown_at": time.time() - 2}
        d.state_path.write_text(json.dumps(stop), encoding="utf-8")         # the stop: 2 s ago
        self.remember(time.time() - 3)                                       # memory: a second before it
        d._load_state()
        self.assertEqual(d._saved_shown, {"ceiling2": WHITE})
        self.remember(time.time() - 1)                                       # (a crash after a later start)
        d._load_state()
        self.assertEqual(d._saved_shown, {"ceiling1": BLUE})

    def test_a_start_that_crashes_before_sending_leaves_the_record_alone(self):
        """A crash loop: each start reads the record and dies before its first frame. The record must outlive it, and
        once a start does send, the lights it hasn't sent to yet keep what the record said."""
        d = self.remember(time.time() - 0.5)
        before = d.live_path.read_text(encoding="utf-8")
        d._load_state()

        def keep_for(seconds):
            async def run():
                task = asyncio.create_task(d._keep_shown())
                await asyncio.sleep(seconds)
                task.cancel()
            asyncio.run(run())
            files.wait_saved_to_memory(5)
        keep_for(desk_mod.SHOWN_EVERY * 3)                                   # nothing sent yet: then the crash
        self.assertEqual(d.live_path.read_text(encoding="utf-8"), before)
        self.assertNotIn("shown", d._state_dict(shown=True))                 # (nor does a stop that early)
        d.lights["ceiling2"].last_sent = WHITE                               # the first frame, to one light
        keep_for(desk_mod.SHOWN_EVERY * 2.5)
        d._load_state()
        self.assertEqual(d._saved_shown, {"ceiling1": BLUE, "ceiling2": WHITE})
        d.lights["ceiling1"].last_sent = Output(True, 40, raw=(1, 2, 3, 4, 5))   # sent a calibration level: gone
        keep_for(desk_mod.SHOWN_EVERY * 2.5)
        d._load_state()
        self.assertEqual(d._saved_shown, {"ceiling2": WHITE})

    def keep_for(self, seconds):
        async def run():
            task = asyncio.create_task(self.desk._keep_shown())
            await asyncio.sleep(seconds)
            task.cancel()
        asyncio.run(run())
        files.wait_saved_to_memory(5)

    def test_a_colour_test_leaves_a_newer_empty_record(self):
        """A crash early in a colour test: the record from before it isn't read as what the bulbs show."""
        d = self.remember(time.time() - 0.5)
        d.lights["ceiling1"].last_sent = Output(True, 40, raw=(1, 2, 3, 4, 5))
        with mock.patch.object(d.colour_test, "running", return_value=True):
            self.keep_for(desk_mod.SHOWN_EVERY * 2.5)
        d._load_state()
        self.assertEqual(d._saved_shown, {})

    def test_a_reconnect_never_brings_the_starts_value_back_as_new(self):
        """Once sent to, a light's value read at the start is dropped: a reconnect's unknown last_sent leaves it out."""
        d = self.remember(time.time() - 0.5, out=WHITE)
        d._load_state()
        d.lights["ceiling1"].last_sent = BLUE
        d.lights["ceiling2"].last_sent = BLUE
        self.keep_for(desk_mod.SHOWN_EVERY * 2.5)
        d.lights["ceiling1"].last_sent = None              # (resend: unknown after a reconnect)
        self.keep_for(desk_mod.SHOWN_EVERY * 2.5)
        d._load_state()
        self.assertEqual(d._saved_shown, {"ceiling2": BLUE})

    def test_a_damaged_time_is_as_if_there_was_none(self):
        d = self.desk
        d.live_path.write_text('{"shown_at": 1' + "0" * 400 + ', "shown": {}}', encoding="utf-8")
        d._load_state()                                    # (no OverflowError: the desk still starts)
        self.assertEqual(d._saved_shown, {})

    def test_a_slow_write_never_holds_up_the_frames(self):
        d = self.desk
        d.lights["ceiling1"].last_sent = BLUE
        gate = __import__("threading").Event()
        real = d._shown_record

        def slow(*a):
            gate.wait(5)
            return real(*a)

        async def run():
            task = asyncio.create_task(d._keep_shown())
            await asyncio.sleep(desk_mod.SHOWN_EVERY * 4.5)
            task.cancel()
        saves = mock.Mock(wraps=files.save_json_to_memory)
        with mock.patch.object(d, "_shown_record", slow), mock.patch.object(desk_mod, "save_json_to_memory", saves):
            asyncio.run(run())                           # (the first write is stuck on the writer's thread)
            gate.set()
            files.wait_saved_to_memory(5)
        self.assertGreaterEqual(saves.call_count, 3)     # the loop went on regardless


class BulbReading(unittest.TestCase):
    def setUp(self):
        self.b = make("mode5")

    def read(self, state, saved=None, live=False):
        return self.b.reading(state, {"live": live}, saved, None).shown

    def state_of(self, out):
        """The JSON state a bulb holding out shows (what its stop posts: hold_body)."""
        return self.b.hold_body(*self.b.frame(out))

    def test_the_held_frame_reads_as_what_was_sent(self):
        self.assertEqual(self.read(self.state_of(WHITE), saved=WHITE), WHITE)

    def test_live_is_unknown_and_off_is_off(self):
        self.assertIsNone(self.read(self.state_of(WHITE), saved=WHITE, live=True))
        self.assertEqual(self.read({"on": False, "bri": 128}), Output(False, 0))

    def test_still_on_the_desks_stream_it_reads_as_what_was_sent(self):
        """After a crash restarted at once the bulb is still on the desk's stream (its live state can't be read on
        this firmware): it shows what it was last sent, if that's known."""
        ours = {"live": True, "lip": "192.0.2.1", "ours": "192.0.2.1"}
        state = self.state_of(WHITE)
        self.assertEqual(self.b.reading(state, ours, WHITE, None).shown, WHITE)
        self.assertIsNone(self.b.reading(state, ours, None, None).shown)
        self.assertIsNone(self.b.reading(state, ours, Output(True, 40, raw=(1, 2, 3, 4, 5)), None).shown)
        other = {**ours, "lip": "192.0.2.9"}
        self.assertIsNone(self.b.reading(state, other, WHITE, None).shown)
        self.assertIsNone(self.b.reading({"on": False}, ours, WHITE, None).shown)     # streamed off: not WHITE
        self.assertEqual(self.b.reading({"on": False}, ours, Output(False, 0), None).shown, Output(False, 0))

    def test_anything_else_is_worked_out_from_its_leds(self):
        fallback = {"on": True, "bri": 128, **self.b.state_body(True)}        # the warm white fallback
        out = self.read(fallback)
        self.assertTrue(out.on)
        self.assertIsNotNone(out.kelvin)
        self.assertIsNone(out.rgb)
        colour = self.read(self.state_of(BLUE), saved=WHITE)                # not what was saved: worked out
        self.assertIsNotNone(colour.rgb)
        self.assertGreater(colour.rgb[2], max(colour.rgb[:2]))


class BarReading(unittest.TestCase):
    def setUp(self):
        self.d = bar()
        self.frame = np.zeros((self.d.cfg.get("pixels", 1) or 1, 3))

    def test_still_on_the_desks_stream_it_shows_what_was_saved(self):
        r = self.d.reading({}, {"live": True, "lip": "192.0.2.1", "ours": "192.0.2.1"}, BLUE, self.frame)
        self.assertEqual(r.shown, BLUE)
        self.assertIs(r.frame, self.frame)

    def test_another_stream_is_unknown(self):
        r = self.d.reading({}, {"live": True, "lip": "192.0.2.9", "ours": "192.0.2.1"}, BLUE, self.frame)
        self.assertIsNone(r.shown)

    def test_otherwise_its_first_segments_colour(self):
        r = self.d.reading({"on": True, "bri": 51, "seg": [{"col": [[255, 0, 0]]}]}, {"live": False}, None, None)
        self.assertEqual(r.shown.rgb, (255.0, 0.0, 0.0))
        self.assertAlmostEqual(r.shown.exact, 20.0)
        self.assertIsNone(r.frame)


class HoldTillAnswered(unittest.TestCase):
    """The stop's hold post may wait behind a request in flight or be slow: the last frame keeps going till it's
    answered (or given up on), so the bulb never drops to its warm fallback in between."""

    def setUp(self):
        for p in (mock.patch.object(drivers, "http", self.slow_http), mock.patch.object(drivers, "record_bulb")):
            p.start()
            self.addCleanup(p.stop)
        self.posts = []

    async def slow_http(self, fn, *args):
        if fn is direct:
            return await fn(*args)
        await asyncio.sleep(0.6)
        return fn(*args)

    def stop(self, b, *outputs, fails=False):
        sent = []
        real_send = b._send
        b._send = lambda slots, record: (sent.append((time.monotonic(), bytes(slots))), real_send(slots, record))

        def post(path, body=None):
            self.posts.append((time.monotonic(), body))
            if fails:
                raise OSError("no route")
            return {}
        b._json = post
        b.keep_alive = 0                                  # (every offer goes on the wire)
        with mock.patch.object(b, "_run"):
            for out in outputs:
                b.apply(out)
        before = len(sent)
        asyncio.run(b.stop())
        return sent[before:]

    def check_kept_going(self, sent, posted_at):
        self.assertGreaterEqual(len(sent), 2, sent)                    # more than one offer through a 0.6 s post
        self.assertEqual({s for _, s in sent}, {sent[0][1]})           # all the last frame
        self.assertLessEqual(sent[-1][0], posted_at)                   # nothing once the post has gone

    def test_a_slow_post_lands_on_the_frame(self):
        sent = self.stop(heard(make("mode5")), WHITE)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0][1], WledE131SunBulb.hold_body(*make("mode5").frame(WHITE)))
        self.check_kept_going(sent, self.posts[0][0])

    def test_a_post_that_fails_late_still_had_the_frame_till_then(self):
        with self.assertLogs("lightdesk", "WARNING"):
            sent = self.stop(heard(make("mode5")), WHITE, fails=True)
        self.check_kept_going(sent, self.posts[0][0])

    def test_a_colour_tests_frame_is_never_held(self):
        sent = self.stop(heard(make("mode5")), WHITE, Output(True, 50, raw=(255, 0, 0, 0, 0)))
        self.assertEqual(self.posts, [])
        self.assertEqual(sent, [])

    def test_the_hold_is_solid_on_each_segments_own_leds(self):
        body = WledE131SunBulb.hold_body(200, (10, 20, 30, 40, 50))
        for seg, boot in zip(body["seg"], WledE131SunBulb.BOOT["seg"]):
            self.assertEqual((seg["fx"], seg["start"], seg["stop"]), (0, boot["start"], boot["stop"]))


if __name__ == "__main__":
    unittest.main()
