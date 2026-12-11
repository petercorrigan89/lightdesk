"""Bad saved files and phone messages, following moved lights, saving, the listener
and the lamps' hand-over (no lights are contacted, nothing is listened to)."""
import asyncio
import json
import random
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from lightdesk import audio, desk as desk_mod, files
from lightdesk.drivers import WispDriver, WledE131SunBulb, WledStrip
from lightdesk.files import load_json, save_json, wait_saved
from lightdesk.house import Habits
from lightdesk.recording import Capture
from lightdesk.looks import LookStore
from lightdesk.room import Room
from tests.helpers import close_sockets, desk_files



class DeskCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        self.dir = Path(self.tmp.name)
        desk_files(self.dir)
        for target in ("start", "stop"):
            p = mock.patch.object(desk_mod.listener, target)
            p.start()
            self.addCleanup(p.stop)

    def new_desk(self):
        d = desk_mod.Desk(self.dir / "lights.json")
        self.addCleanup(close_sockets, d)
        return d


class BadSavedState(DeskCase):
    def write_state(self, data):
        (self.dir / "state.json").write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")

    def test_bad_light_values_fall_back(self):
        st = desk_mod.light_state({"on": "yes", "brightness": None, "hue": "abc", "sat": float("inf"),
                                   "kelvin": [1], "mode": "disco"})
        self.assertEqual(st, desk_mod.LightState())
        st = desk_mod.light_state({"brightness": 250, "kelvin": "3000", "hue": 400, "mode": "colour"})
        self.assertEqual((st.brightness, st.kelvin, st.hue, st.mode), (100, 3000, 360, "colour"))
        self.assertEqual(desk_mod.light_state("junk"), desk_mod.LightState())

    def test_role_settings_saved_under_the_old_name_still_load_and_save_under_the_new(self):
        d = self.new_desk()
        lid = next(iter(d.lights))
        old = {"leans": {"wall": {"held": 0.4}}, "nudges": {lid: {"voice": 0.5}}, "pins": {lid: "mix"}, "fluidity": 0.3}
        self.write_state({"orchestra": old})
        d._load_state()
        self.assertEqual(d.role_settings, old)
        saved = d._state_dict()
        self.assertEqual(saved["role_settings"], old)
        self.assertNotIn("orchestra", saved)

    def test_bad_role_amounts_are_dropped_not_saved_or_crashing(self):
        d = self.new_desk()
        lid = next(iter(d.lights))
        self.write_state({"role_settings": {"nudges": {lid: {"voice": "x", "kick": 0.5}}, "leans": {"wall": {"held": None}}}})
        d._load_state()
        self.assertEqual(d.role_settings["nudges"], {lid: {"kick": 0.5}})
        self.assertEqual(d.role_settings["leans"], {"wall": {}})
        d.tune_role_settings(nudge={"light": lid, "part": "voice", "amount": float("nan")},
                             lean={"kind": "wall", "part": "held", "amount": "lots"}, fluidity="x")
        self.assertEqual(d.role_settings["nudges"], {lid: {"kick": 0.5}})
        self.assertEqual(d.role_settings["leans"], {"wall": {}})
        self.assertIsNone(d.role_settings["fluidity"])

    def test_bad_values_in_state_json_dont_break_the_phone_or_the_show(self):
        d = self.new_desk()
        lid = next(iter(d.lights))
        self.write_state({"master": "loud", "lights": {lid: {"brightness": None, "hue": "x"}},
                          "orchestra": {"nudges": [], "pins": {lid: 5}, "fluidity": "lots"},
                          "mode_settings": {"music": {"excitement": "high", "flow": 1, "vibe": 3}, "living": []},
                          "mode": "music"})
        self.assertEqual(d._load_state(), "music")
        self.assertEqual(d.master, 100)
        self.assertEqual(d.role_settings["nudges"], {})
        self.assertEqual(d.role_settings["pins"], {})
        self.assertIsNone(d.role_settings["fluidity"])
        self.assertEqual(d.mode_settings["music"]["excitement"], desk_mod.MODE_DEFAULTS["music"]["excitement"])
        self.assertEqual(d.mode_settings["music"]["vibe"], "auto")
        d.set_mode("music")
        json.dumps(d.snapshot())          # the phone's page still gets everything

    def test_master_out_of_range_is_clamped(self):
        d = self.new_desk()
        self.write_state({"master": 250})
        d._load_state()
        self.assertEqual(d.master, 100)

    def test_unreadable_state_is_kept_aside(self):
        d = self.new_desk()
        self.write_state("{not json")
        self.assertIsNone(d._load_state())
        self.assertEqual((self.dir / "state.bad.json").read_text(encoding="utf-8"), "{not json")
        self.write_state([1, 2])
        self.assertIsNone(d._load_state())       # a list, not the settings: a fresh start, not a crash

    def test_unreadable_looks_dont_stop_the_desk(self):
        (self.dir / "looks.json").write_text("{oops", encoding="utf-8")
        self.assertEqual(self.new_desk().store.looks, [])
        self.assertTrue((self.dir / "looks.bad.json").exists())
        (self.dir / "looks.json").write_text(json.dumps({"looks": [
            {"id": "a", "name": "Good", "fade": 2, "lights": {}}, {"name": "no id"}, "junk",
            {"id": "b", "name": "Bad fade", "fade": "slow", "lights": []}]}), encoding="utf-8")
        looks = LookStore(self.dir / "looks.json").looks
        self.assertEqual([(l.id, l.fade, l.lights) for l in looks], [("a", 2.0, {}), ("b", 3.0, {})])

    def test_room_with_bad_entries(self):
        (self.dir / "room.json").write_text(json.dumps({"lights": {"bar": "here"}, "items": "none"}), encoding="utf-8")
        room = Room(self.dir / "room.json", ["bar"])
        self.assertEqual(room.data["items"], [])
        self.assertIn("x", room.data["lights"]["bar"])


