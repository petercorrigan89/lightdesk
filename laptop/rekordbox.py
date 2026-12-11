"""Reads rekordbox 6's own library on the laptop, without ever writing to it, even while rekordbox is open.

master.db is SQLCipher (an encrypted SQLite) in WAL mode: recent changes sit in master.db-wal until rekordbox folds them
in. So the two files are copied, as plain file reads, into a folder of the sync's own, and only the copy is opened.
If rekordbox changes either file during the copy, the copy is thrown away and taken again. rekordbox's files are
never opened by SQLite at all, so no lock of ours can ever get in its way.

The key is rekordbox's published one, as pyrekordbox carries it (pyrekordbox.utils.deobfuscate).
"""
import os
import shutil
import sqlite3
import time
from pathlib import Path

DB_FILES = ("master.db", "master.db-wal")
# djmdCue.Kind: 0 a memory point, else a hot cue slot (rekordbox skips 4)
HOT_SLOTS = {1: "A", 2: "B", 3: "C", 5: "D", 6: "E", 7: "F", 8: "G", 9: "H"}


class Busy(RuntimeError):
    """rekordbox kept changing its library while it was being copied; try again next run."""


def default_dir() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Pioneer" / "rekordbox"


def stamp(rb_dir: Path) -> list:
    """Size and modified time of master.db and its WAL: changes whenever rekordbox saves anything."""
    out = []
    for name in DB_FILES:
        try:
            st = (rb_dir / name).stat()
            out.append([name, st.st_size, st.st_mtime_ns])
        except FileNotFoundError:
            out.append([name, None, None])
    return out


def snapshot(rb_dir: Path, into: Path, tries: int = 5, wait: float = 2.0) -> Path:
    """Copy master.db (and its WAL, if there is one) into `into`, consistently. Returns the copy's path."""
    into.mkdir(parents=True, exist_ok=True)
    for _ in range(tries):
        before = stamp(rb_dir)
        if before[0][1] is None:
            raise FileNotFoundError(f"no master.db in {rb_dir}")
        try:
            for name, size, _mtime in before:
                target = into / name
                target.unlink(missing_ok=True)
                if size is not None:
                    shutil.copyfile(rb_dir / name, target)
        except FileNotFoundError:
            pass            # the WAL folded in and went while it was being copied: rekordbox was saving, so again
        else:
            (into / "master.db-shm").unlink(missing_ok=True)
            if stamp(rb_dir) == before:
                return into / "master.db"
        time.sleep(wait)
    raise Busy("rekordbox kept saving while its library was being copied")


def open_copy(path: Path) -> sqlite3.Connection:
    """The copied master.db, unlocked with rekordbox's key, checked whole."""
    import sqlcipher3                                   # (laptop only: laptop/requirements.txt)
    from pyrekordbox.masterdb.database import BLOB
    from pyrekordbox.utils import deobfuscate
    db = sqlcipher3.connect(str(path))
    db.execute(f"PRAGMA key = '{deobfuscate(BLOB)}'")
    ok = db.execute("PRAGMA quick_check").fetchone()[0]
    if ok != "ok":
        db.close()
        raise Busy(f"the copy of rekordbox's library didn't check out ({ok})")
    return db


def read_tracks(db) -> list[dict]:
    """Every track in the collection, with its cues from the database (the cues he sees in rekordbox)."""
    cues: dict = {}
    for cid, in_ms, out_ms, kind, comment in db.execute(
            "SELECT ContentID, InMsec, OutMsec, Kind, Comment FROM djmdCue WHERE rb_local_deleted = 0"):
        if in_ms is None or in_ms < 0:
            continue
        cues.setdefault(str(cid), []).append({
            "ms": int(in_ms), "slot": HOT_SLOTS.get(kind) if kind else None,
            "loop_ms": int(out_ms) if out_ms is not None and out_ms > 0 else None, "comment": comment or ""})
    tracks = []
    for cid, path, title, artist, length, bpm, size, anlz in db.execute(
            "SELECT c.ID, c.FolderPath, c.Title, a.Name, c.Length, c.BPM, c.FileSize, c.AnalysisDataPath "
            "FROM djmdContent c LEFT JOIN djmdArtist a ON a.ID = c.ArtistID WHERE c.rb_local_deleted = 0"):
        tracks.append({"rb_id": str(cid), "path": path or "", "title": title or "", "artist": artist or "",
                       "length_ms": int(length) * 1000 if length else None,
                       "bpm": round(bpm / 100, 2) if bpm else None, "file_size": int(size) if size else None,
                       "anlz": anlz or "",
                       "cues": sorted(cues.get(str(cid), []), key=lambda c: (c["ms"], c["slot"] or ""))})
    return tracks
