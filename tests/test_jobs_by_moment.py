"""Intentional colour, step 2: jobs by moment. Each light's colour is a job (key, fill, accent, shadow, from Peter's
palette order) chosen by the part of the song and the light's place in the room plan; the drop is a colour event; a
returning section brings its colours back; nothing is picked by the chords or a coin flip."""
import random
import unittest

from lightdesk.colour import light_output
from lightdesk.engine import MAKE_UP_KEEP, MOMENT_JOBS, Engine, Room
from tests.helpers import at_bar

# The room plan as it is on the Pi (room.json, 10 Nov): 4.5 x 3.57 m
ROOM = {"ceiling1": (3.37, 1.25, "ceiling"), "ceiling2": (3.32, 1.36, "ceiling"), "ceiling3": (3.44, 1.33, "ceiling"),
        "sconceL": (0.08, 0.0, "wall"), "sconceR": (2.02, 0.0, "wall"), "bar": (3.48, 0.09, "floor"),
        "island": (1.12, 2.4, "ceiling"), "island2": (1.12, 2.28, "ceiling")}
PALETTE = [(200, 0, 60), (90, 0, 140), (255, 120, 40), (40, 0, 30), (0, 90, 160), (160, 160, 0)]


def engine(colours=PALETTE):
    ids = list(ROOM)
    e = Engine({lid: k for k, lid in enumerate(ids)}, {lid: (x / 4.5, y / 3.57) for lid, (x, y, _) in ROOM.items()},
               {lid: m for lid, (_, _, m) in ROOM.items()}, None, lambda: 20.0, 0.0)
    e.configure(mode="music", vibe="party", colours=colours)
    e.song.sections_in_song = 8                       # (the song has opened up: every job allowed)
    return e


def jobs(e):
    e._recolour(0.0, 0.0, first=True)
    return dict(e.light_job)


class Places(unittest.TestCase):
    def test_groups_from_the_room_plan(self):
        e = engine()
        self.assertEqual({lid: e._group(lid) for lid in ROOM},
                         {"ceiling1": "ring", "ceiling2": "ring", "ceiling3": "ring", "sconceL": "walls",
                          "sconceR": "walls", "bar": "bar", "island": "back", "island2": "back"})


class Moments(unittest.TestCase):
    def test_groove_key_on_the_walls_shadow_on_the_dome(self):
        e = engine()
        e.song.section = "groove"
        j = jobs(e)
        self.assertEqual((j["sconceL"], j["sconceR"], j["bar"]), ("key", "key", "key"))
        self.assertEqual({j[k] for k in ("ceiling1", "ceiling2", "ceiling3")}, {"shadow"})
        self.assertEqual({j["island"], j["island2"]}, {"fill"})
        self.assertEqual(e.light_colour["sconceL"].to, tuple(float(c) for c in PALETTE[0]))   # his primary leads

    def test_peak_distribution_and_the_accent(self):
        e = engine()
        e.song.section, e.big_peak = "peak", True                   # (a drop launched it, or it tops the song)
        j = jobs(e)
        self.assertEqual({j[k] for k in ("ceiling1", "ceiling2", "ceiling3")}, {"accent"})
        by_fixture = [j["sconceL"], j["sconceR"], j["bar"], j["island"], j["ceiling1"]]   # (the pair, the dome: one each)
        self.assertEqual(by_fixture.count("key"), 3)                 # 60/20/20 (C1d)

    def test_his_accent_sparingly_a_lesser_peak_keeps_it_off_the_dome(self):
        e = engine()
        e.song.section, e.big_peak = "peak", False
        j = jobs(e)
        self.assertNotIn("accent", j.values())
        self.assertEqual({j[k] for k in ("ceiling1", "ceiling2", "ceiling3")}, {"fill"})

    def test_the_lamps_are_with_the_walls(self):
        e = engine()
        e.mounts["lamp"] = "table"
        self.assertEqual(e._group("lamp"), "walls")
        e.slow_lights = {"ceiling1"}                                 # (the wisp's slow lights, wherever they sit)
        self.assertEqual(e._group("ceiling1"), "walls")

    def test_breakdown_never_wears_the_accent(self):
        e = engine()
        e.song.section = "breakdown"
        self.assertNotIn("accent", jobs(e).values())
        self.assertNotIn("key", jobs(e).values())

    def test_every_section_has_a_row(self):
        for s in ("silence", "quiet", "groove", "build", "peak", "breakdown", "reset"):
            self.assertEqual(len(MOMENT_JOBS[s]), 4)

    def test_last_bars_of_a_build_the_dome_sinks(self):
        e = engine()
        e.song.section, e.director.cues.build_end, e.song.build_bars = "build", 16, 4
        self.assertEqual(jobs(e)["ceiling1"], "key")
        e.song.build_bars = 13
        self.assertEqual(jobs(e)["ceiling1"], "shadow")

    def test_one_colour_dial_one_job(self):
        e = engine()
        e.song.section = "groove"
        e._shown = lambda: 1
        self.assertEqual(set(jobs(e).values()), {"key"})


