"""Keeps the desk's music library in step with rekordbox on this laptop, in the background, with nothing to do by hand.

Windows runs this every ten minutes (laptop/setup-rekordbox-sync.ps1 sets that up, once). Each run:
  1. If rekordbox hasn't saved anything since the last run that reached the desk, stops there (a few milliseconds).
     Every six hours it does a full check anyway, so a desk that lost its library gets it back.
  2. If the desk doesn't answer on any of its addresses (cable, Wi-Fi, Tailscale: desks()), stops there too, having
     read nothing.
  3. While rekordbox is open it saves often (play history), so then it looks at most every 30 minutes.
  4. Copies rekordbox's library database and reads the copy (laptop/rekordbox.py); never writes to rekordbox's files.
  5. For each track: its stable id (laptop/audio_id.py) and its beat grid, phrases and cues (laptop/anlz.py). Both are
     cached by file size and time, so an unchanged track costs two file checks, not a read.
  6. Sends only the tracks that are new or changed, in small batches, then the list of everything rekordbox still has,
     so deleted tracks go (lightdesk/library.py describes the desk's side). A track whose audio can't be found right
     now (a drive unplugged) or whose analysis can't be read stays on the desk as it was; if more than a few percent
     are missing, nothing is deleted at all.
It runs at background priority (CPU and disk), one run at a time, and logs to its own folder.

By hand:  python -m laptop.rekordbox_sync [--desk http://<address>:8000 ...] [--full] [--dry-run]
          (with no --desk it tries the Pi on its cable, then its Wi-Fi, then over Tailscale: desks())
"""
import argparse
import base64
import ctypes
import gzip
import hashlib
import json
import logging
import logging.handlers
import os
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.request
from array import array
from pathlib import Path

from . import anlz, audio_id, rekordbox



def desks() -> list[str]:
    """Where the desk is, tried in this order: the Pi on its cable, on its Wi-Fi (its mesh node or the cable down), then
    over Tailscale (the laptop away from home). The first that answers gets the whole run. They come from the house's
    own file (house.json, lightdesk/housefiles.py) when this runs in the repo; the scheduled task's copy can't see the
    repo, so laptop/setup-rekordbox-sync.ps1 hands it them (--desk)."""
    from lightdesk import housefiles
    return housefiles.desk_urls()


FULL_EVERY = 6 * 3600           # seconds between full checks when nothing in rekordbox changed
OPEN_EVERY = 30 * 60            # seconds between looks while rekordbox is open and saving its play history
BATCH_TRACKS = 40
BATCH_BYTES = 64 * 1024         # JSON per post: unpacking holds Python's lock, ~5 ms on the Pi 3 (256 KB took 18-26 ms)
MISSING_LIMIT = 0.05            # more missing audio than this and nothing is deleted from the desk
TIMEOUT = 60
REACH_TIMEOUT = 5
log = logging.getLogger("rekordbox_sync")


def home() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "LightDesk" / "rekordbox-sync"


# --- Records ----------------------------------------------------------------------------------------------------------

def _b64(kind: str, values) -> str:
    a = array(kind, values)
    if sys.byteorder != "little":
        a.byteswap()
    return base64.b64encode(a.tobytes()).decode("ascii")


def encode_analysis(analysis: dict) -> dict:
    """The parts of the analysis files a record uses, in the form it uses them (and the cache keeps)."""
    grid, ph = analysis["grid"], analysis["phrases"]
    return {"grid": {"ms": _b64("I", [g[2] for g in grid]), "bar": _b64("B", [g[0] for g in grid]),
                     "tempo": _b64("H", [g[1] for g in grid])},
            "has_grid": bool(grid),
            "phrases": None if not ph or not ph["list"] else
            {"mood": ph["mood"], "end_beat": ph["end_beat"], "bank": ph["bank"], "list": ph["list"]},
            "cues": [{"ms": c["ms"], "slot": "ABCDEFGH"[c["hot"] - 1] if 1 <= c["hot"] <= 8 else None,
                      "loop_ms": c["loop_ms"], "comment": c["comment"]} for c in analysis["cues"]]}


