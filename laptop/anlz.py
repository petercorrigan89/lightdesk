"""Reads rekordbox's analysis files (ANLZ0000.DAT and .EXT): the beat grid, the cues, the phrases and the audio path.

Only the tags the desk uses are read; waveforms and anything unknown are stepped over, so a newer rekordbox that adds
tags still reads. The layout is public: Deep Symmetry's analysis notes
(https://djl-analysis.deepsymmetry.org/rekordbox-export-analysis/anlz.html), as pyrekordbox 0.5.0 also reads it.
All numbers in the files are big-endian. Nothing here writes anywhere.

    PQTZ (.DAT)   beat grid: per beat, its place in the bar (1-4), the tempo there (BPM x 100) and its time (ms)
    PCOB          cues: hot cues (slot 1 = A) and memory points, time and loop end (ms)
    PCO2 (.EXT)   the same cues with the comments he typed
    PPTH          where the audio file is
    PSSI (.EXT)   phrases, only if phrase analysis was on. A stick export scrambles it with a known XOR mask; the
                  laptop's own library doesn't. Both are read.
"""
import struct

XOR_MASK = bytes.fromhex("CB E1 EE FA E5 EE AD EE E9 D2 E9 EB E1 E9 F3 E8 E9 F4 E1")
MOODS = {1: "high", 2: "mid", 3: "low"}
# Phrase names by mood (Deep Symmetry's table). High-mood Intro, Up, Chorus and Outro come in numbered variants picked
# by the entry's flags (k1, k2, k3, b); the flags are kept raw with each phrase so part 3 can name the variants.
PHRASE_NAMES = {
    "high": {1: "Intro", 2: "Up", 3: "Down", 5: "Chorus", 6: "Outro"},
    "mid": {1: "Intro", 2: "Verse 1", 3: "Verse 2", 4: "Verse 3", 5: "Verse 4", 6: "Verse 5", 7: "Verse 6",
            8: "Bridge", 9: "Chorus", 10: "Outro"},
    "low": {1: "Intro", 2: "Verse 1", 3: "Verse 1", 4: "Verse 1", 5: "Verse 2", 6: "Verse 2", 7: "Verse 2",
            8: "Bridge", 9: "Chorus", 10: "Outro"},
}


class AnlzError(ValueError):
    """Not an analysis file, or one cut short."""


def _u16(b: bytes, at: int) -> int:
    return struct.unpack_from(">H", b, at)[0]


def _u32(b: bytes, at: int) -> int:
    return struct.unpack_from(">I", b, at)[0]


def tags(data: bytes):
    """Each tag in the file as (fourcc, bytes of the whole tag, header included)."""
    if data[:4] != b"PMAI" or len(data) < 28:
        raise AnlzError("not a rekordbox analysis file")
    at = _u32(data, 4)
    end = min(_u32(data, 8), len(data))
    if not 12 <= at <= end:
        raise AnlzError("analysis file header doesn't add up")
    while at + 12 <= end:
        len_tag = _u32(data, at + 8)
        if len_tag < 12 or at + len_tag > len(data):
            raise AnlzError(f"tag at byte {at} runs past the end")
        yield data[at:at + 4].decode("latin-1"), data[at:at + len_tag]
        at += len_tag


def beat_grid(tag: bytes) -> list[tuple[int, int, int]]:
    """PQTZ: [(beat in bar, tempo x 100, ms), ...]. Beat in bar is 1-4, or 0 where rekordbox gave it none."""
    count = _u32(tag, 20)
    if 24 + 8 * count > len(tag):
        raise AnlzError("beat grid cut short")
    out = [struct.unpack_from(">HHI", tag, 24 + 8 * i) for i in range(count)]
    if any(b > 4 for b, _, _ in out):
        raise AnlzError("beat grid with a beat outside 0-4 in the bar")
    return out


def _loop(t: int) -> int | None:
    return None if t in (0xFFFFFFFF, 0) else t


def cues_pcob(tag: bytes) -> list[dict]:
    """PCOB: [{"ms", "hot" (0 memory, 1 = A ...), "loop_ms"}, ...]."""
    count, out, at = _u16(tag, 18), [], _u32(tag, 4)
    for _ in range(count):
        if tag[at:at + 4] != b"PCPT":
            raise AnlzError("cue entry isn't PCPT")
        out.append({"hot": _u32(tag, at + 12), "ms": _u32(tag, at + 32), "loop_ms": _loop(_u32(tag, at + 36)),
                    "comment": ""})
        at += _u32(tag, at + 8)
    return out