class TheDrop(unittest.TestCase):
    def test_accent_everywhere_then_back_on_the_bar_line_cascading(self):
        e = engine()
        e.song.section = "peak"
        at_bar(e, 40)
        jobs(e)
        e.heard_drop_bar, e.big_peak = 40, True                            # (as update() does on the drop)
        e._recolour(10.0, 0.3, cascade=True)
        self.assertEqual(set(e.light_job.values()), {"accent"})
        starts = {g.start for g in e.light_colour.values()}
        self.assertGreater(len(starts), 1)                            # opening out, not all at once
        e._drop_back(11.0)                                           # same bar: nothing yet
        self.assertEqual(set(e.light_job.values()), {"accent"})
        at_bar(e, 41)
        e._drop_back(12.0)                                           # the next bar line: back to the peak's layout
        self.assertEqual(e.light_job["sconceL"], "key")
        self.assertEqual(e.light_job["ceiling1"], "accent")


def phrase(e, bar, now=None):
    """The desk reaches this bar: the director plans it (its colour-turn timing), then the renderer's colours turn."""
    at_bar(e, bar)
    room = Room(e.positions, e.layout, e.centre, e.mounts, e.zones(), frozenset())
    e.director.plan_bar(e.music_now, e.song, room, 0.5, 0.5, e.dials()["colour"])
    e._colour_turns(float(bar) if now is None else now)


def colour_dial(e, value):
    """Pin the colour dial (how often the colour moves on a phrase line)."""
    dials = e.dials
    e.dials = lambda: {**dials(), "colour": value}


