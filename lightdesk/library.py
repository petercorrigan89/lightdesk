"""The music library: what rekordbox knows about each of Peter's tracks, kept on the desk so the show can know a track's
structure before it plays ("knows the drop", part 1).

The laptop works it all out (laptop/rekordbox_sync.py reads rekordbox's own library, read-only, and sends only the
tracks that changed). The desk only stores it and answers questions about it. Nothing in here reads rekordbox's files,
needs a package beyond the standard library, or touches a light.

Per track, keyed by a stable id (laptop/rekordbox_sync.py: a hash of the audio file's size and its first MB, so the same
song matches across exports and on the stick he plays from):
    the beat grid     every beat's time (ms), its place in the bar (1-4, or 0 where rekordbox gave it none) and the
                      tempo there (BPM x 100)
    the phrases       rekordbox's phrase analysis, if it was on: mood (high, mid, low) and each phrase's first beat
                      and name (Intro, Up, Down, Chorus, Verse 1..6, Bridge, Outro), with rekordbox's own flags kept
                      raw so the numbered variants (Up 1/2/3, Intro 1/2) can be read later without a resync
    the cues          memory points and hot cues: time, slot (A-H, or none for a memory point), loop end, comment
    title, artist, length, BPM, file size, and where the audio sits on the laptop (for building fingerprints there)

Part 2 (recognising the playing track by its sound) stores its fingerprints in the fingerprints table, built on the
laptop and sent the same way. He sometimes rides the tempo fader far and plays two tracks over each other, so whatever
goes in there has to be tempo-robust; the table only says which method and version built each one.

How a sync goes (the laptop drives it, over the desk's HTTP port):
    GET  /api/library/manifest   every stored track's id and content hash
    POST /api/library/tracks     the new and changed tracks, a few dozen at a time
    POST /api/library/finish     the ids rekordbox still has (the rest go) and the laptop's counts; answers the summary
A track on the wire is a JSON object; the grid's three arrays travel as base64 of little-endian arrays (uint32 ms,
uint8 beat in bar, uint16 tempo), which is also how they are stored.
"""
import base64
import json
import logging
import re
import sqlite3
import threading
import time
from array import array
from datetime import datetime
from pathlib import Path

log = logging.getLogger("lightdesk")

SCHEMA = 1                  # a library with another schema is started afresh; the laptop then sends everything again
MAX_BEATS = 20000           # a 2-hour mix at 160 BPM is 19 200 beats
MAX_PHRASES = 400
MAX_CUES = 200
MAX_TEXT = 1000
MAX_TRACKS_PER_POST = 500
ID_RE = re.compile(r"^[0-9a-f]{24}$")
HASH_RE = re.compile(r"^[0-9a-f]{16,64}$")
MOODS = ("high", "mid", "low")
SLOTS = ("A", "B", "C", "D", "E", "F", "G", "H")
PHRASE_FLAGS = ("k1", "k2", "k3", "b", "beat2", "beat3", "beat4", "fill", "beat_fill")

