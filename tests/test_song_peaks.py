"""The song reader tells a song's big parts from the rest of it (16 Nov 2026).

Fed four real songs from Peter's library (the virtual room's cache), it called 69-94% of each song "peak": it judged
each bar against a running average that started at the quiet intro and took minutes to catch up, so every bar after
the first drop read as well above average. Hype then sat at its top for the whole song ("felt pretty similar all the
time", 11 Nov). Now a peak is a bar near the top of the song's own usual range (its recent bars), and it holds there.

Here, a made-up song with the shape of a dance track, as the listener's slow energy (phrase) reads one: an intro, then
grooves and drops in turn, a breakdown between them. The drops must read peak, the grooves and the breakdown not.
(The first groove is left out: straight after the intro it is the biggest part heard yet, and the reader can't know
a drop is coming. Every groove after it must read groove.)

No lights contacted, nothing heard. Under a second.
"""
import unittest

from lightdesk.audio import Features
from lightdesk.song import SongReader

BEAT = 0.5          # 120 bpm: a bar every 2 s
STEP = 0.05


def shape():
    """(seconds, phrase, bass, name) for each part: what a real track gave the listener (song ffca74, 16 Nov)."""
    return [(30, 0.40, 0.2, "intro"), (64, 0.78, 0.8, "groove"), (64, 0.93, 0.9, "drop"), (48, 0.78, 0.8, "groove"),
            (24, 0.45, 0.03, "breakdown"), (64, 0.93, 0.9, "drop"), (64, 0.80, 0.8, "groove")]


def play(reader: SongReader, parts=None, song=0, t=0.0) -> dict:
    """Plays the song through the reader; for each part, the share of its second half read as each section."""
    seen = {}
    for k, (secs, phrase, bass, name) in enumerate(parts or shape()):
        part = f"{k}:{name}"
        for i in range(int(secs / STEP)):
            wobble = 0.03 * ((i // 20) % 3 - 1)          # a little bar-to-bar movement
            f = Features(active=True, t=t, silent=False, energy=phrase + wobble, phrase=phrase + wobble,
                         section=phrase, bass=bass, mids=0.5, highs=0.4, beat_period=BEAT, beat_confidence=0.9,
                         beat_anchor=0.0, bpm=120.0, drive=bass, perc=0.6, song=song)
            reader.update(t, f)
            if i * STEP >= secs / 2:
                seen.setdefault(part, {}).setdefault(reader.section, 0)
                seen[part][reader.section] += 1
            t += STEP
    return {p: {s: n / sum(c.values()) for s, n in c.items()} for p, c in seen.items()}


class SongPeaks(unittest.TestCase):
    def test_drops_read_peak_and_grooves_do_not(self):
        got = play(SongReader())
        for part, shares in got.items():
            peak = shares.get("peak", 0.0) + shares.get("reset", 0.0)
            if part == "1:groove":
                continue
            if part.endswith("drop"):
                self.assertGreater(peak, 0.8, f"{part} should read as a peak: {shares}")
            else:
                self.assertLess(shares.get("peak", 0.0), 0.2, f"{part} should not read as a peak: {shares}")

    def test_a_gentler_song_after_a_banger_has_peaks_of_its_own(self):
        """Each song is judged by its own range: the last song's bars are forgotten when a new one starts."""
        reader = SongReader()
        play(reader)
        gentle = [(20, 0.50, 0.2, "intro"), (40, 0.72, 0.6, "groove"), (40, 0.84, 0.8, "drop")]
        got = play(reader, gentle, song=1, t=1000.0)
        self.assertLess(max(reader.levels), 0.9)                 # none of the banger's drops (0.93) left
        self.assertGreater(got["2:drop"].get("peak", 0.0) + got["2:drop"].get("reset", 0.0), 0.8, got["2:drop"])


if __name__ == "__main__":
    unittest.main()
