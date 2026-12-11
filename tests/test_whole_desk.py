"""The whole desk, mode by mode, on a copy of the project's light settings: no lights contacted, nothing heard.
This began as the first check written, one long script (desk_tests.py). Each check is now a test of its own, on a desk
of its own, and test_a_whole_evening_in_order keeps what the script's running order proved.

Run: .venv/Scripts/python.exe -m unittest tests.test_whole_desk
"""
import json
import time
import tempfile
import unittest

from lightdesk import desk as desk_mod
from lightdesk.audio import Features
from lightdesk.colour import rgb_many, to_oklab
from lightdesk.files import wait_saved
from lightdesk.scenes import THEATRE_DEFAULTS
from tests.helpers import DeskCase, hear, real_desk, close_sockets

OLD_SAVE = {"master": 80, "run": True, "music_vibe": "groove"}    # as saved before the rebuild
CALM = {"dials": {"contrast": 0.2, "pulse": 0.1, "motion": 0.0, "colour": 0.2, "darkness": 0.0},
        "bar": ["field", "shimmer"], "room": [], "colours": 1}
FRIDAY = {"dials": {"pulse": 0.9}, "colours": 4}


def music(t, loud=0.6):
    beat = (t % 0.5) < 0.05
    return Features(active=True, t=t, source="line in", silent=False, bass=0.3 + 0.6 * beat, mids=0.4, highs=0.3,
                    energy=loud, phrase=loud, section=loud, perc=0.5, harm=0.6, perc_share=0.4, lead=0.2,
                    bpm=120, beat_confidence=0.8, key="A minor", key_confidence=0.7, beat_anchor=0.0, beat_period=0.5,
                    kick_t=t - t % 0.5, kick=0.9)                  # (the listener's kick on each beat)


class WholeDesk(DeskCase):
    def setUp(self):
        super().setUp()
        self.desk.master = 100      # these measure light, whatever the master was left at
        self.ids = list(self.desk.lights)

    def past_fade(self):
        self.skip_glide()
        return {i: self.desk.boss.effect_output(self.desk.lights[i]) for i in self.ids}

    def room_off(self, outs):
        """Everything but the bias light and the hallway's walking light is off."""
        return not any(outs[i].on for i in self.ids if i != "bar" and not i.startswith("hall"))


class OldSave(WholeDesk):
    """A save from before the rebuild still loads."""

    def setUp(self):
        super().setUp()
        self.assertTrue(wait_saved(5))       # (the desk's own saves land first)
        self.desk.state_path.write_text(json.dumps(OLD_SAVE), encoding="utf-8")
        self.resume = self.desk._load_state()

    def test_old_saved_state_comes_across(self):
        self.assertIn(self.resume, ("living", "theatre", "music"))

    def test_music_settings_are_migrated(self):
        m = self.desk.mode_settings["music"]
        self.assertTrue(m["vibe"] == "auto" or m["vibe"] in desk_mod.VIBES, m)
        self.assertIn(m["lean"], desk_mod.VIBES)
        self.assertTrue(self.desk.palettes.get(m["palette"]), m)


class Living(WholeDesk):
    def test_daylight_uses_true_whites(self):
        self.desk.tune_mode("living", palette="whites")
        self.desk.set_mode("living")
        outs = self.past_fade()
        self.assertTrue(all(o.kelvin for o in outs.values() if o.on), outs["sconceL"])

    def in_a_palette(self):
        self.desk.tune_mode("living", palette="whites")
        self.desk.set_mode("living")
        self.past_fade()
        self.desk.tune_mode("living", palette="monets-water")
        return self.past_fade()

    def test_takes_a_palette_live(self):
        outs = self.in_a_palette()
        self.assertIs(self.desk.run.engine.whites, False)
        self.assertIsNotNone(outs["sconceL"].rgb)

    def test_the_bar_shimmers_at_equal_lightness(self):
        self.in_a_palette()
        frame = self.desk.boss.frame(self.desk.lights["bar"], time.monotonic())[1]
        self.assertTrue(frame is not None and len(frame))
        frame = rgb_many(frame)                                      # (desk colour, as the bar's RGB)
        lightness = [to_oklab(px)[0] for px in frame if max(px) > 1]
        self.assertLess(max(lightness) - min(lightness), 0.08)