class NoDice(unittest.TestCase):
    def test_phrase_lines_never_flip_colours_on_a_short_palette(self):
        # No coin flip: on a short palette the only change on a phrase line is key and fill trading places, on the
        # colour dial's phrase count (a middling dial: every second phrase), the same whatever the dice say.
        seen = []
        for seed in range(6):
            random.seed(seed)
            e = engine(PALETTE[:4])
            colour_dial(e, 0.45)
            e.song.section, e.song.section_bars = "groove", 32
            before = jobs(e)
            got = []
            for bar in (8, 16, 24, 32):
                phrase(e, bar)
                got.append(dict(e.light_job))
            self.assertEqual(got[0], before)                         # bar 8: one phrase on, nothing
            self.assertEqual(got[1]["sconceL"], "fill")              # bar 16: the second phrase: the swap
            self.assertEqual({got[1]["island"], got[1]["island2"]}, {"key"})
            self.assertEqual({got[1][k] for k in ("ceiling1", "ceiling2", "ceiling3")}, {"shadow"})   # the dome stays
            self.assertEqual(got[2], got[1])                         # bar 24: holds
            self.assertEqual(got[3], before)                         # bar 32: back again
            seen.append(got)
        self.assertTrue(all(g == seen[0] for g in seen))

    def test_a_calm_dial_still_swaps_after_the_fallback(self):
        e = engine(PALETTE[:4])
        colour_dial(e, 0.2)                                          # every fourth phrase
        e.song.section, e.song.section_bars = "groove", 32
        before = jobs(e)
        got = []
        for bar in (8, 16, 24):
            phrase(e, bar)
            got.append(dict(e.light_job))
        self.assertEqual(got[0], before)
        self.assertEqual(got[1], before)
        self.assertEqual(got[2]["sconceL"], "fill")                  # COLOUR_FALLBACK bars without a chorus: the swap

    def test_a_returning_chorus_swaps_key_and_fill(self):
        e = engine(PALETTE[:4])
        e.song.section = "peak"
        at_bar(e, 40)
        e.big_peak = True
        jobs(e)
        e.looks = {"A": {"turn": 0, "palette": list(e.colours), "palette_name": e.palette_name}}
        e.song.section_id, e.song.recognised = "A", True
        e._section_colours(50.0)
        self.assertEqual(e.light_job["sconceL"], "fill")
        self.assertEqual(e.light_job["island"], "key")
        self.assertEqual(e.director.colour_bar, 40)     # the fallback counts from here

    def test_long_palette_brings_the_next_colour_in_every_second_phrase(self):
        e = engine()
        colour_dial(e, 0.45)
        e.song.section, e.song.section_bars = "groove", 32
        jobs(e)
        fills = []
        for bar in (8, 16, 24, 32):
            phrase(e, bar)
            fills.append(e.roles().fill)
        self.assertEqual(fills[0], tuple(float(c) for c in PALETTE[1]))
        self.assertNotEqual(fills[1], fills[0])                      # bar 16
        self.assertEqual(fills[1], fills[2])                         # bar 24: holds
        self.assertNotEqual(fills[3], fills[2])                      # bar 32
        self.assertEqual(e.roles().key, tuple(float(c) for c in PALETTE[0]))

    def test_a_colourful_dial_moves_the_colour_every_phrase(self):
        e = engine()
        colour_dial(e, 0.7)
        e.song.section, e.song.section_bars = "groove", 32
        jobs(e)
        start = e.roles().fill
        fills = []
        for bar in (8, 16):
            phrase(e, bar)
            fills.append(e.roles().fill)
        self.assertNotEqual(fills[0], start)
        self.assertNotEqual(fills[1], fills[0])


