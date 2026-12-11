"""The lamps show the room's palette (Peter, 18 Oct: "the lamps are not and have not been on the same palette").

The wisp reads the palette it's sent as a gradient and gives each lamp two points along it (base and shade),
so a plain palette left most lamps on blends between two colours. The desk now sends each colour as a run
of stops (drivers.stepped). Below is a copy of the wisp's own maths (Lamp OS software/wisp/src/paint/
tuple_sampler.cpp and current_palette.cpp) to check what the lamps would get.

Run: .venv/Scripts/python.exe -m unittest discover -s tests -t .
"""
import math
import random
import unittest

from lightdesk.colour import to_oklab
from lightdesk import palettes
from lightdesk.colournames import COLOURS
from lightdesk.drivers import LAMP_GAMMA_TABLE, WispDriver, slip, osc_message, stepped

M32 = 0xFFFFFFFF


# --- the wisp's maths, line for line -----------------------------------------------------------------

def fnv1a(data: bytes) -> int:
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & M32
    return h


def hash_mac(mac: bytes, salt: int) -> int:
    s = [salt & 0xFF, (salt >> 8) & 0xFF, (salt >> 16) & 0xFF, (salt >> 24) & 0xFF, salt & 0xFF, (salt >> 16) & 0xFF]
    h = fnv1a(bytes(m ^ x for m, x in zip(mac, s)))
    h ^= h >> 16
    h = (h * 0x7FEB352D) & M32
    h ^= h >> 15
    h = (h * 0x846CA68B) & M32
    h ^= h >> 16
    return h


def float_to_byte(v: float) -> int:
    v = struct_float(v)
    if v <= 0:
        return 0
    if v >= 1:
        return 255
    return min(255, max(0, math.floor(v * 255 + 0.5)))      # lroundf, half away from zero


def struct_float(v: float) -> float:
    import struct
    return struct.unpack(">f", struct.pack(">f", v))[0]      # the floats travel as 32-bit


def dedupe(stops):
    out = []
    for c in stops:
        if not out or not all(abs(a - b) < 8 for a, b in zip(out[-1], c)):
            out.append(c)
    return out


def lerp8(a: int, b: int, frac: int) -> int:
    return (a * (0x100000000 - frac) + b * frac) >> 32


def sample_at(stops, pos: int):
    n = len(stops)
    if n == 1:
        return stops[0]
    scaled = pos * (n - 1)
    i, frac = scaled >> 32, scaled & M32
    if i >= n - 1:
        return stops[-1]
    return tuple(lerp8(a, b, frac) for a, b in zip(stops[i], stops[i + 1]))


def tuple_at(colours, pos_a: int, pos_b: int):
    stops = dedupe(colours)
    gap = 0x40000000
    if abs(pos_a - pos_b) < gap:
        pos_b = pos_a + gap if pos_a <= M32 - gap else pos_a - gap
    return sample_at(stops, pos_a), sample_at(stops, pos_b)


def wisp_colours(sent):
    """What the wisp holds after the desk sends `sent` (0-255 RGB, as WispDriver._write puts it on the wire)."""
    return [tuple(float_to_byte(max(0.0, min(1.0, c / 255))) for c in rgb) for rgb in stepped(sent)]


def lamp_tuple(sent, mac: bytes, seed: int = 0):
    """A lamp's base and shade when first painted (assignPaintColor; the swap doesn't change the pair)."""
    return tuple_at(wisp_colours(sent), hash_mac(mac, seed), hash_mac(mac, 0x9E3779B9 ^ seed))


def off_palette(rgb, palette) -> float:
    """How far (Oklab) a lamp's colour is from the nearest colour in the palette."""
    lab = to_oklab(rgb)
    return min(math.dist(lab, to_oklab(p)) for p in palette)


# Peter's lamps (from the wisp's roster on the Pi, 18 Oct; striated wasn't seen)
LAMPS = {"strange": "02:00:00:00:00:01", "foxglove": "02:00:00:00:00:02",
         "bounty": "02:00:00:00:00:03", "geenie": "02:00:00:00:00:04"}
CLOSE = 0.03        # Oklab distance: under this the eye takes it for the same colour


def _library_rgbs(pid: str):
    names = next(p["colours"] for p in palettes.PALETTES if p["id"] == pid)
    return [tuple(COLOURS[n]) for n in names]