def cues_pco2(tag: bytes) -> list[dict]:
    """PCO2: as PCOB, with the comment typed in rekordbox."""
    count, out, at = _u16(tag, 16), [], _u32(tag, 4)
    for _ in range(count):
        if tag[at:at + 4] != b"PCP2":
            raise AnlzError("cue entry isn't PCP2")
        len_entry = _u32(tag, at + 8)
        comment = ""
        if len_entry >= 48:
            n = _u32(tag, at + 40)
            comment = tag[at + 44:at + 44 + n].decode("utf-16-be", "replace").rstrip("\x00")
        out.append({"hot": _u32(tag, at + 12), "ms": _u32(tag, at + 20), "loop_ms": _loop(_u32(tag, at + 24)),
                    "comment": comment})
        at += len_entry
    return out


def audio_path(tag: bytes) -> str:
    """PPTH: the audio file's path as rekordbox wrote it."""
    n = _u32(tag, 12)
    return tag[16:16 + n].decode("utf-16-be", "replace").rstrip("\x00")


def unmask_pssi(tag: bytes) -> bytes:
    """PSSI as written, or unscrambled if it came from a stick export (its mood then reads as nonsense)."""
    if 1 <= _u16(tag, 18) <= 3:
        return tag
    len_entries, version = _u16(tag, 16), _u16(tag, 12)
    start = version % len(XOR_MASK)
    out = bytearray(tag)
    for x in range(len(tag) - 18):
        out[18 + x] ^= (XOR_MASK[(x + start) % len(XOR_MASK)] + len_entries) & 0xFF
    return bytes(out)


def phrases(tag: bytes) -> dict:
    """PSSI: {"mood", "end_beat", "bank", "list": [{"beat", "kind", "name", flags...}, ...]}."""
    tag = unmask_pssi(tag)
    mood = MOODS.get(_u16(tag, 18))
    if mood is None:
        raise AnlzError("phrases with an unknown mood")
    entry_len = _u16(tag, 14) or 24
    count, at = _u16(tag, 16), _u32(tag, 4)
    if entry_len < 24 or at + count * entry_len > len(tag):
        raise AnlzError("phrases cut short")
    out = []
    for i in range(count):
        e = at + i * entry_len
        kind = _u16(tag, e + 4)
        out.append({"beat": _u16(tag, e + 2), "kind": kind, "name": PHRASE_NAMES[mood].get(kind, "Unknown"),
                    "k1": tag[e + 7], "k2": tag[e + 9], "b": tag[e + 11], "beat2": _u16(tag, e + 12),
                    "beat3": _u16(tag, e + 14), "beat4": _u16(tag, e + 16), "k3": tag[e + 19], "fill": tag[e + 21],
                    "beat_fill": _u16(tag, e + 22)})
    return {"mood": mood, "end_beat": _u16(tag, 26), "bank": tag[30], "list": out}


def read(dat: bytes | None, ext: bytes | None) -> dict:
    """What the desk needs from one track's .DAT and .EXT (either may be missing):
    {"grid": [(bar, tempo, ms)...] or [], "cues": [...], "phrases": {...} or None, "path": str or None}.
    Cues come from PCO2 when it's there (it has the comments), else PCOB. Anything wrong with a file, however it
    shows (a tag cut short, a nonsense count), comes out as AnlzError."""
    try:
        return _read(dat, ext)
    except AnlzError:
        raise
    except (struct.error, IndexError, ValueError, KeyError, OverflowError) as e:
        raise AnlzError(f"damaged analysis file ({type(e).__name__}: {e})") from e


def _read(dat: bytes | None, ext: bytes | None) -> dict:
    out = {"grid": [], "phrases": None, "path": None}
    pcob, pco2 = [], []
    for data in (dat, ext):
        if not data:
            continue
        for fourcc, tag in tags(data):
            if fourcc == "PQTZ" and not out["grid"]:
                out["grid"] = beat_grid(tag)
            elif fourcc == "PCOB":
                pcob += cues_pcob(tag)
            elif fourcc == "PCO2":
                pco2 += cues_pco2(tag)
            elif fourcc == "PPTH" and not out["path"]:
                out["path"] = audio_path(tag)
            elif fourcc == "PSSI" and out["phrases"] is None:
                out["phrases"] = phrases(tag)
    out["cues"] = sorted(pco2 or pcob, key=lambda c: (c["ms"], c["hot"]))
    return out
