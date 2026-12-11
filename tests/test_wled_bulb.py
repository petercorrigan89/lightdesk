"""WLED bulbs (Athom's RGBW bulbs) and the bar, decided once from lights.json: a WLED light with "pixels" is a
strip (WledStrip, the bar), one without is a bulb (WledE131SunBulb, E1.31 DMX mode 5). What every WLED light
shares: the power-on preset, the keep-alive, coming back, waking and the wall switch, and the desk finding them.
The real desk in a temporary folder, no lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_wled_bulb
"""
import asyncio
import json
import time
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod
from lightdesk import drivers as drv_mod
from lightdesk.drivers import Output, WledE131SunBulb, WledStrip
from lightdesk.files import wait_saved
from tests.helpers import close_sockets, desk_files



def bulb(**cfg) -> WledE131SunBulb:
    sock = mock.Mock(spec=socket.socket)
    return WledE131SunBulb({"id": "b", "name": "Bulb", "ip": "192.168.1.200", **cfg}, sock)


class FakeWled:
    """Answers a bulb's JSON calls like WLED does, keeping what was posted."""

    def __init__(self, presets, cfg_ps):
        self.files = {"presets.json": presets, "json/cfg": {"def": {"ps": cfg_ps, "on": True, "bri": 255}},
                      "json/state": {"on": False, "bri": 200, "seg": [{"fx": 0, "cct": 75, "col": [[0, 0, 0, 255]]}]}}
        self.posts = []

    def urlopen(self, req, timeout):
        path = req.full_url.split("/", 3)[3]
        if req.data is not None:
            self.posts.append((path, json.loads(req.data)))
            body = {"success": True}
        else:
            body = self.files[path]
        answer = mock.MagicMock()
        answer.__enter__.return_value.read.return_value = json.dumps(body).encode()
        return answer


