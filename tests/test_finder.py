"""The neighbour table look-up (finder.from_neighbours, find_wled_nearby; 7 Dec): what it reads from /proc/net/arp,
and that it only ever takes a light's own word for where it is."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import finder

TABLE = """IP address       HW type     Flags       HW address            Mask     Device
192.168.1.124   0x1         0x2         02:00:00:00:72:44     *        wlan0
192.168.1.132   0x1         0x2         02:00:00:00:84:44     *        wlan0
192.168.1.133   0x1         0x0         00:00:00:00:00:00     *        wlan0
192.168.1.140   0x1         0x0         02:00:00:00:72:44     *        wlan0
192.168.1.150   0x1         0x2         02:00:00:00:84:44     *        wlan0
192.168.1.124   0x1         0x2         02:00:00:00:72:44     *        eth0
192.168.1.1     0x1         0x2         aa:bb:cc:00:00:01     *        wlan0
"""
ISLAND, ISLAND2 = "020000007244", "020000008444"


class Neighbours(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "arp"
        self.path.write_text(TABLE, encoding="ascii")

    def test_complete_entries_only_each_address_once(self):
        got = finder.from_neighbours(["02:00:00:00:72:44", ISLAND2], self.path)
        self.assertEqual(got, {ISLAND: ["192.168.1.124"], ISLAND2: ["192.168.1.132", "192.168.1.150"]})

    def test_other_macs_are_left_out(self):
        self.assertEqual(finder.from_neighbours(["aabbccddeeff"], self.path), {})

    def test_no_table_is_empty_not_an_error(self):
        """Not Linux (the PC, CI on Windows), or unreadable: nothing, and the sweep still covers it."""
        self.assertEqual(finder.from_neighbours([ISLAND], Path(self.path.parent) / "missing"), {})

    def test_only_a_lights_own_answer_counts_and_its_own_old_address_is_never_asked(self):
        """island2 is lost at .133 and the table lists it at .132 and .150; .132 is skipped (a light answering
        there), so .150 is asked. island is lost at .124, where the table lists it: never asked (it's only off).
        A table that's out of date (an address handed on) is caught by the light's own MAC: .150 here answers as
        another light, so nothing is followed."""
        asked = []

        def at(ip, seconds):
            asked.append(ip)
            return {"192.168.1.150": ISLAND2}.get(ip)
        with mock.patch.object(finder, "NEIGHBOURS", self.path), mock.patch.object(finder, "mac_at", at):
            got = finder.find_wled_nearby({ISLAND: "192.168.1.124", ISLAND2: "192.168.1.133"},
                                          skip=["192.168.1.132"])
            self.assertEqual((got, asked), ({ISLAND2: "192.168.1.150"}, ["192.168.1.150"]))
            asked.clear()
            with mock.patch.object(finder, "mac_at", lambda ip, s: asked.append(ip) or "aabbccddeeff"):
                self.assertEqual(finder.find_wled_nearby({ISLAND2: "192.168.1.133"}, skip=["192.168.1.132"]), {})

    def test_one_lights_old_address_can_be_anothers_new_one(self):
        """6 Dec: the router gave island's old address (.132 here) to island2. island2, lost at .133, is followed
        to .132; only the addresses of lights answering are skipped, not every lost light's."""
        with mock.patch.object(finder, "NEIGHBOURS", self.path), \
                mock.patch.object(finder, "mac_at", lambda ip, s: {"192.168.1.132": ISLAND2}.get(ip)):
            got = finder.find_wled_nearby({ISLAND: "192.168.1.132", ISLAND2: "192.168.1.133"})
        self.assertEqual(got, {ISLAND2: "192.168.1.132"})


if __name__ == "__main__":
    unittest.main()