class DayCurve(WholeDesk):
    def setUp(self):
        super().setUp()
        d = self.desk
        d.tune_mode("living", palette="monets-water")
        d.set_mode("living")
        d.set_day(day=0.5)
        self.eng = d.run.engine

    def test_daytime_brightness(self):
        self.eng.hour_fn = lambda: 13.0
        self.assertEqual(self.eng.home_base("sconceL")[0], round(50 * 0.8))

    def test_late_night_and_evening_warmth(self):
        self.eng.hour_fn = lambda: 23.0
        was = self.eng.home_base("sconceL")
        self.desk.set_day(warmth=1.0, night=0.3)
        now = self.eng.home_base("sconceL")
        self.assertGreater(now[0], was[0])
        self.assertLess(now[1], was[1])

    def test_ceilings_can_stay_up_at_night(self):
        d = self.desk
        self.eng.hour_fn = lambda: 23.0
        d.set_day(warmth=1.0, night=0.3)
        ceilings = [i for i, m in d._mounts().items() if m == "ceiling" and i in d.run_lights]
        self.assertTrue(ceilings)      # (the script skipped this check if there were none)
        dropped = self.eng.home_base(ceilings[0])[0]
        d.set_day(overhead=False)
        self.assertGreater(self.eng.home_base(ceilings[0])[0], dropped)


class Theatre(WholeDesk):
    def setUp(self):
        super().setUp()
        self.at_hour(13)                    # daylight: after sunset the bias light is firelit (tests/test_firelight.py)
        self.desk.tune_mode("theatre", palette="whites")
        self.desk.set_mode("theatre", "movie")

    def test_movie_is_the_bias_light_only_d65_at_10_percent(self):
        outs = self.past_fade()
        self.assertEqual(outs["bar"].kelvin, 6500)
        bias = THEATRE_DEFAULTS["bias"]                       # 10% of the light, as the master gives it (master 100 here)
        self.assertAlmostEqual(outs["bar"].exact, bias * 100 * self.desk.master / 100, places=6, msg=outs["bar"])
        self.assertTrue(self.room_off(outs))

    def test_the_hallway_keeps_a_walking_light(self):
        outs = self.past_fade()
        self.assertTrue(all(outs[i].on for i in self.ids if i.startswith("hall")))

    def test_the_scene_changes_without_a_restart(self):
        eng = self.desk.run.engine
        self.desk.tune_mode("theatre", scene="casual")
        self.assertIs(self.desk.run.engine, eng)
        self.assertEqual(eng.scene, "casual")

    def test_the_bias_light_level(self):
        self.desk.set_theatre_levels(bias=0.2)
        outs = self.past_fade()
        self.assertAlmostEqual(outs["bar"].exact, 0.2 * 100 * self.desk.master / 100, places=6, msg=outs["bar"])

    def test_casual_lamps_off(self):
        self.desk.set_theatre_levels(casual=0.0)
        self.desk.tune_mode("theatre", scene="casual")
        self.assertTrue(self.room_off(self.past_fade()))


