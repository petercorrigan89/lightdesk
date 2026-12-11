"""Recordings the desk makes only when asked: the bulbs' commands, the bar's frames and, for "record tonight", the
line input's sound too. Each is made only while its flag file exists, and each stops at its own size cap, so a flag
left behind can't fill the disk.

"Record tonight" is one switch over all three: it writes the three flags with the time to stop in them (the next
morning), and a flag whose time has passed counts as off and is removed. Off by default; nothing the lights do
changes while it's on. The laptop pulls logs/ afterwards and scores the night (python -m tools.scorecard replay).
Starting a new night moves the last night's recordings aside (*.prev.*) and drops the one before, so nights never
pile up, and it won't start without room on the disk for a full night.

"That bit was bad" (stamp()) notes the moment in logs/bad_bits.jsonl, on the same clock as the line input, so the
replay can jump to it (python -m tools.scorecard replay LOGS --stamps / --around N).

Nothing that records ever waits on the disk: a recording's write() only queues the bytes, and one writer thread does
all the file work (the flag checks, opening, the size cap, the writes). The light loop, the bulbs' sends and the
listener carry on at their own pace whatever the card is doing. The recordings land in the desk's own logs/ folder,
whatever folder the desk was started from.
"""
from __future__ import annotations

import datetime
import atexit
import json
import logging
import queue
import shutil
import struct
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("lightdesk")

# The desk's own logs/ folder, whatever folder it was started from (the desk's log files go here too). absolute(), not
# resolve(): on the Pi this folder is a link into versions/, and logs stay outside any version.
LOGS = Path(__file__).absolute().parent.parent / "logs"
BULB_FLAG, BULB_OUT = LOGS / "bulb_capture.on", LOGS / "bulb_commands.jsonl"
BAR_FLAG, BAR_OUT = LOGS / "bar_capture.on", LOGS / "bar_frames.bin"
LINE_FLAG, LINE_OUT = LOGS / "line_capture.on", LOGS / "line_audio.bin"
LINE_LIMIT = 2 * 1024 ** 3        # about 3 hours of the line input (int16 stereo, 48 kHz: ~690 MB an hour)
STAMP_OUT = LOGS / "bad_bits.jsonl"
LINE_HEAD = struct.Struct("<dI")  # each block: the desk's clock (time.monotonic) and the number of frames that follow
STOP_HOUR = 6                     # "tonight" runs until 06:00
SPARE = 512 * 1024 ** 2           # room left on the disk beyond a full night's recordings


def flag_on(flag: Path, now_wall: float | None = None) -> bool:
    """Whether a flag is on: it exists and the stop time written in it (if any) hasn't passed. A flag past its
    time is removed."""
    try:
        text = flag.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        until = float(text) if text else None
    except ValueError:
        until = None
    if until is not None and (time.time() if now_wall is None else now_wall) >= until:
        flag.unlink(missing_ok=True)
        log.info("%s: its time is up, so it is removed", flag.name)
        return False
    return True


