"""The house running itself (lightdesk/house.py), with a stand-in desk and made-up sound.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import unittest
from pathlib import Path

from lightdesk.house import Habits, band_of
from tests.helpers import MUSIC, QUIET, TALK, HouseCase

YOUTUBE = {"found": True, "kind": "video", "app": "YouTube", "playing": True}
CLUB = {**MUSIC, "drive": 0.7, "beat_period": 0.48}        # a DJ set: a steady 125 bpm, kick and bass
SOUNDTRACK = {**MUSIC, "drive": 0.3}                        # a film's song: a beat, not a club kick


class Hearing(HouseCase):
    def test_music_starts_music_after_eight_bars(self):
        self.settle_quiet()
        self.play(MUSIC, 10)                  # 5 bars at 120 bpm: not sure yet
        self.assertEqual(self.house.hearing.situation, "quiet")
        self.play(MUSIC, 12)
        self.assertEqual(self.house.hearing.situation, "music")
        self.assertEqual(self.modes_set(), ["music"])
        self.assertEqual(self.desk.calls[-1][2], "house")

    def test_record_flip_keeps_music(self):
        self.settle_quiet()
        self.play(MUSIC, 30)
        self.play(QUIET, 60)                  # 30 bars of the last tempo: flipping the record
        self.assertEqual(self.house.hearing.situation, "music")
        self.play(MUSIC, 30)
        self.assertEqual(self.modes_set(), ["music"])

    def test_long_silence_goes_back_to_living(self):
        self.settle_quiet()
        self.play(MUSIC, 30)
        self.play(QUIET, 135)                 # 64 bars at 120 bpm is 128 s
        self.assertEqual(self.house.hearing.situation, "quiet")
        self.assertEqual(self.modes_set(), ["music", "living"])

    def test_silence_is_counted_in_the_last_songs_bars(self):
        self.settle_quiet()
        self.play({**MUSIC, "beat_period": 1.0}, 50)    # a slow song: 60 bpm, 4 s bars
        self.play(QUIET, 135)                 # 64 bars at 60 bpm is 256 s
        self.assertEqual(self.house.hearing.situation, "music")

    def test_talk_means_theatre(self):
        self.settle_quiet()
        self.play(TALK, 25)
        self.assertEqual(self.house.hearing.situation, "screen")
        self.assertEqual(self.modes_set(), ["theatre"])

    def test_a_films_song_stays_theatre(self):
        self.settle_quiet()
        self.play(TALK, 25)
        self.play(MUSIC, 40)                  # 20 bars of a song in the film
        self.assertEqual(self.house.hearing.situation, "screen")
        self.play(MUSIC, 30)                  # past 32 bars: it's really music now
        self.assertEqual(self.house.hearing.situation, "music")

    def test_music_after_a_silence_leaves_theatre_sooner(self):
        self.settle_quiet()
        self.play(TALK, 25)
        self.play(QUIET, 20)                  # the video ended
        self.play(MUSIC, 22)
        self.assertEqual(self.house.hearing.situation, "music")

    def test_a_video_takes_the_room_out_of_music(self):
        self.settle_quiet()
        self.play(MUSIC, 30)
        self.assertEqual(self.house.hearing.situation, "music")
        self.play(MUSIC, 4, tv=YOUTUBE)       # 2 bars of video: not yet
        self.assertEqual(self.house.hearing.situation, "music")
        self.play(MUSIC, 10, tv=YOUTUBE)      # 7 bars in all: Theatre, long before 16 bars of talk
        self.assertEqual(self.house.hearing.situation, "screen")

    def test_a_video_opening_with_music_isnt_music(self):
        """Peter, 19 Oct: a YouTube video opening with music went Living to Music after 8 bars, then to Theatre
        when the talking started. While the TV says a video is playing, its music is Theatre's music moment."""
        self.settle_quiet()
        self.play(MUSIC, 3)                   # the video's opening music, before the TV has said what's on
        self.play(MUSIC, 27, tv=YOUTUBE)      # 15 bars of it in all
        self.assertEqual(self.house.hearing.situation, "screen")   # Theatre, moving with the music
        self.play(TALK, 20, tv=YOUTUBE)       # then the talking
        self.assertEqual(self.house.hearing.situation, "screen")
        self.assertEqual(self.modes_set(), ["theatre"])     # one change, no round trip through Music

    def test_a_video_opening_with_music_after_quiet_is_the_tv(self):
        self.settle_quiet()
        self.play(MUSIC, 30, tv=YOUTUBE)
        self.play(TALK, 20, tv=YOUTUBE)
        self.assertEqual(self.modes_set(), ["theatre"])

    def test_never_music_while_a_video_plays(self):
        """Peter, 19 Oct: "react to the music, but not hard shift into a different palette"."""
        self.settle_quiet()
        self.play(TALK, 25, tv=YOUTUBE)
        self.play(QUIET, 20, tv=YOUTUBE)      # a quiet moment in the video (no shortcut while it plays)
        self.play(MUSIC, 200, tv=YOUTUBE)     # 100 bars of a concert in it
        self.assertEqual(self.house.hearing.situation, "screen")
        self.assertEqual(self.modes_set(), ["theatre"])

    def test_a_blip_in_what_the_tv_says_doesnt_switch_to_music(self):
        self.settle_quiet()
        self.play(TALK, 25, tv=YOUTUBE)
        self.play(MUSIC, 100, tv=YOUTUBE)     # 50 bars of music in the video
        self.play(MUSIC, 2, tv={**YOUTUBE, "playing": None})   # the TV says neither playing nor paused, briefly
        self.play(MUSIC, 10, tv=YOUTUBE)
        self.assertEqual(self.house.hearing.situation, "screen")

    def test_after_the_video_a_song_counts_afresh(self):
        self.settle_quiet()
        self.play(TALK, 25, tv=YOUTUBE)
        self.play(MUSIC, 100, tv=YOUTUBE)
        self.play(MUSIC, 40, tv={"found": True, "kind": "idle"})   # the video closed, the music plays on: 20 bars
        self.assertEqual(self.house.hearing.situation, "screen")
        self.play(MUSIC, 30, tv={"found": True, "kind": "idle"})   # past 32 bars of its own
        self.assertEqual(self.house.hearing.situation, "music")
        self.assertEqual(self.desk.bars, 8)                         # (the slow glide)

    def test_a_record_still_goes_on_after_eight_bars(self):
        paused = {**YOUTUBE, "playing": False}
        self.settle_quiet()
        self.play(TALK, 25, tv=paused)
        self.play(QUIET, 20, tv=paused)       # the video paused, a record goes on
        self.play(MUSIC, 22, tv=paused)
        self.assertEqual(self.house.hearing.situation, "music")

    def test_a_dj_set_on_the_tv_holds_the_look(self):
        """Peter, 1 Dec: the 32-bar club exception is retired. A DJ set on the TV holds the look until Phase 3."""
        self.settle_quiet()
        self.play(CLUB, 200, tv=YOUTUBE)      # ~100 bars of a steady club beat in a video
        self.assertEqual(self.house.hearing.situation, "screen")
        self.assertEqual(self.modes_set(), ["theatre"])

    def test_a_films_song_in_a_video_stays_theatre(self):
        self.settle_quiet()
        self.play(TALK, 25, tv=YOUTUBE)
        self.play(CLUB, 60, tv=YOUTUBE)       # a one-minute club song in the film
        self.play(TALK, 20, tv=YOUTUBE)
        self.play(SOUNDTRACK, 200, tv=YOUTUBE)   # a long soundtrack, beat but no club kick
        self.play({**CLUB, "beat_confidence": 0.5}, 100, tv=YOUTUBE)   # a loose beat
        self.assertEqual(self.modes_set(), ["theatre"])

    def test_the_houses_own_mode_change_glides_over_eight_bars(self):
        self.settle_quiet()
        self.play(MUSIC, 20)
        self.assertEqual(self.modes_set(), ["music"])
        self.assertEqual(self.desk.bars, 8)

    def test_a_mode_he_asks_back_for_keeps_the_quick_glide(self):
        self.settle_quiet()
        self.desk.set_mode("music", by="you")
        self.house.chose("mode", "music", "quiet")
        self.house.release(self.desk)         # let the house decide again: his tap, so not the slow glide
        self.assertEqual(self.desk.mode, "living")
        self.assertIsNone(self.desk.bars)

    def test_spoken_intro_doesnt_end_music(self):
        self.settle_quiet()
        self.play(MUSIC, 30)
        self.play(TALK, 20)                   # 10 bars of talking
        self.assertEqual(self.house.hearing.situation, "music")

    def test_listener_off_counts_as_quiet(self):
        self.play(dict(active=False), 20)
        self.assertEqual(self.house.hearing.situation, "quiet")


