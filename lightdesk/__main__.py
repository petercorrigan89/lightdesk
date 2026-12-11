"""Start the lighting desk:  python -m lightdesk

Only the Pi's desk service drives the house (live.py): any other desk started this way runs muted, talking to nothing
beyond this computer, unless it's given --drive-real-lights. --help and anything it doesn't know end it before it starts.

With --service (as the Raspberry Pi's systemd service runs it), the log goes to logs/lightdesk.log and to the
console, which systemd keeps in its journal. Started any other way, the log goes to the console only. With --dry-run
it starts nothing: it prints the light registry (profiles.py) as lights.json gives it, one line a light (kind,
protocol, channels by name, flags, white range), and stops; a lights.json it can't run stops it with the reason.
"""
import argparse
import atexit
import faulthandler
import logging
import logging.handlers
import os
import queue
import sys
import time

import uvicorn

from lightdesk import flashlog, housefiles, live, profiles, slowtick
from lightdesk.finder import local_ip
from lightdesk.recording import LOGS

# Only pi-release.sh's rehearsal changes these: a new version tried on a spare port, on this computer only.
PORT = int(os.environ.get("LIGHTDESK_PORT", 8000))
HOST = os.environ.get("LIGHTDESK_HOST", "0.0.0.0")
LOG_DIR = LOGS                       # the one logs/ folder (recording.py): the desk's log files and its recordings


def lan_address() -> str:
    try:
        return local_ip()
    except (OSError, housefiles.Missing):   # no house.json yet: a log line must never stop the desk
        return "this-computer"


# The log's queue holds this many lines. Past that (the disk or the journal stuck for a long time) new lines are
# dropped and counted, and the count is logged as soon as there's room, so a long stall can't eat the Pi's memory.
LOG_QUEUE_LINES = 10_000
# At exit the log's thread gets this long to write out what's queued, so a stuck disk or journal can't hold up the
# stop. Part of the shutdown's one deadline, which fits inside TimeoutStopSec (scripts/pi/lightdesk.service).
LOG_STOP_SECONDS = 2.0


class DroppingQueueHandler(logging.handlers.QueueHandler):
    """Queues a record without ever waiting. When the queue is full the line is dropped and counted, and the count
    goes into the log as soon as there's room again."""

    def __init__(self, records: queue.Queue):
        super().__init__(records)
        self.dropped = 0

    def enqueue(self, record: logging.LogRecord) -> None:
        # Runs with the handler's lock held (Handler.handle), so the count is safe across threads.
        try:
            self.report_dropped()
            self.queue.put_nowait(record)
        except queue.Full:
            self.dropped += 1

    def report_dropped(self) -> None:
        """Queue the count of dropped lines, if any (raises queue.Full while there's still no room)."""
        if self.dropped:
            self.queue.put_nowait(logging.LogRecord(
                "lightdesk", logging.WARNING, __file__, 0, "The log fell behind (the disk or the journal was stuck):"
                " %d lines dropped", (self.dropped,), None))
            self.dropped = 0


def stop_logging(listener: logging.handlers.QueueListener, handler: DroppingQueueHandler,
                 limit: float = LOG_STOP_SECONDS) -> bool:
    """At exit: write out what's queued, for at most `limit` seconds. Returns whether it all got written; if not, the
    rest is lost with the process (its thread is a daemon), rather than the stop waiting on a stuck disk or journal."""
    end = time.monotonic() + limit
    handler.acquire()
    try:
        handler.report_dropped()
    except queue.Full:
        pass
    finally:
        handler.release()
    thread = listener._thread
    if thread is None:
        return True
    try:
        # QueueListener.stop's own end: its sentinel, then a join, but with a deadline on both.
        listener.queue.put(listener._sentinel, timeout=max(0.0, end - time.monotonic()))
    except queue.Full:
        return False
    thread.join(max(0.0, end - time.monotonic()))
    if thread.is_alive():
        return False
    listener._thread = None
    return True


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    """The command line. --help, and anything it doesn't know, end the program here: nothing has started yet."""
    ask = argparse.ArgumentParser(prog="python -m lightdesk", description="The lighting desk.")
    ask.add_argument("--service", action="store_true",
                     help="run as the Pi's systemd service (scripts/pi/lightdesk.service): the log goes to the journal "
                          "and logs/; it drives the house only when systemd started it")
    ask.add_argument("--drive-real-lights", action="store_true",
                     help="drive the house (lights, lamps, TV, phones) from this desk although it isn't the Pi's "
                          "service; for Peter only, by hand: no test, check or script ever passes it")
    ask.add_argument("--dry-run", action="store_true",
                     help="start nothing: print the light registry from lights.json, a line a light, and stop")
    return ask.parse_args(argv)


