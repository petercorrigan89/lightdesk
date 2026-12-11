"""Rebuild step 3, chunk D (25 Nov 2026): zones, the parts of one light the director plans like small lights.

  - The vine's four zones cover its pixels once, with no overlaps; a bad zone list is refused.
  - A chase runs up the climber, along the runner and out of both gallery shoots, in the order the vine is built.
  - Pixels behind the art stay dark whatever plays, on every way a strip's frame goes out (the show, its glide, a
    fade, one colour set by hand): Zones.blank, called from Boss._strip, is the one owner of dark.
  - The room's fixtures are read and checked in one place (zones.fixture_zones).
  - Every zone (the vine's runs, the sofa ring's and island pair's bulbs) is planned every bar.
  - Lights without zones play byte for byte as they did.
  - A vine of about 2,000 pixels goes out whole: DDP splits it into packets by offset.
No lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest tests.test_zones
"""
import dataclasses
import random
import tempfile
import time
import unittest
import zlib
from types import SimpleNamespace
from unittest import mock

import numpy as np

from lightdesk.audio import Features
from lightdesk.director import ORCH_PARTS, ROLES, ZONE, BarPlan, Director, Room
from lightdesk.colour import xyz_many
from lightdesk.drivers import WledStrip
from lightdesk.engine import Engine
from lightdesk.profiles import build
from lightdesk.zones import Zones, fixture_zones
from tests.helpers import FRAME, MUSIC, DeskCase, hear, real_desk

# A vine shaped like the real one (12 V, 160 px/m, about 2,000 px on one index): the climber up the wall, the top
# runner, two gallery shoots branching off the runner, and the pixels behind the art kept dark. Test data only: the
# first sketch's runs (numbered at 20 px/m) at 8 pixels each. The real run lengths come from the vine's own file.
STEP = 8


def _run(a: int, b: int) -> list[int]:
    return [a * STEP, b * STEP + STEP - 1]


VINE_SPEC = [{"name": "climber", "pixels": _run(0, 21)},
             {"name": "runner", "pixels": _run(22, 158), "from": ["climber", 21 * STEP + STEP - 1]},
             {"name": "dj-shoot", "pixels": _run(159, 208), "from": ["runner", 35 * STEP]},
             {"name": "dining-shoot", "pixels": _run(209, 252), "from": ["runner", 121 * STEP]}]
VINE_PIXELS = VINE_SPEC[-1]["pixels"][1] + 1
VINE_DARK = [_run(60, 75), _run(180, 186)]
CLIMBER, RUNNER, DJ, DINING = VINE_SPEC


def vine() -> Zones:
    return Zones.parse(VINE_SPEC, VINE_PIXELS, VINE_DARK)


def span(zone: dict) -> int:
    return zone["pixels"][1] - zone["pixels"][0] + 1