class PowerOn(unittest.TestCase):
    """The wall switch turns a bulb on in soft warm white: the desk saves that as a preset the bulb starts with."""

    @staticmethod
    def step(b, wled):
        """One try of the power-on job against a fake bulb, on a loop of its own."""
        with mock.patch("urllib.request.urlopen", wled.urlopen), mock.patch.object(drv_mod, "HTTP_GAP", 0.0):
            asyncio.run(b._power_on_step())

    def test_sets_up_a_new_bulb_and_the_desk_sends_its_own_state_again(self):
        b, wled = bulb(), FakeWled({"0": {}}, 0)
        with mock.patch.object(b, "_resend") as resend:
            self.step(b, wled)
        (p1, save), (p2, cfg) = wled.posts           # no old state read back from the bulb and put back
        self.assertEqual((p1, save), ("json/state", {"psave": 1, "o": True, **WledE131SunBulb.BOOT}))
        self.assertEqual((p2, cfg), ("json/cfg", {"def": {"ps": 1}}))
        resend.assert_called_once_with()             # the desk's newest, on its loop
        self.assertTrue(b._power_on_ok)
        self.assertEqual([s["col"] for s in WledE131SunBulb.BOOT["seg"]],
                         [[[0, 0, 0]], [[255, 255, 255]], [[0, 0, 0]]])   # the warm white LEDs alone

    def test_came_back_sends_the_desks_state_again(self):
        """The JSON state goes again; its frame goes at the next output tick, as every tick."""
        b = bulb()
        b._state_want = b._state_sent = True
        b.last_frame = (40.0, 0.0, 0.0, 0.0)
        gen = b._state_gen

        async def run():
            b._came_back()
            await b._tasks["state"]

        b._post_state = lambda state: True
        asyncio.run(run())
        self.assertEqual(b._state_gen, gen + 1)
        self.assertEqual(b._state_sent, True)

    def test_after_a_restart_the_preset_is_checked_again(self):
        b = bulb()
        b._post_state = lambda state: True
        b._power_on_ok = True
        b._came_back(restarted=True)                       # restarted: maybe swapped or reset
        self.assertFalse(b._power_on_ok)
        wled = FakeWled({"0": {}}, 0)
        with mock.patch.object(b, "_resend"):
            self.step(b, wled)
        self.assertEqual(len(wled.posts), 2)               # set up again
        self.assertTrue(b._power_on_ok)

    def test_back_after_missed_checks_asks_nothing(self):
        """It didn't restart, so it still has its preset and the desk's state: nothing goes over JSON."""
        b = bulb()
        b._power_on_ok = True
        b._state_want = b._state_sent = True
        with mock.patch.object(b, "_resend") as resend:
            b._came_back(restarted=False)
        resend.assert_not_called()
        self.assertTrue(b._power_on_ok)

    def test_a_setup_that_spans_a_restart_isnt_taken(self):
        """A restart while a power-on try is on its way: that try's settings and its "done" are dropped, so the
        bulb is set up again (the restart could have reset it)."""
        for part in ("_read_settings", "_save_power_on_preset", "_start_with_power_on_preset"):
            b = bulb()
            wled = FakeWled({"0": {}, "1": json.loads(json.dumps(WledE131SunBulb.BOOT))}, 1)
            real = getattr(b, part)

            def set_up(*args, real=real, b=b):
                b._power_gen += 1                    # restarted meanwhile
                return real(*args)

            with mock.patch.object(b, part, set_up), mock.patch.object(b, "_on_settings") as took, \
                    mock.patch.object(b, "_resend"):
                self.step(b, wled)
            if part == "_read_settings":
                took.assert_not_called()
            self.assertFalse(b._power_on_ok, part)

    def test_a_try_that_fails_after_the_save_goes_on_from_there(self):
        """The save went through but making it the boot preset didn't: the desk's state went again at once, the
        settings were taken, and the next try only does what's left (item 3/4 of the 24 Nov re-audit)."""
        b, wled = bulb(), FakeWled({"0": {}}, 0)
        real = wled.urlopen

        def urlopen(req, timeout):
            if req.data is not None and req.full_url.endswith("json/cfg") and not getattr(urlopen, "ok", False):
                raise OSError("timed out")
            return real(req, timeout)

        wled.urlopen = urlopen
        with mock.patch.object(b, "_resend") as resend, mock.patch.object(b, "_on_settings") as took, \
                self.assertLogs(drv_mod.log, "WARNING"):
            self.step(b, wled)
        self.assertEqual([p for p, _ in wled.posts], ["json/state"])     # saved; the boot preset failed
        resend.assert_called_once_with()                                 # shown, so the desk's state went again
        took.assert_called_once()                                        # its settings taken already
        self.assertFalse(b._power_on_ok)
        wled.files["presets.json"]["1"] = json.loads(json.dumps(WledE131SunBulb.BOOT))   # (what the save left)
        urlopen.ok = True
        with mock.patch.object(b, "_resend") as resend, mock.patch.object(b, "_on_settings") as took:
            self.step(b, wled)
        self.assertEqual(wled.posts[1:], [("json/cfg", {"def": {"ps": 1}})])     # only what was left
        resend.assert_not_called()
        took.assert_not_called()                                         # once per start
        self.assertTrue(b._power_on_ok)

    def test_a_save_that_doesnt_answer_still_sends_the_desks_state_again(self):
        """A save that times out may still have gone through and shown the preset: the desk's state goes again."""
        b, wled = bulb(), FakeWled({"0": {}}, 0)
        real = wled.urlopen

        def urlopen(req, timeout):
            if req.data is not None and req.full_url.endswith("json/state"):
                raise OSError("timed out")
            return real(req, timeout)

        wled.urlopen = urlopen
        with mock.patch.object(b, "_resend") as resend, self.assertLogs(drv_mod.log, "WARNING"):
            self.step(b, wled)
        resend.assert_called_once_with()
        self.assertFalse(b._power_on_ok)

    def test_its_settings_are_taken_even_when_its_presets_cant_be_read(self):
        b, wled = bulb(), FakeWled({"0": {}}, 0)
        real = wled.urlopen

        def urlopen(req, timeout):
            if req.full_url.endswith("presets.json"):
                raise OSError("timed out")
            return real(req, timeout)

        wled.urlopen = urlopen
        with mock.patch.object(b, "_on_settings") as took, mock.patch.object(b, "_resend") as resend, \
                self.assertLogs(drv_mod.log, "WARNING"):
            self.step(b, wled)
        took.assert_called_once_with(wled.files["json/cfg"])
        resend.assert_not_called()                                       # nothing was sent
        self.assertEqual(wled.posts, [])
        self.assertFalse(b._power_on_ok)

    def test_a_restart_reads_its_settings_again(self):
        b, wled = bulb(), FakeWled({"0": {}, "1": json.loads(json.dumps(WledE131SunBulb.BOOT))}, 1)
        with mock.patch.object(b, "_on_settings") as took:
            self.step(b, wled)
            b._post_state = lambda state: True
            with mock.patch.object(b, "_resend"):
                b._came_back(restarted=True)
            self.step(b, wled)
        self.assertEqual(took.call_count, 2)

    def test_a_bulb_already_set_up_is_only_read(self):
        b = bulb()
        wled = FakeWled({"0": {}, "1": json.loads(json.dumps(WledE131SunBulb.BOOT))}, 1)
        self.step(b, wled)
        self.assertEqual(wled.posts, [])
        with mock.patch.object(b, "_run") as run:
            b._on_info({"ver": "0.15.0", "leds": {"count": 1, "rgbw": True}})
        run.assert_not_called()                              # set up: the checks start nothing more

    def test_extra_fields_wled_keeps_still_count_as_set_up(self):
        saved = json.loads(json.dumps(WledE131SunBulb.BOOT))
        saved.update(transition=7, mainseg=0)
        saved["seg"][0].update(start=0, stop=1, sx=128, col=[[0, 0, 0], [0, 0, 0], [0, 0, 0]])
        b, wled = bulb(), FakeWled({"0": {}, "1": saved}, 1)
        self.step(b, wled)
        self.assertEqual(wled.posts, [])
        self.assertTrue(b._power_on_ok)

    def test_a_post_in_flight_cant_undo_a_reset(self):
        b = bulb()
        posted = []

        def post(state):
            posted.append(state)
            if len(posted) == 1:
                b._state_gen += 1                   # the bulb was reset while this post was on its way
                b._state_sent = None
            return True

        b._post_state = post

        async def run():
            b._want_state(True)
            await b._tasks["state"]

        asyncio.run(run())
        self.assertEqual(posted, [True, True])
        self.assertEqual(b._state_sent, True)

    def test_not_answering_warns_and_tries_again_after_a_wait(self):
        b = bulb()
        b.online = True
        wled = FakeWled({"0": {}, "1": json.loads(json.dumps(WledE131SunBulb.BOOT))}, 1)
        calls = []

        def urlopen(req, timeout):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise OSError("timed out")
            return wled.urlopen(req, timeout)

        waits = []

        async def sleep(seconds, _real=asyncio.sleep):
            waits.append(seconds)
            await _real(0)

        async def run():
            b._on_info({"ver": "0.15.0", "leds": {"count": 1, "rgbw": True}})
            await b._tasks["power-on"]

        with mock.patch("urllib.request.urlopen", urlopen), mock.patch.object(drv_mod, "HTTP_GAP", 0.0), \
                mock.patch.object(asyncio, "sleep", sleep), self.assertLogs(drv_mod.log, "WARNING"):
            asyncio.run(run())
        self.assertEqual(waits, [WledE131SunBulb.RETRY])              # a wait, never straight back at it
        self.assertTrue(b._power_on_ok)


