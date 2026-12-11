"""The reference show: a whole song played through the real desk and output path with the house on, every send of
every light kept at three layers (intent, the output stage, the wire) plus the flash limit's answers to the shows'
quick retriggers, in tests/data/reference_show.json.gz. tests/reference.py records, compares and reports it.

A change to what the lights do in a show fails this on purpose, with a report of what moved, light by light and layer
by layer. When the change is meant, record it again by hand and say in the pull request what moved:
    python -m tests.reference show            # the report alone
    python -m tests.reference show --write    # record it again
"""
import copy
import unittest

from tests.reference import SHOW, SONG_TOLERANCE, compare_show, load_show, play_show, report_show


class ReferenceShow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.show, _ = play_show()                       # once for every test: a song takes a while to play

    def test_the_show_matches_the_reference(self):
        self.assertTrue(SHOW.exists(), "no reference show yet: record it (see the top of this file)")
        moved = compare_show(load_show(), self.show)
        self.assertFalse(moved, "the show moved from the reference:\n" + report_show(moved))

    def test_the_show_covers_what_it_is_for(self):
        """The recording still holds what step 5 needs to tell its changes apart: the house went to music, every light
        sent, and the flash limit both allowed and refused retriggers."""
        about = self.show["about"]
        self.assertEqual([m for _, m in about["modes"]][-1], "music", f"the house never went to music: {about['modes']}")
        self.assertEqual([lid for lid, r in self.show["lights"].items() if not r["t"]], [], "lights that sent nothing")
        said = {ok for _, ok in self.show["retriggers"]}
        self.assertEqual(said, {0, 1}, "the flash limit should both allow and refuse retriggers in this song")


class CompareShow(unittest.TestCase):
    """The compare and its report find what moved, at the layer it moved in (on the kept reference, nothing played)."""

    @classmethod
    def setUpClass(cls):
        cls.want = load_show()

    def test_the_reference_matches_itself(self):
        self.assertEqual(compare_show(self.want, self.want), {})

    def test_a_moved_send_is_named_by_light_and_layer(self):
        got = copy.deepcopy(self.want)
        lid = next(iter(got["lights"]))
        i = len(got["lights"][lid]["t"]) // 2
        got["lights"][lid]["intent"][i] = [v + 50 for v in got["lights"][lid]["intent"][i]]
        moved = compare_show(self.want, got)
        self.assertEqual(list(moved), [lid])
        self.assertEqual(list(moved[lid]), ["intent"])
        self.assertEqual(moved[lid]["intent"]["moved"], 1)
        self.assertIn(lid, report_show(moved))

    def test_within_tolerance_is_no_change(self):
        got = copy.deepcopy(self.want)
        lid = next(iter(got["lights"]))
        got["lights"][lid]["intent"][0] = [v + 0.5 for v in got["lights"][lid]["intent"][0]]
        self.assertEqual(compare_show(self.want, got), {})

    def test_a_moved_retrigger_answer_is_reported_apart(self):
        got = copy.deepcopy(self.want)
        got["retriggers"][0][1] = 1 - got["retriggers"][0][1]
        moved = compare_show(self.want, got)
        self.assertIn("retriggers", moved.get("(the room)", {}))
        self.assertIn("retriggers", report_show(moved))

    def test_the_song_is_told_apart_by_its_print_within_its_tolerance(self):
        # Another computer's maths (last-bit noise) is the same song; a louder second or another length is not.
        rms = self.want["about"]["song"]["rms"]
        for nudge, moved in ((SONG_TOLERANCE / 10, False), (1e-3, True)):
            got = copy.deepcopy(self.want)
            got["about"]["song"]["rms"][len(rms) // 2][0] += nudge
            self.assertEqual("(the song)" in compare_show(self.want, got), moved)
        got = copy.deepcopy(self.want)
        got["about"]["song"]["samples"] += 1
        self.assertIn("(the song)", compare_show(self.want, got))


if __name__ == "__main__":
    unittest.main()
