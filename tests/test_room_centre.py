"""The room's centre for left and right (10 Nov 2026): in Peter's room the speakers flank the TV at about 3.5 m of 4.5,
so left/right, the mirror and the stereo beat are judged from there (from between the speakers), not from the room's middle (2.25 m), which is
left of all of it. The two table lamps (Bounty, Geenie) are on the plan by name.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import json
import tempfile
import unittest
from pathlib import Path

from lightdesk import housefiles
from lightdesk.director import Room as DirectorRoom
from lightdesk.engine import Engine, spatial_patterns
from lightdesk.room import Room



def room_with(items, width=4.5):
    d = tempfile.TemporaryDirectory()
    p = Path(d.name) / "room.json"
    p.write_text(json.dumps({"width": width, "depth": 3.6, "items": items, "lights": {}}), encoding="utf-8")
    r = Room(p, [])
    d.cleanup()
    return r


class RoomCentre(unittest.TestCase):
    def test_between_the_speakers(self):
        r = room_with([{"kind": "tv", "x": 3.0}, {"kind": "speaker", "x": 2.7}, {"kind": "speaker", "x": 4.2}])
        self.assertAlmostEqual(r.centre(), 3.45 / 4.5, places=3)

    def test_the_tv_without_speakers(self):
        self.assertAlmostEqual(room_with([{"kind": "tv", "x": 3.6}]).centre(), 0.8)

    def test_the_middle_without_either(self):
        self.assertEqual(room_with([{"kind": "sofa", "x": 4.0}]).centre(), 0.5)

    def test_peters_room(self):
        data = json.loads((housefiles.path("room.json")).read_text(encoding="utf-8"))
        r = Room(housefiles.path("room.json"), list(data["lights"]))
        # (the room file is the Pi's mirror, so this follows the room as measured, not a number from an older plan)
        speakers = sorted(it["x"] for it in r.data["items"] if it["kind"] == "speaker")
        tv = next(it["x"] for it in r.data["items"] if it["kind"] == "tv")
        self.assertEqual(len(speakers), 2)
        self.assertTrue(speakers[0] < tv < speakers[1], "the speakers flank the TV")
        self.assertAlmostEqual(r.centre() * r.data["width"], sum(speakers) / 2, places=3)   # judged from between them
        self.assertGreater(r.centre(), 0.5, "right of the room's middle")
        lamps = {it["name"]: it["x"] for it in r.data["items"] if it["kind"] == "lamp"}
        self.assertLess(lamps["Bounty"], tv, "Bounty: the side table left of the TV")
        self.assertGreater(lamps["Geenie"], tv, "Geenie: the record cabinet right of the TV")

    def test_names_kept_and_trimmed(self):
        r = room_with([{"kind": "lamp", "name": "  Geenie  "}, {"kind": "lamp", "name": "x" * 60},
                       {"kind": "lamp", "name": 5}])
        names = [it.get("name") for it in r.data["items"]]
        self.assertEqual(names, ["Geenie", "x" * 24, None])
        self.assertIn("centre", r.describe())


class PatternsFromTheCentre(unittest.TestCase):
    LAYOUT = {"far_left": (0.05, 0.1), "left": (0.45, 0.1), "tv": (0.77, 0.1), "right": (0.95, 0.1)}

    def test_left_and_right_of_the_speakers(self):
        p = spatial_patterns(self.LAYOUT, centre=0.77)
        self.assertEqual(p["ping-pong"], [{"far_left", "left"}, {"right"}])

    def test_the_mirror_is_judged_from_the_speakers(self):
        outer, inner = spatial_patterns(self.LAYOUT, centre=0.77)["mirror"]
        self.assertIn("tv", inner)
        self.assertIn("far_left", outer)

    def test_all_on_one_side_falls_back_to_the_room(self):
        layout = {"a": (0.1, 0.1), "b": (0.3, 0.1), "c": (0.6, 0.1), "d": (0.7, 0.1)}
        p = spatial_patterns(layout, centre=0.9)
        self.assertEqual(p["ping-pong"], [{"a", "b"}, {"c", "d"}])      # still a bounce across the room

    def test_default_is_the_middle_as_before(self):
        self.assertEqual(spatial_patterns(self.LAYOUT), spatial_patterns(self.LAYOUT, centre=0.5))


class EngineCentre(unittest.TestCase):
    def engine(self, centre=None):
        ids = list(PatternsFromTheCentre.LAYOUT)
        e = Engine({i: k for k, i in enumerate(ids)}, PatternsFromTheCentre.LAYOUT, {i: "wall" for i in ids}, None,
                   lambda: 20.0, 0.0)
        if centre is not None:
            e.set_layout(PatternsFromTheCentre.LAYOUT, centre=centre)
        e.dials = lambda: {"pulse": 0.8}
        return e

    def test_stereo_beat_sides_from_the_speakers(self):
        e = self.engine(centre=0.77)
        self.assertEqual([e._side(i) for i in ("far_left", "left", "tv", "right")], ["left", "left", "both", "right"])

    def test_centre_kept_when_layout_changes_without_it(self):
        e = self.engine(centre=0.77)
        e.set_layout(PatternsFromTheCentre.LAYOUT)
        self.assertEqual(e.centre, 0.77)
        self.assertEqual(self.engine().centre, 0.5)

    def test_far_off_lights_are_judged_from_the_speakers(self):
        """The Pi's plan (17 Nov): 3.785 x 4.216 m, the speakers at 2.35 and 3.3 m. The kitchen island's light
        (0.38, 3.09 m) is far from them, though near the room's middle; one beside the speakers is not, though far
        from the room's middle; the hallway (off the plan, just past its back edge) still is."""
        w, d = 3.785, 4.216
        layout = {"island": (0.38 / w, 3.091 / d), "geenie": (3.615 / w, 0.25 / d), "bar": (2.81 / w, 0.09 / d),
                  "ceiling1": (2.83 / w, 1.25 / d), "hall1": (0.5, 1.2)}
        e = Engine({i: k for k, i in enumerate(layout)}, layout, {i: "ceiling" for i in layout}, None,
                   lambda: 20.0, 0.0)
        e.set_layout(layout, centre=(2.35 + 3.3) / 2 / w)
        def far_lights():
            room = DirectorRoom(e.positions, e.layout, e.centre, e.mounts, e.zones())
            return {i for i in layout if e.director.lean_of(i, room) == e.director.leans["far"]}
        far = far_lights()
        self.assertEqual(far, {"island", "hall1"})
        e.set_layout(layout, centre=0.5)                            # (from the room's middle it was the other way)
        self.assertEqual(far_lights(), {"geenie", "hall1"})


if __name__ == "__main__":
    unittest.main()
