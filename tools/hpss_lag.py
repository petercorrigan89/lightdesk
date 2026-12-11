"""MUS-08's probe: how long after a held note starts the listener's drums-versus-held-notes split (sensing.Separator)
calls it held. Measured, not estimated: a held note (a 220 Hz tone and its harmonics) starts at a known moment over a
quiet hiss, and the real Listener hears it block by block (audio.BLOCK, ~21 ms) as it hears the line in.

Three moments, each the end of the first block where it is true, after the note's start:
    heard     the note's bins carry 10x the hiss's power: the 85 ms look (audio.LONG) has the note in it
    held      once heard, the separator gives the note's bins more held power than hit power. Until then a new note
              counts as a hit: its bins stand far above the median of the looks before it
    settled   the listener's smoothed share (Features.perc_share, an EMA) has come down half way from the hiss to the note

held - heard is the separator's own lag (the median of its last 9 looks has to fill with the note); heard is the look's.
No sound: the note is numbers handed to the listener, never played.

    python -m tools.hpss_lag            # the three, in ms, from one run
"""
import sys

import numpy as np

from lightdesk import audio

NOTE_AT = 2.0       # Claude's pick: two seconds of hiss first, so the listener's ranges and smoothing have settled
AFTER = 1.5         # Claude's pick: listen this long after; the smoothed share settles well inside it (EMA 0.3 s)
NOTE_HZ = 220.0     # Claude's pick: a low voice's note, with harmonics up to 1.1 kHz, inside the held-note range
HISS = 0.01         # Claude's pick: about -40 dBFS of hiss: over the line's quiet gate (audio.LINE_QUIET), far under the note
TONE = 0.2          # Claude's pick: the note's level, about -14 dBFS, a loud line-level note (26 dB over the hiss).
                    # Measured: "heard" is the same from 0.05 to 0.5; "held" is 91 ms at 0.05-0.1 and 112 ms at
                    # 0.2-0.5, which is where the 90-110 ms range quoted in sensing.py comes from
HEARD = 10.0        # Claude's pick: the note's bins over the hiss's, in power (10 dB), to call the note in the look:
                    # well clear of the hiss's own wobble. Measured: any value from 2 to 1000 gives the same 27 ms,
                    # the end of the first block whose look holds the note, so the "~27 ms" doesn't rest on it


def signal(seed: int = 1) -> np.ndarray:
    rate = audio.RATE
    n = int((NOTE_AT + AFTER) * rate)
    t = np.arange(n) / rate
    x = HISS * np.random.default_rng(seed).standard_normal(n)
    on = t >= NOTE_AT
    x[on] += TONE * sum(np.sin(2 * np.pi * NOTE_HZ * k * (t[on] - NOTE_AT)) / k for k in range(1, 6))
    return x.astype(np.float32)


def measure(seed: int = 1) -> dict:
    """The three moments, in ms after the note starts (None if never), and what they were measured on."""
    listener = audio.Listener()
    sep = listener.separator
    seen: list = []

    def kept(spec):
        perc, harm = sep_call(spec)
        seen.append((spec ** 2, perc, harm))
        return perc, harm

    sep_call = sep.__call__
    listener.separator = kept
    x = signal(seed)
    freqs = np.fft.rfftfreq(audio.LONG, 1 / audio.RATE)
    bins = np.zeros(len(freqs), bool)
    for k in range(1, 6):
        bins[np.argmin(abs(freqs - NOTE_HZ * k))] = True
    ends, shares = [], []
    for i in range(0, len(x) - audio.BLOCK + 1, audio.BLOCK):
        block = x[i:i + audio.BLOCK]
        before = len(seen)
        listener._analyse(block, "line in", np.stack([block, block], axis=1))
        if len(seen) > before:
            ends.append((i + audio.BLOCK) / audio.RATE)
            shares.append(listener.split["share"])
    assert len(ends) == len(seen), "the probe lost track of the listener's blocks"
    hiss = np.mean([p[bins].sum() for (p, _, _), e in zip(seen, ends) if e < NOTE_AT])
    heard = held = settled = None
    hiss_share = shares[max(k for k, e in enumerate(ends) if e < NOTE_AT)]
    for (p, perc, harm), e, share in zip(seen, ends, shares):
        if e < NOTE_AT:
            continue
        if heard is None and p[bins].sum() > HEARD * hiss:
            heard = e
        if held is None and heard is not None and harm[bins].sum() > perc[bins].sum():
            held = e
        if settled is None and held is not None and share < hiss_share - 0.5 * (hiss_share - shares[-1]):
            settled = e

    def ms(when):
        return None if when is None else round((when - NOTE_AT) * 1000)
    return {"heardMs": ms(heard), "heldMs": ms(held), "separatorLagMs": None if None in (heard, held) else ms(held) - ms(heard),
            "settledMs": ms(settled), "blockMs": round(audio.BLOCK / audio.RATE * 1000, 1),
            "lookMs": round(audio.LONG / audio.RATE * 1000, 1), "separatorFrames": sep.history.maxlen}


def main() -> int:
    m = measure()
    print(f"a held note, from its start (each to the end of a {m['blockMs']} ms block):")
    print(f"  heard   {m['heardMs']} ms   in the {m['lookMs']} ms look")
    print(f"  held    {m['heldMs']} ms   the separator calls it held ({m['separatorLagMs']} ms of that is its own "
          f"lag: the median of its last {m['separatorFrames']} looks)")
    print(f"  settled {m['settledMs']} ms   the smoothed share (Features.perc_share) half way there")
    return 0


if __name__ == "__main__":
    sys.exit(main())