class LampsShowThePalette(unittest.TestCase):
    CONTRASTING = ["warm-and-cool", "halloween", "cruz-diez", "sunset-strip", "lavender-haze", "main-stage"]

    def share_on_palette(self, pal, sent):
        rng = random.Random(1)
        hits = total = 0
        for _ in range(1500):                      # the wisp's drift picks both points at random
            for rgb in tuple_at(sent, rng.getrandbits(32), rng.getrandbits(32)):
                hits += off_palette(rgb, pal) < CLOSE
                total += 1
        return hits / total

    def test_plain_palette_left_the_lamps_on_blends(self):
        """The cause: sent as it was, most of what the lamps showed was a blend, not a palette colour."""
        for pid in self.CONTRASTING:
            pal = _library_rgbs(pid)
            plain = [tuple(float_to_byte(c / 255) for c in rgb) for rgb in pal]
            self.assertLess(self.share_on_palette(pal, plain), 0.35, pid)

    def test_stepped_palette_lands_on_palette_colours(self):
        for p in palettes.PALETTES:
            pal = _library_rgbs(p["id"])
            want = 0.9 if len(pal) <= 5 else 0.85      # more colours, more gaps between runs
            self.assertGreater(self.share_on_palette(pal, wisp_colours(pal)), want, p["id"])

    def test_peters_lamps_on_palette_colours(self):
        pal = _library_rgbs("deep-reds-purples")
        hits = total = 0
        for seed in range(256):                        # the wisp's shuffle seed is its own setting
            for mac in LAMPS.values():
                for rgb in lamp_tuple(pal, bytes.fromhex(mac.replace(":", "")), seed):
                    hits += off_palette(rgb, pal) < CLOSE
                    total += 1
        self.assertGreater(hits / total, 0.9)

    def test_wisp_keeps_every_stop(self):
        """The wisp merges neighbours within 8 in every channel; the runs alternate so none merge."""
        for pid in ("deep-reds-purples", "velvet-night", "amethyst"):
            colours = wisp_colours(_library_rgbs(pid))
            self.assertEqual(len(dedupe(colours)), len(colours), pid)

    def test_each_stop_stays_true_to_its_colour(self):
        for pal in ([(220, 20, 60), (40, 0, 90)], [(255, 255, 255), (255, 140, 30)], [(9, 2, 4), (3, 0, 12)]):
            out = stepped(pal)
            per = len(out) // len(pal)
            for i, rgb in enumerate(pal):
                for twin in out[i * per:(i + 1) * per]:
                    self.assertTrue(all(abs(a - b) <= 8 for a, b in zip(twin, rgb)), (rgb, twin))
                    self.assertTrue(all(0 <= c <= 255 for c in twin))

    def test_twins_look_alike_on_the_lamps(self):
        """Every stop in a run gives the same light after the lamps' gamma, or near enough (a tenth of the
        colour's light), so no lamp is darker or brighter than its neighbour, near black above all."""
        g = LAMP_GAMMA_TABLE
        for pal in ([(44, 10, 30), (44, 0, 0)], [(60, 60, 60), (50, 20, 0)], [(255, 180, 120), (120, 0, 255)],
                    [(255, 255, 255), (0, 0, 0)], [(4, 1, 3), (2, 0, 3)]):
            out = stepped(pal)
            per = len(out) // len(pal)
            for i, rgb in enumerate(pal):
                run = out[i * per:(i + 1) * per]
                light = [sum(g[c] for c in twin) for twin in run]
                self.assertLessEqual(max(light) - min(light), max(1, g[max(rgb)] // 10), (rgb, run))

    def test_dim_colours_keep_their_twins_where_it_shows_nothing(self):
        """A dim lamp colour with a weak channel still gets two stops the wisp keeps apart."""
        out = stepped([(44, 10, 30), (0, 0, 0)])
        self.assertEqual(len(set(out[:25])), 2)
        self.assertEqual(len(dedupe(out[:25])), 25)

    def test_whites_and_off_unchanged(self):
        self.assertEqual(stepped([(255, 180, 120)]), [(255, 180, 120)])
        self.assertEqual(stepped([(0, 0, 0)]), [(0, 0, 0)])
        many = [(i * 5, 0, 0) for i in range(30)]          # more than 25 colours: no room for runs
        self.assertEqual(stepped(many), many)

    def test_frame_fits_the_wisp(self):
        """50 colours at most, and one SLIP frame under the wisp's 1500 bytes."""
        w = WispDriver({})
        w.ser = object()
        w._write(_library_rgbs("deep-reds-purples"))
        frame = w._take_pending()
        self.assertLess(len(frame), 1500)
        self.assertLessEqual(len(stepped(_library_rgbs("amethyst"))), 50)
        self.assertEqual(frame, slip(osc_message(w.address, [c / 255 for rgb in stepped(_library_rgbs(
            "deep-reds-purples")) for c in rgb])))


if __name__ == "__main__":
    unittest.main()