class Levels(unittest.TestCase):
    def test_key_brighter_than_fill_by_the_vibe(self):
        """As far as the plan is contrast, the fill gives at most 1/ratio of the key's light (C1b: Chill 1.5, Hype 3)."""
        # (key and fill nearly alike, the fill a little darker: less of every channel, so on any light model. The
        # old fill, 190,0,70, gives a hair more light than the key on the measured bar, so it stayed lighter: PR 4)
        e = engine([(200, 0, 60), (180, 0, 60), (255, 120, 40)])
        e.plan.amount = 1.0
        jobs(e)
        r = e.roles()
        fill = next(k for k, j in e.light_job.items() if j == "fill")
        key = next(k for k, j in e.light_job.items() if j == "key")
        for contrast, ratio in ((0.7, 2.45), (0.9, 3.0)):          # (fully split from contrast 0.7: JOB_SPLIT)
            d = {"contrast": contrast, "darkness": 0.0}      # (no deep dips: deep_dips, below)
            lf = e._job_level(fill, 1.0, d) * light_output(r.fill)
            lk = e._job_level(key, 1.0, d) * light_output(r.key)
            self.assertLessEqual(lf, lk / ratio + 1e-6)

    def test_hypes_deep_dips(self):
        """Hype's deep dips (engine.deep_dips, Peter's yes 3 Dec): none at Party's darkness and under, all of it at
        Hype's, where a fill under the key sits DEEP_FILL times further under it, taken off after the moves
        (engine._dipped: its share of the resting level, so its swing keeps its full size); the key doesn't move, and a
        fill set lighter than the key stays as it is."""
        from lightdesk.engine import DEEP_FILL, deep_dips
        from lightdesk.vibes import BUILT_IN
        dark = {v: BUILT_IN[v]["dials"]["darkness"] for v in ("chill", "party", "hype")}
        self.assertEqual(deep_dips(dark["chill"]), 0.0)
        self.assertEqual(deep_dips(dark["party"]), 0.0)
        self.assertEqual(deep_dips(dark["hype"]), 1.0)
        for colours, under in (([(200, 0, 60), (180, 0, 60), (255, 120, 40)], True),
                               ([(180, 0, 60), (255, 255, 255), (255, 120, 40)], False)):
            e = engine(colours)
            e.plan.amount = 1.0
            jobs(e)
            fill = next(k for k, j in e.light_job.items() if j == "fill")
            key = next(k for k, j in e.light_job.items() if j == "key")
            flat, deep = {"contrast": 0.9, "darkness": 0.0}, {"contrast": 0.9, "darkness": dark["hype"]}
            for lid in (key, fill):
                level = e._job_level(lid, 1.0, flat)
                self.assertAlmostEqual(e._job_level(lid, 1.0, deep), level, places=9)      # the level doesn't move...
            self.assertEqual(e._job_dip[key], 0.0)                                       # ... the key has no dip...
            dip = 1 - 1 / DEEP_FILL if under else 0.0
            self.assertAlmostEqual(e._job_dip[fill], dip, places=9, msg=colours)          # ... a fill under it does
            # at rest it sits DEEP_FILL times under; a swing above or below rest keeps its full size, down to nothing
            self.assertAlmostEqual(e._dipped(fill, 0.6, 0.6), 0.6 * (1 - dip), places=9)
            self.assertAlmostEqual(e._dipped(fill, 0.9, 0.6) - e._dipped(fill, 0.6, 0.6), 0.3, places=9)
            self.assertEqual(e._dipped(fill, 0.1, 0.6), max(0.0, 0.1 - dip * 0.6))


class Split(unittest.TestCase):
    def test_ambient_even_chill_a_little_groove_and_up_all(self):
        from lightdesk.engine import job_split
        from lightdesk.vibes import BUILT_IN
        got = {v: job_split(BUILT_IN[v]["dials"]["contrast"]) for v in ("ambient", "chill", "groove", "party", "hype")}
        self.assertEqual(got["ambient"], 0.0)                        # an even wash
        self.assertTrue(0.0 < got["chill"] < 0.5, got)
        self.assertEqual({got[v] for v in ("groove", "party", "hype")}, {1.0})



class MakeUp(unittest.TestCase):
    """engine._make_up: when some lights stop at their top, the rise on every level that keeps the room's light."""
    def test_the_others_rise_to_give_back_what_a_light_at_its_top_cant(self):
        from lightdesk.engine import _make_up
        # (wanted, top, light): 130 wanted, 100 given; the other two rise 30 between them, 1.25 each
        self.assertAlmostEqual(_make_up([(130, 100, 1), (60, 100, 1), (60, 100, 1)]), 1.25, places=4)

    def test_nothing_to_make_up(self):
        from lightdesk.engine import _make_up
        self.assertEqual(_make_up([]), 1.0)
        self.assertEqual(_make_up([(80, 100, 1), (60, 100, 1)]), 1.0)          # nothing stops at its top
        self.assertEqual(_make_up([(130, 100, 1), (120, 100, 1)]), 1.0)        # every light at its top: nowhere to rise

    def test_lights_sent_on_their_own_ticks_still_make_up_for_the_whole_room(self):
        """Regression (review, 2 Dec): the output loop sends each light when its own time comes round (per-light rates),
        so one frame holds only a few lights. The make-up must count every light's last values, not just the ones in
        the frame before, or it sees one light at its top alone and gives nothing back."""
        e = engine()
        sends = [("ceiling1", 130), ("sconceL", 60), ("sconceR", 60)]     # one light per tick, staggered
        for k, (lid, wanted) in enumerate(sends):
            e._frame = 1.0 + 0.02 * k
            e._made_up(lid, wanted, 1.0)
        e._frame = 1.06
        self.assertAlmostEqual(e._made_up("ceiling1", 130, 1.0), 1.25, places=4)   # = _make_up of the whole room
        e._frame = 1.06 + MAKE_UP_KEEP + 0.5                                       # long gone: they no longer count
        e._made_up("ceiling1", 130, 1.0)
        e._frame += 0.02
        self.assertEqual(e._made_up("sconceL", 60, 1.0), 1.0)