class BadPhoneMessages(DeskCase):
    def test_a_bad_value_changes_nothing(self):
        d = self.new_desk()
        lid = next(iter(d.lights))
        before = desk_mod.LightState(**vars(d.lights[lid].state))
        with self.assertRaises(ValueError):
            d.set([lid], brightness=40, kelvin="warm")
        with self.assertRaises(ValueError):
            d.set([lid], hue=float("nan"))
        self.assertEqual(d.lights[lid].state, before)

    def test_numbers_as_text_still_work(self):
        d = self.new_desk()
        lid = next(iter(d.lights))
        d.set([lid], brightness="40.4", kelvin="3000")
        self.assertEqual((d.lights[lid].state.brightness, d.lights[lid].state.kelvin), (40, 3000))


class FollowingLights(DeskCase):
    def scan(self, d, wled=None):
        d._wled_search_at = 0.0                   # (the sweep is rate-limited; each test scan may run it)
        for l in d.lights.values():               # (and only for lights gone a while: these went a minute ago)
            if not l.driver.online:
                l.driver.lost_at -= d.WLED_SEARCH_AFTER
        with mock.patch.object(desk_mod, "find_wled", return_value=wled or {}),                 mock.patch.object(desk_mod, "find_wled_nearby", return_value={}):   # (not this machine's table)
            asyncio.run(d._relocate())

    def bulb(self, d):
        return next(l for l in d.lights.values() if isinstance(l.driver, WledE131SunBulb))

    def test_moved_light_is_remembered_without_touching_lights_json(self):
        d = self.new_desk()
        lights_json = (self.dir / "lights.json").read_text(encoding="utf-8")
        g = self.bulb(d)
        g.driver.online = False                    # it stopped answering at its old address
        self.scan(d, {desk_mod.norm_mac(g.driver.cfg["mac"]): "192.168.1.250"})
        self.assertEqual(g.driver.ip, "192.168.1.250")
        self.assertTrue(wait_saved(5))       # (the save has reached the file)
        self.assertEqual((self.dir / "lights.json").read_text(encoding="utf-8"), lights_json)
        self.assertEqual(json.loads((self.dir / "addresses.json").read_text())[g.id], "192.168.1.250")
        self.assertEqual(self.new_desk().lights[g.id].driver.ip, "192.168.1.250")   # and after a restart

    def test_a_missing_light_is_listed_and_looked_for(self):
        d = self.new_desk()
        g = self.bulb(d)
        self.assertEqual(d._missing(), [])
        g.driver.online = False
        self.assertEqual(d._missing(), [g])
        self.scan(d)                                         # not found: stays where it was
        self.assertEqual(g.driver.ip, g.driver.cfg["ip"])
        g.driver.online = True                               # (its own check sees it answering again)
        self.assertEqual(d._missing(), [])

    def test_sooner_while_missing(self):
        d = self.new_desk()
        waits = []

        async def run():
            async def fake_wait_for(aw, timeout):
                aw.close()
                waits.append(timeout)
                if len(waits) >= 2:
                    raise asyncio.CancelledError
                raise asyncio.TimeoutError

            async def relocate(at_start=False):
                next(l for l in d.lights.values() if isinstance(l.driver, WledE131SunBulb)).driver.online = False

            with mock.patch.object(desk_mod.asyncio, "wait_for", fake_wait_for), \
                    mock.patch.object(d, "_relocate", relocate):
                try:
                    await d._keep_finding()
                except asyncio.CancelledError:
                    pass
        asyncio.run(run())
        self.assertEqual(waits, [d.RELOCATE_SECONDS, d.RELOCATE_SOON])

    def test_light_bar_lost_looks_at_once(self):
        d = self.new_desk()
        bar = next(l for l in d.lights.values() if isinstance(l.driver, WledStrip))
        bar.driver.on_lost()
        self.assertTrue(d._look_now.is_set())

    def test_no_network_doesnt_stop_the_search_or_the_start(self):
        d = self.new_desk()
        self.addCleanup(d._let_go)          # (only its start is tested: never stopped, so its hold on live.py is let go)
        self.bulb(d).driver.online = False
        with mock.patch.object(desk_mod, "find_wled", side_effect=OSError("network unreachable")):
            asyncio.run(d._relocate())

        async def nothing(*a, **k):
            return None

        async def run():
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(d, "_relocate", side_effect=OSError("no network")))
                stack.enter_context(mock.patch.object(d, "_read_initial_states", side_effect=OSError("no network")))
                stack.enter_context(mock.patch.object(d.outputs, "start"))   # (no light is sent anything)
                for name in ("_keep_finding",):
                    stack.enter_context(mock.patch.object(d, name, nothing))
                stack.enter_context(mock.patch.object(d.tv, "run", nothing))
                for l in d.lights.values():
                    stack.enter_context(mock.patch.object(l.driver, "start", nothing))
                await d.start()
                await asyncio.sleep(0)
        asyncio.run(run())