NETFLIX = {"found": True, "on": True, "kind": "video", "app": "Netflix", "playing": None}   # an app that never says


class TvHoldsTheLook(HouseCase):
    """Phase 1 (1 Dec): sound alone picks Music only when the TV is off or idle, can't be asked, says music, or says
    its video is paused. With the TV on with anything else, or on and not saying what's open, the room holds its look."""

    def test_a_paused_video_lets_a_record_pick_music(self):
        self.settle_quiet()
        self.play(MUSIC, 22, tv={**YOUTUBE, "on": True, "playing": False})
        self.assertEqual(self.modes_set(), ["music"])

    def test_music_in_a_film_app_that_doesnt_say_playing_isnt_music(self):
        self.settle_quiet()
        self.play(MUSIC, 200, tv=NETFLIX)     # 100 bars of a film's score
        self.assertNotEqual(self.house.hearing.situation, "music")
        self.assertNotIn("music", self.modes_set())

    def test_on_but_not_saying_whats_open_holds(self):
        self.settle_quiet()
        self.play(MUSIC, 200, tv={"found": True, "on": True, "kind": None, "app": None, "playing": None})
        self.assertNotIn("music", self.modes_set())

    def test_from_the_tv_a_film_app_never_goes_to_music(self):
        self.settle_quiet()
        self.play(TALK, 25, tv=YOUTUBE)
        self.play(QUIET, 20, tv=NETFLIX)
        self.play(MUSIC, 200, tv=NETFLIX)
        self.assertEqual(self.modes_set(), ["theatre"])

    def test_tv_off_lets_sound_decide(self):
        self.settle_quiet()
        self.play(MUSIC, 22, tv={"found": True, "on": False, "kind": "off", "app": None, "playing": None})
        self.assertEqual(self.modes_set(), ["music"])

    def test_tv_idle_lets_sound_decide(self):
        self.settle_quiet()
        self.play(MUSIC, 22, tv={"found": True, "on": True, "kind": "idle", "app": None, "playing": None})
        self.assertEqual(self.modes_set(), ["music"])

    def test_tv_that_cant_be_asked_lets_sound_decide(self):
        self.settle_quiet()
        self.play(MUSIC, 22, tv={"found": False})
        self.assertEqual(self.modes_set(), ["music"])

    def test_tv_saying_music_lets_sound_decide(self):
        self.settle_quiet()
        self.play(MUSIC, 22, tv={"found": True, "on": True, "kind": "music", "app": "Spotify", "playing": True})
        self.assertEqual(self.modes_set(), ["music"])