class Capture:
    """A recording made only while its flag is on (checked once a second). It stops by itself at `limit` bytes
    (LIMIT unless given); delete the flag (or the recording) and make it again to record more.
    off: the flag turns it off instead (on while there's no flag). keep: at `limit` it rolls over instead of stopping,
    keeping that many old files (out.1 the newest, as the desk log's are named), so it never takes more than
    (keep + 1) x limit, and after a failed write it tries again a minute later (RETRY) instead of waiting for the flag.

    Callers ask `on` (the writer's last answer: no file work) and write() their bytes, which only queues them; the
    writer thread (_Writer) does the rest. check, write_now, open_file and failed are the writer's side."""
    LIMIT = 200 * 1024 * 1024
    RETRY = 60.0                       # Claude's pick: seconds before a capture that keeps old files tries again after a
    #                                    failure; often enough to come back the same evening, rarely enough not to fill the log

    def __init__(self, flag: Path, out: Path, binary: bool, limit: int | None = None, off: bool = False,
                 keep: int = 0):
        self.flag, self.out, self.binary, self.off, self.keep = flag, out, binary, off, keep
        if limit is not None:
            self.LIMIT = limit
        self.file = None
        self.checked = float("-inf")
        self.full = False
        self.retry_at = float("inf")       # (keep only) when a capture stopped by a failure tries again
        self.lock = threading.Lock()       # the writer's file work, and stop() from another thread
        self._on = False
        self._live = False

    @property
    def on(self) -> bool:
        """Whether it's recording, as the writer last found (about once a second). The first ask hands it to the
        writer, so a capture that's never asked costs nothing."""
        if not self._live:
            self.start()
        return self._on

    def write(self, data: bytes | str) -> None:
        """Queue a record (bytes, or a line of text for a text capture) for the writer. Never waits."""
        if self.on:
            _WRITER.put(self, data)

    def start(self) -> None:
        """Hand it to the writer, which checks its flag from now on (straight away, then once a second)."""
        self._live = True
        _WRITER.add(self)

    def stop(self) -> None:
        """Take it off the writer and close its file (the desk stopping; a test done with it)."""
        _WRITER.discard(self)
        self._live = False
        with self.lock:
            self._on = False
            if self.file is not None:
                try:
                    self.file.close()
                except OSError:
                    pass
                self.file = None

    def check(self, now: float) -> None:
        """The writer's look at its flag (open_file looks at most once a second)."""
        with self.lock:
            self._on = self.open_file(now) is not None

    def write_now(self, now: float, data) -> None:
        """The writer's write of one queued record."""
        with self.lock:
            f = self.open_file(now)
            if f is not None:
                try:
                    f.write(data)
                except (OSError, ValueError) as e:      # never let a recording stop anything else
                    self.failed(e)
            self._on = self.file is not None

    def open_file(self, now: float):
        """The file to write to now, or None while not recording (the writer's side)."""
        if now - self.checked >= 1.0:
            self.checked = now
            on = flag_on(self.flag) != self.off
            if self.full and self.keep and now >= self.retry_at:
                self.full, self.retry_at = False, float("inf")
            if not self.out.exists():           # moved aside or deleted (a new night): start afresh
                self.full = False
                if self.file is not None:
                    self.file.close()
                    self.file = None
            rolled = False
            if self.file is not None and on and self.keep and self.file.tell() >= self.LIMIT:
                self.file.close()
                self.file = None
                self.roll()
                rolled = True                   # (once a look: a roll that failed is tried again after RETRY)
            if self.file is not None and (not on or self.file.tell() >= self.LIMIT):
                if on:
                    log.warning("Stopped recording %s: it reached %d MB", self.out.name, self.LIMIT // 2 ** 20)
                    self.full = True
                self.file.close()
                self.file = None
            if not on:
                self.full = False
            elif self.file is None and not self.full:
                if self.keep and not rolled and self.out.exists() and self.out.stat().st_size >= self.LIMIT:
                    self.roll()
                if self.out.exists() and self.out.stat().st_size >= self.LIMIT:
                    log.warning("Not recording %s: it's already %d MB", self.out.name, self.LIMIT // 2 ** 20)
                    self.full = True
                    self.retry_at = now + self.RETRY
                else:
                    self.out.parent.mkdir(parents=True, exist_ok=True)
                    self.file = open(self.out, "ab") if self.binary else open(self.out, "a", encoding="utf-8")
        return self.file

    def roll(self) -> None:
        """Move the full file aside (out.1, the one before to out.2, ...), dropping the oldest past keep."""
        for n in range(self.keep, 0, -1):
            older = self.out.with_name(f"{self.out.name}.{n}")
            newer = self.out if n == 1 else self.out.with_name(f"{self.out.name}.{n - 1}")
            if newer.exists():
                try:
                    newer.replace(older)
                except OSError as e:        # the file stays where it is: open_file then finds it full
                    log.warning("Couldn't roll %s over: %s", newer.name, e)
                    return

    def failed(self, e: Exception) -> None:
        """A write failed (disk full, card gone): stop this recording until its flag is switched off and on (one that
        keeps old files tries again after RETRY)."""
        log.warning("Stopped recording %s: %s", self.out.name, e)
        self.full = True
        self.retry_at = self.checked + self.RETRY
        try:
            if self.file is not None:
                self.file.close()
        except OSError:
            pass
        self.file = None


class _Writer:
    """The one thread that touches the recordings' files. Records queue up (to MAX_QUEUED; past that they're dropped
    and it says so once, so a stuck disk can't eat the memory), and every live capture's flag is checked about once
    a second whether or not anything is being written."""
    MAX_QUEUED = 10000           # a couple of minutes of every recording at once
    SWEEP = 1.0                  # seconds between looks at every live capture's flag

    def __init__(self):
        self.queue: queue.Queue = queue.Queue(self.MAX_QUEUED)
        self.live: set[Capture] = set()
        self.thread: threading.Thread | None = None
        self.dropping = False
        self.swept = float("-inf")
        self.guard = threading.Lock()

    def add(self, cap: Capture) -> None:
        with self.guard:
            self.live.add(cap)
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, name="recordings", daemon=True)
                self.thread.start()
        self._queue((cap, None))                      # its first check straight away

    def discard(self, cap: Capture) -> None:
        with self.guard:
            self.live.discard(cap)

    def put(self, cap: Capture, data) -> None:
        self._queue((cap, data))

    def _queue(self, item) -> None:
        try:
            self.queue.put_nowait(item)
            if self.dropping and self.queue.qsize() < self.MAX_QUEUED // 2:   # caught up, not one slot free
                self.dropping = False
                log.info("Recordings have caught up")
        except queue.Full:
            if not self.dropping:
                log.warning("Recordings are behind (the disk is slow): dropping records until they catch up")
                self.dropping = True

    def run(self) -> None:
        while True:
            try:
                item = self.queue.get(timeout=0.25)
            except queue.Empty:
                item = None
            now = time.monotonic()
            try:
                if item is not None:
                    cap, data = item
                    if data is None:                  # a new capture: its first look straight away
                        cap.checked = float("-inf")
                        cap.check(now)
                    elif cap in self.live:
                        cap.write_now(now, data)
                if now - self.swept >= self.SWEEP:    # every live capture's flag, about once a second
                    self.swept = now
                    with self.guard:
                        live = list(self.live)
                    for cap in live:
                        cap.check(now)
            except Exception:  # noqa: BLE001 — the writer never stops: a recording's trouble is its own
                log.exception("Recording error (still running)")
            finally:
                if item is not None:
                    self.queue.task_done()

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait (up to timeout) for everything queued to be written. True if it was."""
        end = time.monotonic() + timeout
        while self.queue.unfinished_tasks:
            if time.monotonic() > end:
                return False
            time.sleep(0.005)
        return True


_WRITER = _Writer()


def flush(timeout: float = 5.0) -> bool:
    """Wait for the queued records to reach their files (the desk stopping; tests)."""
    return _WRITER.flush(timeout)


@atexit.register
def _close() -> None:
    """At exit: what's queued is written and every file closed, so nothing recorded is lost (or it says how much
    was, when the disk can't keep up in time)."""
    if not flush(2.0):
        log.warning("Recordings: %d records still queued at exit were not written", _WRITER.queue.qsize())
    with _WRITER.guard:
        live = list(_WRITER.live)
    for cap in live:
        cap.stop()


class LineRecorder:
    """The line input's sound, block by block, while record tonight is on: each block is LINE_HEAD (the clock,
    the frame count) then int16 stereo samples, so gaps (the listener stopped, the house off) stay visible."""

    def __init__(self, flag: Path = LINE_FLAG, out: Path = LINE_OUT, limit: int = LINE_LIMIT):
        self.cap = Capture(flag, out, binary=True, limit=limit)

    def write(self, now: float, block: np.ndarray) -> None:
        if not self.cap.on:
            return
        x = np.asarray(block, dtype=np.float32)
        if x.ndim == 1:
            x = np.stack([x, x], axis=1)
        pcm = np.clip(x[:, :2] * 32768, -32768, 32767).astype("<i2")
        self.cap.write(LINE_HEAD.pack(now, len(pcm)) + pcm.tobytes())


def read_line(path: Path):
    """The recorded blocks back: (clock times [n], int16 stereo samples [n, frames, 2] joined as one array with the
    frame counts). Yields (time, samples) per block."""
    with open(path, "rb") as f:
        while True:
            head = f.read(LINE_HEAD.size)
            if len(head) < LINE_HEAD.size:
                return
            t, n = LINE_HEAD.unpack(head)
            data = f.read(n * 4)
            if len(data) < n * 4:
                return
            yield t, np.frombuffer(data, dtype="<i2").reshape(n, 2)


# --- the switch ---------------------------------------------------------------------------------------------

FLAGS = (BULB_FLAG, BAR_FLAG, LINE_FLAG)
OUTS = (BULB_OUT, BAR_OUT, LINE_OUT, STAMP_OUT)
PARTS = {"bulbs": BULB_FLAG, "bar": BAR_FLAG, "line": LINE_FLAG}
NIGHT_BYTES = LINE_LIMIT + 2 * Capture.LIMIT     # a full night: the line input and the two others at their caps


def previous(out: Path) -> Path:
    return out.with_name(f"{out.stem}.prev{out.suffix}")


def rotate() -> None:
    """The last night's recordings become *.prev.* (the one before is dropped): at most one old night is kept."""
    for out in OUTS:
        if out.exists():
            out.replace(previous(out))


def next_morning(now: datetime.datetime | None = None) -> datetime.datetime:
    now = now or datetime.datetime.now()
    stop = now.replace(hour=STOP_HOUR, minute=0, second=0, microsecond=0)
    return stop if stop > now else stop + datetime.timedelta(days=1)


def tonight(on: bool, now: datetime.datetime | None = None) -> dict:
    """Switch record tonight on (until the next morning) or off. Returns status()."""
    if on:
        until = next_morning(now).timestamp()
        LOGS.mkdir(exist_ok=True)
        if not any(flag_on(f) for f in FLAGS):      # a new night (not a second press of on)
            rotate()
        free = shutil.disk_usage(LOGS).free
        if free < NIGHT_BYTES + SPARE:
            need = (NIGHT_BYTES + SPARE) // 2 ** 20
            log.warning("Record tonight not started: %d MB free, a night needs %d MB", free // 2 ** 20, need)
            return {**status(), "error": f"not enough room on the disk ({free // 2 ** 20} MB free, a night needs "
                                         f"{need} MB)"}
        for flag in FLAGS:
            flag.write_text(f"{until:.0f}\n", encoding="utf-8")
        log.info("Record tonight on, until %s", datetime.datetime.fromtimestamp(until).strftime("%a %H:%M"))
    else:
        for flag in FLAGS:
            flag.unlink(missing_ok=True)
        log.info("Record tonight off")
    return status()


def status() -> dict:
    """Whether record tonight is on (any of its three recordings; `parts` says which), when it stops, and how big
    each recording is so far (MB)."""
    parts = {name: flag_on(flag) for name, flag in PARTS.items()}
    until = None
    for name, flag in PARTS.items():
        if parts[name]:
            try:
                until = max(until or 0.0, float(flag.read_text(encoding="utf-8").strip()))
            except (OSError, ValueError):
                pass
    sizes = {p.name: round(p.stat().st_size / 2 ** 20, 1) for p in OUTS if p.exists()}
    return {"on": any(parts.values()), "parts": parts, "until": until, "sizes_mb": sizes}


def stamp(source: str = "") -> dict:
    """"That bit was bad": the moment, on the desk's clock (time.monotonic, as the line input's blocks) and the wall
    clock (to tell nights and restarts apart). Kept with the night's recordings and moved aside with them."""
    entry = {"t": round(time.monotonic(), 3), "wall": round(time.time(), 3), "from": str(source)[:20]}
    try:
        LOGS.mkdir(exist_ok=True)
        with open(STAMP_OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError as e:
        log.warning("Couldn't note a bad bit: %s", e)
        return {"error": f"couldn't note it ({e})"}
    log.info("Bad bit noted (%s)", entry["from"] or "?")
    return {**entry, "recording": status()["on"]}
