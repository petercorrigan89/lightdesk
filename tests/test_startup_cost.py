"""The desk's start must stay quick: on the Pi 3 the whole start (the desk built, its lights' drivers made, the first
frames) took 0.23-0.50 s on 25 Nov, and pi-release.sh gives it 90 s to answer. A start that grows (a table worked out
on the event loop, say) shows up here first; the bound is loose for a slow test machine, tight against a regression."""
import tempfile
import time
import unittest

from tests import helpers

BUILD_SECONDS = 2.0     # the desk on the project's settings, built (on this computer it takes well under a second)


class StartupCost(unittest.TestCase):
    def test_the_desk_builds_quickly(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        t0 = time.perf_counter()
        desk = helpers.real_desk(self.addCleanup, folder)
        took = time.perf_counter() - t0
        self.assertTrue(desk.lights)
        self.assertLess(took, BUILD_SECONDS, f"building the desk took {took:.2f} s")


if __name__ == "__main__":
    unittest.main()
