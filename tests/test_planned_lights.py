"""The lights designed but not installed yet (planned-lights.json: the vine) join a lights.json for the virtual room,
tools and tests, never the desk. A light lights.json already has wins, except a bare entry with no pixel map: the Pi's
file can hold an old, map-less vine, and that would draw with no pixels."""
import json
import tempfile
import unittest
from pathlib import Path

from lightdesk import space
from tools.virtual_room import server

VINE = {"id": "vine", "driver": "wled", "map": "vine.json", "planned": True}


class WithPlanned(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.planned = Path(self.tmp.name) / "planned-lights.json"
        self.planned.write_text(json.dumps({"lights": [VINE]}))

    def test_a_missing_planned_light_is_added(self):
        cfg = space.with_planned({"lights": [{"id": "bar", "driver": "wled"}]}, self.planned)
        self.assertEqual([lc["id"] for lc in cfg["lights"]], ["bar", "vine"])
        self.assertEqual(cfg["lights"][1], VINE)

    def test_a_bare_map_less_entry_is_replaced_by_the_planned_light(self):
        # Regression (review, 30 Nov 2026): moving the vine to planned-lights.json lost this, so a Pi file with an old
        # vine entry and no map kept it, and the virtual room drew the vine empty.
        bare = {"id": "vine", "driver": "wled", "name": "Vine"}
        cfg = space.with_planned({"lights": [{"id": "bar"}, bare]}, self.planned)
        self.assertEqual(cfg["lights"], [{"id": "bar"}, VINE])

    def test_an_installed_light_with_its_own_map_wins(self):
        mine = {"id": "vine", "driver": "wled", "map": "vine-as-built.json"}
        cfg = space.with_planned({"lights": [mine]}, self.planned)
        self.assertEqual(cfg["lights"], [mine])

    def test_the_virtual_room_writes_the_replacement_into_its_fetched_copy(self):
        dest = Path(self.tmp.name) / "fetched"
        dest.mkdir()
        (dest / "lights.json").write_text(json.dumps({"lights": [{"id": "vine", "driver": "wled"}]}))
        real = space.with_planned
        space.with_planned = lambda cfg, planned=self.planned: real(cfg, planned)
        self.addCleanup(setattr, space, "with_planned", real)
        self.assertIn("planned lights", server.add_planned(dest))
        self.assertEqual(json.loads((dest / "lights.json").read_text())["lights"], [VINE])


if __name__ == "__main__":
    unittest.main()