class Holds(HouseCase):
    def test_your_mode_holds_until_the_situation_changes(self):
        self.settle_quiet()
        self.play(MUSIC, 22)
        self.desk.mode = "living"             # Peter picks Living during the music
        self.house.chose("mode", "living", "music")
        self.desk.calls.clear()
        self.song += 1                        # a new song: still his
        self.play(MUSIC, 30)
        self.assertEqual(self.modes_set(), [])
        self.assertEqual(self.house.describe(self.desk)["choices"]["mode"]["until"], "until the music stops")
        self.play(QUIET, 135)                 # the music stops: Living again, now the house's choice
        self.assertEqual(self.house.hearing.situation, "quiet")
        self.assertEqual(self.house.describe(self.desk)["choices"]["mode"]["by"], "house")

    def test_your_choice_in_quiet_ends_when_something_else_plays(self):
        self.settle_quiet()
        self.desk.mode = "music"              # Peter starts Music, then puts the TV on instead
        self.house.chose("mode", "music", "quiet")
        self.play(TALK, 25)
        self.assertEqual(self.modes_set(), ["theatre"])

    def test_let_the_house_decide_again(self):
        self.settle_quiet()
        self.desk.mode = "music"
        self.house.chose("mode", "music", "quiet")
        self.house.release(self.desk)
        self.assertEqual(self.modes_set(), ["living"])

    def test_off_stays_off(self):
        self.settle_quiet()
        self.house.switched_off()
        self.play(MUSIC, 30)
        self.play(TALK, 40)
        self.assertEqual(self.desk.calls, [])
        self.assertIn("waits", self.house.describe(self.desk)["summary"])

    def test_house_switched_off_does_nothing(self):
        self.house.set_on(False, self.desk)
        self.play(QUIET, 20)
        self.play(MUSIC, 30)
        self.assertEqual(self.desk.calls, [])


