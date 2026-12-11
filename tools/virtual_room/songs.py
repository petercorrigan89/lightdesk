"""The virtual room's song list: songs prepared once, kept, and switched between instantly.

The page decodes each music file (the browser reads MP3, M4A, FLAC... at the listener's 48 kHz) and sends it here as
16-bit stereo PCM. Each is kept as songs/<id>.npy (id: a hash of the sound, so the same song added twice is one entry)
and listed in songs/list.json with its name and which one is playing. The list outlives a page reload and a server
restart; the desks load a song straight from its .npy, and the page gets the same sound back from /api/songs/<id>.pcm
(no second decode), so switching songs needs no reading or decoding of music files.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

RATE = 48000                # the listener's rate (lightdesk/audio.py RATE): songs arrive at it
MAX_SONGS = 60              # each is about 11 MB a minute on disk; a list this long is plenty for testing


class SongList:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.file = folder / "list.json"
        self.songs: list[dict] = []
        self.current: str | None = None
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            self.songs = [s for s in d.get("songs", []) if isinstance(s, dict) and self._ok(s.get("id"))]
            self.current = d.get("current") if any(s["id"] == d.get("current") for s in self.songs) else None
        except (OSError, ValueError, AttributeError):
            pass

    def _ok(self, sid) -> bool:
        return isinstance(sid, str) and len(sid) == 16 and all(c in "0123456789abcdef" for c in sid) \
            and (self.folder / f"{sid}.npy").is_file()

    def path(self, sid: str) -> Path:
        return self.folder / f"{sid}.npy"

    def get(self, sid: str) -> dict | None:
        return next((s for s in self.songs if s["id"] == sid), None)

    def entry(self, sid: str) -> dict:
        """A song as the room and the page see it (the desks need its file's path)."""
        s = self.get(sid)
        return {**s, "path": str(self.path(sid))}

    def listing(self) -> dict:
        return {"songs": list(self.songs), "current": self.current}

    def add(self, data: bytes, name: str) -> dict:
        """Keep a song (16-bit stereo PCM at RATE). Added at the end of the list, or found if it is there already."""
        sid = hashlib.sha1(data).hexdigest()[:16]
        path = self.path(sid)
        if not path.exists():
            pcm = np.frombuffer(data, dtype="<i2")
            pcm = pcm[: len(pcm) // 2 * 2].reshape(-1, 2)
            tmp = path.with_suffix(".part.npy")
            np.save(tmp, pcm)
            os.replace(tmp, path)
        have = self.get(sid)
        if have is None:
            if len(self.songs) >= MAX_SONGS:
                raise ValueError(f"the list holds {MAX_SONGS} songs: remove some first")
            have = {"id": sid, "name": name[:200] or "song", "seconds": round(path.stat().st_size / 4 / RATE, 2)}
            self.songs.append(have)
            self._write()
        return have

    def select(self, sid: str) -> dict:
        if self.get(sid) is None:
            raise KeyError(sid)
        self.current = sid
        self._write()
        return self.entry(sid)

    def remove(self, sid: str, in_use: bool = False) -> None:
        """Off the list; its sound file goes too unless something still uses it (a desk playing it)."""
        self.songs = [s for s in self.songs if s["id"] != sid]
        if self.current == sid:
            self.current = None
        self._write()
        if not in_use:
            self.path(sid).unlink(missing_ok=True)

    def move(self, sid: str, to: int) -> None:
        s = self.get(sid)
        if s is None:
            return
        self.songs.remove(s)
        self.songs.insert(max(0, min(to, len(self.songs))), s)
        self._write()

    def pcm_parts(self, sid: str, chunk: int = 1 << 20):
        """The song's raw PCM (what the page plays), read from its .npy past the header, in pieces."""
        with open(self.path(sid), "rb") as f:
            major, _ = np.lib.format.read_magic(f)
            if major == 1:
                np.lib.format.read_array_header_1_0(f)
            else:
                np.lib.format.read_array_header_2_0(f)
            while True:
                b = f.read(chunk)
                if not b:
                    return
                yield b

    def _write(self) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"songs": self.songs, "current": self.current}, indent=1), encoding="utf-8")
        os.replace(tmp, self.file)
