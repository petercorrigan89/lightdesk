"""The desk on the Raspberry Pi: the sound box found by its Linux names, and the service's log (no Pi needed)."""
import io
import logging
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import __main__ as start
from lightdesk.audio import find_line_input


class Sounds:
    """A stand-in for the soundcard library: just the inputs' names."""
    def __init__(self, *names):
        self.mics = [mock.Mock() for _ in names]
        for m, n in zip(self.mics, names):
            m.name = n

    def all_microphones(self, include_loopback=False):
        return self.mics


class LineInput(unittest.TestCase):
    def test_found_on_windows_and_linux(self):
        for name in ("Microphone (USB AUDIO  CODEC)",                     # Windows
                     "USB Audio CODEC Analog Stereo",                     # PulseAudio
                     "PCM2902 Audio Codec Analog Stereo",                 # PipeWire, named from the chip
                     "Line In (High Definition Audio)"):
            self.assertEqual(find_line_input(Sounds("Built-in Audio Analog Stereo", name)).name, name)

    def test_not_found(self):
        self.assertIsNone(find_line_input(Sounds("Built-in Audio Analog Stereo", "Microphone Array (Realtek(R) Audio)")))


class PiWithoutLineInput(unittest.TestCase):
    """On the Pi the listener never opens its own output as an input: with the line unplugged it hears silence
    ("no input"), and it picks the line up once it's plugged in."""

    def test_silence_till_the_line_is_plugged_in(self):
        import numpy as np
        from lightdesk import audio

        class Recorder:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def record(self, numframes):
                time.sleep(audio.BLOCK_SECONDS)
                return np.zeros((numframes, 2), dtype=np.float32)

        sounds = Sounds()                       # nothing plugged in; no default_speaker: loopback would fail
        lst = audio.Listener()

        def wait_for(source):
            end = time.monotonic() + 5.0
            while time.monotonic() < end and lst.state.source != source:
                time.sleep(0.02)
            return lst.state.source

        with mock.patch.dict(sys.modules, {"soundcard": sounds}), mock.patch.object(audio, "ON_A_PI", True), \
                mock.patch.object(audio, "RESCAN_SECONDS", 0.05):
            lst.start()
            try:
                self.assertEqual(wait_for("no input"), "no input")
                line = mock.Mock()
                line.name = "USB Audio CODEC Analog Stereo"
                line.recorder = lambda **kw: Recorder()
                sounds.mics.append(line)                                # plugged in
                self.assertEqual(wait_for("line in"), "line in")
            finally:
                lst.stop()
                lst._thread.join(timeout=2.0)