class TheVinesZones(unittest.TestCase):

    def test_every_pixel_in_exactly_one_zone(self):
        zs = vine()
        seen = [px for z in zs.zones for px in z.pixels]
        self.assertEqual(sorted(seen), list(range(VINE_PIXELS)), "every pixel once")
        self.assertEqual(zs.names, ("climber", "runner", "dj-shoot", "dining-shoot"))

    def test_a_bad_zone_list_is_refused(self):
        def bad(spec, pixels=VINE_PIXELS, dark=()):
            with self.assertRaises(ValueError):
                Zones.parse(spec, pixels, dark)
        top = CLIMBER["pixels"][1]
        bad([{**CLIMBER, "pixels": [0, top + 1]}, *VINE_SPEC[1:]])                        # overlaps the runner
        bad([{**CLIMBER, "pixels": [0, top - 1]}, *VINE_SPEC[1:]])                        # its top pixel in no zone
        bad(VINE_SPEC, pixels=VINE_PIXELS + 1)                                           # the last pixel in none
        bad([{**CLIMBER, "from": ["runner", RUNNER["from"][1] + 10]}, *VINE_SPEC[1:]])   # the first flows from nothing
        bad([CLIMBER, RUNNER, {**DJ, "from": ["runner", 5]}, DINING])                    # pixel 5 isn't the runner's
        bad([CLIMBER, RUNNER, {**DJ, "from": ["dining-shoot", DINING["pixels"][0] + 1]}, DINING])   # not earlier
        bad([CLIMBER, RUNNER, {k: v for k, v in DJ.items() if k != "from"}, DINING])
        bad([CLIMBER, {**RUNNER, "name": "climber"}, DJ, DINING])                        # a name twice
        bad(VINE_SPEC, dark=[VINE_PIXELS])                                               # dark past the end

    def test_the_flow_follows_the_branches(self):
        zs = vine()
        self.assertEqual(zs.order(), ["climber", "runner", "dj-shoot", "dining-shoot"])
        top, run0 = CLIMBER["pixels"][1], RUNNER["pixels"][0]
        self.assertEqual(zs.dist[top] + 1, zs.dist[run0], "the runner carries on from the climber's top")
        for shoot in (DJ, DINING):
            at = shoot["from"][1]
            self.assertEqual(zs.dist[shoot["pixels"][0]], zs.dist[at + 1], f"{shoot['name']} leaves where {at} does")
        ends = [RUNNER["pixels"][1]] + [int(zs.dist[s["from"][1]]) + span(s) for s in (DJ, DINING)]
        self.assertEqual(zs.length, max(ends) + 1)                  # the longest way along the flow
        for z in zs.zones:                                       # each zone runs on, one step per pixel
            self.assertTrue(np.all(np.diff(zs.dist[list(z.pixels)]) == 1), z.name)

    def test_a_chase_reaches_the_zones_in_branch_order(self):
        """A head travelling the flow lights the climber, then the runner, and both shoots from their branch points:
        each shoot's first pixel lights with the runner pixel just past its branch."""
        zs = vine()
        flow = np.arange(zs.length, dtype=float)
        first_lit = {}
        for step in range(zs.length):
            _, lit = zs.lay(np.zeros((zs.length, 3)), (flow == step).astype(float))
            for px in np.flatnonzero(lit):
                first_lit.setdefault(int(px), step)
        for shoot in (DJ, DINING):
            self.assertEqual(first_lit[shoot["pixels"][0]], first_lit[shoot["from"][1] + 1], shoot["name"])
        reached = {z.name: min(first_lit.get(px, zs.length) for px in z.pixels) for z in zs.zones}
        self.assertEqual(sorted(reached, key=reached.get), ["climber", "runner", "dj-shoot", "dining-shoot"])

    def test_a_fixtures_bulbs_are_its_zones(self):
        ring = Zones.of_fixture(["ceiling1", "ceiling3", "ceiling2"], "ring")
        self.assertEqual(ring.order(), ["ceiling1", "ceiling3", "ceiling2"])
        self.assertEqual([ring.place(b) for b in ring.order()], [0, 1 / 3, 2 / 3])
        line = Zones.of_fixture(["island", "island2"], "line")
        self.assertEqual([line.place(b) for b in line.order()], [0, 1])

    def test_some_of_a_fixtures_bulbs_are_a_fixture_of_their_own_places(self):
        ring = Zones.of_fixture(["ceiling1", "ceiling3", "ceiling2", "ceiling4"], "ring")
        some = ring.only(["ceiling2", "ceiling3"])
        self.assertEqual(some.names, ("ceiling3", "ceiling2"))           # in the fixture's order
        self.assertEqual([some.place(b) for b in some.names], [0, 1 / 2])
        self.assertTrue(some.loop)
        self.assertEqual(ring.names, ("ceiling1", "ceiling3", "ceiling2", "ceiling4"))   # the checked one untouched
        self.assertIs(ring.only(ring.names), ring)

    def test_dark_without_zones_is_refused_naming_the_light(self):
        for lc in ({"name": "Vine", "driver": "wled", "pixels": 10, "dark": [[2, 3]]},
                   {"name": "Bulb", "driver": "wled", "dark": []}):
            with self.assertRaisesRegex(ValueError, rf"^{lc['name']}: "):
                build(lc)

    def test_a_malformed_zone_or_dark_entry_is_refused_naming_the_light(self):
        good = [{"name": "a", "pixels": [0, 4]}, {"name": "b", "pixels": [5, 9], "from": ["a", 4]}]
        for zones, dark in (([*good[:1], "b"], []),                                # a zone that isn't a zone
                            ([{"name": "a", "pixels": [0, 4.5]}, good[1]], []),    # not a whole pixel
                            ([{"name": "a", "pixels": [0, True]}, good[1]], []),
                            ([{"name": "a", "pixels": [0, 9]}], [[1, 2, 3]]),      # a dark run of three
                            ([{"name": "a", "pixels": [0, 9]}], ["x"]),
                            ([{"name": "a", "pixels": [0, 9]}], [None]),
                            ([{"name": "a", "pixels": [0, 9]}], 5),                # dark not a list
                            ([{"name": "a", "pixels": [0, 9]}], [2.5]),
                            (good[:1], [])):                                       # (pixels 5-9 in no zone)
            lc = {"name": "Vine", "driver": "wled", "pixels": 10, "zones": zones, "dark": dark}
            with self.assertRaisesRegex(ValueError, r"^Vine: ", msg=repr((zones, dark))):
                build(lc)

    def test_the_fixtures_are_read_and_checked_in_one_place(self):
        lights = ["ceiling1", "ceiling2", "ceiling3", "island", "island2", "lamp"]
        zs = fixture_zones(FIXTURES + [{"bulbs": ["lamp"]}], lights)              # one bulb: no fixture
        self.assertEqual(list(zs), ["sofa", "islandlight"])
        self.assertEqual((zs["sofa"].names, zs["sofa"].loop), (("ceiling1", "ceiling3", "ceiling2"), True))
        self.assertFalse(zs["islandlight"].loop)
        self.assertEqual(list(fixture_zones([{"bulbs": ["island", "island2"]}], lights)), ["island+island2"])
        for bad, why in (([{"id": "lamp", "bulbs": ["island", "island2"]}], "a light's"),
                         ([FIXTURES[0], {"id": "other", "bulbs": ["ceiling2", "island"]}], "two fixtures"),
                         ([FIXTURES[0], {**FIXTURES[1], "id": "sofa"}], "both")):
            with self.assertRaisesRegex(ValueError, why):
                fixture_zones(bad, lights)

    def test_a_bad_fixture_is_named_and_refused(self):
        lights = ["ceiling1", "ceiling2", "ceiling3", "island", "island2"]
        for bad, why in (({"id": "sofa", "bulbs": ["ceiling1", "ceilng2"]}, r"fixture 'sofa': 'ceilng2' is not a light"),
                         ({"id": "sofa", "bulbs": "ceiling1"}, r"fixture 'sofa': \"bulbs\" is a list"),
                         ({"id": "sofa", "bulb": ["ceiling1", "ceiling2"]}, r"fixture 'sofa': needs \"bulbs\""),
                         ({"bulbs": ["island", "island2"], "shape": "Line"}, r"\"ring\" or \"line\", not 'Line'"),
                         ({"id": "sofa", "bulbs": ["ceiling1", "ceiling2", "ceiling1"]}, r"fixture 'sofa': 'ceiling1' is in it twice")):
            with self.assertRaisesRegex(ValueError, why):
                fixture_zones([bad], lights)
        with self.assertRaisesRegex(ValueError, r"fixture 2: needs"):
            fixture_zones([FIXTURES[1], "island"], lights)
        with self.assertRaisesRegex(ValueError, r"'line' or|\"ring\" or \"line\""):
            Zones.of_fixture(["island", "island2"], "Line")

    def test_a_bar_plans_fixtures_are_worked_out_once(self):
        p = BarPlan(1, "groove", "kick", None, "", False, {}, owners={"ceiling1": "sofa", "island": "islandlight"})
        self.assertEqual(p.fixtures, frozenset({"sofa", "islandlight"}))
        self.assertIs(p.fixtures, p.fixtures)


