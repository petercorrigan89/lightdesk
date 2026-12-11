"""Suggest order (the palette maker's button) and long palettes: no 8-colour limit any more, and the engine, the
lamps and palette flow handling palettes of up to MAX_PALETTE_COLOURS."""
import random
import shutil
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

from lightdesk.colour import to_oklab, xyz_many
from lightdesk.files import wait_saved
from lightdesk.drivers import WispDriver
from lightdesk.engine import Engine
from lightdesk.colournames import COLOURS
from lightdesk.palettes import (MAX_PALETTE_COLOURS, PALETTES, PaletteStore, _loop, _rainbow, _step, _warmth,
                                suggest_order)


def rgb(name):
    return COLOURS[name]


def loop_cost(names):
    labs = [to_oklab(rgb(n)) for n in names]
    return sum(_step(labs[i - 1], labs[i]) for i in range(len(labs)))


def mean(xs):
    return sum(xs) / len(xs)


class SuggestOrder(unittest.TestCase):
    def test_keeps_every_colour(self):
        """It only rearranges: the same colours, duplicates too, nothing added or taken away."""
        for p in PALETTES:
            out = suggest_order(p["colours"], rgb)["colours"]
            self.assertEqual(Counter(out), Counter(p["colours"]), p["name"])
        twice = ["Crimson", "Teal", "Crimson", "Gold", "Grape"]
        self.assertEqual(Counter(suggest_order(twice, rgb)["colours"]), Counter(twice))

    def test_gentlest_loop(self):
        """Round the loop, the fades are never harder (further apart, or through grey) than in the order given."""
        for p in PALETTES:
            out = suggest_order(p["colours"], rgb)["colours"]
            self.assertLessEqual(loop_cost(out), loop_cost(p["colours"]) + 1e-9, p["name"])

    def test_warm_half_for_the_walls(self):
        """Warm and cool colours: the warmer half comes first (the walls), the cooler half second (the ceilings)."""
        names = ["Teal", "Crimson", "Just Blue (L079)", "Gold", "Aqua", "Ember"]
        out = suggest_order(names, rgb)
        warm = [_warmth(to_oklab(rgb(n))) for n in out["colours"]]
        self.assertGreater(mean(warm[:3]), mean(warm[3:]) + 0.5)
        self.assertTrue(out["why"].startswith("Warmer half for the walls"))

    def test_one_family_splits_lighter_and_deeper(self):
        """Colours of one family split by lightness instead: with no warm and cool to split, lighter against
        deeper is the biggest contrast the walls and ceilings can have."""
        names = ["Grape", "Orchid", "Deep Purple (L797)", "Amethyst", "Medium Purple (L049)", "Pale Violet (L142)"]
        out = suggest_order(names, rgb)
        light = [to_oklab(rgb(n))[0] for n in out["colours"]]
        self.assertGreater(mean(light[:3]), mean(light[3:]))
        self.assertTrue(out["why"].startswith("Lighter half for the walls"))

    def test_why_is_one_plain_line(self):
        for p in PALETTES:
            why = suggest_order(p["colours"], rgb)["why"]
            self.assertNotIn("\n", why)
            self.assertLess(len(why), 240, why)
            self.assertNotIn("(L", why)          # names as the phone shows them, without gel numbers

    def test_small_palettes(self):
        self.assertEqual(suggest_order([], rgb)["colours"], [])
        self.assertEqual(suggest_order(["Teal"], rgb), {"colours": ["Teal"], "why": "One colour: nothing to arrange yet.",
                                                         "same": True, "options": []})
        out = suggest_order(["Moonlight", "Candle"], rgb)
        self.assertEqual(out["colours"], ["Candle", "Moonlight"])      # warm first, for the walls
        self.assertFalse(out["same"])
        self.assertTrue(suggest_order(out["colours"], rgb)["same"])    # asked again, it stays

    def test_settles(self):
        """Pressed twice, the second press keeps the order (it's not random)."""
        random.seed(5)
        for n in (5, 9, 16, 30):
            names = random.sample(sorted(COLOURS), n)
            once = suggest_order(names, rgb)["colours"]
            self.assertEqual(suggest_order(names, rgb)["colours"], once)

    def test_long_palette_quick_and_complete(self):
        random.seed(7)
        names = random.sample(sorted(COLOURS), MAX_PALETTE_COLOURS)
        t = time.perf_counter()
        out = suggest_order(names, rgb)
        self.assertLess(time.perf_counter() - t, 2.0)
        self.assertEqual(Counter(out["colours"]), Counter(names))
        # better than the random order it was given, and than plain hue order
        self.assertLess(loop_cost(out["colours"]), loop_cost(names))

    def test_loop_exact_for_few(self):
        """Up to 8 colours every order is tried: no other loop is gentler."""
        import itertools
        names = ["Crimson", "Gold", "Teal", "Grape", "Peach", "Azure", "Sage"]
        labs = [to_oklab(rgb(n)) for n in names]
        best = _loop(labs)
        cost = lambda t: sum(_step(labs[t[i - 1]], labs[t[i]]) for i in range(len(t)))
        self.assertAlmostEqual(cost(best), min(cost((0,) + p) for p in itertools.permutations(range(1, 7))))