class ServiceLog(unittest.TestCase):
    def setUp(self):
        self.root = logging.getLogger()
        self.before = list(self.root.handlers)

    def tearDown(self):
        for h in self.root.handlers:
            if h not in self.before:
                self.root.removeHandler(h)
                h.close()

    def start(self):
        d = self.enterContext(tempfile.TemporaryDirectory())     # (cleared last, once the log file is closed)
        with mock.patch.object(start, "LOG_DIR", Path(d)), mock.patch.object(start.atexit, "register"), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            listener = start.setup_logging(start.parse(["--service"]))
        self.addCleanup(lambda: [h.close() for h in listener.handlers])
        self.addCleanup(lambda: listener._thread and listener.stop())
        return listener, d

    def test_service_logs_to_the_file_and_the_journal(self):
        out = sys.stdout
        listener, d = self.start()
        self.assertIs(sys.stdout, out)                     # printed output stays on the console (the journal)
        new = [h for h in self.root.handlers if h not in self.before]
        self.assertEqual([type(h).__name__ for h in new], ["DroppingQueueHandler"])   # the event loop only queues
        self.assertEqual(sorted(type(h).__name__ for h in listener.handlers),    # ... its thread writes these
                         ["RotatingFileHandler", "StreamHandler"])
        logging.getLogger("lightdesk").info("hello from the Pi")
        listener.stop()                                    # (writes out what is queued)
        self.assertIn("hello from the Pi", (Path(d) / "lightdesk.log").read_text(encoding="utf-8"))
        console = next(h for h in listener.handlers if type(h).__name__ == "StreamHandler")
        self.assertNotIn("asctime", console.formatter._fmt)   # the journal stamps the time itself

    def test_a_stalled_journal_never_holds_up_the_desk(self):
        """25 Nov deploy: the journal stopped reading for 16 s, the desk's console writes waited on it on the event
        loop, and the desk stopped answering. A log call now only queues; a stuck write holds up only its thread."""
        listener, d = self.start()
        stuck, written = self.stuck_journal(listener)
        log = logging.getLogger("lightdesk")
        for i in range(200):
            log.info("frame %d", i)
        self.assertEqual(written, [])                      # every call came back with the journal stuck the whole time
        stuck.set()
        self.caught_up(listener)                           # (its thread catches up; the stop's own time limit has a test)
        self.assertEqual(written, ["frame %d" % i for i in range(200)])   # nothing lost, in order
        self.assertIn("frame 199", (Path(d) / "lightdesk.log").read_text(encoding="utf-8"))

    def test_a_long_stall_drops_lines_and_says_how_many(self):
        """The queue is bounded, so a stall that outlasts it can't eat the Pi's memory: the lines past it are
        dropped, counted, and the count is logged once there's room."""
        with mock.patch.object(start, "LOG_QUEUE_LINES", 5):
            listener, d = self.start()
        stuck, written = self.stuck_journal(listener)
        log = logging.getLogger("lightdesk")
        log.info("frame %d", 0)
        # The journal really stuck first: its thread holding frame 0, so no room opens part-way through the lines
        # below (a slot freed mid-way let a first count go out early, and the test saw two counts).
        self.assertTrue(self.in_journal.wait(10), "the log's thread never reached the journal")
        for i in range(1, 50):
            log.info("frame %d", i)
        stuck.set()
        self.caught_up(listener)                           # the stall is over: all caught up
        log.info("after")
        self.caught_up(listener)
        frames = [w for w in written if w.startswith("frame")]
        report = [w for w in written if "lines dropped" in w]
        self.assertEqual(len(report), 1)
        dropped = int(report[0].split(": ")[1].split()[0])
        self.assertEqual(len(frames) + dropped, 50)
        self.assertGreater(dropped, 40)
        self.assertEqual(written[-2:], [report[0], "after"])   # said before the next line

    def test_a_stuck_journal_cant_hold_up_the_stop(self):
        """At exit the log gets LOG_STOP_SECONDS to write out its queue, inside TimeoutStopSec; a journal that never
        moves again can't make systemd kill the desk mid-stop."""
        listener, d = self.start()
        stuck, written = self.stuck_journal(listener)
        logging.getLogger("lightdesk").info("last words")
        t0 = time.perf_counter()
        self.assertFalse(start.stop_logging(listener, self.queued(), 0.3))
        self.assertLess(time.perf_counter() - t0, 1.0)

    def stuck_journal(self, listener):
        """A journal that stops reading until the event is set (always set at the end, so a failure can't hang)."""
        stuck, written = threading.Event(), []
        self.addCleanup(stuck.set)
        in_journal = self.in_journal = threading.Event()   # set once its thread is held in the journal
        # Only this test's own lines go in: a thread another test left running (a desk, a fake light) can still log
        # through the root logger, and its lines would fill the queue and the counts these tests check.
        me = threading.get_ident()
        self.queued().addFilter(lambda record: record.thread == me)

        class Journal(logging.Handler):
            def emit(self, record):
                in_journal.set()
                stuck.wait(10)
                written.append(record.getMessage())

        listener.handlers = (*listener.handlers, Journal())
        return stuck, written

    def caught_up(self, listener, within=30.0):
        """Waits for the log's thread to write out everything queued. The limit only stops a broken listener hanging
        the suite (a failure, not a timing check): with nothing stuck it catches up in milliseconds."""
        q = listener.queue
        with q.all_tasks_done:
            self.assertTrue(q.all_tasks_done.wait_for(lambda: q.unfinished_tasks == 0, within), "the log never caught up")

    def queued(self):
        return next(h for h in self.root.handlers if h not in self.before)


if __name__ == "__main__":
    unittest.main()
