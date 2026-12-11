"""Holds in a recording of sent frames, shared by bar_smoothness and bulb_smoothness.

Only changed frames are sent, plus the unchanged one again each keep-alive, so a frame equal to the one before it is a
keep-alive and a run of them is a hold: the colour stood still. Reads numbers only: no lights contacted.
"""
import statistics as st


def holds(times, changed):
    """Keep-alives, and each hold's length in seconds (from the last change before it to the next change, or the end).

    times: when each frame went; changed: for each frame after the first, whether it differs from the one before it.
    """
    keep_alives = sum(1 for c in changed if not c)
    lengths, start = [], None
    for k, c in enumerate(changed, start=1):
        if not c and start is None:
            start = times[k - 1]                     # the change this hold stands on
        elif c and start is not None:
            lengths.append(times[k] - start)
            start = None
    if start is not None:
        lengths.append(times[-1] - start)
    return keep_alives, lengths


def describe(times, changed) -> str:
    """One line: the keep-alive count, the hold count and how long the holds were."""
    keep_alives, lengths = holds(list(times), list(changed))
    line = f"{keep_alives} keep-alives, {len(lengths)} holds"
    if lengths:
        line += f" (median {st.median(lengths):.1f} s, max {max(lengths):.1f} s)"
    return line
