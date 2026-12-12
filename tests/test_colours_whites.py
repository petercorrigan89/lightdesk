"""More colours, colours of your own, and the white looks (Candle, Soft white ... Bright). No lights contacted."""
import json
from datetime import timezone
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import desk as desk_mod, fire
from lightdesk.files import wait_saved
from lightdesk.colour import to_oklab
from lightdesk.gels import MORE_COLOURS
from lightdesk.colournames import COLOURS
from lightdesk.palettes import COLOUR_GROUPS, PALETTES, PaletteStore, colour_group, library, short_name
from lightdesk.scenes import FOLDED_LOOKS, WHITE_LOOKS, living_targets, saved_look
from tests.helpers import close_sockets, desk_files, pin_time_zone

ROOT = Path(__file__).resolve().parent.parent
MOUNTS = {"c": "ceiling", "w": "wall", "f": "floor"}


class Library(unittest.TestCase):
    def test_many_more_colours(self):
        self.assertGreaterEqual(len(COLOURS), 220)

    def test_the_old_names_all_still_there(self):
        for p in PALETTES:
            for c in p["colours"]:
                self.assertIn(c, COLOURS, f"{p['name']}: {c}")
        for name in ("Primary Red (L106)", "Candle", "Warm white", "Daylight", "Oxblood", "Deep Purple (L797)"):
            self.assertIn(name, COLOURS)

    def test_every_name_reads_differently(self):
        # The phone shows names without the gel number: no two may read the same.
        shorts = [short_name(n).lower() for n in COLOURS]
        self.assertEqual(len(set(shorts)), len(shorts))

    def test_new_colours_are_each_distinct(self):
        # No new colour sits on top of another one (Oklab distance under 0.012 looks the same on a bulb).
        labs = {n: to_oklab(rgb) for n, rgb in COLOURS.items()}
        for a in MORE_COLOURS:
            for b, lab in labs.items():
                if a != b:
                    self.assertGreaterEqual(math.dist(labs[a], lab), 0.012, f"{a} and {b}")

    def test_families_lightest_first(self):
        lib = library()["colours"]
        self.assertEqual(len(lib), len(COLOURS))
        order = [COLOUR_GROUPS.index(c["group"]) for c in lib]
        self.assertEqual(order, sorted(order))
        for g in COLOUR_GROUPS[1:]:
            ls = [to_oklab(COLOURS[c["name"]])[0] for c in lib if c["group"] == g]
            self.assertGreaterEqual(len(ls), 6, g)                   # every family has a real choice
            self.assertEqual(ls, sorted(ls, reverse=True), g)
        self.assertTrue(all(c["short"] == short_name(c["name"]) for c in lib))

    def test_family_follows_the_name(self):
        # Peter can't tell blue from purple by eye: a colour sits in the family its name says.
        self.assertEqual(colour_group("Congo Blue (L181)", COLOURS["Congo Blue (L181)"]), "Blues")
        self.assertEqual(colour_group("Lavender (L058)", COLOURS["Lavender (L058)"]), "Purples and violets")
        self.assertEqual(colour_group("Rose Purple (L048)", COLOURS["Rose Purple (L048)"]), "Purples and violets")
        self.assertEqual(colour_group("Candle", COLOURS["Candle"]), "Whites")
        self.assertEqual(colour_group("Crimson", COLOURS["Crimson"]), "Reds")               # by hue
        self.assertEqual(colour_group("Grape", COLOURS["Grape"]), "Purples and violets")    # by hue