class SeveralOrders(unittest.TestCase):
    """Peter, 24 Oct: one answer felt rigid. Several orders, each from a different idea, with a plain name."""

    def test_each_idea_named_and_different(self):
        names = ["Teal", "Crimson", "Just Blue (L079)", "Gold", "Aqua", "Ember", "Ice blue", "Wine"]
        out = suggest_order(names, rgb)
        keys = [o["key"] for o in out["options"]]
        self.assertEqual(keys, ["smooth", "rainbow", "light", "turns"])
        self.assertEqual([o["name"] for o in out["options"]],
                         ["Smooth blend", "Rainbow", "Light to deep", "Light and deep take turns"])
        orders = [tuple(o["colours"]) for o in out["options"]]
        self.assertEqual(len(set(orders)), len(orders))
        for o in out["options"]:
            self.assertEqual(Counter(o["colours"]), Counter(names), o["name"])
            self.assertNotIn("\n", o["why"])
            self.assertLess(len(o["why"]), 240, o["why"])
            self.assertNotIn("(L", o["why"])
        # the first is the Smooth blend, as before (older apps read colours/why/same)
        self.assertEqual(out["colours"], out["options"][0]["colours"])
        self.assertEqual(out["why"], out["options"][0]["why"])

    def test_every_built_in_palette(self):
        for p in PALETTES:
            out = suggest_order(p["colours"], rgb)
            self.assertGreaterEqual(len(out["options"]), 1, p["name"])
            orders = [tuple(o["colours"]) for o in out["options"]]
            self.assertEqual(len(set(orders)), len(orders), p["name"])      # the same order is never offered twice

    def test_light_to_deep(self):
        names = ["Wine", "Ice blue", "Gold", "Teal", "Crimson"]
        o = next(o for o in suggest_order(names, rgb)["options"] if o["key"] == "light")
        light = [to_oklab(rgb(n))[0] for n in o["colours"]]
        self.assertEqual(light, sorted(light, reverse=True))

    def test_take_turns(self):
        names = ["Wine", "Ice blue", "Gold", "Teal", "Crimson", "Peach"]
        o = next(o for o in suggest_order(names, rgb)["options"] if o["key"] == "turns")
        light = [to_oklab(rgb(n))[0] for n in o["colours"]]
        steps = [light[i + 1] - light[i] for i in range(len(light) - 1)]
        self.assertTrue(all(a * b < 0 for a, b in zip(steps, steps[1:])), steps)   # down, up, down...
        self.assertEqual(light[0], max(light))

    def test_rainbow_goes_round_the_wheel(self):
        import math
        names = ["Grape", "Gold", "Teal", "Crimson", "Just Blue (L079)", "Orange (L105)"]
        labs = [to_oklab(rgb(n)) for n in names]
        order, _ = _rainbow(names, labs)        # (left out of the options when it matches the Smooth blend)
        hues = [(math.degrees(math.atan2(labs[i][2], labs[i][1])) - 15) % 360 for i in order]
        self.assertEqual(hues, sorted(hues))

    def test_no_light_ideas_when_all_as_light(self):
        """Colours all about as light as each other: no light-to-deep orders (there would be nothing to see)."""
        names = ["Crimson", "Crimson", "Crimson"]
        keys = [o["key"] for o in suggest_order(names, rgb)["options"]]
        self.assertNotIn("light", keys)
        self.assertNotIn("turns", keys)

    def test_store_options_keep_unknown_at_the_end(self):
        store = PaletteStore(Path(tempfile.mkdtemp()) / "palettes.json")
        out = store.suggest(["Gold", "Crimson", "Teal", "not a colour"])
        for o in out["options"]:
            self.assertEqual(o["colours"][-1], "not a colour")
            self.assertEqual(o["same"], o["colours"] == ["Gold", "Crimson", "Teal", "not a colour"])


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(wait_saved, 10.0)   # (saves land before the folder is cleared)

    def test_no_eight_colour_limit(self):
        store = PaletteStore(self.dir / "palettes.json")
        names = sorted(COLOURS)[:20]
        pid = store.add("Lots", names)
        self.assertEqual(store.get(pid)["colours"], names)
        again = PaletteStore(self.dir / "palettes.json")             # and back from the file
        self.assertEqual(again.get(pid)["colours"], names)
        self.assertEqual(len(again.rgbs(pid)), 20)

    def test_never_the_same_colour_twice(self):
        """Peter, 24 Oct: a palette never holds the same colour twice. A repeat sent is dropped, the first kept."""
        store = PaletteStore(self.dir / "palettes.json")
        pid = store.add("Twice", ["Crimson", "Teal", "Crimson", "Gold", "Teal"])
        self.assertEqual(store.get(pid)["colours"], ["Crimson", "Teal", "Gold"])

    def test_runaway_list_is_cut(self):
        store = PaletteStore(self.dir / "palettes.json")
        pid = store.add("Everything", sorted(COLOURS))
        self.assertEqual(len(store.get(pid)["colours"]), MAX_PALETTE_COLOURS)

    def test_suggest_with_his_colours(self):
        store = PaletteStore(self.dir / "palettes.json")
        mine = store.save_colour("Night sky", [10, 20, 90])
        out = store.suggest(["Gold", mine, "Crimson", "not a colour"])
        self.assertEqual(Counter(out["colours"]), Counter(["Gold", mine, "Crimson", "not a colour"]))
        self.assertEqual(out["colours"][-1], "not a colour")          # an unknown name is kept, at the end
        self.assertEqual(store.suggest("nonsense")["colours"], [])


