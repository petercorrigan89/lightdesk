"""Saving and reading the desk's own files (state, habits, looks, palettes, the room plan, votes, addresses).

Every save goes to a temporary file first, is flushed all the way to the disk, and then replaces the old file in
one step, so a crash or a power cut leaves either the old file or the new one, never half of one. (On a
Raspberry Pi's SD card a power cut can otherwise leave an empty file.) A file that can't be read is kept aside
as name.bad.json, so a fresh start never writes over something that could still be rescued.

The writing itself happens on one background thread (21 Nov): flushing to the SD card can take tens of seconds
when the card is busy (right after a deploy, it froze the desk for half a minute), and the shows must never wait
for the disk. A save takes its copy of the data at once; if the same file is saved again before the disk catches
up, only the latest copy is written. wait_saved() waits for everything to reach the disk (on the way out).
"""
import atexit
import json
import logging
import os
import shutil
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("lightdesk")


def save_json(path: Path, data, indent: int | None = 1) -> None:
    """Save data as JSON, safely, in the background: the data is copied now, and written as soon as the disk can.
    A disk that refuses is logged by the writer."""
    text = json.dumps(data, indent=indent)
    global _writer
    with _cond:
        _queued[Path(path)] = text
        if _writer is None or not _writer.is_alive():
            _writer = threading.Thread(target=_write_loop, name="lightdesk-files", daemon=True)
            _writer.start()
        _cond.notify_all()


def wait_saved(timeout: float | None = None) -> bool:
    """Wait until every save so far has reached the disk (or failed and been logged); False if it timed out."""
    with _cond:
        return _cond.wait_for(lambda: not _queued and _writing is None, timeout)


_cond = threading.Condition()
_queued: dict[Path, str] = {}       # the latest copy waiting for each file
_writing: Path | None = None       # the file being written now
_writer: threading.Thread | None = None


def _write_loop() -> None:
    global _writing
    while True:
        with _cond:
            _writing = None
            _cond.notify_all()
            _cond.wait_for(lambda: _queued)
            path, text = next(iter(_queued.items()))
            del _queued[path]
            _writing = path
        try:
            _write(path, text)
        except Exception as e:      # (the writer must keep going whatever one file does)
            log.warning("Couldn't save %s (%s)", path.name, e)


REPLACE_PATIENCE = 2.0   # seconds a Windows replace keeps trying past another program's brief hold (_replace)


def _replace(tmp: Path, path: Path, patience: float = REPLACE_PATIENCE) -> None:
    """The temporary file put in the file's place in one step. On Windows a file another program has open (the
    virus scanner or the search indexer looking at a file just written) can't be replaced or renamed, and says
    access denied (PermissionError) for the moment it's held: tried again until it lets go, for at most
    patience (REPLACE_PATIENCE unless said). Linux (the Pi) never refuses that way, so a refusal there is real and
    raised at once."""
    end = time.monotonic() + patience
    while True:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() >= end:
                raise
            time.sleep(0.02)


def _write(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    _replace(tmp, path)
    if sys.platform != "win32":
        # The rename itself is only safe once the folder is written too (Linux; Windows does this itself).
        try:
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass


# Saves to memory (tmpfs: /dev/shm on the Pi), a few a second: what each light was last sent, while the desk runs
# (desk.py, _keep_shown). They have their own thread, so a busy SD card's flush never holds one up, and the data is
# turned into JSON there, not on the event loop that runs the shows. Nothing is flushed: memory has no disk to reach,
# and a power cut clears it anyway. The rename still means a crash never leaves half a file.
_mem_cond = threading.Condition()
_mem_queued: dict[Path, object] = {}   # the latest make() waiting for each file
_mem_writer: threading.Thread | None = None
_mem_failing: set[Path] = set()        # files whose saves are failing (logged once, when it starts)


def save_json_to_memory(path: Path, make) -> None:
    """Save make()'s data as JSON to a file in memory, in the background: make (a function of no arguments) is
    called on the writer's thread, and if the same file is saved again before it gets there, only the latest goes."""
    global _mem_writer
    with _mem_cond:
        _mem_queued[Path(path)] = make
        if _mem_writer is None or not _mem_writer.is_alive():
            _mem_writer = threading.Thread(target=_mem_write_loop, name="lightdesk-memory", daemon=True)
            _mem_writer.start()
        _mem_cond.notify_all()


def wait_saved_to_memory(timeout: float | None = None) -> bool:
    """Wait until every save to memory so far is written (or failed); False if it timed out."""
    with _mem_cond:
        return _mem_cond.wait_for(lambda: not _mem_queued and _mem_writing is None, timeout)


_mem_writing: Path | None = None


def _mem_write_loop() -> None:
    global _mem_writing
    while True:
        with _mem_cond:
            _mem_writing = None
            _mem_cond.notify_all()
            _mem_cond.wait_for(lambda: _mem_queued)
            path, make = next(iter(_mem_queued.items()))
            del _mem_queued[path]
            _mem_writing = path
        try:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(make(), separators=(",", ":")), encoding="utf-8")
            _replace(tmp, path, 0.0 if path in _mem_failing else REPLACE_PATIENCE)   # (a lasting refusal isn't waited out every save)
            if path in _mem_failing:
                _mem_failing.discard(path)
                log.info("Saving %s again", path.name)
        except Exception as e:      # (the writer must keep going; a failing file is logged once, not every save)
            if path not in _mem_failing:
                _mem_failing.add(path)
                log.warning("Couldn't save %s (%s)", path.name, e)


# A save in the last moments isn't lost when the desk closes. Part of the shutdown's one deadline, which fits inside
# TimeoutStopSec (scripts/pi/lightdesk.service; see desk.py).
EXIT_SAVE_SECONDS = 10.0
atexit.register(wait_saved, EXIT_SAVE_SECONDS)


def load_json(path: Path, what: str, kind: type = dict):
    """The file's contents, or None if it's missing or unreadable (then kept aside as name.bad.json). A save of
    the same file still on its way lands first, so a read always sees the latest save."""
    path = Path(path)
    with _cond:
        _cond.wait_for(lambda: path not in _queued and _writing != path, 10.0)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, kind):
            raise ValueError(f"expected a {kind.__name__}, found a {type(data).__name__}")
        return data
    except (OSError, ValueError) as e:
        bad = path.with_suffix(".bad.json")
        try:
            shutil.copyfile(path, bad)
            log.warning("Couldn't read %s (%s); kept a copy as %s and started fresh", what, e, bad.name)
        except OSError:
            log.warning("Couldn't read %s (%s); started fresh", what, e)
        return None