class Saving(DeskCase):
    def test_habits_save_once_when_choices_settle(self):
        h = Habits(self.dir / "habits.json")

        async def drag():
            with mock.patch.object(h, "save", wraps=h.save) as save:
                for v in range(20, 80, 3):
                    h.note("brightness", "music", "evening", v)
                self.assertEqual(save.call_count, 0)
                await asyncio.sleep(1.1)
                self.assertEqual(save.call_count, 1)
        asyncio.run(drag())
        self.assertEqual(Habits(self.dir / "habits.json").records[-1]["value"], 77)

    def test_habits_with_broken_records_load(self):
        (self.dir / "habits.json").write_text(json.dumps({"choices": [{"what": "mode"}, "x",
            {"what": "mode", "ctx": "music", "band": "late", "value": "music", "t": 1.0}]}), encoding="utf-8")
        self.assertEqual(len(Habits(self.dir / "habits.json").records), 1)

    def test_stopping_saves_what_was_waiting(self):
        d = self.new_desk()

        async def run():
            d.house.hearing.situation = "music"
            d.set_mode("living")                    # a choice the house learns (habits.json)
            d.set_master(37)
            self.assertTrue(d._save_pending and d.house.habits._save_pending)
            with ExitStack() as stack:
                for l in d.lights.values():
                    async def nothing():
                        return None
                    stack.enter_context(mock.patch.object(l.driver, "stop", nothing))
                await d.stop()
        asyncio.run(run())
        self.assertEqual(json.loads((self.dir / "state.json").read_text())["master"], 37)
        self.assertTrue((self.dir / "habits.json").exists())

    def test_save_and_load(self):
        p = self.dir / "x.json"
        save_json(p, {"a": 1})
        self.assertTrue(wait_saved(5))
        self.assertEqual(load_json(p, "x"), {"a": 1})
        self.assertFalse(p.with_suffix(".tmp").exists())
        self.assertIsNone(load_json(self.dir / "missing.json", "missing"))

    def held(self, platform, refusals):
        """A save while another program holds the file (Windows says access denied) for this many tries."""
        p = self.dir / "x.json"
        real, tries = files.os.replace, []

        def replace(src, dst):
            if Path(dst) != p:          # (another thread's save isn't counted)
                return real(src, dst)
            tries.append(1)
            if len(tries) <= refusals:
                raise PermissionError(5, "Access is denied")
            real(src, dst)
        with mock.patch.object(files.os, "replace", replace), mock.patch.object(files.sys, "platform", platform):
            save_json(p, {"a": 2})
            self.assertTrue(wait_saved(5))
        return load_json(p, "x"), len(tries)

    def test_a_file_held_for_a_moment_on_windows_is_still_saved(self):
        self.assertEqual(self.held("win32", 3), ({"a": 2}, 4))

    def test_on_linux_a_refusal_is_real(self):
        with self.assertLogs("lightdesk", "WARNING"):
            self.assertEqual(self.held("linux", 1), (None, 1))