class Lamps(unittest.TestCase):
    def test_long_palette_thinned_evenly(self):
        """The wisp takes 50 colours: a longer palette is thinned evenly, so both ends of it reach the lamps."""
        w = WispDriver({})
        sent = []
        w.ser = object()
        w._write = sent.append
        palette = [(i, 255 - i, 0) for i in range(64)]
        w.send_palette(xyz_many(palette))                              # (as desk colour)
        self.assertEqual(len(sent[0]), 50)
        self.assertEqual(sent[0][0], (0, 255, 0))
        self.assertGreater(sent[0][-1][0], 60)                         # the far end too, not cut off
        w.send_palette(xyz_many([(1, 2, 3)] * 20))
        self.assertEqual(len(sent[1]), 20)                             # shorter ones unchanged


class Engine_(unittest.TestCase):
    def make(self, n):
        eng = Engine({"a": 0, "b": 1}, {"a": (0.2, 0.5), "b": (0.8, 0.5)}, {"a": "floor", "b": "ceiling"}, None,
                     lambda: 20.0, 0.0)
        cols = [tuple(float(c) for c in rgb(name)) for name in sorted(COLOURS)[:n]]
        eng.configure(mode="music", colours=cols)
        return eng, cols

    def test_every_colour_of_a_long_palette_comes_round(self):
        """His primary stays the key; on the colour turns the next of his colours no job holds comes in as the fill,
        so every colour of a long palette comes round (no chords picking, no coin flip)."""
        eng, cols = self.make(12)
        rest = eng.roles().rest
        self.assertEqual(len(rest), 12 - 4 + eng.roles().made.count("shadow"))   # all but key, fill, accent, shadow
        fills = set()
        for turn in range(12):
            eng.turn = turn
            r = eng.roles()
            self.assertEqual(r.key, cols[0])
            fills.add(r.fill)
        self.assertEqual(fills, {cols[1]} | {cols[i] for i in rest})

    def test_walk_lands_after_the_room_colours(self):
        """Palette flow walks one colour a chord, the room's first; the unseen rest of a long palette lands with
        the last of them, so the walk never drags on for dozens of chords."""
        eng, cols = self.make(4)
        target = [tuple(float(c) for c in rgb(n)) for n in sorted(COLOURS)[-30:]]
        eng.target = list(target)
        steps = 0
        while eng.target is not None and steps < 50:
            eng._flow_step(steps, steps, False, 1.0)
            steps += 1
        self.assertIsNone(eng.target)
        self.assertEqual(eng.colours, target)
        self.assertLessEqual(steps, 5)

    def test_long_palette_drifts_colour_by_colour_as_slowly(self):
        """Living: a 32-colour palette spreads round the room and drifts at the pace of an 8-colour one."""
        eng, _ = self.make(8)
        place8 = eng._home_place("b") - 0.5
        eng32, _ = self.make(32)
        self.assertAlmostEqual((eng32._home_place("b") - 0.5) * 32, place8 * 8)
        self.assertEqual(eng._stretch(), 1.0)
        self.assertEqual(eng32._stretch(), 0.25)


if __name__ == "__main__":
    unittest.main()
