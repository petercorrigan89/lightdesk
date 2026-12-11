"""The desk says when its room pattern takes lights in turns (ping-pong, a chase), so record tonight and the
scorecard can tell a deliberate turn from two deciders fighting. Saying it changes nothing the lights do.

The real desk in a temporary folder, no lights contacted, nothing heard. A few seconds.
"""
import random
import tempfile
from dataclasses import replace
from unittest import mock

from lightdesk import desk as desk_mod
from lightdesk import engine as engine_mod
from tests.helpers import DeskCase, real_desk
from tests.test_rescale import STEP, big


class RoomLog(DeskCase):
    def frames(self, desk, seconds: float = 20.0) -> list:
        """Every light's output and turn level, frame by frame, through a loud song with a steady beat."""
        random.seed(7)
        desk.tune_mode("music", palette="neon-night", vibe="hype", excitement=0.5, by="test")
        desk.set_mode("music")
        eng = desk.run.engine
        t, out = 0.0, []
        while t < seconds:
            eng.update(t, big(t))
            out.append((eng.pattern, eng.pattern_step, dict(eng.turn_level),
                        {lid: eng.output(lid, t) for lid in sorted(eng.positions)}))
            t += STEP
        return out

    def test_the_lights_are_the_same_with_and_without_it(self):
        # One hour for both runs: Music sits at the room's level, which follows the sun, so two runs a few seconds
        # apart on the real clock can differ by the sun's own step (seen in the evening under load, 4 Dec).
        hour = mock.patch.object(desk_mod.clock, "hour", return_value=21.7)
        hour.start()
        self.addCleanup(hour.stop)
        saved = list(engine_mod.ROOM_LOG)
        self.addCleanup(lambda: engine_mod.ROOM_LOG.__setitem__(slice(None), saved))
        engine_mod.ROOM_LOG[:] = []
        without = self.frames(self.desk)
        heard = []
        engine_mod.ROOM_LOG[:] = [lambda pattern, ids: heard.append((pattern, ids))]
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        with_it = self.frames(real_desk(self.addCleanup, other.name))
        self.assertEqual(without, with_it)
        turning = [(p, ids) for p, ids in heard if p]
        self.assertTrue(turning)                                     # it did say so
        for _, ids in turning:
            self.assertTrue(ids)
            self.assertTrue(set(ids) <= set(self.desk.run.engine.positions))

    def test_only_patterns_that_go_back_and_forth(self):
        saved = list(engine_mod.ROOM_LOG)
        self.addCleanup(lambda: engine_mod.ROOM_LOG.__setitem__(slice(None), saved))
        heard = []
        engine_mod.ROOM_LOG[:] = [lambda pattern, ids: heard.append((pattern, ids))]
        self.desk.set_mode("music")
        eng = self.desk.run.engine
        eng.patterns = {"ping-pong": [{"a"}, {"b"}], "rising": [{"a"}, {"a", "b"}]}
        moves = eng.director.moves
        d = {"motion": 0.5, "pulse": 0.0}
        for room in ("ping-pong", "rising"):           # lights join a build one at a time: no turns
            moves.move = replace(moves.move, room=room, room_seed=1, chase=None)
            eng._room_turns(0.0, 0.02, d)
        self.assertEqual(heard, [("ping-pong", ["a", "b"]), (None, [])])