class TvWithoutNetwork(unittest.TestCase):
    def test_waits_the_usual_time_before_looking_again(self):
        from lightdesk import tv
        sleeps = []

        async def fake_sleep(s):
            sleeps.append(s)
            raise asyncio.CancelledError

        async def run():
            t = tv.Tv()
            with mock.patch.object(tv, "find", side_effect=OSError("network unreachable")), \
                    mock.patch.object(tv.asyncio, "sleep", fake_sleep):
                try:
                    await t.run()
                except asyncio.CancelledError:
                    pass
        asyncio.run(run())
        self.assertEqual(sleeps, [tv.FIND_SECONDS])


class Capturing(unittest.TestCase):
    def test_a_capture_stops_at_its_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag, out = Path(tmp) / "c.on", Path(tmp) / "c.bin"
            cap = Capture(flag, out, binary=True)
            cap.LIMIT = 1000
            t = 0.0
            self.assertIsNone(cap.open_file(t))
            flag.touch()
            for _ in range(50):
                t += 1.0
                f = cap.open_file(t)
                if f is not None:
                    f.write(b"x" * 300)
            self.assertLessEqual(out.stat().st_size, 1300)
            self.assertTrue(cap.full)
            flag.unlink()
            out.unlink()
            t += 1.0
            cap.open_file(t)
            flag.touch()
            t += 1.0
            self.assertIsNotNone(cap.open_file(t))      # a new flag (and room) records again
            cap.file.close()


class Listening(unittest.TestCase):
    def test_no_second_listener_while_the_first_is_still_stopping(self):
        lis = audio.Listener()
        stuck = mock.Mock()
        stuck.is_alive.return_value = True
        lis._thread = stuck
        lis._stop.set()
        with mock.patch.object(audio.threading, "Thread") as make:
            lis.start()
        make.assert_not_called()
        self.assertFalse(lis._stop.is_set())            # the one still running carries on listening

    def test_extra_inputs_are_optional_with_a_line_input(self):
        def gone():
            raise RuntimeError("no default speaker")
        with ExitStack() as stack:
            self.assertIsNone(audio._optional_recorder(stack, gone, True))
            with self.assertRaises(RuntimeError):
                audio._optional_recorder(stack, gone, False)


