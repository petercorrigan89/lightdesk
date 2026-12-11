"""A track's stable id: a hash of its audio data, not of its tags.

The id is the length of the audio data plus its first MB, so the same song matches across exports and on the stick he
plays from (rekordbox copies the files byte for byte). Tags and cover art sit at the start of most files, so hashing the
file's first MB would change the id whenever a title or a picture is edited; this finds where the audio itself starts
and ends instead:
    MP3    after the ID3v2 tag; before an ID3v1 or APE tag at the end
    WAV    the "data" chunk          AIFF   the "SSND" chunk
    FLAC   after the metadata blocks (tags and pictures live there)
    M4A    the "mdat" box (tags live in "moov")
Anything else: the whole file.
"""
import hashlib
import struct
from pathlib import Path

ID_BYTES = 1024 * 1024
SCHEME = 2                  # the cache on the laptop is keyed by this, so a change of scheme recomputes every id


def _chunks(f, start: int, end: int, big_endian: bool, pad: bool):
    """RIFF/AIFF chunks: (id, data offset, data size)."""
    at = start
    while at + 8 <= end:
        f.seek(at)
        head = f.read(8)
        if len(head) < 8:
            return
        cid, size = head[:4], struct.unpack(">I" if big_endian else "<I", head[4:])[0]
        yield cid, at + 8, size
        at += 8 + size + (size & 1 if pad else 0)


def audio_span(path: Path) -> tuple[int, int]:
    """(start, end) of the audio data in the file, in bytes. A file whose layout doesn't add up (cut short, damaged)
    counts as all audio, so it still gets an id and never stops the sync; raises OSError only if it can't be read."""
    size = path.stat().st_size
    try:
        return _audio_span(path, size)
    except (struct.error, IndexError, ValueError, OverflowError):
        return 0, size


def _audio_span(path: Path, size: int) -> tuple[int, int]:
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
            for cid, at, n in _chunks(f, 12, size, big_endian=False, pad=True):
                if cid == b"data":
                    return at, min(at + n, size)
        elif head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
            for cid, at, n in _chunks(f, 12, size, big_endian=True, pad=True):
                if cid == b"SSND":
                    return min(at + 8, size), min(at + n, size)     # (after its offset and block size fields)
        elif head[:4] == b"fLaC":
            at = 4
            while at + 4 <= size:
                f.seek(at)
                b = f.read(4)
                at += 4 + int.from_bytes(b[1:4], "big")
                if b[0] & 0x80:                                       # the last metadata block
                    return min(at, size), size
        elif head[4:8] == b"ftyp":
            at = 0
            while at + 8 <= size:
                f.seek(at)
                h = f.read(16)
                n, kind, header = struct.unpack(">I", h[:4])[0], h[4:8], 8
                if n == 1:
                    n, header = struct.unpack(">Q", h[8:16])[0], 16
                elif n == 0:
                    n = size - at
                if n < header:
                    break
                if kind == b"mdat":
                    return at + header, min(at + n, size)
                at += n
        else:
            start, end = 0, size
            if head[:3] == b"ID3" and len(head) >= 10:
                f.seek(0)
                h = f.read(10)
                start = 10 + ((h[6] & 0x7F) << 21 | (h[7] & 0x7F) << 14 | (h[8] & 0x7F) << 7 | (h[9] & 0x7F))
                if h[5] & 0x10:
                    start += 10                                       # a footer after the tag
            if end - start >= 128:
                f.seek(end - 128)
                if f.read(3) == b"TAG":
                    end -= 128
            if end - start >= 32:
                f.seek(end - 32)
                foot = f.read(32)
                if foot[:8] == b"APETAGEX":
                    end -= struct.unpack("<I", foot[12:16])[0] + (32 if struct.unpack("<I", foot[20:24])[0] & 0x80000000
                                                                  else 0)
            if 0 <= start < end:
                return start, end
    return 0, size


def track_id(path: Path) -> str:
    start, end = audio_span(path)
    h = hashlib.sha1(b"lightdesk-track-2")
    h.update((end - start).to_bytes(8, "big"))
    with open(path, "rb") as f:
        f.seek(start)
        h.update(f.read(min(ID_BYTES, end - start)))
    return h.hexdigest()[:24]
