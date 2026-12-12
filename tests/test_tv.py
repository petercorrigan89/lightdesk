"""The TV as a hint for the house (lightdesk/tv.py), with no network: made-up TV answers and made-up sound."""
import asyncio
import ssl
import unittest
from unittest import mock

from lightdesk import tv
from tests.helpers import MUSIC, QUIET, TALK, HouseCase

SPOTIFY = {"status": {"applications": [{"displayName": "Spotify", "transportId": "t1",
                                         "namespaces": [{"name": tv.MEDIA}]}]}}
YOUTUBE = {"status": {"applications": [{"displayName": "YouTube", "transportId": "t2"}]}}
IDLE = {"status": {"applications": [{"displayName": "Backdrop", "isIdleScreen": True}]}}


def media(state):
    return {"status": [{"playerState": state}]}


class Answers(unittest.TestCase):
    def test_what_the_tv_says(self):
        self.assertEqual(tv.classify(SPOTIFY, media("PLAYING")), {"kind": "music", "app": "Spotify", "playing": True})
        self.assertEqual(tv.classify(YOUTUBE, media("PAUSED")), {"kind": "video", "app": "YouTube", "playing": False})
        self.assertEqual(tv.classify(YOUTUBE, None)["playing"], None)
        self.assertEqual(tv.classify(IDLE, None)["kind"], "idle")
        self.assertEqual(tv.classify({"status": {}}, None)["kind"], "idle")

    def test_messages_round_trip(self):
        raw = tv.encode("receiver-0", tv.RECEIVER, {"type": "GET_STATUS", "requestId": 1})
        self.assertEqual(int.from_bytes(raw[:4], "big"), len(raw) - 4)
        ns, payload = tv.decode(raw[4:])
        self.assertEqual((ns, payload["type"]), (tv.RECEIVER, "GET_STATUS"))

    def test_not_found_until_found(self):
        self.assertFalse(tv.Tv().state["found"])


def state(kind, playing=None, app="YouTube"):
    return {"found": True, "name": "Basement TV", "on": kind != "off", "kind": kind, "app": app, "playing": playing}


class HintedHearing(HouseCase):
    def play_tv(self, kind: dict, seconds: float, tv_state: dict) -> None:
        from lightdesk.audio import Features
        f = Features(song=self.song, **kind)
        for _ in range(int(seconds / 0.1)):
            self.t += 0.1
            self.house.tick(self.t, f, self.desk, tv_state)

    def test_a_paused_film_stays_the_screen(self):
        self.settle_quiet()
        self.play_tv(TALK, 25, state("video", True))
        self.play_tv(QUIET, 300, state("video", False))      # paused for five minutes
        self.assertEqual(self.house.hearing.situation, "screen")

    def test_tv_off_brings_living_back_sooner(self):
        self.settle_quiet()
        self.play_tv(TALK, 25, state("video", True))
        self.play_tv(QUIET, 20, state("off"))                # 10 bars, not 64
        self.assertEqual(self.house.hearing.situation, "quiet")

    def test_spotify_playing_holds_music_through_a_quiet_passage(self):
        self.settle_quiet()
        self.play_tv(MUSIC, 22, state("music", True, "Spotify"))
        self.play_tv(QUIET, 200, state("music", True, "Spotify"))
        self.assertEqual(self.house.hearing.situation, "music")
        self.play_tv(QUIET, 135, state("music", False, "Spotify"))   # paused: the usual 64 bars
        self.assertEqual(self.house.hearing.situation, "quiet")

    def test_a_video_with_no_sound_reaching_the_desk(self):
        self.settle_quiet()
        self.play_tv(QUIET, 20, state("video", True))
        self.assertEqual(self.house.hearing.situation, "screen")

    def test_youtube_open_but_idle_doesnt_hold_the_screen(self):
        self.settle_quiet()
        self.play_tv(TALK, 25, state("video", True))
        self.play_tv(QUIET, 135, state("video", None))       # the app open, nothing playing or paused
        self.assertEqual(self.house.hearing.situation, "quiet")

    def test_the_phone_sees_the_tv(self):
        self.play_tv(MUSIC, 1, state("music", True, "Spotify"))
        d = self.house.describe(self.desk)
        self.assertEqual(d["tv"]["app"], "Spotify")
        self.assertIn("The TV has Spotify playing.", d["heard"])

    def test_tv_changes_are_shown(self):
        from lightdesk.audio import Features
        self.assertTrue(self.house.tick(0.1, Features(), self.desk, state("video", True)))
        self.assertFalse(self.house.tick(0.2, Features(), self.desk, state("video", True)))
        self.assertTrue(self.house.tick(0.3, Features(), self.desk, state("video", False)))


class AskingDoesNotStallTheDesk(unittest.TestCase):
    def test_no_certificate_list_is_loaded_for_a_question(self):
        """Loading the system's certificates took over 100 ms on the Pi, on the desk's loop, every 3 s."""
        with mock.patch("ssl.create_default_context", side_effect=AssertionError("loads every certificate")),                 mock.patch("asyncio.open_connection", side_effect=OSError("no TV here")) as opened:
            with self.assertRaises(OSError):
                asyncio.run(tv.ask("192.0.2.1"))
        self.assertIs(opened.call_args.kwargs["ssl"], tv._TLS)
        self.assertFalse(tv._TLS.check_hostname)
        self.assertEqual(tv._TLS.verify_mode, ssl.CERT_NONE)


if __name__ == "__main__":
    unittest.main()