LIGHTS = ["wall1", "lamp", "bar", "vine", "ceiling1", "ceiling2", "ceiling3", "island", "island2"]
MOUNTS = {"wall1": "wall", "lamp": "table", "bar": "floor", "vine": "wall", "ceiling1": "ceiling",
          "ceiling2": "ceiling", "ceiling3": "ceiling", "island": "ceiling", "island2": "ceiling"}
FIXTURES = [{"id": "sofa", "bulbs": ["ceiling1", "ceiling3", "ceiling2"], "shape": "ring"},
            {"id": "islandlight", "bulbs": ["island", "island2"], "shape": "line"}]


class EveryZoneEveryBar(unittest.TestCase):
    """The director alone: the vine's four zones and the two fixtures' bulbs each get an entry every bar."""

    def test_every_zone_is_planned_every_bar(self):
        layout = {lid: ((i + 0.5) / len(LIGHTS), 0.1 + 0.8 * (i % 3) / 2) for i, lid in enumerate(LIGHTS)}
        zones = {"vine": vine(), "sofa": Zones.of_fixture(FIXTURES[0]["bulbs"]),
                 "islandlight": Zones.of_fixture(FIXTURES[1]["bulbs"], "line")}
        room = Room({lid: i for i, lid in enumerate(LIGHTS)}, layout, 0.5, MOUNTS, zones, frozenset({"lamp"}))
        self.assertEqual(room.fixtures(), {"sofa": ["ceiling1", "ceiling3", "ceiling2"],
                                           "islandlight": ["island", "island2"]})
        d, chance = Director(seed=3), random.Random(5)
        for bar in range(48):
            d.lead = chance.choice(["kick", "snare", "hat", "pad"])
            for part in ORCH_PARTS:
                d.presence[part] = chance.uniform(0.02, 1.0)
            song = SimpleNamespace(section=("groove", "peak")[bar // 16 % 2], prev_section="groove")
            mn = SimpleNamespace(bar=bar, phrase_pos=bar % 8, phrase_index=bar // 8, first_phrase=bar < 8)
            p = d.plan_bar(mn, song, room, pulse=0.6, motion=0.7)
            self.assertEqual(set(p.light_ids()), set(LIGHTS), f"bar {bar}: every light the desk drives")
            self.assertEqual(list(p.lights["vine"].zones), ["climber", "runner", "dj-shoot", "dining-shoot"])
            self.assertEqual(list(p.lights["sofa"].zones), ["ceiling1", "ceiling3", "ceiling2"])
            self.assertEqual(list(p.lights["islandlight"].zones), ["island", "island2"])
            for lid in ("wall1", "lamp", "bar"):
                self.assertEqual(set(p.lights[lid].zones), {ZONE})
            for lid in LIGHTS:
                self.assertIn(p.of(lid).role, ROLES, f"bar {bar}: {lid}")
            self.assertIs(p.of("ceiling3"), p.lights["sofa"].zones["ceiling3"])
            shown = p.to_dict()
            self.assertEqual(shown["ceiling3"]["fixture"], "sofa")
            self.assertEqual(list(shown["vine"]["zones"]), [z["name"] for z in VINE_SPEC])



def run_room(zoned: bool, mode: str = "music", seconds: float = 24.0):
    """One engine on a fixed seed, music playing: every light's output and each strip's pixels, frame by frame."""
    layout = {lid: ((i + 0.5) / len(LIGHTS), 0.1 + 0.8 * (i % 3) / 2) for i, lid in enumerate(LIGHTS)}
    e = Engine({lid: i for i, lid in enumerate(LIGHTS)}, layout, MOUNTS, None, lambda: 20.0, 0.0, seed=9)
    e.configure(mode=mode, fixtures=fixture_zones(FIXTURES, LIGHTS), zones={"vine": vine()} if zoned else None)
    f = Features(song=e.song, **MUSIC)
    frames, t = [], 0.0
    for _ in range(int(seconds / FRAME)):
        t += FRAME
        hear(e, t, f)
        out = {lid: e.output(lid, t) for lid in LIGHTS if lid not in ("bar", "vine")}
        out["bar"] = e.pixel_shape("bar", 108, t, (200, 80, 40))
        out["vine"] = e.pixel_shape("vine", VINE_PIXELS, t, (200, 80, 40))
        frames.append(out)
    return e, frames


class OnTheEngine(unittest.TestCase):

    def test_dark_pixels_stay_dark(self):
        """Whatever the engine plays on the vine, its frame through the dark owner (Zones.blank) is dark behind the
        art and lit elsewhere."""
        zs = vine()
        rest = np.ones(VINE_PIXELS, bool)
        rest[zs.dark] = False
        for mode in ("music", "home"):
            _, frames = run_room(True, mode, seconds=10.0)
            lit_somewhere = False
            for out in frames:
                rgb, lit = out["vine"]
                self.assertEqual((len(rgb), len(lit)), (VINE_PIXELS, VINE_PIXELS))
                frame = zs.blank(np.asarray(rgb, float) * np.asarray(lit, float)[:, None])
                self.assertEqual(np.abs(frame[zs.dark]).max(), 0, mode)
                lit_somewhere |= bool(np.any(frame[rest] > 0))
            self.assertTrue(lit_somewhere, f"{mode}: the rest of the vine plays")

    def test_lights_without_zones_play_as_they_did(self):
        """The vine's zones change only the vine: every other light's output, and the bar's pixels, byte for byte."""
        e1, plain = run_room(False)
        e2, zoned = run_room(True)
        self.assertGreater(e2.director.bar_plan.bar, 4, "a few bars played")
        for a, b in zip(plain, zoned):
            for lid in LIGHTS:
                if lid == "vine":
                    continue
                if lid == "bar":
                    self.assertEqual(np.asarray(a[lid][0]).tobytes(), np.asarray(b[lid][0]).tobytes())
                    self.assertEqual(np.asarray(a[lid][1]).tobytes(), np.asarray(b[lid][1]).tobytes())
                else:
                    self.assertEqual(a[lid], b[lid], lid)


class OnTheRealDesk(unittest.TestCase):
    """The desk as the reels and the scorecard run it, on the project's own lights.json (the sofa ring, the island
    pair): every light plays every frame, the fixtures' bulbs are planned as zones of their fixture."""

    def test_the_desk_plays_its_fixtures_as_zones(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        desk = real_desk(self.addCleanup, folder.name)
        desk.set_mode("music")
        engine, t = desk.run.engine, 1000.0
        fixtures = {fx["id"]: fx["bulbs"] for fx in desk.fixtures if len(fx["bulbs"]) >= 2}
        self.assertTrue(fixtures, "the project's room has fixtures")
        f = Features(song=engine.song, **MUSIC)
        for _ in range(int(20 / FRAME)):
            t += FRAME
            engine.update(t, f)
            for lid, lt in desk.lights.items():
                if lt.profile.pixels > 1:
                    rgb, lit = engine.pixel_shape(lid, lt.profile.pixels, t, (200, 80, 40))
                    self.assertEqual(len(lit), lt.profile.pixels)
                else:
                    (r, g, b), level = engine.output(lid, t)
                    self.assertTrue(0.0 <= level <= 100.0, lid)            # (brightness, per cent)
        plan, shown = engine.director.bar_plan, engine.arrangement()
        self.assertEqual(set(plan.light_ids()), set(engine.positions))
        for fixture, bulbs in fixtures.items():
            self.assertEqual(list(plan.lights[fixture].zones), bulbs)
            for b in bulbs:
                self.assertEqual(shown[b]["fixture"], fixture)
                self.assertEqual(set(shown[b]["zones"]), {b})

    def test_a_show_takes_the_desks_own_fixtures(self):
        """A show of some of the lights takes the fixtures with a bulb in it from the ones the desk checked when it
        loaded, under the same ids, never re-read or renamed; a fixture partly in the show is its bulbs in the show
        alone (the swell and flame spread over the bulbs playing, none over the one left out) and one wholly out of it
        isn't there."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        desk = real_desk(self.addCleanup, folder.name)
        (part, part_zs), (out, out_zs) = list(desk.fixture_zones.items())[:2]
        dropped = part_zs.names[0]                               # (its lead bulb, so another leads it in the show)
        ids = [i for i in desk.lights if i != dropped and i not in out_zs.names]
        desk.set_mode("music", ids=ids)
        engine = desk.run.engine
        self.assertEqual(set(engine.fixture_zones), {fid for fid, zs in desk.fixture_zones.items()
                                                     if any(b in ids for b in zs.names)})
        shown = engine.fixture_zones[part]
        self.assertEqual(shown.names, part_zs.names[1:])
        self.assertEqual(shown.loop, part_zs.loop)
        self.assertEqual([shown.place(b) for b in shown.names],
                         [k / len(shown.names) if shown.loop else k / max(1, len(shown.names) - 1)
                          for k in range(len(shown.names))])
        self.assertEqual(desk.fixture_zones[part].names, part_zs.names)    # the desk's own are left as they were
        self.assertNotIn(out, engine.fixture_zones)
        self.assertNotIn(dropped, engine.positions)
        turns, turn = [], engine.director.turn_colours
        engine.director.turn_colours = lambda moment, lights: turns.append(lights) or turn(moment, lights)
        t, f = 1000.0, Features(song=engine.song, **MUSIC)
        for _ in range(int(8 / FRAME)):
            t += FRAME
            engine.update(t, f)
            for b in part_zs.names[1:]:
                self.assertTrue(0.0 <= engine.output(b, t)[1] <= 100.0, b)
        seeds = []                                               # the flame: the fixture's own seed, by its id
        with mock.patch.object(engine, "_fire", return_value=(1.0, 0.0)), \
                mock.patch("lightdesk.engine.fire.fixture_flame", lambda t, seed, *a: seeds.append(seed) or 0.0):
            for b in shown.names:
                engine._flicker(b, t)
        self.assertEqual(seeds, [zlib.crc32(part.encode()) & 0xFFFF] * len(shown.names))
        engine._recolour(t, 1.0)
        lead = engine.positions[part_zs.names[1]]               # (a colour turn leads it from its first bulb shown)
        for lights in turns:
            self.assertEqual({lights[b][1] for b in part_zs.names[1:]}, {lead})

    def test_one_bulb_of_a_fixture_in_a_show_plays_as_a_bulb(self):
        """A fixture cut down to one bulb in the show is no fixture there: that bulb plays as a plain bulb."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        desk = real_desk(self.addCleanup, folder.name)
        fid, zs = next(iter(desk.fixture_zones.items()))
        alone = zs.names[-1]
        ids = [i for i in desk.lights if i not in zs.names[:-1]]
        desk.set_mode("music", ids=ids)
        engine = desk.run.engine
        self.assertNotIn(fid, engine.fixture_zones)
        self.assertNotIn(alone, engine.fixture_of)
        self.assertIn(alone, engine.positions)


# A zoned strip on the desk: the bar (108 px) given two runs, with two stretches behind the art.
BAR_SPEC = [{"name": "left", "pixels": [0, 53]}, {"name": "right", "pixels": [54, 107], "from": ["left", 53]}]
BAR_DARK = [[10, 19], [70, 79]]


class DarkOnEveryPath(DeskCase):
    """Every frame a zoned strip is sent comes through Boss._strip, and the pixels behind the art are dark in
    each: the show's, its glide's, a fade's and one colour set by hand. A strip without zones is sent as it was."""

    def setUp(self):
        super().setUp()
        self.bar = self.desk.lights["bar"]
        self.zones = Zones.parse(BAR_SPEC, self.bar.profile.pixels, BAR_DARK)
        self.bar.profile = dataclasses.replace(self.bar.profile, zones=self.zones)
        self.rest = np.ones(self.bar.profile.pixels, bool)
        self.rest[self.zones.dark] = False

    def frame(self):
        return self.desk.boss.frame(self.bar, time.monotonic())[1]

    def assertDarkBehindTheArt(self, frame, why):
        self.assertEqual(np.abs(frame[self.zones.dark]).max(), 0, why)
        self.assertGreater(frame[self.rest].max(), 0, f"{why}: the rest is lit")

    def all_lit(self):
        return xyz_many(np.full((self.bar.profile.pixels, 3), (200.0, 80.0, 40.0)))   # (desk colour, as the sender keeps it)

    def test_the_show_and_its_glide(self):
        d = self.desk
        d.set_mode("living")
        self.skip_glide()
        self.assertDarkBehindTheArt(self.frame(), "the show")
        self.bar.frame = self.all_lit()                 # all lit on the bar, then a new mode glides in from it
        d.set_mode("music")
        self.assertLess(d.run_glide(time.monotonic()), 1, "(still gliding)")
        self.assertDarkBehindTheArt(self.frame(), "the glide")

    def test_a_fade_and_one_colour_by_hand(self):
        d = self.desk
        d.set_mode("living")
        self.skip_glide()
        self.bar.frame = self.all_lit()
        d.stop_show()                                   # leaving the show: the pattern fades to the bar's own colour
        self.assertIsNotNone(d.boss.faded_frame(self.bar), "(a fade from the pattern)")
        self.assertDarkBehindTheArt(self.frame(), "the fade")
        self.bar.fade.start -= 100
        d.set(["bar"], on=True, brightness=80, hue=30, sat=80)
        if self.bar.fade is not None:
            self.bar.fade.start -= 100
        self.assertIsNone(d.boss.faded_frame(self.bar), "(one colour, no pattern)")
        self.assertDarkBehindTheArt(self.frame(), "one colour by hand")
        with mock.patch.object(self.bar.driver, "send_pixels") as sent:      # and so on the way out
            d.outputs.send(self.bar, 1000.0)
        self.assertDarkBehindTheArt(np.asarray(sent.call_args[0][0], float).reshape(-1, 3), "sent")

    def test_a_strip_without_zones_is_sent_as_it_was(self):
        d, bar = self.desk, self.bar
        bar.profile = dataclasses.replace(bar.profile, zones=None)
        d.set_mode("living")
        self.skip_glide()
        shows = np.full((bar.profile.pixels, 3), 7.0)
        with mock.patch.object(d.boss, "_pattern", return_value=shows):          # (the show's frame, held still)
            self.assertIs(d.boss.frame(bar, time.monotonic())[1], shows)           # the very frame, untouched


class TheWholeVineGoesOut(unittest.TestCase):
    """About 2,000 px on one index, one IP (the Dig-Quad joins its four outputs): DDP sends it as packets of 480 px
    by offset, the push on the last, so the whole frame lands."""

    def test_a_2000_pixel_frame(self):
        class Sock:
            def __init__(self):
                self.packets = []

            def sendto(self, packet, addr):
                self.packets.append(packet)

        sock, n = Sock(), 2000
        drv = WledStrip({"ip": "192.0.2.1", "pixels": n}, sock)
        drv.keep_alive = 0.0
        frame = np.random.default_rng(1).integers(0, 256, (n, 3)).astype(float)
        drv.send_pixels(frame)
        offsets = [int.from_bytes(p[4:8], "big") for p in sock.packets]
        self.assertEqual(offsets, list(range(0, n * 3, 1440)))
        self.assertEqual([p[0] & 0x01 for p in sock.packets], [0] * (len(offsets) - 1) + [1])   # push on the last
        wire = b"".join(p[10:] for p in sock.packets)
        self.assertEqual(len(wire), n * 3)
        self.assertEqual(wire, drv.last_frame.astype(np.uint8).tobytes())


if __name__ == "__main__":
    unittest.main()
