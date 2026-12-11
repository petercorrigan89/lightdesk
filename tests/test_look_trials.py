"""The look calls on trial (director plan step C, 27 Nov): each an option played only in the demo reel's B pane, never
a shipped change. Off by default; each does what it says when the virtual room turns it on."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from lightdesk import cues as C
from lightdesk import director as D
from lightdesk import engine as E
from lightdesk.moves import STILL_BARS, Moves, Scene
from lightdesk.pixels import BY_SECTION, BY_VIBE
from tests.helpers import pin_chance, real_desk

ROOT = Path(__file__).resolve().parents[1]


class Trials(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        pin_chance(self.addCleanup)
        self.desk = real_desk(self.addCleanup, folder.name)
        self.desk.set_mode("music")
        self.e = self.desk.run.engine

    def test_off_by_default(self):
        self.assertEqual(self.desk.trials, set())
        self.assertEqual(self.e.director.trials, set())
        self.assertIs(self.e.director.moves.trials, self.e.director.trials)     # one switch
        self.assertEqual(self.e._build_top(), E.BUILD_TOP)

    def test_desk_carries_them_onto_the_running_show_and_new_ones(self):
        self.desk.set_trials(["drop_hold", "not_a_trial"])
        self.assertEqual(self.e.director.trials, {"drop_hold"})
        self.desk.set_mode("living")
        self.desk.set_mode("music")
        self.assertEqual(self.desk.run.engine.director.trials, {"drop_hold"})
        self.desk.set_trials([])
        self.assertEqual(self.desk.run.engine.director.trials, set())

    def test_drop_hold_keeps_the_lift_full_for_longer(self):
        e, now, beat = self.e, 400.0, 0.43
        e.director.commit_t, e.director.beat = now, beat
        cues = e.director.cues
        shipped = cues.drop_lift(now + 3 * beat, beat)
        self.assertLess(shipped, 0.3)
        self.assertGreater(cues.drop_lift(now + 3.9 * beat, beat), 0.0)
        self.assertEqual(cues.drop_lift(now + 4.05 * beat, beat), 0.0)      # the shipped tail: over at 4 beats
        e.director.set_trials(["drop_hold"])
        self.assertEqual(cues.drop_lift(now + (C.DROP_HOLD_BEATS - 0.1) * beat, beat), 1.0)
        self.assertLess(cues.drop_lift(now + (C.DROP_HOLD_BEATS + 3) * beat, beat), 0.3)
        self.assertEqual(cues.drop_lift(now + (C.DROP_HOLD_BEATS + 5) * beat, beat), 0.0)

    def test_build_under_keeps_the_build_below_the_drop(self):
        e = self.e
        e.configure(vibe="hype")
        e._look = lambda section, d: 0.4
        e._rhythm = lambda *a: 1.0
        lid = next(lid for lid in e.positions if lid not in e.echo)

        def top():
            e.song.section = e.song.prev_section = "build"
            e.director.cues.build_now = 1.0
            e.slew.clear()
            return e.output(lid, 100.0)[1]
        shipped = top()
        e.director.set_trials(["build_under"])
        self.assertEqual(e._build_top(), E.BUILD_UNDER)
        self.assertLess(top(), shipped)


class BusierPeak(unittest.TestCase):
    def moves(self, trials):
        moves = Moves(7, lambda options, kind: options)
        moves.trials = set(trials)
        sc = Scene(music=True, mode="music", motion=0.8, pulse=0.8, energy=0.8, big=False, seed=1, room_set=(),
                   bar_set=(), patterns=(), by_vibe=BY_VIBE["groove"], by_section=BY_SECTION,
                   key_confidence=0.0, mood=0.0, beat_confidence=0.9, colour=0.5, pixel_lights=("bar",))
        song = SimpleNamespace(section="peak", changed_at=1.0)
        moves._bar(SimpleNamespace(bar=0, first_phrase=False, phrase_size=8, phrase_pos=0), song, sc, True, False,
                   drop=True)
        still = next(o for o in moves.bar_options("peak", sc) if o in STILL_BARS)
        moves._take_bar("bar", still, (song.section, song.changed_at))
        return moves, song, sc, still

    def at(self, moves, song, sc, pos):
        moves._bar(SimpleNamespace(bar=pos, first_phrase=False, phrase_size=8, phrase_pos=pos), song, sc, True, False,
                   drop=False)
        return moves.move.pattern("bar")

    def test_a_still_pattern_is_swapped_halfway_through_the_peak(self):
        moves, song, sc, still = self.moves(["busier_peak"])
        self.assertEqual(self.at(moves, song, sc, 3), still)            # not before the halfway bar
        busy = self.at(moves, song, sc, 4)
        self.assertNotIn(busy, STILL_BARS)

    def test_shipped_keeps_it(self):
        moves, song, sc, still = self.moves([])
        self.assertEqual(self.at(moves, song, sc, 4), still)


class InTheVirtualRoom(unittest.TestCase):
    def test_worker_message_sets_the_desks_trials(self):
        from tools.virtual_room import worker
        desk = mock.Mock()
        worker.Worker._app(SimpleNamespace(desk=desk), {"type": "look_trials", "on": ["build_under"]})
        desk.set_trials.assert_called_once_with(["build_under"])

    def test_the_reel_turns_them_on_in_pane_b_only(self):
        from tools import reel_render as rr
        reel = json.loads((ROOT / "tools/virtual_room/demo.json").read_text(encoding="utf-8"))["reels"][0]
        on = {pane: [m for m in rr.setup_for(reel, pane) if m["type"] == "look_trials"] for pane in "AB"}
        self.assertEqual(on["A"], [])
        self.assertEqual(on["B"], [{"type": "look_trials", "on": list(D.TRIALS)}])
        self.assertTrue(all("to" not in m for m in rr.setup_for(reel, "B")))

    def test_each_pane_has_its_own_render(self):
        from tools import reel_render as rr
        with mock.patch.object(rr, "tree_hash", return_value="x"):
            self.assertNotEqual(rr.render_key(ROOT, {}, ROOT, "A"), rr.render_key(ROOT, {}, ROOT, "B"))


if __name__ == "__main__":
    unittest.main()