_TABLES = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tracks (
    id TEXT PRIMARY KEY,
    hash TEXT NOT NULL,
    title TEXT NOT NULL,
    artist TEXT NOT NULL,
    length_ms INTEGER,
    bpm REAL,
    file_size INTEGER,
    laptop_path TEXT,
    beats_ms BLOB NOT NULL,
    beat_in_bar BLOB NOT NULL,
    tempo BLOB NOT NULL,
    mood TEXT,
    end_beat INTEGER,
    phrases TEXT,
    cues TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS fingerprints (
    track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    method TEXT NOT NULL,
    version INTEGER NOT NULL,
    data BLOB NOT NULL,
    built REAL NOT NULL,
    PRIMARY KEY (track_id, method)
);
"""


class BadTrack(ValueError):
    """A track from the laptop that doesn't hold together; it's turned away on its own, the rest still go in."""


def _array(kind: str, b64, what: str) -> array:
    try:
        raw = base64.b64decode(b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise BadTrack(f"{what} isn't base64") from e
    a = array(kind)
    if len(raw) % a.itemsize:
        raise BadTrack(f"{what} has a broken length")
    a.frombytes(raw)
    if array("H", [1]).tobytes()[0] != 1:      # (stored little-endian whatever the machine; the Pi and laptop both are)
        a.byteswap()
    return a


def _text(v, what: str, allow_none: bool = False) -> str | None:
    if v is None and allow_none:
        return None
    if not isinstance(v, str) or len(v) > MAX_TEXT:
        raise BadTrack(f"{what} isn't a short text")
    return v


def _int(v, what: str, lo: int = 0, hi: int = 2**53, allow_none: bool = False) -> int | None:
    if v is None and allow_none:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise BadTrack(f"{what} isn't a whole number from {lo} to {hi}")
    return v


def check_track(t) -> dict:
    """A track from the laptop, checked all the way through, as the row it becomes. Raises BadTrack."""
    if not isinstance(t, dict):
        raise BadTrack("not an object")
    tid = t.get("id")
    if not isinstance(tid, str) or not ID_RE.match(tid):
        raise BadTrack("no proper id")
    h = t.get("hash")
    if not isinstance(h, str) or not HASH_RE.match(h):
        raise BadTrack("no proper hash")
    grid = t.get("grid") or {}
    if not isinstance(grid, dict):
        raise BadTrack("grid isn't an object")
    ms, bar, tempo = (_array("I", grid.get("ms"), "grid times"), _array("B", grid.get("bar"), "beats in bar"),
                      _array("H", grid.get("tempo"), "grid tempo"))
    if not len(ms) == len(bar) == len(tempo) or len(ms) > MAX_BEATS:
        raise BadTrack("grid arrays don't match")
    if any(b > a for a, b in zip(ms[1:], ms)):
        raise BadTrack("grid times go backwards")
    if any(b > 4 for b in bar):                 # (0: rekordbox gave it no place in the bar; seen once in his library)
        raise BadTrack("beat in bar outside 0-4")
    mood = end_beat = phrases = None
    ph = t.get("phrases")
    if ph is not None:
        if not isinstance(ph, dict) or ph.get("mood") not in MOODS:
            raise BadTrack("phrases without a mood")
        end_beat = _int(ph.get("end_beat"), "phrase end", 0, 65535)
        items = ph.get("list")
        if not isinstance(items, list) or not 0 < len(items) <= MAX_PHRASES:
            raise BadTrack("phrase list missing or too long")
        phrases, last = [], 0
        for p in items:
            if not isinstance(p, dict):
                raise BadTrack("phrase isn't an object")
            beat = _int(p.get("beat"), "phrase beat", 0, 65535)
            if beat < last:
                raise BadTrack("phrases out of order")
            last = beat
            row = {"beat": beat, "kind": _int(p.get("kind"), "phrase kind", 0, 65535),
                   "name": _text(p.get("name"), "phrase name")}
            for k in PHRASE_FLAGS:
                if k in p:
                    row[k] = _int(p[k], f"phrase {k}", 0, 65535)
            phrases.append(row)
        mood = ph["mood"]
    cues_in = t.get("cues", [])
    if not isinstance(cues_in, list) or len(cues_in) > MAX_CUES:
        raise BadTrack("cue list isn't a list or is too long")
    cues = []
    for c in cues_in:
        if not isinstance(c, dict) or (c.get("slot") is not None and c.get("slot") not in SLOTS):
            raise BadTrack("cue isn't an object with a proper slot")
        cues.append({"ms": _int(c.get("ms"), "cue time", 0, 2**31), "slot": c.get("slot"),
                     "loop_ms": _int(c.get("loop_ms"), "loop end", 0, 2**31, allow_none=True),
                     "comment": _text(c.get("comment", ""), "cue comment")})
    bpm = t.get("bpm")
    if bpm is not None and (isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not 0 <= bpm < 1000):
        raise BadTrack("bpm isn't a tempo")
    return {"id": tid, "hash": h, "title": _text(t.get("title", ""), "title"),
            "artist": _text(t.get("artist", ""), "artist"),
            "length_ms": _int(t.get("length_ms"), "length", allow_none=True), "bpm": bpm,
            "file_size": _int(t.get("file_size"), "file size", allow_none=True),
            "laptop_path": _text(t.get("laptop_path"), "laptop path", allow_none=True),
            "beats_ms": ms.tobytes(), "beat_in_bar": bar.tobytes(), "tempo": tempo.tobytes(),
            "mood": mood, "end_beat": end_beat, "phrases": json.dumps(phrases) if phrases is not None else None,
            "cues": json.dumps(cues), "updated": time.time()}


class Library:
    """The library on the desk, in one SQLite file. Each call opens its own connection, so the server can run them off
    its event loop (asyncio.to_thread); one lock keeps writes to one at a time."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._write = threading.Lock()
        self._ready = False

    def _db(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA foreign_keys = ON")
        if not self._ready:
            with self._write:
                self._prepare(db)
            self._ready = True
        return db

    def _prepare(self, db: sqlite3.Connection) -> None:
        db.executescript(_TABLES)
        row = db.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
        if row is None or row[0] != str(SCHEMA):
            if row is not None:
                log.warning("Music library had schema %s; starting it afresh (the laptop sends it all again)", row[0])
            with db:
                db.execute("DELETE FROM fingerprints")
                db.execute("DELETE FROM tracks")
                db.execute("DELETE FROM meta")
                db.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA),))

    def _meta(self, db, key: str, default=None):
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    # --- The sync, driven by the laptop -----------------------------------------------------------------------------

    def manifest(self) -> dict:
        db = self._db()
        try:
            return {"schema": SCHEMA, "tracks": dict(db.execute("SELECT id, hash FROM tracks"))}
        finally:
            db.close()

    def put_tracks(self, tracks) -> dict:
        """Store new and changed tracks, all in one step. A track that doesn't hold together is turned away, named in
        the answer, and the rest still go in."""
        if not isinstance(tracks, list) or len(tracks) > MAX_TRACKS_PER_POST:
            raise ValueError(f"expected a list of at most {MAX_TRACKS_PER_POST} tracks")
        rows, rejected = [], []
        for t in tracks:
            try:
                rows.append(check_track(t))
            except BadTrack as e:
                rejected.append({"id": t.get("id") if isinstance(t, dict) else None, "why": str(e)})
        cols = list(rows[0]) if rows else []
        db = self._db()
        try:
            with self._write, db:
                for r in rows:
                    db.execute("DELETE FROM fingerprints WHERE track_id = ? AND ? <> "
                               "COALESCE((SELECT hash FROM tracks WHERE id = ?), '')", (r["id"], r["hash"], r["id"]))
                    # (an upsert, not INSERT OR REPLACE: that deletes the row first, taking its fingerprints with it)
                    db.execute(f"INSERT INTO tracks ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
                               f"ON CONFLICT(id) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in cols[1:])}",
                               [r[c] for c in cols])
        finally:
            db.close()
        if rejected:
            log.warning("Music library: turned away %d track(s) from the laptop, e.g. %s", len(rejected), rejected[0])
        return {"stored": len(rows), "rejected": rejected}

    def finish(self, keep, stats) -> dict:
        """End of a sync: tracks rekordbox no longer has go, and the laptop's counts are kept for the summary."""
        if not isinstance(keep, list) or not keep or not all(isinstance(k, str) and ID_RE.match(k) for k in keep):
            raise ValueError("expected the list of ids rekordbox still has")
        if not isinstance(stats, dict) or len(json.dumps(stats)) > 4000:
            raise ValueError("expected a small object of counts")
        db = self._db()
        try:
            with self._write, db:
                db.execute("CREATE TEMP TABLE keep (id TEXT PRIMARY KEY)")
                db.executemany("INSERT OR IGNORE INTO keep VALUES (?)", [(k,) for k in keep])
                gone = db.execute("DELETE FROM tracks WHERE id NOT IN (SELECT id FROM keep)").rowcount
                db.execute("INSERT OR REPLACE INTO meta VALUES ('last_sync', ?)", (json.dumps(time.time()),))
                db.execute("INSERT OR REPLACE INTO meta VALUES ('laptop', ?)", (json.dumps(stats),))
        finally:
            db.close()
        if gone:
            log.info("Music library: %d track(s) no longer in rekordbox were dropped", gone)
        return self.summary()

    # --- What the app and the show ask -----------------------------------------------------------------------------

    def summary(self) -> dict:
        """The Library line for the app: how many tracks, how many with phrases, when the laptop last synced."""
        if not self.path.exists():
            return {"tracks": 0, "with_phrases": 0, "with_grid": 0, "last_sync": None, "laptop": {}}
        db = self._db()
        try:
            n, phrased, gridded = db.execute(
                "SELECT COUNT(*), COUNT(mood), COALESCE(SUM(LENGTH(beats_ms) > 0), 0) FROM tracks").fetchone()
            last = self._meta(db, "last_sync")
            return {"tracks": n, "with_phrases": phrased, "with_grid": gridded,
                    "last_sync": datetime.fromtimestamp(last).isoformat(timespec="seconds") if last else None,
                    "laptop": self._meta(db, "laptop", {})}
        finally:
            db.close()

    def track(self, track_id: str) -> dict | None:
        """One track as the show uses it: plain lists for the grid, phrases and cues. None if it isn't here."""
        db = self._db()
        try:
            db.row_factory = sqlite3.Row
            r = db.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        finally:
            db.close()
        if r is None:
            return None
        out = {k: r[k] for k in ("id", "hash", "title", "artist", "length_ms", "bpm", "file_size", "laptop_path")}
        for key, kind in (("beats_ms", "I"), ("beat_in_bar", "B"), ("tempo", "H")):
            out[key] = _array(kind, base64.b64encode(r[key]), key).tolist()
        out["phrases"] = ({"mood": r["mood"], "end_beat": r["end_beat"], "list": json.loads(r["phrases"])}
                          if r["mood"] else None)
        out["cues"] = json.loads(r["cues"])
        return out
