"""The house's own switches keep the room's brightness (Peter, 24 Oct 2026: "keep the room's brightness, no big
shifts"; 9 Nov 2026: "If I have things set to a certain brightness, it should probably stay", and on leaving Music, "I
think just leaves brightness and I can change them. I'll see how that feels", a trial). Audit of 8 Nov, F3: with
Follows the sun the house's switch to Music used to glide the master back to the sun's full curve (100), so a room he
had dimmed to about 40% climbed back up over eight bars as the record started; leaving Music did the same.

Through the real desk on a stepped clock, the house hearing made-up music, talk and quiet frame by frame, as on the Pi:

  - Follows the sun, Firelight and a colour palette in Living, dimmed by him: the house's switch to Music keeps the
    master and the room's real level (the snapshot's roomLevel, what the phone shows) every frame through the
    eight-bar glide and after it, and the lights he sees stay round that level. The bar says it's his level, kept.
  - Music picked by hand and dimmed, then a record on: the house hears music and lands in the Music it's already in;
    the level stays the same way (manager's review of 9 Nov: it used to climb to the sun's curve here).
  - Out of Music again (after the quiet hold, shortened to 8 bars here; the glide is the same eight bars): the master
    and the room's level stay, Follows the sun included, and no light jumps in a frame.
  - The TV on (talk): Theatre, at his master, every frame.
  - The hand-backs (All on, "Let the house decide again", the house switched on) still bring the sun's curve back,
    gliding.

No lights contacted, nothing heard.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
from unittest import mock

import numpy as np

from lightdesk import house as house_mod, sun
from lightdesk.audio import Features
from lightdesk.colour import from_kelvin, light_output
from lightdesk.engine import Engine
from lightdesk.house import KEPT_LEVEL, SUN_LEVEL
from lightdesk.palettes import PALETTES
from tests.helpers import FRAME, OnAClock, begin_frame
from tests.test_theatre_music import music, talk

ROOM_FLOOR = 0.75    # Music's light at least this share of Living's, never more than all of it (main's rule, kept)


def quiet(t):
    return Features(active=True, t=t, source="line in", silent=True)


class MusicKeepsTheLevel(OnAClock):
    STEP = 10          # the most any light may change in one frame without music (of 255, its colour at its level)

    def setUp(self):
        super().setUp()
        p = mock.patch.object(Engine, "_flicker", lambda *a, **k: 0.0)   # (a flame's licks are steps of their own)
        p.start()
        self.addCleanup(p.stop)

    phase = None           # where Living's colours have drifted to round the palette when he dims (None: as started)

    def dimmed(self, palette, level=None, mode="living"):
        """This mode (picked by hand) with this palette, the house hearing quiet, and Peter's bar dimmed to `level`%
        (None: to 60% of the look's own level, a dim with every look at any hour)."""
        d = self.desk
        self.start(mode, palette)
        if self.phase is not None:
            d.run.engine.phase = self.phase
        if level is None:
            level = round(0.6 * d._room()[2])
        h = d.house.hearing
        h.situation, h.settled, h.period = "quiet", True, 0.5
        h.bars["quiet"] = 100.0
        d.house.last_tick = None
        d.set_room_level(level)                 # his finger on the bar (the room's real level; with colours too)
        self.frames(3.0)
        self.assertIn("brightness", d.house.held)
        self.assertLess(d.full_master, 100)                                    # dimmed: below the look's own level
        self.assertLessEqual(abs(d.shown_level() - level), 1)
        return d.full_master, round(d.shown_level())

    as_light = False       # lit_average in light (level x the colour's light_output) rather than level

    def lit_average(self):
        """The lights' real level this frame, averaged over every lit light in All (what he sees, music and all). With
        as_light, the light the room's own lights give: their level times their colour's light_output on their own
        light model, as Music anchors it (Engine._room). Not the rooms that follow it (the hallway): late at night
        Living makes it a path light and Music over colours doesn't (Engine._path_night), a difference by design,
        not in the level (4 Dec: counted in, it put Music 20% over Living on forest, 0% on deep reds)."""
        d, levels = self.desk, []
        e = d.run.engine if d.run is not None else None
        for i in d._all_ids():
            o = d.boss.output(d.lights[i])
            if not o.on:
                continue
            lv = o.exact if o.exact is not None else o.brightness
            if self.as_light:
                if e is not None and i in e.echo:
                    continue
                rgb = o.rgb if o.rgb is not None else from_kelvin(o.kelvin).to_rgb(rounded=True)
                lv *= light_output(rgb, e.light_models.get(i) if e is not None else None)
            levels.append(lv)
        return sum(levels) / len(levels)

    def hear(self, feed, seconds, each=None):
        """The house hears this, frame by frame, and the desk sends every frame; each(k) after every frame."""
        d = self.desk
        for k in range(round(seconds / FRAME)):
            self.clock += FRAME
            heard = feed(self.clock)
            if d.house.tick(self.clock, heard, d):
                d._changed([])
            if d.run is not None:
                d.run.engine.hour_fn = lambda: self.hour
            begin_frame(d, self.clock, heard)
            self.last_sent = self.sent()                                       # (each(k) reads this frame's)
            if each is not None:
                each(k)

    def into_music(self, palette, level=None, mode="living"):
        """Dimmed in this mode, then a record on: the house lands in Music. Returns (master, shown level, the lights'
        average before, in Music)."""
        d = self.desk
        master, shown = self.dimmed(palette, level, mode)
        before = []
        self.hear(quiet, 1.0, lambda k: before.append(self.lit_average()))
        living = float(np.mean(before))
        switched, last = [], []

        def check(k):
            if d.house.hearing.situation == "music" and not switched:
                switched.append(k)
            if d.mode != "music":                                              # Living as the record plays, until
                last.append(self.lit_average())                                # the switch (its last second: below)
            self.assertEqual(d.full_master, master, (palette, k, d.mode))      # the master stays his, every frame
            rl = d.room_level(d._room())                                       # (the snapshot's roomLevel, as light)
            if rl is not None:                                                 # the bar the phone shows
                self.assertLessEqual(abs(rl["level"] - shown), 1, (palette, k, d.mode, rl["level"], shown))
            else:                                                              # (Music's colours: the master's bar)
                self.assertEqual(d.mode, "music")
                self.assertLessEqual(abs(d.shown_level() - master), 0.5, (palette, k))

        self.hear(music, 60.0, check)                                          # 8 bars to believe it, 8 to glide, more
        self.assertTrue(switched, palette)
        # The room as Music takes it over: Living's light over its last second before the switch. Living hears the
        # record for the eight bars before it, its colours drifting on and richer with the excitement (Engine.richness),
        # so that is the light Music anchors to (Engine.keep_room), not the quiet room's before the record.
        self.at_switch = float(np.mean(last[-round(1.0 / FRAME):]))
        self.assertEqual(d.mode, "music")
        self.assertIsNone(d.run_prev, palette)                                 # the eight-bar glide is over
        self.assertNotIn("brightness", d.house.held)                           # the house's now, as ever after a switch
        self.assertEqual(d.house.choices["brightness"]["why"], KEPT_LEVEL)
        music_levels = []
        self.hear(music, 20.0, lambda k: music_levels.append(self.lit_average()))
        return master, shown, living, float(np.mean(music_levels))

    def test_follows_the_sun(self):
        """The audit's case: by day, Follows the sun dimmed to 40%, then a record on. The room stays at 40% (it used to
        climb back to the sun's full curve over the eight bars)."""
        rise, sset = sun.sun_times()[:2]
        self.hour = (rise + sset) / 2                                          # midday: the sun's own level is high
        d = self.desk
        master, shown, living, in_music = self.into_music("white-sun", 40)
        self.assertTrue(d.run.engine.whites and d.run.engine.white_look == "white-sun")
        self.assertLessEqual(abs(in_music - living), 0.1 * living + 1, (living, in_music))   # the lights stay there
        rl = d.room_level()
        self.assertEqual(rl["level"], shown)
        self.assertEqual((rl["by"], rl["label"]), ("house", "Your level, kept for the music"))

    def test_music_picked_by_hand_then_a_record(self):
        """Music picked in the app, dimmed, then a record on: what's on changes (quiet to music), the house decides,
        and Music is what it lands in, the mode it's already in. The level stays, as when the house switches."""
        for palette, hour in (("white-sun", "midday"), ("white-fire", "evening")):
            with self.subTest(palette=palette):
                if hour == "midday":
                    rise, sset = sun.sun_times()[:2]
                    self.hour = (rise + sset) / 2
                d = self.desk
                master, shown, before, in_music = self.into_music(palette, 40 if hour == "midday" else None, "music")
                self.assertLessEqual(abs(in_music - before), 0.1 * before + 1, (before, in_music))
                rl = d.room_level()
                self.assertEqual((rl["level"], rl["label"]), (shown, "Your level, kept for the music"))

    def test_the_hand_backs_bring_the_suns_curve_back(self):
        """All on, "Let the house decide again" and the house switched back on are hand-backs: in Music on Follows
        the sun, kept at his level, each glides to the sun's curve (SUN_LEVEL), as in Living (unchanged)."""
        rise, sset = sun.sun_times()[:2]
        self.hour = (rise + sset) / 2
        d = self.desk

        def house_back_on(desk):
            desk.house.set_on(False, desk)
            desk.house.set_on(True, desk)

        for name, hand_back in (("All on", lambda desk: desk.all_on()),
                                ("Let the house decide again", lambda desk: desk.house.release(desk)),
                                ("The house switched on", house_back_on)):
            with self.subTest(hand_back=name):
                master, *_ = self.into_music("white-sun", 40)
                self.assertLess(master, SUN_LEVEL)
                hand_back(d)
                steps, last = [], [d.full_master]

                def check(k, steps=steps, last=last):
                    steps.append(abs(d.full_master - last[0]))
                    last[0] = d.full_master
                self.hear(music, 10.0, check)
                self.assertEqual(d.mode, "music")
                self.assertEqual(d.full_master, SUN_LEVEL, name)
                self.assertLessEqual(max(steps), 5, (name, steps))                 # a glide, not a jump
                self.assertEqual(d.room_level()["label"], "Set by the sun")

    def test_the_tv_on_keeps_his_master(self):
        """Talk heard (the TV): the house switches to Theatre at his master, every frame, with no light jumping.
        Theatre's scene has levels of its own, so the room's level is the scene's at his master."""
        d = self.desk
        master, shown = self.dimmed("white-sun")
        worst, prev = [0.0], [self.sent()]

        def check(k):
            self.assertEqual(d.full_master, master, (k, d.mode))
            now = self.last_sent
            worst[0] = max(worst[0], max(float(np.abs(now[i] - prev[0][i]).max()) for i in now))
            prev[0] = now
        self.hear(talk, 50.0, check)                                           # 8 bars to believe it, 8 to glide, more
        self.assertEqual(d.mode, "theatre")
        self.assertIsNone(d.run_prev)
        self.assertLessEqual(worst[0], self.STEP, worst)
        self.assertEqual(d.house.choices["brightness"]["why"], KEPT_LEVEL)
        self.assertEqual(d.room_level()["label"], "Your level, kept for the TV")

    def out_of_music(self, palette, in_music=None):
        """Into Music (one shared run: in_music(master, shown, living, in Music) checks it there, as the tests of the
        way in), then the quiet hold after the record (shortened to 8 bars: 16 s; QUIET only decides leaving, so the
        way in is the same as ever), then Living again over the same eight-bar glide as ever. The master stays every
        frame, and the room's level wherever the bar shows it (Living, Music over a white); no light jumps in a
        frame."""
        d = self.desk
        hold = mock.patch.object(house_mod, "QUIET", 8)
        hold.start()
        self.addCleanup(hold.stop)
        master, shown, living, music_level = self.into_music(palette)
        if in_music is not None:
            in_music(master, shown, living, music_level)
        self.hear(quiet, 6.0)                                                  # the music stops; the beat dies away
        prev, worst = [self.sent()], [0.0]

        def check(k):
            self.assertEqual(d.full_master, master, (palette, k, d.mode))
            rl = d.room_level(d._room())                                       # (the snapshot's roomLevel, as light)
            if rl is not None:
                self.assertLessEqual(abs(rl["level"] - shown), 1, (palette, k, d.mode, rl["level"], shown))
            now = self.last_sent
            worst[0] = max(worst[0], max(float(np.abs(now[i] - prev[0][i]).max()) for i in now))
            prev[0] = now

        self.assertEqual(d.mode, "music")                                      # (the switch is inside the window)
        self.hear(quiet, 34.0, check)                                          # the rest of the hold, then the glide
        self.assertEqual(d.mode, "living")
        self.assertIsNone(d.run_prev)
        self.assertLessEqual(worst[0], self.STEP, (palette, worst))
        self.assertEqual(d.house.choices["brightness"]["why"], KEPT_LEVEL)
        return master, shown

    def test_out_of_music_on_the_sun_keeps_the_level(self):
        """In the evening on Follows the sun, dimmed, then a record on: the lights stay where they were in Music.
        Then back to Living: the level stays (it used to glide back to the sun's curve)."""
        d = self.desk

        def in_music(master, shown, living, music_level):
            self.assertLessEqual(abs(music_level - living), 0.1 * living + 1, (living, music_level))
            self.assertEqual(d.room_level()["level"], shown)
        master, shown = self.out_of_music("white-sun", in_music)
        self.assertLess(master, SUN_LEVEL)
        rl = self.desk.room_level()
        self.assertEqual((rl["level"], rl["label"]), (shown, "Your level, kept"))

    def test_firelight_into_music_and_out(self):
        """Into Music and back out on Firelight, the level kept both ways: on the way in, Firelight's lights stay where
        they were."""
        def firelight(master, shown, living, music_level):
            self.assertLessEqual(abs(music_level - living), 0.1 * living + 1, (living, music_level))
        self.start("living", "white-candle")                              # (from a calm room)
        self.out_of_music("white-fire", firelight)

    def test_colours_into_music_and_out(self):
        """Into Music and back out on a colour palette, the level kept both ways. Music's colours set the lights' levels
        from moment to moment round the master, so the master is what holds (the bar shows it in Music), and the light
        the room gives stays round where it was in Living (Engine._room)."""
        d = self.desk

        def colours(master, shown, living, music_level):
            self.assertFalse(d.run.engine.whites)
            self.assertLessEqual(music_level, living, (living, music_level))          # never brighter: no climb
            self.assertGreaterEqual(music_level, ROOM_FLOOR * living, (living, music_level))
        self.start("living", "white-candle")
        self.as_light = True
        self.out_of_music("turrell", colours)

    def test_every_palette_sits_at_the_rooms_level(self):
        """Every colour palette, each on a fresh desk (so none's result hangs on the one before it): dimmed in Living,
        then a record on, and Music's light averages at most the room's as Music took it over (Living's at the switch)
        and at least ROOM_FLOOR of it (Peter's "Fixed scale (a)": Music's average sits at the room's level, its pulse
        round it; never brighter, so no climb into Music; before Engine._room it ran up to 30% over on some palettes).
        Living's colours drifted to a quarter of the palette apart from one palette to the next (audit, 5 Dec: Music
        anchored to the palette's start sat 0.75-1.05 of Living by where the drift was), the three the audit measured
        among them, and every fourth by day, where Music's peaks reach full: there the scale stops at the cap
        (Engine._room, manager's call (a)), and Music sits under the room, by the cap's own margin, not the floor's. Every
        evening palette at 19:15 and at 21:00: early on the cap can stop velvet-night's peaks too, and the floor still holds."""
        # The hours are the test's own, not the sun's (at an hour that moved with the date and the computer's zone,
        # this test passed or failed with them): by day 15:00; in the evening 19:15, about three hours after a
        # winter's sunset, still bright enough that velvet-night's dark colours would need peaks past full, so the
        # cap stops them, by less than the floor; and 21:00 at night, dim enough that no palette's peaks reach the top.
        audited = {"jam-band": 0.25, "velvet-night": 0.5, "stardust": 0.5}
        for n, palette in enumerate(p["id"] for p in PALETTES):
            phase = audited.get(palette, (0.0, 0.25, 0.5, 0.75)[n % 4])
            day = n % 4 == 3 and palette not in audited       # (Claude's pick: 15:00, the afternoon, sun high)
            for hour in (15.0,) if day else (19.25, 21.0):
                with self.subTest(palette=palette, phase=phase, hour=hour):
                    self.doCleanups()                                     # a fresh desk, clock and all
                    self.setUp()
                    self.as_light, self.phase = True, phase
                    self.hour = hour
                    _, _, _, music_level = self.into_music(palette)
                    room = self.at_switch
                    self.assertLessEqual(music_level, room, (palette, phase, hour, room, music_level))  # never brighter
                    e = self.desk.run.engine
                    cap = min(e._real_top(i) for i in e.positions if i not in e.echo) / e.level
                    capped = e._room() >= cap - 1e-9                      # Music's peaks at the light's full
                    self.assertFalse(capped and hour == 21.0, (palette, phase, "capped at 21:00"))
                    if capped and day:                                    # by day: under, by the cap's margin
                        continue
                    # In the evening, capped or not, Music sits at the room's level: its floor holds too.
                    self.assertGreaterEqual(music_level, ROOM_FLOOR * room, (palette, phase, hour, room, music_level))