class Learning(HouseCase):
    def test_three_times_makes_a_habit(self):
        h = self.house.habits
        for t in (0, 100, 200):
            h.note("vibe", "music", "late", "chill", when=t)
        self.assertEqual(h.usual("vibe", "music", "late"), "chill")
        self.hour = 23.0
        texts = [x["text"] for x in self.house.describe(self.desk)["habits"]]
        self.assertEqual(texts, ["You usually pick Chill after 10 pm."])

    def test_two_of_every_three(self):
        h = self.house.habits
        for t, v in enumerate(("chill", "chill", "groove", "chill", "groove", "groove")):
            h.note("vibe", "music", "late", v, when=t * 100)
        self.assertIsNone(h.usual("vibe", "music", "late"))

    def test_a_dragged_slider_is_one_choice(self):
        h = self.house.habits
        for t, v in enumerate((40, 45, 50, 55)):
            h.note("brightness", "music", "evening", v, when=t)
        self.assertEqual(len(h.records), 1)
        self.assertEqual(h.records[0]["value"], 55)

    def test_habits_are_saved_and_forgotten(self):
        for t in (0, 100, 200):
            self.house.habits.note("scene", "theatre", "late", "movie", when=t)
        again = Habits(Path(self.dir.name) / "habits.json")
        self.assertEqual(again.usual("scene", "theatre", "late"), "movie")
        self.house.forget("scene:theatre:late")
        self.assertEqual(self.house.habits.all(), [])

    def test_the_house_uses_your_habits(self):
        self.hour = 23.0
        for t in (0, 100, 200):
            self.house.habits.note("vibe", "music", "late", "chill", when=t)
            self.house.habits.note("palette", "music", "late", "ember", when=t)
        self.settle_quiet()
        self.play(MUSIC, 22)
        self.assertEqual(self.desk.mode_settings["music"]["vibe"], "chill")
        self.assertEqual(self.desk.mode_settings["music"]["palette"], "velvet-bloom")   # never swapped by the house
        self.assertEqual(self.house.describe(self.desk)["habits"][0]["what"], "vibe")    # nor shown as a habit
        why = self.house.describe(self.desk)["choices"]["vibe"]["why"]
        self.assertEqual(why, "You usually pick Chill after 10 pm.")

    def test_mode_habit_beats_the_default(self):
        self.hour = 23.0
        for t in (0, 100, 200):
            self.house.habits.note("mode", "music", "late", "living", when=t)
        self.settle_quiet()
        self.play(MUSIC, 22)
        self.assertEqual(self.modes_set(), [])          # already Living, which is what he'd pick
        self.assertIn("you usually pick Living", self.house.describe(self.desk)["summary"])

    def test_brightness_glides_with_the_mode(self):
        """The house's brightness for a new mode travels with the mode's own glide: eight bars (19 Oct)."""
        for t, v in enumerate((60, 55, 62)):
            self.house.habits.note("brightness", "music", "evening", v, when=t * 100)
        self.settle_quiet()
        self.play(MUSIC, 18.5)                # music believed just now
        self.assertEqual(self.house.glide_bars, 8)
        self.play(MUSIC, 8)                   # four bars: about half way
        levels = [c[1] for c in self.desk.calls if c[0] == "master"]
        self.assertTrue(62 < levels[-1] < 78, levels[-1])
        self.play(MUSIC, 9)                   # eight bars
        levels = [c[1] for c in self.desk.calls if c[0] == "master"]
        self.assertEqual(levels[-1], 60)
        self.assertTrue(all(abs(a - b) <= 1 for a, b in zip([80] + levels, levels)))   # no jumps

    def test_a_new_part_of_the_evening_changes_nothing_while_the_lights_are_on(self):
        """Peter, 18 Oct: the lights shouldn't change by themselves while they're on. A new song after 10 pm used to
        bring in the "late" habits (vibe, brightness, mode); now they wait for the situation to change or a switch-on."""
        for t in (0, 100, 200):
            self.house.habits.note("vibe", "music", "late", "chill", when=t)
        self.hour = 21.9
        self.settle_quiet()
        self.play(MUSIC, 22)
        self.assertEqual(self.desk.mode_settings["music"]["vibe"], "auto")
        self.hour = 22.1
        self.play(MUSIC, 30)                  # the same song carries on
        self.song += 1
        self.play(MUSIC, 30)                  # and a new one starts
        self.assertEqual(self.desk.mode_settings["music"]["vibe"], "auto")
        self.house.switched_off()
        self.house.all_on(self.desk)          # switched back on: now the late habit applies
        self.assertEqual(self.desk.mode_settings["music"]["vibe"], "chill")


class Parts(unittest.TestCase):
    def test_parts_of_the_day(self):
        self.assertEqual(band_of(23)[0], "late")
        self.assertEqual(band_of(1)[0], "late")
        self.assertEqual(band_of(3)[0], "night")
        self.assertEqual(band_of(9)[0], "morning")
        self.assertEqual(band_of(18)[0], "evening")


if __name__ == "__main__":
    unittest.main()