def record(tid: str, t: dict, enc: dict) -> dict:
    """One track as the desk takes it (lightdesk/library.py), with a hash of its contents for change checks."""
    cues = t["cues"] or enc["cues"]
    rec = {"id": tid, "title": t["title"][:1000], "artist": t["artist"][:1000], "length_ms": t["length_ms"],
           "bpm": t["bpm"], "file_size": t["file_size"], "laptop_path": t["path"][:1000], "grid": enc["grid"],
           "phrases": enc["phrases"], "cues": [{**c, "comment": (c["comment"] or "")[:1000]} for c in cues[:200]]}
    rec["hash"] = hashlib.sha1(json.dumps(rec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:32]
    return rec


def _stat_key(*paths: Path) -> str:
    parts = []
    for p in paths:
        try:
            st = p.stat()
            parts.append(f"{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            parts.append("-")
    return "|".join(parts)


class Cache:
    """Track ids by audio file, and read analysis by analysis file, each kept with the file's size and time."""

    def __init__(self, path: Path):
        self.db = sqlite3.connect(path)
        self.db.executescript("CREATE TABLE IF NOT EXISTS ids (path TEXT PRIMARY KEY, key TEXT, id TEXT);"
                              "CREATE TABLE IF NOT EXISTS analysis (path TEXT PRIMARY KEY, key TEXT, data TEXT);")

    def get(self, table: str, path: str):
        return self.db.execute(f"SELECT key, {'id' if table == 'ids' else 'data'} FROM {table} WHERE path = ?",
                               (path,)).fetchone()

    def put(self, table: str, path: str, key: str, value: str) -> None:
        self.db.execute(f"INSERT OR REPLACE INTO {table} VALUES (?, ?, ?)", (path, key, value))

    def close(self) -> None:
        self.db.commit()
        self.db.close()


def track_id(cache: Cache, audio: Path) -> str:
    """The audio file's id; raises OSError if it can't be read now."""
    key = f"{audio_id.SCHEME}:{_stat_key(audio)}"
    if key.endswith("-"):
        raise FileNotFoundError(audio)
    row = cache.get("ids", str(audio))
    if row and row[0] == key:
        return row[1]
    tid = audio_id.track_id(audio)
    cache.put("ids", str(audio), key, tid)
    return tid


def known_id(cache: Cache, audio: Path) -> str | None:
    """The id this file had when last read, whatever has happened to it since."""
    row = cache.get("ids", str(audio))
    return row[1] if row else None


def analysis(cache: Cache, rb_dir: Path, anlz_path: str) -> dict:
    """A track's analysis, encoded; read again only when its .DAT or .EXT changed. Raises AnlzError."""
    if not anlz_path:
        return encode_analysis(anlz.read(None, None))
    dat = rb_dir / "share" / anlz_path.lstrip("/\\")
    ext = dat.with_suffix(".EXT")
    key = _stat_key(dat, ext)
    row = cache.get("analysis", str(dat))
    if row and row[0] == key:
        return json.loads(row[1])
    files = []
    for p in (dat, ext):
        try:
            files.append(p.read_bytes())
        except OSError:
            files.append(None)
    try:
        enc = encode_analysis(anlz.read(*files))
    except (OverflowError, ValueError) as e:
        if isinstance(e, anlz.AnlzError):
            raise
        raise anlz.AnlzError(f"analysis out of range ({e})") from e
    cache.put("analysis", str(dat), key, json.dumps(enc))
    return enc


# --- The desk -------------------------------------------------------------------------------------------------------

class Desk:
    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def _call(self, path: str, body=None, timeout: float = TIMEOUT):
        data = None if body is None else gzip.compress(json.dumps(body, separators=(",", ":")).encode(), 6)
        req = urllib.request.Request(self.url + path, data=data, method="GET" if body is None else "POST")
        if data is not None:
            req.add_header("Content-Type", "application/json")
            req.add_header("Content-Encoding", "gzip")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())

    def manifest(self, timeout: float = TIMEOUT) -> dict:
        return self._call("/api/library/manifest", timeout=timeout)["tracks"]

    def put(self, tracks: list) -> dict:
        return self._call("/api/library/tracks", {"tracks": tracks})

    def finish(self, keep: list, stats: dict) -> dict:
        return self._call("/api/library/finish", {"keep": keep, "stats": stats})


def batches(records: list):
    """Lists of records of at most BATCH_TRACKS and about BATCH_BYTES of JSON (a lone big track goes on its own)."""
    batch, size = [], 0
    for r in records:
        n = len(json.dumps(r, separators=(",", ":")))
        if batch and (len(batch) >= BATCH_TRACKS or size + n > BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(r)
        size += n
    if batch:
        yield batch


# --- One run --------------------------------------------------------------------------------------------------------

def build(rb_dir: Path, folder: Path, open_db=rekordbox.open_copy) -> tuple[list, list, dict]:
    """Every track rekordbox has that can be read now, as records; the ids of those that can't be read now but should
    stay on the desk; and the counts for the desk's summary."""
    db = open_db(rekordbox.snapshot(rb_dir, folder / "db-copy"))
    try:
        tracks = rekordbox.read_tracks(db)
    finally:
        db.close()
    cache = Cache(folder / "cache.db")
    records, held, seen = [], [], set()
    stats = {"in_rekordbox": len(tracks), "no_audio": 0, "no_grid": 0, "no_phrases": 0, "unreadable_analysis": 0,
             "duplicates": 0}
    try:
        for t in tracks:
            audio = Path(t["path"])
            try:
                tid = track_id(cache, audio)
            except OSError:
                stats["no_audio"] += 1          # moved, deleted, a drive unplugged, or a streaming track
                old = known_id(cache, audio)
                if old and old not in seen:
                    seen.add(old)
                    held.append(old)            # (it stays on the desk as it was)
                continue
            if tid in seen:
                stats["duplicates"] += 1        # the same file twice in the collection
                continue
            seen.add(tid)
            try:
                rec = record(tid, t, analysis(cache, rb_dir, t["anlz"]))
            except anlz.AnlzError as e:
                log.warning("Couldn't read the analysis of %s (%s); the desk keeps what it had", t["path"], e)
                stats["unreadable_analysis"] += 1
                held.append(tid)
                continue
            stats["no_grid"] += not rec["grid"]["ms"]
            stats["no_phrases"] += rec["phrases"] is None
            records.append(rec)
    finally:
        cache.close()
    stats["tracks"] = len(records)
    stats["with_phrases"] = len(records) - stats["no_phrases"]
    return records, held, stats


def sync(desk, have: dict, records: list, held: list, stats: dict) -> dict:
    """Send what changed; returns the desk's summary, plus how many were sent."""
    changed = [r for r in records if have.get(r["id"]) != r["hash"]]
    rejected = []
    for batch in batches(changed):
        rejected += desk.put(batch).get("rejected", [])
    if rejected:
        log.warning("The desk turned away %d track(s), e.g. %s", len(rejected), rejected[0])
    keep = [r["id"] for r in records] + held
    if stats["no_audio"] > MISSING_LIMIT * max(stats["in_rekordbox"], 1):
        log.warning("%d tracks' audio can't be found (a drive unplugged?): deleting nothing from the desk this time",
                    stats["no_audio"])
        keep = list(dict.fromkeys(keep + list(have)))
        stats["deletes_held"] = True
    summary = desk.finish(keep, {**stats, "sent": len(changed), "rejected": len(rejected),
                                 "laptop_time": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return {**summary, "sent": len(changed), "rejected": len(rejected)}


def rekordbox_open() -> bool:
    try:
        import psutil
        return any((p.info["name"] or "").lower().startswith("rekordbox") for p in psutil.process_iter(["name"]))
    except Exception:  # noqa: BLE001 — no psutil, or a process list it can't read: treat as closed
        return False


def _as_desks(desk) -> list:
    """desk: an address, a list of them to try in order, or anything with Desk's three calls (the tests' stand-in)."""
    desks = [desk] if isinstance(desk, str) or not isinstance(desk, (list, tuple)) else list(desk)
    return [Desk(d) if isinstance(d, str) else d for d in desks]


def reach(desk) -> tuple:
    """The first desk that answers, in order, with its manifest: (desk, manifest, "") or (None, {}, what each said)."""
    missed = []
    for d in _as_desks(desk):
        try:
            return d, d.manifest(timeout=REACH_TIMEOUT), ""
        except (OSError, urllib.error.URLError, ValueError, KeyError) as e:
            missed.append(f"{getattr(d, 'url', d)}: {e}")
    return None, {}, "; ".join(missed)


def run(desk, rb_dir: Path, folder: Path, full: bool = False, dry_run: bool = False,
        open_db=rekordbox.open_copy, is_open=rekordbox_open) -> dict:
    """One run. desk: the desk's address, several to try in order (desks()), or anything with Desk's three calls (the
    tests' stand-in)."""
    state_path = folder / "state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    now_stamp, now = rekordbox.stamp(rb_dir), time.time()
    if not full and not dry_run:
        if state.get("delivered") == now_stamp and now - state.get("last_full", 0) < FULL_EVERY:
            return {"skipped": "nothing changed in rekordbox"}
        if is_open() and now - state.get("last_look", 0) < OPEN_EVERY:
            return {"skipped": "rekordbox is open; looking again within 30 minutes"}
    have = {}
    if dry_run:
        desk = _as_desks(desk)[0]
    else:
        desk, have, missed = reach(desk)
        if desk is None:
            return {"skipped": f"the desk isn't answering ({missed}); nothing read"}
    records, held, stats = build(rb_dir, folder, open_db)
    state["last_look"] = now                # (only after a good read: a busy copy tries again in ten minutes)
    _save(state_path, state)
    if not records:
        raise RuntimeError("rekordbox's library read as empty; not telling the desk to forget everything")
    if dry_run:
        return {"stats": stats}
    result = sync(desk, have, records, held, stats)
    state.update(delivered=now_stamp, last_full=now)
    _save(state_path, state)
    return result


def _save(path: Path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _background_priority() -> None:
    """Lowest CPU and disk priority on Windows: the laptop has two cores and has crashed under load before."""
    if sys.platform == "win32":
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x00100000)     # PROCESS_MODE_BACKGROUND_BEGIN


def _one_at_a_time(folder: Path):
    """A lock held for the life of the process; None if another run has it."""
    f = open(folder / "run.lock", "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Send rekordbox's analysis of each track to the lighting desk.")
    p.add_argument("--desk", action="append", help="the desk's address; give it more than once to try several in "
                   "order (default: the house's cable, Wi-Fi and Tailscale addresses, from house.json)")
    p.add_argument("--rekordbox", type=Path, default=rekordbox.default_dir(), help="rekordbox's own folder")
    p.add_argument("--folder", type=Path, default=home(), help="this sync's own folder (state, log, copy)")
    p.add_argument("--full", action="store_true", help="check everything even if rekordbox hasn't changed")
    p.add_argument("--dry-run", action="store_true", help="read everything, send nothing, print the counts")
    a = p.parse_args(argv)
    a.folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(a.folder / "sync.log", maxBytes=1_000_000, backupCount=3,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler] + ([logging.StreamHandler()] if sys.stderr else []))
    lock = _one_at_a_time(a.folder)
    if lock is None:
        log.info("Another sync is running; leaving it to that one")
        return 0
    _background_priority()
    started = time.time()
    try:
        result = run(a.desk or desks(), a.rekordbox, a.folder, a.full, a.dry_run)
        ok = True
    except rekordbox.Busy as e:
        result, ok = {"error": f"{e}; trying again next run"}, True
    except Exception as e:  # noqa: BLE001 — logged in full (a broken install too); the next run tries again
        log.exception("Sync failed")
        result, ok = {"error": f"{type(e).__name__}: {e}"}, False
    result["took_s"] = round(time.time() - started, 1)
    result["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    if "skipped" not in result:             # (a skip is in last.json; logging each would fill the log away from home)
        log.info("Sync: %s", json.dumps(result))
    _save(a.folder / "last.json", result)
    print(json.dumps(result, indent=1))     # (pythonw has nowhere to print, and print then does nothing)
    lock.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