class OnChange(unittest.TestCase):
    """A frame goes only when it changes, and an unchanged one again after keep_alive (Nov 2026: a constant stream
    dropped Peter's bulbs off the Wi-Fi). The keep-alive stays under the bulb's realtime timeout."""

    def setUp(self):
        self.t = [100.0]
        clock = mock.patch.object(drv_mod.time, "monotonic", lambda: self.t[0])
        clock.start()
        self.addCleanup(clock.stop)
        self.b = bulb()
        for name in ("_want_state",):
            patch = mock.patch.object(self.b, name)
            patch.start()
            self.addCleanup(patch.stop)
        rec = mock.patch.object(drv_mod, "record_bulb")
        rec.start()
        self.addCleanup(rec.stop)

    def sent(self):
        return self.b.sock.sendto.call_count

    def test_an_unchanged_frame_goes_again_only_after_the_keep_alive(self):
        white = Output(on=True, brightness=60, kelvin=3000)
        for _ in range(39):                                    # a second at 40 frames a second
            self.b.apply(white)
            self.t[0] += 0.025
        self.assertEqual(self.sent(), 1)
        self.t[0] = 100.0 + WledE131SunBulb.KEEP_ALIVE
        self.b.apply(white)
        self.assertEqual(self.sent(), 2)

    def test_a_changed_frame_goes_at_once(self):
        self.b.apply(Output(on=True, brightness=100, rgb=(255, 0, 0)))
        self.t[0] += 0.025
        self.b.apply(Output(on=True, brightness=40, rgb=(255, 0, 0)))
        self.assertEqual(self.sent(), 2)

    def test_back_the_next_frame_goes_at_once(self):
        red = Output(on=True, brightness=100, rgb=(255, 0, 0))
        self.b.apply(red)
        self.b.online = False                                          # missed its checks ...
        with mock.patch.object(self.b, "_on_info"), mock.patch.object(self.b, "on_reconnect"), \
                mock.patch.object(self.b, "_came_back"):
            self.b._checked({"uptime": 50}, 0, 100.0, 100.05)         # it was offline: back
        self.t[0] += 0.1
        self.b.apply(red)
        self.assertEqual(self.sent(), 2)

    def test_the_keep_alive_follows_its_realtime_timeout(self):
        self.b._note_timeout({"if": {"live": {"timeout": 25}}})        # the room's bulbs: 2.5 s
        self.assertEqual(self.b.keep_alive, WledE131SunBulb.KEEP_ALIVE)
        with mock.patch.object(drv_mod.log, "warning") as warned:
            self.b._note_timeout({"if": {"live": {"timeout": 15}}})
        self.assertAlmostEqual(self.b.keep_alive, 0.6)                  # two lost in a row still fit
        warned.assert_called_once()
        with mock.patch.object(drv_mod.log, "warning") as warned:
            self.b._note_timeout({"if": {"live": {"timeout": 0}}})
        warned.assert_called_once()
        self.assertEqual(self.b.keep_alive, WledE131SunBulb.KEEP_ALIVE)        # unusable: back to the usual, not the old
        with mock.patch.object(drv_mod.log, "warning"):
            self.b._note_timeout({"if": {"live": {"timeout": 15}}})
        self.b._note_timeout({})                                        # none given: back to the usual too
        self.assertEqual(self.b.keep_alive, WledE131SunBulb.KEEP_ALIVE)


