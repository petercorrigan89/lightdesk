"""The light bar's levels and current, decided by the desk (WledStrip): WLED's "Force max brightness" on, so its
master brightness no longer halves the stream; LEVEL keeps the bar as bright as it was; and the desk's power cap keeps
the bar under WLED's own current limiter, so that never acts."""
import unittest
from unittest import mock

import numpy as np

from lightdesk.colour import xyz_many
from lightdesk.drivers import WledStrip

N = 108
ROUNDING = N * 3 * 0.5 * 55 / 765     # mA: the one rounding, at most half a step a channel


def strip(**cfg) -> WledStrip:
    d = WledStrip({"id": "bar", "name": "Light bar", "ip": "192.0.2.1", "pixels": N, **cfg}, mock.Mock())
    d._push = mock.Mock(return_value=True)
    d._record = mock.Mock()
    return d


def wled_ma(levels, ledma=55) -> float:
    """WLED's own estimate of the bar's current for the levels it's sent (bus_manager, global limiter)."""
    return float(np.asarray(levels, dtype=float).sum()) * ledma / 765 + len(levels)


def wled_before(sum_per_led: float) -> float:
    """The light a flat frame gave before 27 Nov, as a share of its bytes: master brightness 128 (about c*129/256),
    then WLED's limiter on what's left (newBri = budget*255/mA + 1 over 1300 - 120 mA)."""
    s = sum_per_led * 129 / 256
    ma = N * s * 55 / 765 + N
    cut = min(1.0, ((1300 - 120) * 255 / ma + 1) / 255) if ma > 1300 - 120 else 1.0
    return 129 / 256 * cut


class BarPower(unittest.TestCase):
    def test_the_dim_end_has_a_step_for_each_level(self):
        """Desk levels that went out as 0, 1 and 1 under master brightness 128 now go out as 1, 2 and 3."""
        d = strip()
        for v, want in ((2, 1), (4, 2), (6, 3)):
            d.send_pixels(xyz_many(np.full((N, 3), float(v))))   # (the bar's RGB, as desk colour)
            self.assertEqual(int(d.last_frame[0][0]), want, v)

    def test_a_frame_under_the_cap_is_only_levelled(self):
        rng = np.random.default_rng(1)
        frame = rng.uniform(0, 60, (N, 3))
        d = strip()
        d.send_pixels(xyz_many(frame))                       # (the bar's RGB, as desk colour)
        np.testing.assert_array_equal(d.last_frame, np.rint(frame * WledStrip.LEVEL))
        np.testing.assert_allclose(d.shown_frame, frame, atol=1e-9)

    def test_no_frame_goes_over_the_cap(self):
        """Whatever it's sent, WLED's own estimate stays SPARE_MA under its limiter's budget (less the one rounding,
        half a step a channel, ROUNDING), so that never acts."""
        rng = np.random.default_rng(2)
        d = strip()
        for _ in range(200):
            d.send_pixels(xyz_many(rng.uniform(0, 255, (N, 3)) * rng.uniform(0.3, 1)))
            self.assertLessEqual(wled_ma(d.last_frame), 1300 - 120 - 30 + ROUNDING)
        d.send_pixels(np.full((N, 3), 255.0), raw=True)          # the calibration hold too
        self.assertLessEqual(wled_ma(d.last_frame), 1300 - 120 - 30 + ROUNDING)

    def test_the_cap_keeps_the_colour(self):
        frame = np.tile([255.0, 140.0, 40.0], (N, 1))
        d = strip()
        d.send_pixels(xyz_many(frame))
        out = d.last_frame[0]
        self.assertLess(out[0], 255 * WledStrip.LEVEL)          # capped ...
        np.testing.assert_allclose(out / out[0], frame[0] / 255, atol=2 / out[0])    # ... the same colour
        np.testing.assert_allclose(d.shown_frame[0] / frame[0], out[0] / (255 * WledStrip.LEVEL), atol=0.01)

    def test_as_bright_as_before_up_to_the_spare(self):
        """The 25 Nov calibration frames (each LED's red+green+blue as sent): measured 0.56, 0.735 and 0.96 of the
        light at full scale, which WLED's model gives. The desk gives the same light, a few per cent less where the
        cap acts (its cap is on the real draw, and SPARE_MA under), never more."""
        d = strip()
        for sent, measured in ((514, 0.56), (384, 0.735), (292, 0.96)):
            self.assertAlmostEqual(wled_before(sent) / (129 / 256), measured, delta=0.015)   # the model: 0.56, 0.74, 0.95
            was = wled_before(sent)
            levelled = sent * WledStrip.LEVEL / 3
            d.send_pixels(np.full((N, 3), levelled), raw=True)  # what the desk now sends for that frame
            now = d.last_frame[0].sum() / sent
            self.assertLessEqual(now, was + 0.005)
            self.assertGreater(now, was * 0.9)

    def test_its_settings_set_the_cap_and_a_wrong_one_is_warned_about(self):
        d = strip()
        cfg = {"hw": {"led": {"maxpwr": 1300, "ins": [{"ledma": 55}]}}, "if": {"live": {"maxbri": True}}}
        with self.assertNoLogs("lightdesk", level="WARNING"):
            d._note_power(cfg)
        cfg["hw"]["led"]["maxpwr"] = 0                            # no limit on the bar: no cap from the desk
        cfg["if"]["live"]["maxbri"] = False
        with self.assertLogs("lightdesk", level="WARNING") as said:
            d._note_power(cfg)
        self.assertIn("maxbri", said.output[0])
        d.send_pixels(np.full((N, 3), 255.0), raw=True)
        self.assertEqual(int(d.last_frame[0][0]), 255)


if __name__ == "__main__":
    unittest.main()