class Smooth(unittest.TestCase):
    def test_a_new_job_glides_its_level_with_its_colour(self):
        """A swap (or the drop, the bar after, a phrase turn) changes jobs: each light's level glides from its old job's
        to the new over its colour's glide, never a step in one frame."""
        e = engine([(200, 0, 60), (180, 0, 60), (255, 120, 40)])   # (key and fill nearly alike, as in Levels: the levels split them)
        e.song.section, e.plan.amount = "groove", 1.0
        at_bar(e, 40)
        d = {"contrast": 0.9, "darkness": 0.0}
        jobs(e)
        before = {lid: e._job_level(lid, 1.0, d, 9.99) for lid in ROOM}
        e._swap(40)
        e._recolour(10.0, 2.0)
        self.assertEqual(e.light_job["sconceL"], "fill")
        after = {lid: e._job_level(lid, 1.0, d, 20.0) for lid in ROOM}
        e._job_fade, e._job_shown = {}, dict(before)
        e._recolour(10.0, 2.0)
        self.assertGreater(max(abs(after[k] - before[k]) for k in ROOM), 0.2)   # (a real change of level)
        prev = dict(before)
        for i in range(0, 150):
            t = 10.0 + i / 60
            for lid in ROOM:
                lv = e._job_level(lid, 1.0, d, t)
                self.assertLess(abs(lv - prev[lid]), 0.05, (lid, t))
                prev[lid] = lv
        self.assertEqual({k: round(v, 6) for k, v in prev.items()}, {k: round(v, 6) for k, v in after.items()})

    def test_the_dome_sinks_on_the_bar_line_four_bars_from_the_drop(self):
        e = engine()
        e.song.section, e.director.cues.build_end, e.song.build_bars = "build", 16, 11
        jobs(e)
        e.director.cues.build_sink = False

        def frame(now):                                              # as the engine's frame does: the cue, then its glide
            if e.director.cues.build_sinks(e.song):
                e._recolour(now, 4 * e.song.beat_period())
        frame(5.0)
        self.assertEqual(e.light_job["ceiling1"], "key")             # 5 bars to go: not yet
        e.song.build_bars = 12
        frame(6.0)                                                   # the bar line that counts 4 to go
        self.assertEqual(e.light_job["ceiling1"], "shadow")
        g = e.light_colour["ceiling1"]
        self.assertEqual((g.start, g.dur), (6.0, 4 * e.song.beat_period()))   # over that bar
        frame(6.5)
        self.assertIs(e.light_colour["ceiling1"], g)                 # once

    def test_the_fallback_never_swaps_back_under_a_returning_chorus(self):
        e = engine(PALETTE[:4])
        e.song.section, e.song.section_bars, e.song.changed_at = "groove", 32, 30.0
        at_bar(e, 40)
        jobs(e)
        e.looks = {"A": {"turn": 0, "palette": list(e.colours), "palette_name": e.palette_name}}
        e.song.section_id, e.song.recognised = "A", True
        e._section_colours(50.0)
        self.assertTrue(e.swap)
        phrase(e, 56, 60.0)                                     # 16 bars on, the chorus still running
        self.assertTrue(e.swap)
        e.song.changed_at = 70.0
        phrase(e, 72, 80.0)                                     # a later section, 16 bars without a chorus
        self.assertFalse(e.swap)


if __name__ == "__main__":
    unittest.main()