class ComeBack(unittest.TestCase):
    """A light that answers its checks but not a JSON request is asked again after a wait that doubles, never once a
    check, and nothing is asked while it's offline (no storm of requests when the room comes back)."""

    def setUp(self):
        self.b = bulb()
        self.b.online = True
        self.waits = []

        async def sleep(seconds, _real=asyncio.sleep):
            if seconds:
                self.waits.append(seconds)
            await _real(0)

        async def direct(fn, *args):
            return fn(*args)

        for patch in (mock.patch.object(asyncio, "sleep", sleep), mock.patch.object(drv_mod, "http", direct)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_wait_doubles_up_to_a_minute(self):
        tries = []

        def step():
            tries.append(1)
            raise OSError("timed out")

        async def run():
            await self.b._keep_trying(step, lambda: len(tries) >= 8)

        with self.assertLogs(drv_mod.log, "WARNING"):
            asyncio.run(run())
        self.assertEqual(len(tries), 8)
        self.assertEqual(self.waits, [2, 4, 8, 16, 32, 60, 60])

    def test_nothing_is_asked_while_it_is_offline(self):
        tries = []
        self.b.online = False

        async def sleep(seconds, _real=asyncio.sleep):
            if seconds:
                self.waits.append(seconds)
            if len(self.waits) == 3:
                self.b.online = True                             # back after three waits
            await _real(0)

        async def run():
            await self.b._keep_trying(lambda: tries.append(1), lambda: bool(tries))

        with mock.patch.object(asyncio, "sleep", sleep):
            asyncio.run(run())
        self.assertEqual(self.waits, [WledE131SunBulb.RETRY] * 3)
        self.assertEqual(len(tries), 1)

    def test_the_check_itself_asks_nothing_more(self):
        """The power-on setup runs as a job of its own after the check, never inside it."""
        async def set_up():
            self.b._power_on_ok = True

        async def run():
            with mock.patch.object(self.b, "_power_on_step", side_effect=set_up) as setup:
                self.b._checked({"uptime": 50, "leds": {"count": 1, "rgbw": True}}, 0, 100.0, 100.05)
                setup.assert_not_called()
                await self.b._tasks["power-on"]
                setup.assert_called_once()

        asyncio.run(run())
        self.assertTrue(self.b._power_on_ok)


class Wake(unittest.TestCase):
    """A back-off wait ends early when there's something new to send or the light is back, so a new look never
    waits out a minute's back-off; and back with no start time to go by counts as restarted."""

    def setUp(self):
        self.b = bulb()

    def test_a_wake_ends_a_backoff_wait(self):
        async def run():
            nap = asyncio.ensure_future(self.b._pause(60))
            await asyncio.sleep(0)
            self.b._wake()
            return await asyncio.wait_for(nap, 1), await self.b._pause(0)
        self.assertEqual(asyncio.run(run()), (True, False))

    def test_a_new_state_wakes_it_and_the_same_one_does_not(self):
        async def run():
            with mock.patch.object(self.b, "_wake") as woke, mock.patch.object(self.b, "_run"):
                self.b._want_state(True)
                self.b._want_state(True)
                self.b._want_state(False)
            return woke.call_count
        self.assertEqual(asyncio.run(run()), 2)

    def check(self, info):
        self.b.online = False
        with mock.patch.object(self.b, "_wake") as woke, mock.patch.object(self.b, "_came_back") as came, \
                mock.patch.object(self.b, "_on_info"), mock.patch.object(self.b, "on_reconnect"), \
                self.assertLogs(drv_mod.log, "INFO"):
            self.b._checked(info, 0, 100.0, 100.1)
        woke.assert_called_once()
        return came.call_args.args[0]

    def test_back_wakes_it(self):
        self.b._started = (40.0, 41.0)
        self.assertFalse(self.check({"leds": {"count": 1}, "uptime": 60}))    # same start: only back

    def test_back_with_no_uptime_counts_as_restarted(self):
        self.assertTrue(self.check({"leds": {"count": 1}}))


class WokenMidTry(unittest.TestCase):
    """Audit, 24 Nov: something new wanted while a post is failing (or a blip ending) was lost, so the post that
    failed waited out its whole back-off before the new one went. Now a wake at any point sends the newest at once."""

    setUp = ComeBack.setUp

    def test_a_new_state_while_a_post_fails_goes_at_once(self):
        posted = []

        def post(state):
            posted.append(state)
            if len(posted) == 1:
                self.b._want_state(False)                          # a new look, while this post is failing
                return False
            return True

        async def run():
            with mock.patch.object(self.b, "_post_state", side_effect=post):
                self.b._want_state(True)
                await self.b._tasks["state"]

        asyncio.run(run())
        self.assertEqual(posted, [True, False])
        self.assertEqual(self.waits, [])                            # no back-off before the new one
        self.assertEqual(self.b._state_sent, False)

    def test_a_wake_during_any_try_skips_the_wait(self):
        tries = []

        def step():
            tries.append(1)
            if len(tries) == 1:
                self.b._wake()
            raise OSError("timed out")

        async def run():
            await self.b._keep_trying(step, lambda: len(tries) >= 3)

        with self.assertLogs(drv_mod.log, "WARNING"):
            asyncio.run(run())
        self.assertEqual(self.waits, [WledE131SunBulb.RETRY])              # the woken try went at once; then RETRY again

    def test_answering_again_after_a_missed_check_wakes_it(self):
        """A blip (fewer misses than MISSES_LOST): it never counted as lost, but its back-offs start again."""
        with mock.patch.object(self.b, "_wake") as woke, mock.patch.object(self.b, "_on_info"):
            self.b._checked({"uptime": 50}, 0, 100.0, 100.05)       # answered: nothing to wake
            woke.assert_not_called()
            self.b._checked(None, 1, 105.0, 106.0)                   # missed once: still online
            self.assertTrue(self.b.online)
            woke.assert_not_called()
            self.b._checked({"uptime": 60}, 0, 110.0, 110.05)       # answers again
            woke.assert_called_once()
            self.b._checked({"uptime": 65}, 0, 115.0, 115.05)       # and again: no more wakes
        woke.assert_called_once()

    def test_a_blip_ends_a_long_backoff(self):
        tries = []

        def step():
            tries.append(1)
            if len(tries) == 4:
                self.b._checked(None, 1, 105.0, 106.0)               # (the blip, while it waits)
                self.b._checked({"uptime": 60}, 0, 110.0, 110.05)
            if len(tries) < 6:
                raise OSError("timed out")

        async def run():
            with mock.patch.object(self.b, "_on_info"):
                await self.b._keep_trying(step, lambda: len(tries) >= 6)

        with self.assertLogs(drv_mod.log, "WARNING"):
            asyncio.run(run())
        self.assertEqual(self.waits, [2, 4, 8, 2])                  # back to RETRY, not 16


class Nits(unittest.TestCase):
    """The audit's small ones (24 Nov)."""

    def test_resend_sends_the_frame_whole_too(self):
        b = bulb()
        b._wire = b"old"
        with mock.patch.object(b, "_run"), mock.patch.object(b, "_wake") as woke:
            b._resend()
        self.assertIsNone(b._wire)
        woke.assert_called_once()

    def test_a_bad_leds_answer_still_starts_its_jobs(self):
        b = bulb()
        with mock.patch.object(b, "_info_mismatch", side_effect=KeyError("count")),                 mock.patch.object(b, "_run") as run, self.assertLogs(drv_mod.log, "ERROR"):
            b._on_info({"leds": {}})
        self.assertEqual(run.call_args.args[0], "power-on")


class StripTimeout(unittest.TestCase):
    """The bar reads its realtime timeout too (read only), again after a restart, and records only frames that went."""

    def setUp(self):
        self.s = WledStrip({"id": "bar", "name": "Light bar", "ip": "192.0.2.1", "pixels": 3}, mock.Mock())

    def test_its_timeout_is_read_as_a_job_until_it_goes_through(self):
        with mock.patch.object(self.s, "_run") as run:
            self.s._on_info({"leds": {"count": 3}})
        self.assertEqual(run.call_args.args[0], "timeout")
        with mock.patch.object(self.s, "_json", return_value={"if": {"live": {"timeout": 15}}}) as asked, \
                self.assertLogs(drv_mod.log, "WARNING"):
            self.s._read_settings()
        asked.assert_called_once_with("json/cfg")                 # a read: no body, nothing posted
        self.assertAlmostEqual(self.s.keep_alive, 0.6)
        with mock.patch.object(self.s, "_run") as run:
            self.s._on_info({"leds": {"count": 3}})
            run.assert_not_called()
            self.s._came_back(restarted=True)
            self.s._on_info({"leds": {"count": 3}})
        run.assert_called_once()

    def test_it_starts_sending_every_frame_until_its_timeout_is_read(self):
        """Its timeout isn't known yet, so nothing is held back (a keep-alive too long for it would let it drop
        out); once read, and again after a restart until read again."""
        frame = [[10, 20, 30]] * 3
        self.assertEqual(self.s.keep_alive, 0.0)
        with mock.patch.object(self.s, "_record") as recorded:
            self.s._send(frame)
            self.s._send(frame)
        self.assertEqual(recorded.call_count, 2)
        self.s._note_timeout({"if": {"live": {"timeout": 25}}})
        self.assertEqual(self.s.keep_alive, WledStrip.KEEP_ALIVE)
        self.s._came_back(restarted=True)
        self.assertEqual(self.s.keep_alive, 0.0)

    def test_only_frames_that_went_are_recorded(self):
        frame = [[10, 20, 30]] * 3
        self.s.keep_alive = WledStrip.KEEP_ALIVE                    # (its timeout read)
        with mock.patch.object(self.s, "_record") as recorded:
            self.s._send(frame)
            self.s._send(frame)                                     # unchanged, inside the keep-alive: not sent
        recorded.assert_called_once()

    def test_an_unchanged_frame_is_no_stall(self):
        """While recording, a frame held (not sent) still beats the stall watcher: a steady bar isn't a stall."""
        frame = [[10, 20, 30]] * 3
        self.s.keep_alive = WledStrip.KEEP_ALIVE                    # (its timeout read)
        with mock.patch.object(self.s, "_record"):
            self.s._send(frame)
            self.s._capture, self.s._beat = object(), 0.0             # (recording on, last beat long ago)
            self.s._send(frame)                                     # unchanged, inside the keep-alive: not sent
        self.s._capture = None
        self.assertGreater(self.s._beat, 0.0)


class WallSwitch(unittest.TestCase):
    """A bulb switched off and on at the wall rejoins the look, every time (23 Nov: some came back warm and late, and
    the sconces twice never rejoined)."""

    def test_a_restart_between_two_checks_sends_the_look_again(self):
        """Off and on again inside one check's gap never misses a check, but WLED's uptime starts again from 0."""
        b = bulb()
        b.online = True
        with mock.patch.object(b, "_came_back") as back, mock.patch.object(b, "on_reconnect") as rejoin, \
                mock.patch.object(b, "_on_info"):
            b._checked({"uptime": 500}, 0, 1000.0, 1000.05)
            b._checked({"uptime": 510}, 0, 1010.0, 1013.9)     # (a slow answer is no restart)
            b._checked({"uptime": 520}, 0, 1020.0, 1020.05)
            back.assert_not_called()
            b._checked({"uptime": 3}, 0, 1030.0, 1030.05)
        back.assert_called_once()
        rejoin.assert_called_once()
        self.assertTrue(b.online)

    def test_a_restart_soon_after_the_last_is_seen_too(self):
        """Switched on, checked 4 s later, then off and on again: the uptime has grown since that check, but it
        started again all the same."""
        b = bulb()
        b.online = True
        with mock.patch.object(b, "_came_back") as back, mock.patch.object(b, "on_reconnect"), \
                mock.patch.object(b, "_on_info"):
            b._checked({"uptime": 4}, 0, 1000.0, 1000.05)
            b._checked({"uptime": 6}, 0, 1010.0, 1010.05)
        back.assert_called_once()

    def test_a_failing_check_keeps_checking(self):
        """An error handling one check is logged and the checking goes on (once it stopped, the light was never
        found again)."""
        b = bulb()
        b.CHECK_SECONDS = 0
        with mock.patch("urllib.request.urlopen", side_effect=OSError), \
                mock.patch.object(b, "_checked", side_effect=[RuntimeError, None, asyncio.CancelledError]) as checked, \
                mock.patch.object(drv_mod.log, "exception") as logged:
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(b._check_alive())
        self.assertEqual(checked.call_count, 3)
        logged.assert_called_once()

    def test_another_lights_answer_is_a_miss(self):
        """The router can give this address to another WLED light while ours is off: its answer (another MAC) is a
        miss, never this light back; our own MAC, in any spelling, is."""
        def answer(mac):
            body = json.dumps({"ver": "0.15.0", "leds": {"count": 1}, "mac": mac, "uptime": 5}).encode()
            r = mock.MagicMock()
            r.__enter__.return_value.read.return_value = body
            return r
        for mac, found in (("020000006bac", True), ("aabbccddee01", False)):
            b = bulb(mac="02:00:00:00:6B:AC")
            b.CHECK_SECONDS = 0
            with mock.patch("urllib.request.urlopen", return_value=answer(mac)),                     mock.patch.object(b, "_checked", side_effect=[None, asyncio.CancelledError]) as checked:
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(b._check_alive())
            self.assertEqual(checked.call_args_list[0].args[0] is not None, found, mac)


class OnTheDesk(unittest.TestCase):
    """The real desk, with one WLED bulb (no "pixels") given a test address and MAC."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        desk_files(folder)
        cfg = json.loads((folder / "lights.json").read_text())
        lc = next(l for l in cfg["lights"] if l.get("driver") == "wled" and "pixels" not in l)
        lc.update(driver="wled", ip="192.168.1.200", mac="aa:bb:cc:dd:ee:01")
        self.bulb_id = lc["id"]
        (folder / "lights.json").write_text(json.dumps(cfg))
        # (find_wled_nearby reads the machine's own neighbour table: empty here, so a test's answer never depends
        # on the network it runs on; a test that wants a hit patches it again)
        for p in (mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop"),
                  mock.patch.object(desk_mod, "find_wled_nearby", return_value={})):
            p.start()
            self.addCleanup(p.stop)
        self.desk = desk_mod.Desk(folder / "lights.json")
        self.addCleanup(close_sockets, self.desk)
        self.addCleanup(wait_saved, 10.0)
        self.desk.ALERTS_CLONE = folder / "no-alerts"

    def test_one_place_decides_strip_or_bulb(self):
        d = self.desk
        self.assertIsInstance(d.lights[self.bulb_id].driver, WledE131SunBulb)
        self.assertIsInstance(d.lights["bar"].driver, WledStrip)
        self.assertFalse(hasattr(d, "_is_strip"))

    def test_bulb_is_not_a_fine_light(self):
        d = self.desk
        d.set_mode("music")
        fine = [i for i in d.run_lights if isinstance(d.lights[i].driver, WledStrip)]
        self.assertNotIn(self.bulb_id, fine)
        self.assertIn("bar", fine)

    def test_bulb_and_bar_fade_to_black_smoothly(self):
        d = self.desk
        d.set_mode("music")
        deep = d._room_settings(d.run_lights)["deep"]
        self.assertIn(self.bulb_id, deep)
        self.assertIn("bar", deep)

    def test_lost_bulb_and_bar_found_in_one_sweep(self):
        d = self.desk
        bar, bulb_ = d.lights["bar"].driver, d.lights[self.bulb_id].driver
        bar.online = bulb_.online = False
        bar.lost_at = bulb_.lost_at = time.monotonic() - d.WLED_SEARCH_AFTER    # gone a minute: looked for
        found = {"020000000006": "192.168.1.150", "aabbccddee01": "192.168.1.151"}
        with mock.patch.object(desk_mod, "find_wled", return_value=found) as sweep:
            asyncio.run(d._relocate())
        sweep.assert_called_once()
        self.assertEqual(sorted(desk_mod.norm_mac(m) for m in sweep.call_args.args[0]), sorted(found))
        self.assertEqual((bar.ip, bulb_.ip), ("192.168.1.150", "192.168.1.151"))

    def test_a_light_just_switched_off_is_not_swept_for(self):
        """Most lights that stop answering are off at the wall and come back where they were, and a sweep is a
        burst of Wi-Fi traffic next to the show's frames (the bulbs flashed during one, 23 Nov): it waits a minute,
        and skips the addresses of lights answering where they are."""
        d = self.desk
        bulb_ = d.lights[self.bulb_id].driver
        bulb_.online = False
        with mock.patch.object(desk_mod, "find_wled", return_value={}) as sweep:
            asyncio.run(d._relocate())
            sweep.assert_not_called()
            bulb_.lost_at -= d.WLED_SEARCH_AFTER
            asyncio.run(d._relocate())
        sweep.assert_called_once()
        taken = sweep.call_args.args[1]
        self.assertIn(d.lights["bar"].driver.ip, taken)
        self.assertNotIn(bulb_.ip, taken)

    def test_a_light_missing_at_the_start_is_swept_for_at_once(self):
        """The first look (_keep_finding(first=True)) sweeps for a light that didn't answer the start's read straight
        away: it has been gone at least as long as the desk was down. The next look keeps the usual minute's wait."""
        d = self.desk
        bulb_ = d.lights[self.bulb_id].driver
        bulb_.online = False                      # (just marked, as the start's read does)
        found = {desk_mod.norm_mac(str(bulb_.cfg["mac"])): "192.168.1.151"}

        async def first_look_then_stop():
            d._look_now.clear()
            task = asyncio.create_task(d._keep_finding(first=True))
            for _ in range(200):                  # (the sweep runs on a worker thread)
                await asyncio.sleep(0.01)
                if sweep.called and bulb_.ip == "192.168.1.151":
                    break
            task.cancel()

        with mock.patch.object(desk_mod, "find_wled", return_value=found) as sweep, \
                mock.patch.object(d, "_health_check"), mock.patch.object(d, "START_SEARCH_AFTER", 0):
            asyncio.run(first_look_then_stop())
        sweep.assert_called_once()
        self.assertEqual(bulb_.ip, "192.168.1.151")
        bulb_.ip, bulb_.online = "192.168.1.9", True
        bulb_.online = False
        d._wled_search_at = 0.0
        with mock.patch.object(desk_mod, "find_wled", return_value={}) as later:
            asyncio.run(d._relocate())
        later.assert_not_called()

    def test_the_start_sweep_waits_for_the_glide_and_an_empty_one_books_nothing(self):
        """The start's sweep waits START_SEARCH_AFTER (past the restart's glide, never alongside its frames). One that
        finds nothing (after a power cut the network or the bulb may not be up yet) books nothing: the usual one
        still comes a minute after the light went, not WLED_SEARCH_SECONDS later."""
        d = self.desk
        self.assertGreater(d.START_SEARCH_AFTER, desk_mod.EFFECT_FADE_IN)
        bulb_ = d.lights[self.bulb_id].driver
        bulb_.online = False
        for found in ({"return_value": {}}, {"side_effect": OSError("network unreachable")}):
            d._wled_search_at, d._swept = 0.0, set()
            with mock.patch.object(desk_mod, "find_wled", **found) as sweep:
                asyncio.run(d._relocate(at_start=True))
            sweep.assert_called_once()
            self.assertEqual((d._wled_search_at, d._swept), (0.0, set()))
        bulb_.lost_at = time.monotonic() - d.WLED_SEARCH_AFTER
        with mock.patch.object(desk_mod, "find_wled", return_value={}) as later:
            asyncio.run(d._relocate())
        later.assert_called_once()

    def test_sweeps_keep_a_steady_pace_while_a_light_is_missing(self):
        """Each sweep that misses books the next WLED_SEARCH_SECONDS on, never longer (before 7 Dec the wait doubled
        to an hour: a light that moved while the bar was off went unfound for most of it). In between, no sweep;
        found, or nothing missing, books none."""
        d = self.desk
        bulb_ = d.lights[self.bulb_id].driver
        bulb_.online = False
        bulb_.lost_at = time.monotonic() - d.WLED_SEARCH_AFTER
        gaps = []
        with mock.patch.object(desk_mod, "find_wled", return_value={}) as sweep:
            for _ in range(4):
                t = time.monotonic()
                asyncio.run(d._relocate())
                gaps.append(round(d._wled_search_at - t))
                asyncio.run(d._relocate())               # (booked: not again yet)
                d._wled_search_at = 0.0                  # (its time comes)
        self.assertEqual(sweep.call_count, 4)
        self.assertEqual(gaps, [d.WLED_SEARCH_SECONDS] * 4)
        with mock.patch.object(desk_mod, "find_wled",
                               return_value={desk_mod.norm_mac(str(bulb_.cfg["mac"])): "192.168.1.201"}):
            asyncio.run(d._relocate())
        self.assertEqual((d._wled_search_at, d._swept, bulb_.ip), (0.0, set(), "192.168.1.201"))

    def test_a_newly_missing_light_is_swept_for_though_one_is_booked(self):
        """The booked wait is for lights the last sweep already missed: one gone since (another light lost, or this
        one back and gone again) is swept for when its minute is up, not WLED_SEARCH_SECONDS later."""
        d = self.desk
        bar_, bulb_ = d.lights["bar"].driver, d.lights[self.bulb_id].driver
        bulb_.online = False
        bulb_.lost_at = time.monotonic() - d.WLED_SEARCH_AFTER
        with mock.patch.object(desk_mod, "find_wled", return_value={}) as sweep:
            asyncio.run(d._relocate())
            bar_.online = False
            bar_.lost_at = time.monotonic() - d.WLED_SEARCH_AFTER
            asyncio.run(d._relocate())
        self.assertEqual(sweep.call_count, 2)
        self.assertEqual(sorted(sweep.call_args.args[0]),
                         sorted(desk_mod.norm_mac(str(x.cfg["mac"])) for x in (bar_, bulb_)))

    def test_a_proven_move_is_swept_for_without_the_minutes_wait(self):
        """Another light answering at its address is proof it moved (Driver.moved): no point waiting to see whether
        it's only switched off."""
        d = self.desk
        bulb_ = d.lights[self.bulb_id].driver
        bulb_.lose(moved=True)
        with mock.patch.object(desk_mod, "find_wled", return_value={}) as sweep:
            asyncio.run(d._relocate())
        sweep.assert_called_once()

    def test_the_neighbour_table_follows_a_move_in_the_same_look_without_a_sweep(self):
        """Every look asks the addresses the Pi's neighbour table names for the missing lights (a few requests, no
        sweep): a move it shows is followed at once, before the minute is up; the addresses of lights answering
        where they are are never asked."""
        d = self.desk
        bulb_ = d.lights[self.bulb_id].driver
        bulb_.online = False                              # (just gone: no sweep yet)
        mac = desk_mod.norm_mac(str(bulb_.cfg["mac"]))
        with mock.patch.object(desk_mod, "find_wled_nearby", return_value={mac: "192.168.1.202"}) as near, \
                mock.patch.object(desk_mod, "find_wled", return_value={}) as sweep:
            asyncio.run(d._relocate())
        sweep.assert_not_called()
        self.assertEqual(near.call_args.args[0], {mac: "192.168.1.200"})
        self.assertIn(d.lights["bar"].driver.ip, near.call_args.args[1])
        self.assertEqual(bulb_.ip, "192.168.1.202")
        self.assertEqual(d.addresses[self.bulb_id], "192.168.1.202")

    def test_a_lost_light_is_shown_as_being_looked_for(self):
        """The app says "looking for it" (as words: never colour alone) from the light's own "finding"."""
        d = self.desk
        light = d.lights[self.bulb_id]
        self.assertFalse(light.describe()["finding"])
        light.driver.lose()
        self.assertEqual((light.describe()["online"], light.describe()["finding"]), (False, True))
        self.assertTrue(next(x for x in d.health_report()["lights"] if x["id"] == self.bulb_id)["finding"])


if __name__ == "__main__":
    unittest.main()