class AFilm(unittest.TestCase):
    """A film in Theatre: talk (no beat), then a musical scene, then talk again. Once through, for all these tests."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        desk = real_desk(cls.addClassCleanup, folder.name)
        desk.master = 100
        desk.tune_mode("theatre", palette="whites")
        desk.set_mode("theatre", "movie")
        desk.tune_mode("theatre", scene="casual")
        eng = desk.run.engine
        cls.film = {"talk": [], "music": [], "after": []}
        t = 0.0
        for phase, secs, beat_conf in (("talk", 30, 0.05), ("music", 40, 0.85), ("after", 30, 0.05)):
            end = t + secs
            while t < end:
                f = music(t, 0.7)
                f.beat_confidence = beat_conf
                if beat_conf < 0.2:
                    f.key_confidence, f.harm = 0.15, 0.3
                hear(eng, t, f)
                cls.film[phase].append((eng.theatre_music, eng.output("sconceL", t, 0.1)[1],
                                        eng.output("bar", t, 0.1)[1]))
                t += 0.02

    def how_musical(self, phase):
        return max(x[0] for x in self.film[phase][-200:])

    def swing(self, phase):
        levels = [x[1] for x in self.film[phase][-1000:]]
        return max(levels) - min(levels)

    def test_dialogue_stays_calm(self):
        self.assertLess(self.how_musical("talk"), 0.05)

    def test_a_musical_scene_is_recognised(self):
        self.assertGreater(self.how_musical("music"), 0.5)

    def test_and_it_eases_back_after(self):
        self.assertLess(self.how_musical("after"), 0.15)

    def test_the_bias_light_never_moves(self):
        bias = {round(x[2], 3) for phase in self.film.values() for x in phase}
        self.assertEqual(len(bias), 1, bias)

    def test_the_room_moves_more_in_the_musical_scene(self):
        self.assertGreater(self.swing("music"), self.swing("talk") + 1)


class Music(WholeDesk):
    def setUp(self):
        super().setUp()
        self.desk.set_mode("music")
        self.eng = self.desk.run.engine

    def test_runs(self):
        self.assertEqual(self.desk.mode, "music")
        self.assertEqual(self.eng.mode, "music")
        self.assertTrue(self.eng.flow.pool)

    def test_vibe_and_excitement_change_live(self):
        self.desk.tune_mode("music", vibe="hype", excitement=0.8)
        self.assertEqual(self.eng.vibe, "hype")
        self.assertEqual(self.eng.excitement, 0.8)

    def test_auto_lean_range_and_flow(self):
        self.desk.tune_mode("music", vibe="auto", lean="chill", freedom=0.4, flow=False)
        self.assertEqual(self.eng.vibe, "auto")
        self.assertEqual(self.eng.auto.base, "chill")
        self.assertEqual(self.eng.auto.freedom, 0.4)
        self.assertFalse(self.eng.flow_on)

    def test_now_playing_has_the_bar_pattern(self):
        for k in range(400):
            self.eng.update(k * 0.02, music(k * 0.02))
            for i in self.ids:
                self.desk.boss.effect_output(self.desk.lights[i])
            self.desk.boss.frame(self.desk.lights["bar"], time.monotonic())
        self.assertIn("bar", self.eng.now_playing())


class Palettes(WholeDesk):
    def setUp(self):
        super().setUp()
        self.pid = self.desk.save_palette("Test glow", ["Apricot", "Aqua", "Not a colour"])

    def test_your_own_palette_is_saved(self):
        self.assertEqual(self.desk.palettes.get(self.pid)["colours"], ["Apricot", "Aqua"])

    def test_and_usable(self):
        self.desk.tune_mode("music", palette=self.pid)
        self.assertEqual(self.desk.mode_settings["music"]["palette"], self.pid)

    def test_deleting_it_falls_back(self):
        self.desk.tune_mode("music", palette=self.pid)
        self.desk.delete_palette(self.pid)
        self.assertEqual(self.desk.mode_settings["music"]["palette"], "velvet-bloom")


class ByHandAndSaving(WholeDesk):
    def setUp(self):
        super().setUp()
        self.desk.set_mode("music")

    def test_a_light_set_by_hand_is_listed(self):
        self.desk.set(["island"], brightness=40, kelvin=3000)
        self.assertIn("island", self.desk.snapshot()["mode"]["held"])

    def test_stop_leaves_the_modes(self):
        self.desk.stop_show()
        self.assertIsNone(self.desk.mode)
        self.assertIsNone(self.desk.run)

    def test_the_phones_update_is_valid(self):
        self.desk.stop_show()
        snap = self.desk.snapshot()
        json.dumps(snap)
        self.assertIn("palettes", snap)
        self.assertTrue(snap["mode"]["vibes"])

    def test_the_state_saves_the_new_way(self):
        json.dumps(self.desk.debug())
        state = self.desk._state_dict()
        json.dumps(state)
        self.assertEqual(state["mode"], "music")
        self.assertNotIn("run", state)


class ShapingVibes(WholeDesk):
    def setUp(self):
        super().setUp()
        self.desk.set_mode("music")
        self.desk.tune_mode("music", vibe="groove", excitement=0.5)
        self.eng = self.desk.run.engine

    def test_a_vibe_being_shaped_shows_on_the_lights(self):
        self.desk.try_vibe("groove", CALM)
        self.assertLess(self.eng.dials()["pulse"], 0.15)
        self.assertEqual(self.eng._shown(), 1)
        self.assertEqual(self.desk.vibes.dials("groove")["pulse"], 0.6)       # tried, not saved

    def test_its_bar_patterns_are_the_ones_chosen(self):
        self.desk.try_vibe("groove", CALM)
        for k in range(600):
            self.eng.update(50 + k * 0.02, music(50 + k * 0.02))
            for i in self.ids:
                self.desk.boss.effect_output(self.desk.lights[i])
            self.desk.boss.frame(self.desk.lights["bar"], time.monotonic())
        chosen = list(self.eng.pix_name.values())
        self.assertTrue(chosen)
        self.assertTrue(all(p in ("field", "shimmer") for p in chosen), chosen)

    def test_no_room_patterns_the_room_moves_together(self):
        self.desk.try_vibe("groove", CALM)
        rooms = set()
        for section in ("groove", "peak"):
            self.eng.song.section = section
            for k in range(300):
                self.eng.update(50 + k * 0.02, music(50 + k * 0.02))
                rooms.add(self.eng.director.move.room)
        self.assertEqual(rooms, {None})

    def test_leaving_the_page_brings_the_vibe_back(self):
        self.desk.try_vibe("groove", CALM)
        self.desk.try_vibe(None, None)
        self.assertIsNone(self.eng.trying)
        self.assertGreater(self.eng.dials()["pulse"], 0.4)

    def test_the_phone_sees_every_vibe(self):
        vibes = self.desk.snapshot()["vibes"]
        self.assertEqual([v["id"] for v in vibes["list"]][:5], ["ambient", "chill", "groove", "party", "hype"])
        self.assertEqual(len(vibes["barPatterns"]), 12)
        self.assertEqual(len(vibes["roomPatterns"]), 8)

    def save_calm_groove(self):
        self.desk.save_vibe("groove", {**CALM, "dials": {**CALM["dials"], "pulse": 0.3}})

    def test_a_built_in_saves(self):
        self.save_calm_groove()
        self.assertEqual(self.desk.vibes.dials("groove")["pulse"], 0.3)
        self.assertLess(self.eng.dials()["pulse"], 0.35)
        self.assertTrue(next(v for v in self.desk.snapshot()["vibes"]["list"] if v["id"] == "groove")["changed"])

    def test_reset_a_built_in(self):
        self.save_calm_groove()
        self.desk.reset_vibe("groove")
        self.assertEqual(self.desk.vibes.get("groove"), desk_mod.BUILT_IN_VIBES["groove"])

    def save_friday(self):
        return self.desk.save_vibe(None, FRIDAY, name="Friday", start="party")

    def test_save_as_new_yours_next_to_the_others(self):
        mine = self.save_friday()
        self.assertEqual(mine, "my-friday")
        self.assertEqual(self.desk.snapshot()["mode"]["vibes"][mine], "Friday")
        self.assertEqual(self.desk.vibes.get(mine)["from"], "party")
        self.assertEqual(self.desk.vibes.get(mine)["room"], self.desk.vibes.get("party")["room"])

    def test_and_playable(self):
        mine = self.save_friday()
        self.desk.tune_mode("music", vibe=mine)
        self.assertEqual(self.eng.vibe, mine)
        self.assertEqual(self.eng.style_now(), "party")
        self.assertEqual(self.eng.dials()["pulse"], 0.9)
        self.assertIn("Friday", self.eng.describe())

    def test_auto_can_lean_on_yours(self):
        mine = self.save_friday()
        self.desk.tune_mode("music", vibe="auto", lean=mine)
        self.assertEqual(self.eng.auto.base, mine)

    def test_deleting_yours_auto_leans_on_where_it_came_from(self):
        mine = self.save_friday()
        self.desk.tune_mode("music", vibe="auto", lean=mine)
        self.desk.delete_vibe(mine)
        self.assertNotIn(mine, self.desk.vibes)
        self.assertEqual(self.desk.mode_settings["music"]["lean"], "party")

    def test_vibes_day_and_levels_are_remembered_across_a_restart(self):
        d = self.desk
        self.save_calm_groove()
        mine = self.save_friday()
        saved = d._state_dict()
        saved["day"], saved["theatre_levels"] = {**d.day, "night": 0.2}, {**d.theatre_levels, "bright": 0.6}
        self.assertTrue(wait_saved(5))       # (the desk's own saves land before the file is written)
        d.state_path.write_text(json.dumps(saved), encoding="utf-8")
        again = desk_mod.Desk(d.state_path.parent / "lights.json")
        self.addCleanup(close_sockets, again)
        again._load_state()
        self.assertIn(mine, again.vibes)
        self.assertEqual(again.day["night"], 0.2)
        self.assertEqual(again.theatre_levels["bright"], 0.6)
        self.assertEqual(again.vibes.dials("groove")["pulse"], 0.3)


class AllInOrder(WholeDesk):
    def test_a_whole_evening_in_order(self):
        """One desk through every mode, one after another, as the old script went: whatever a mode leaves behind must
        not trip up the next one, and the phone's update must stay valid all the way."""
        d = self.desk

        def still_fine():
            self.past_fade() if d.run else None
            json.dumps(d.snapshot())
            json.dumps(d._state_dict())

        self.assertTrue(wait_saved(5))       # (the desk's own saves land first)
        d.state_path.write_text(json.dumps(OLD_SAVE), encoding="utf-8")
        d._load_state()
        d.master = 100
        for step in (
            lambda: (d.tune_mode("living", palette="whites"), d.set_mode("living")),
            lambda: d.tune_mode("living", palette="monets-water"),
            lambda: (d.tune_mode("theatre", palette="whites"), d.set_mode("theatre", "movie")),
            lambda: d.tune_mode("theatre", scene="casual"),
            lambda: (d.set_mode("music"), d.tune_mode("music", vibe="hype", excitement=0.8)),
            lambda: d.tune_mode("music", vibe="auto", lean="chill", freedom=0.4, flow=False),
            lambda: d.set(["island"], brightness=40, kelvin=3000),
            d.stop_show,
            lambda: d.set_mode("music"),
            lambda: d.try_vibe("groove", CALM),
            lambda: d.try_vibe(None, None),
            lambda: d.set_mode("living"),
            lambda: d.set_day(day=0.5),
            lambda: (d.tune_mode("theatre", scene="movie"), d.set_mode("theatre")),
        ):
            step()
            still_fine()
        self.assertEqual(d.mode, "theatre")
        self.assertEqual(d._state_dict()["mode"], "theatre")


if __name__ == "__main__":
    unittest.main()