class LampHandOver(unittest.TestCase):
    def test_newest_palette_goes_out(self):
        w = WispDriver({})
        w.ser = object()
        w._write([(255, 0, 0)])
        w._write([(0, 0, 255)])
        frame = w._take_pending()
        self.assertIn(b"/straylight", frame)
        self.assertIsNone(w._take_pending())

    def test_hand_over_never_loses_the_last_palette(self):
        w = WispDriver({})
        w.ser = object()
        taken = []
        done = threading.Event()

        def writer_thread():
            while not done.is_set():
                f = w._take_pending()
                if f is not None:
                    taken.append(f)
        t = threading.Thread(target=writer_thread)
        t.start()
        for i in range(2000):
            w._write([(i % 256, 0, 0)])
        done.set()
        t.join()
        last = w._take_pending()                        # the newest went out, or is still waiting to
        self.assertEqual(last if last is not None else taken[-1], palette_frame(w, [(1999 % 256, 0, 0)]))


def palette_frame(w, palette):
    from lightdesk.drivers import osc_message, slip
    return slip(osc_message(w.address, [max(0.0, min(1.0, c / 255)) for rgb in palette for c in rgb]))


if __name__ == "__main__":
    unittest.main()


class CountedInBars(unittest.TestCase):
    """Follow-ups (Peter, 18 Oct): the silence lift and Auto's quick settle count bars, not seconds; the song's
    memory keeps its latest 64 sections."""

    def test_auto_settles_quickly_for_twelve_bars(self):
        from lightdesk.audio import Features
        from lightdesk.engine import AutoVibe, QUICK_BARS
        for bpm, quick_secs in ((120, QUICK_BARS * 2.0), (60, QUICK_BARS * 4.0)):
            auto, t = AutoVibe(), 0.0
            f = Features(active=True, silent=False, song=1, bpm=bpm, beat_period=60 / bpm, beat_confidence=0.8)
            auto.update(t, 0.02, f)
            while t < quick_secs - 1:
                t += 0.1
                auto.update(t, 0.1, f)
            self.assertGreater(auto.quick_bars, 0, bpm)
            t += 2
            auto.update(t, 2, f)
            self.assertEqual(auto.quick_bars, 0, bpm)

    def test_the_silence_lift_waits_ten_bars_of_the_last_tempo(self):
        from lightdesk.audio import Features
        from lightdesk.cues import SILENT_LIFT_BARS
        from lightdesk.engine import Engine
        e = Engine({"a": 0}, {}, {}, None, lambda: 20.0, 0.0)
        d = {"darkness": 0.8}
        cues = e.director.cues

        def blackout(f):
            cues.blackout(0.0, 0.1, f, d, e.song, e.music_now, e.cue_geometry())
        blackout(Features(active=True, silent=False, energy=0.5, beat_period=1.0, beat_confidence=0.8))
        e.song.section = "silence"
        quiet = Features(active=True, silent=True)
        t = 0.0
        while t < SILENT_LIFT_BARS * 4.0 - 2:            # 60 bpm: ten bars is 40 s (it was always 20 s)
            blackout(quiet)
            t += 0.1
        self.assertLess(cues.black, 0.05)
        for _ in range(200):
            blackout(quiet)
        self.assertGreater(cues.black, 0.9)

    def test_song_memory_keeps_the_latest_sections(self):
        from lightdesk.song import MEMORY_SECTIONS, SongReader
        s = SongReader()
        s.section = "groove"
        for n in range(100):
            s.section_bars, s.print_acc = 0, [0.0] * 12
            rng = random.Random(n)
            chroma = [rng.random() ** 4 for _ in range(12)]                   # all different
            for _ in range(4):
                s._remember({"chroma": chroma, "energy": 0.5 if n % 2 else 0.1})
        self.assertEqual(len(s.memory), MEMORY_SECTIONS)
        ids = [m["id"] for m in s.memory]
        self.assertEqual(len(set(ids)), MEMORY_SECTIONS)
        self.assertIn(s.section_id, ids)                    # its own id, or a remembered one it returns to