def setup_logging(opts: argparse.Namespace) -> logging.handlers.QueueListener:
    """The desk's log: to logs/lightdesk.log and/or the console (on the Pi, systemd's journal). The writing happens on
    a thread of its own, so a slow disk or a busy journal never holds up the event loop: a log call only queues its
    record (25 Nov: during a deploy every log on the Pi went quiet for 16 s, most likely the SD card stalling; the
    desk's log writes most likely waited on it on the event loop, and the desk stopped answering). Returns the thread's listener; it is stopped (its queue written out, within LOG_STOP_SECONDS) when
    Python exits."""
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    handlers: list[logging.Handler] = []
    if opts.service:
        LOG_DIR.mkdir(exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(LOG_DIR / "lightdesk.log", maxBytes=1_000_000,
                                                             backupCount=3, encoding="utf-8"))
    # Systemd adds its own time stamp to each line in the journal, so the console copy leaves it out.
    console = logging.StreamHandler()
    if opts.service:
        console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    handlers.append(console)
    for handler in handlers:
        if handler.formatter is None:
            handler.setFormatter(fmt)
    records: queue.Queue = queue.Queue(LOG_QUEUE_LINES)
    listener = logging.handlers.QueueListener(records, *handlers, respect_handler_level=True)
    listener.start()
    handler = DroppingQueueHandler(records)
    atexit.register(stop_logging, listener, handler)
    root.addHandler(handler)
    return listener


# uvicorn's own stop: open connections and requests get this long, then it moves on to the desk's stop (Desk.stop).
# Part of the shutdown's one deadline, which fits inside TimeoutStopSec (scripts/pi/lightdesk.service; see desk.py).
SERVER_STOP_SECONDS = 2


def dry_run(path) -> int:
    """Print the registry from lights.json at path, a line a light; 0, or 1 (with the reason) if it can't load."""
    try:
        reg = profiles.load(path)
    except (OSError, ValueError) as e:
        print(f"lights.json can't run: {e}")
        return 1
    for line in profiles.describe(reg):
        print(line)
    return 0


def main(argv: list[str] | None = None) -> None:
    opts = parse(argv)
    if opts.dry_run:      # starts nothing: no desk, no log, no sockets
        sys.exit(dry_run(housefiles.path("lights.json")))   # the house's own (lightdesk/housefiles.py)
    setup_logging(opts)
    house = live.may_reach_house(opts.service, opts.drive_real_lights)
    live.choose(house)
    if house:             # the house's desk alone keeps the flash log (flashlog.py) and catches slow spells (slowtick.py):
        flashlog.FLASH.arm()          # no test or bench writes either
        slowtick.WATCH.arm()
    if not house:
        logging.getLogger("lightdesk").warning(
            "Muted: this desk talks to nothing beyond this computer (only the Pi's desk service drives the house;"
            " --drive-real-lights to override)")
    if opts.service:
        # systemd's watchdog (scripts/pi/lightdesk.service, WatchdogSec) ends a desk that stopped going round with
        # SIGABRT: this writes where every thread was stuck to the journal first, so the hang can be found.
        faulthandler.enable()
    logging.getLogger("lightdesk").info("Starting: open http://%s:%s on your phone", lan_address(), PORT)
    uvicorn.run("lightdesk.server:app", host=HOST, port=PORT, log_level="warning", log_config=None,
                timeout_graceful_shutdown=SERVER_STOP_SECONDS)


if __name__ == "__main__":
    main()