class ColourContract(unittest.TestCase):
    """The page and the phone name colours and lay out the colour controls from the desk's contract alone."""

    def test_sent_with_the_library(self):
        c = library()["contract"]
        self.assertEqual([w[0] for w in c["whitePresets"]],
                         ["Candle", "Soft white", "Warm white", "Neutral white", "Cool white", "Daylight"])
        self.assertEqual(c["white"], {"min": 2200, "max": 6500, "step": 50, "default": 2700})
        # Each quick button carries its swatch: the colour the desk drives a light with for it.
        self.assertEqual(c["colourPresets"][0], ["Red", 0, 100, "#ff0000"])
        self.assertTrue(all(len(w) == 3 and w[2][0] == "#" for w in c["whitePresets"]))

    def test_the_phones_test_copy_matches(self):
        c = library()["contract"]
        copy = json.loads((ROOT / "app" / "test" / "colour_contract.json").read_text(encoding="utf-8"))
        self.assertEqual(copy, json.loads(json.dumps(c)))


class MyColours(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        self.path = Path(self.dir.name) / "palettes.json"
        self.store = PaletteStore(self.path)

    def test_make_and_use_in_a_palette(self):
        name = self.store.save_colour("Sofa glow", [250, 120, 90])
        self.assertEqual(name, "Sofa glow")
        pid = self.store.add("Mine", ["Sofa glow", "Candle"])
        self.assertEqual(self.store.rgbs(pid), [(250, 120, 90), COLOURS["Candle"]])
        again = PaletteStore(self.path)                               # kept across a restart
        self.assertEqual(again.custom["Sofa glow"], (250, 120, 90))
        self.assertEqual(again.get(pid)["colours"], ["Sofa glow", "Candle"])

    def test_names_never_clash(self):
        self.assertEqual(self.store.save_colour("candle", [1, 2, 3]), "candle 2")    # a library colour
        self.assertEqual(self.store.save_colour("Scarlet", [1, 2, 3]), "Scarlet 2")  # reads like Scarlet (L024)
        self.assertEqual(self.store.save_colour("Mine", [1, 2, 3]), "Mine")
        self.assertEqual(self.store.save_colour("Mine", [4, 5, 6]), "Mine 2")
        self.assertEqual(self.store.save_colour("   ", [4, 5, 6]), "My colour")

    def test_change_and_rename_reach_the_palettes(self):
        self.store.save_colour("Glow", [200, 100, 0])
        self.store.save_colour("Other", [0, 0, 200])
        pid = self.store.add("Mine", ["Glow", "Other"])
        self.assertEqual(self.store.save_colour("Ember glow", [210, 90, 0], old="Glow"), "Ember glow")
        self.assertEqual(self.store.get(pid)["colours"], ["Ember glow", "Other"])
        self.assertEqual(self.store.rgbs(pid)[0], (210, 90, 0))
        self.assertEqual(list(self.store.custom), ["Ember glow", "Other"])            # keeps its place
        self.assertEqual(self.store.save_colour("Ember glow", [1, 1, 1], old="Ember glow"), "Ember glow")

    def test_delete_only_when_unused(self):
        self.store.save_colour("Glow", [200, 100, 0])
        pid = self.store.add("Mine", ["Glow", "Candle"])
        self.assertEqual(self.store.delete_colour("Glow"), ["Mine"])
        self.assertIn("Glow", self.store.custom)
        self.store.delete(pid)
        self.assertEqual(self.store.delete_colour("Glow"), [])
        self.assertNotIn("Glow", self.store.custom)

    def test_bad_values_and_files(self):
        self.assertEqual(self.store.save_colour("X", [1, 2]), "")
        self.assertEqual(self.store.save_colour("X", "red"), "")
        self.assertEqual(self.store.save_colour("X", [300, -5, 12.6]), "X")
        self.assertEqual(self.store.custom["X"], (255, 0, 13))
        self.assertTrue(wait_saved(5))       # (the save has reached the file)
        self.path.write_text(json.dumps({"palettes": [], "colours": [
            {"name": "Good", "rgb": [1, 2, 3]}, {"name": "Candle", "rgb": [1, 2, 3]}, {"name": "Bad", "rgb": [1, 2]},
            {"name": 5, "rgb": [1, 2, 3]}, "junk", {"name": "Big", "rgb": [999, 0, 0]}]}), encoding="utf-8")
        self.assertEqual(PaletteStore(self.path).custom, {"Good": (1, 2, 3)})

    def test_old_palettes_file_still_loads(self):
        self.path.write_text(json.dumps({"palettes": [{"id": "mine-x", "name": "X", "mood": "", "colours": ["Candle"]}]}),
                             encoding="utf-8")
        s = PaletteStore(self.path)
        self.assertEqual(s.custom, {})
        self.assertEqual(s.get("mine-x")["colours"], ["Candle"])


class WhiteLooks(unittest.TestCase):
    def test_a_white_holds_its_kelvin_and_follows_the_day(self):
        for hour in (3, 10, 13, 19, 22):
            day = living_targets(MOUNTS, hour)
            soft = living_targets(MOUNTS, hour, look="white-soft")
            warm = living_targets(MOUNTS, hour, look="white-warm")
            for lid in MOUNTS:
                self.assertEqual(soft[lid].kelvin, 2500)
                self.assertEqual(warm[lid].kelvin, 2700)
                self.assertLessEqual(soft[lid].brightness, day[lid].brightness + 1)
                self.assertAlmostEqual(warm[lid].brightness, day[lid].brightness, delta=1)

    def test_candle_is_low_and_warm(self):
        t = living_targets(MOUNTS, 13, look="white-candle")
        day = living_targets(MOUNTS, 13)
        self.assertEqual(t["w"].kelvin, 2200)
        self.assertLess(t["w"].brightness, 0.6 * day["w"].brightness + 1)

    def test_bright_is_up_all_day_and_night(self):
        night = living_targets(MOUNTS, 23, look="white-bright")
        noon = living_targets(MOUNTS, 12)
        self.assertEqual(night["c"].brightness, noon["c"].brightness)   # the ceilings stay up
        self.assertEqual(night["w"].kelvin, 4500)

    def test_through_the_day_is_folded_into_follows_the_sun(self):
        """Peter, 11 Dec 2026: one white that moves with the day, Follows the sun; an old pick of Through the day is it."""
        self.assertNotIn("whites", WHITE_LOOKS)
        self.assertEqual(FOLDED_LOOKS, {"whites": "white-sun"})
        self.assertEqual(saved_look("whites"), "white-sun")
        self.assertEqual(saved_look("white-candle"), "white-candle")

    def test_every_look_has_a_name_kelvin_and_feel(self):
        for pid, w in WHITE_LOOKS.items():
            self.assertTrue(w["about"], pid)
            if pid not in ("white-sun", "white-fire"):
                self.assertTrue(w["name"] and 2200 <= w["kelvin"] <= 6500, pid)


class OnTheDesk(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)
        self.path = Path(self.dir.name)
        desk_files(self.path)
        for p in (mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop")):
            p.start()
            self.addCleanup(p.stop)
        self.desk = self.fresh()

    def fresh(self):
        d = desk_mod.Desk(self.path / "lights.json")
        self.addCleanup(close_sockets, d)
        return d

    def test_swatches_are_what_the_light_is_sent(self):
        """Every swatch the page and phone show is exactly the colour the desk drives the light with (Peter rejected
        swatches up to a level off): the light's own swatches at every white and across hues and saturations, and
        the quick buttons'."""
        d = self.desk
        light = next(iter(d.lights.values()))
        lid = light.id

        def check(**kw):
            d.set([lid], on=True, brightness=100, **kw)
            info, sent = light.describe(), desk_mod.shown_swatch(d.boss.target(light))
            self.assertEqual(info["swatch"], sent, kw)
            self.assertEqual(info["colourSwatch" if "hue" in kw else "whiteSwatch"], sent, kw)
            return sent

        lo, hi = desk_mod.WHITE_KELVIN_RANGE
        for k in list(range(lo, hi + 1, 50)) + list(range(lo, hi + 1, 43)):   # every slider step and the phone's dial
            check(kelvin=k)
        for h in range(0, 360, 3):
            for s in (0, 7, 20, 35, 50, 65, 80, 95, 100):
                check(hue=h, sat=s)
        c = library()["contract"]
        for name, h, s, hex_ in c["colourPresets"]:
            self.assertEqual(check(hue=h, sat=s), hex_, name)
        for name, k, hex_ in c["whitePresets"]:
            self.assertEqual(check(kelvin=k), hex_, name)

    def test_pick_a_white_in_living(self):
        d = self.desk
        d.set_mode("living")
        d.tune_mode("living", palette="white-soft")
        eng = d.run.engine
        self.assertTrue(eng.whites)
        self.assertEqual(eng.palette_name, "Soft white")
        lid = next(iter(d.run_lights))
        if eng.home_base(lid)[0] > 0:
            self.assertEqual(eng.white(lid), 2500)
        snap = d.snapshot()
        self.assertIn("Soft white at 2500 K", snap["mode"]["living"])
        self.assertEqual(d.house_name("palette", "white-soft"), "Soft white")
        names = [w["name"] for w in snap["mode"]["whites"]["living"]]
        self.assertEqual(names[:2], ["Follows the sun", "Firelight"])

    def test_music_keeps_the_white_then_living_too(self):
        """Every palette in every mode (Peter, 7 Nov 2026): Music runs the white he chose, the music on top."""
        d = self.desk
        d.tune_mode("music", palette="turrell")
        d.tune_mode("living", palette="white-candle")
        d.set_mode("music")
        self.assertEqual(d.mode_settings["music"]["palette"], "white-candle")
        self.assertTrue(d.run.engine.whites)
        self.assertEqual(d.run.engine.white("w1") if "w1" in d.run.engine.positions else 2200, 2200)
        d.set_mode("living")
        self.assertTrue(d.run.engine.whites)
        self.assertEqual(d.run.engine.white_look, "white-candle")

    def test_remembered_across_a_restart(self):
        d = self.desk
        d.tune_mode("living", palette="white-cool")
        d._save_state_now()
        again = self.fresh()
        again._load_state()
        self.assertEqual(again.palette, "white-cool")

    def test_unknown_white_is_refused(self):
        d = self.desk
        self.assertFalse(d.choose_palette("white-purple"))

    def test_colours_of_his_own_on_the_phone(self):
        d = self.desk
        v = d.palettes_version
        name = d.save_colour("Sofa glow", [250, 120, 90])
        self.assertGreater(d.palettes_version, v)
        pid = d.save_palette("Mine", [name, "Candle"])
        snap = d.snapshot()
        self.assertEqual(snap["myColours"][0]["name"], "Sofa glow")
        self.assertEqual(snap["myColours"][0]["usedIn"], ["Mine"])
        self.assertEqual(next(p for p in snap["palettes"] if p["id"] == pid)["swatches"][0], "#fa785a")
        self.assertEqual(d.delete_colour("Sofa glow"), ["Mine"])
        d.tune_mode("music", palette=pid)
        d.set_mode("music")
        d.save_colour("Sofa glow", [10, 20, 30], old="Sofa glow")        # a palette playing it changes at once
        self.assertEqual(d.run.engine.colours[0], (10.0, 20.0, 30.0))


class FollowsTheSun(unittest.TestCase):
    """A white that follows the real sun where the house is, with a blue-light filter from sunset."""

    def setUp(self):
        from lightdesk import sun
        self.sun = sun
        sun.set_place({"lat": 47.61, "lon": -122.33, "name": "Seattle"})
        self.addCleanup(sun.set_place, None)
        pin_time_zone(self.addCleanup, -7)                        # Seattle's clocks in October (PDT), on any computer

    def test_sunrise_and_sunset(self):
        from datetime import date
        rise, set_ = self.sun.sun_times(date(2026, 10, 18))      # published: 7:32 and 18:13 (PDT)
        self.assertEqual(self.sun.local_moment(12, date(2026, 10, 18)).astimezone(timezone.utc).hour, 19)   # noon PDT
        self.assertAlmostEqual(rise, 7 + 32 / 60, delta=0.1)
        self.assertAlmostEqual(set_, 18 + 13 / 60, delta=0.1)

    def test_daylight_then_the_blue_filter(self):
        from datetime import date
        day = date(2026, 10, 18)
        ks = [self.sun.sun_kelvin(h, day) for h in (13, 16, 17.5, 18.5, 19.5, 21, 23)]
        self.assertGreater(ks[0], 4500)
        self.assertEqual(ks, sorted(ks, reverse=True))           # warmer and warmer into the evening
        self.assertEqual(round(ks[-1]), 2200)                     # the blue filtered out
        self.assertFalse(self.sun.filtered(13, day))
        self.assertTrue(self.sun.filtered(21, day))

    def test_living_uses_it_by_day_and_embers_at_night(self):
        # (Since 19 Oct 2026 the evening is firelight, burning down to embers: tests/test_firelight.py.)
        night = living_targets(MOUNTS, 0.5, look="white-sun")
        self.assertLess(night["w"].kelvin, 1000)                  # embers: deep red-orange
        self.assertAlmostEqual(night["w"].exact, 100 * fire.LEVELS["night"], delta=0.5)
        self.assertTrue(night["c"].on)                            # the ceilings stay on, low (Peter, 19 Oct)
        self.assertGreater(living_targets(MOUNTS, 13, look="white-sun")["w"].kelvin, 4000)

    def test_bad_places_are_ignored(self):
        for bad in (None, {}, {"lat": "x", "lon": 1}, {"lat": 91, "lon": 0}, {"lat": 10, "lon": float("nan")}):
            self.assertIsNone(self.sun.clean_place(bad), bad)
        self.assertEqual(self.sun.clean_place({"lat": 47.6123, "lon": -122.3321})["lat"], 47.61)


class DeskSunAndChoices(OnTheDesk):
    def test_place_is_remembered(self):
        from lightdesk import sun
        self.addCleanup(sun.set_place, None)
        d = self.desk
        d.set_place({"lat": 45.52, "lon": -122.68, "name": "Portland"})
        self.assertEqual(d.snapshot()["mode"]["sun"]["place"], "Portland")
        d._save_state_now()
        sun.set_place(None)
        again = self.fresh()
        again._load_state()
        self.assertEqual(sun.place()["name"], "Portland")

    def test_late_night_leaning_can_be_turned_off(self):
        from lightdesk.palettes import PaletteFlow, night_fit
        d = self.desk
        d.set_mode("music")
        d.tune_mode("music", night_deep=False)
        self.assertFalse(d.run.engine.flow.night_deep)
        self.assertFalse(d.mode_settings["music"]["night_deep"])
        pool = d.palettes.pool()
        fit = {n: night_fit(r) for n, r in pool}
        flow = PaletteFlow(pool, hour_fn=lambda: 23.5, night_deep=False)
        picks = [flow.choose([COLOURS[c]], 0.8, 0.9)[0] for c in ("Cyan", "Green", "Ice blue", "Teal") * 3]
        self.assertTrue(any(fit[p] < 0 for p in picks), picks)   # blues and greens can come at night again


if __name__ == "__main__":
    unittest.main()


class ResearchAndPeter(unittest.TestCase):
    """Peter, 18 Oct: "Blues and greens are too bright for late night ... I like the deep colours a lot." Plus what
    the bulbs can show, and the research behind the whites."""

    def test_every_colour_holds_its_hue_when_dimmed(self):
        # A dim room takes the values to a tenth or less; under about 10 they come in coarse steps.
        for name, rgb in COLOURS.items():
            self.assertGreaterEqual(max(rgb), 100, name)

    def test_no_chalky_near_whites_among_the_new(self):
        named_whites = {"Halogen", "Neutral white", "Cool white"}
        for name, rgb in MORE_COLOURS.items():
            if name not in named_whites:
                L, a, b = to_oklab(rgb)
                self.assertGreaterEqual(math.hypot(a, b), 0.05, name)

    def test_the_library_leans_deep(self):
        import colorsys
        deep = [n for n, rgb in COLOURS.items() if to_oklab(rgb)[0] < 0.5
                and colorsys.rgb_to_hsv(*(c / 255 for c in rgb))[1] > 0.85
                and not 0.05 < colorsys.rgb_to_hsv(*(c / 255 for c in rgb))[0] < 0.74]
        self.assertGreaterEqual(len(deep), 30, deep)

    def test_late_and_low_is_wine_and_plum_now(self):
        import colorsys
        from lightdesk.palettes import PALETTES
        p = next(p for p in PALETTES if p["id"] == "late-and-low")
        self.assertEqual(p["name"], "Late and low")
        self.assertEqual(next(p for p in PALETTES if p["id"] == "blue-hour")["name"], "Blue hour")   # still there
        for c in p["colours"]:
            h = colorsys.rgb_to_hsv(*(v / 255 for v in COLOURS[c]))[0] * 360
            self.assertFalse(70 <= h <= 250, c)                           # no greens, teals or blues

    def test_night_fit(self):
        from lightdesk.palettes import night_fit
        rgbs = lambda *names: [COLOURS[n] for n in names]               # noqa: E731
        self.assertGreater(night_fit(rgbs("Wine", "Grape", "Oxblood")), 0.8)
        self.assertLess(night_fit(rgbs("Cyan", "Green", "Ice blue")), -0.5)
        self.assertGreater(night_fit(rgbs("Congo Blue (L181)", "Deep Blue (L120)", "Violet")), 0)  # very dark: fine

    def test_flow_goes_deep_late_at_night_only(self):
        from lightdesk.palettes import PaletteFlow, night_fit
        store = PaletteStore(Path(tempfile.gettempdir()) / "no-such-palettes.json")
        pool = store.pool()
        fit = {n: night_fit(r) for n, r in pool}
        for hour, late in ((23.5, True), (2.0, True), (13.0, False)):
            flow = PaletteFlow(pool, hour_fn=lambda h=hour: h)
            picks = []
            for start, mood, energy in [(COLOURS["Cyan"], 0.8, 0.9), (COLOURS["Golden Amber (L134)"], 0.5, 0.2),
                                        (COLOURS["Green"], -0.5, 0.6), (COLOURS["Ice blue"], 0.0, 0.5)] * 3:
                picks.append(flow.choose([start], mood, energy)[0])
            if late:
                self.assertTrue(all(fit[p] > 0.5 for p in picks), (hour, picks))
            else:
                self.assertTrue(any(fit[p] < 0 for p in picks), (hour, picks))

    def test_cool_whites_ease_warmer_late_at_night(self):
        self.assertEqual(living_targets(MOUNTS, 13, look="white-daylight")["w"].kelvin, 6500)
        self.assertEqual(living_targets(MOUNTS, 23.5, look="white-daylight")["w"].kelvin, 3000)
        self.assertEqual(living_targets(MOUNTS, 23.5, look="white-cool")["w"].kelvin, 3000)
        self.assertEqual(living_targets(MOUNTS, 23.5, look="white-warm")["w"].kelvin, 2700)   # warm ones stay
        self.assertEqual(living_targets(MOUNTS, 23.5, look="white-bright")["w"].kelvin, 4500)  # Bright is for seeing
        k21 = living_targets(MOUNTS, 21, look="white-daylight")["w"].kelvin
        self.assertTrue(3000 < k21 < 6500, k21)                                                 # glides, no jump

    def test_library_gives_lightness_for_shimmer_pairs(self):
        lib = library()["colours"]
        self.assertTrue(all(0 <= c["light"] <= 100 for c in lib))


class OneWhiteEntryPoint(unittest.TestCase):
    """Every white the desk makes goes through engine.white_output (phase 3, step 5): the looks' whites, a white
    set by hand, a fade between whites and a test white. Pinned values: the white looks give what they gave before
    the one entry point came in (Through the day folded into Follows the sun in step 4)."""

    # Where an Output gets a kelvin of its own making (not carried over from another output's .kelvin): only the
    # one entry point, and a bulb's calibration levels read back as the white they show (drivers: not a white the
    # desk makes, and calibration is not in this phase).
    ALLOWED = {("engine.py", "white_output"), ("drivers.py", "as_desk")}

    def test_every_white_goes_through_the_one_entry_point(self):
        import ast
        found = set()
        for path in sorted(Path(desk_mod.__file__).parent.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for call in ast.walk(fn):
                    if not isinstance(call, ast.Call):
                        continue
                    name = getattr(call.func, "id", None) or getattr(call.func, "attr", None)
                    if name not in ("Output", "replace"):
                        continue
                    for kw in call.keywords:
                        v = kw.value
                        made = not (isinstance(v, ast.Constant) and v.value is None) and not (
                            isinstance(v, ast.Attribute) and v.attr == "kelvin")
                        if kw.arg == "kelvin" and made:
                            found.add((path.name, fn.name))
        self.assertEqual(found, self.ALLOWED)

    def test_the_white_looks_give_what_they_gave(self):
        from datetime import date
        from lightdesk import sun
        from tests.helpers import PLACE, pin_wall_clock
        sun.set_place(PLACE)
        self.addCleanup(sun.set_place, None)
        pin_time_zone(self.addCleanup, -8)
        wall = pin_wall_clock(self.addCleanup, 12.0, date(2026, 12, 11))
        with tempfile.TemporaryDirectory() as tmp:
            desk_files(Path(tmp))
            with mock.patch.object(desk_mod.listener, "start"), mock.patch.object(desk_mod.listener, "stop"):
                d = desk_mod.Desk(Path(tmp) / "lights.json")
                try:
                    d.set_mode("living")
                    # (look, hour): the kelvin ceiling1 is sent, None where it shows firelight (colour LEDs)
                    pins = {("white-bright", 19.0): 4500, ("white-candle", 23.0): 2200, ("white-cool", 10.0): 5000,
                            ("white-cool", 16.5): 4449, ("white-cool", 19.0): 3584, ("white-cool", 23.0): 3000,
                            ("white-daylight", 16.5): 5536, ("white-daylight", 19.0): 4022,
                            ("white-neutral", 19.0): 3292, ("white-soft", 10.0): 2500, ("white-sun", 10.0): 4658,
                            ("white-sun", 16.5): None, ("white-sun", 23.0): None, ("white-warm", 19.0): 2700,
                            ("white-fire", 10.0): None}
                    for (look, hour), kelvin in pins.items():
                        d.tune_mode("living", palette=look)
                        wall.hour = hour
                        eng = d.run.engine
                        k = eng.white("ceiling1")
                        out = d.boss.look_output((10.0, 20.0, 30.0), k, eng.flame("ceiling1"), 55.5,
                                                 eng.white_under("ceiling1"))
                        self.assertEqual((k, out.kelvin), (kelvin, kelvin), (look, hour))
                        if kelvin is not None:
                            self.assertEqual((out.on, out.brightness, out.exact), (True, 56, 55.5), (look, hour))
                    wall.hour = 16.5
                    d.tune_mode("living", palette="white-sun")    # handing over to firelight at dusk
                    k, share = d.run.engine.white_under("ceiling1")
                    self.assertEqual(k, 2422.0)
                    self.assertAlmostEqual(share, 0.090453, places=5)
                    for asked, sent in ((2000, 2200), (2700, 2700), (6500, 6500)):   # a white set by hand
                        d.set(["ceiling1"], on=True, brightness=60, kelvin=asked)
                        o = d.boss.target(d.lights["ceiling1"])
                        self.assertEqual((o.on, o.brightness, o.kelvin, o.rgb), (True, 60, sent, None))
                finally:
                    close_sockets(d)
                    wait_saved(10.0)
