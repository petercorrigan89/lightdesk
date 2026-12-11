"""The music listener in its own process: its readings reach the desk straight away, start and stop work as
before, it comes back after a crash, and it never outlives the desk, however the desk ends (no sound card is
touched: a made-up tone stands in for the line input)."""
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

import numpy as np

from lightdesk import audio

ROOT = Path(__file__).resolve().parent.parent

try:
    import psutil
except ImportError:          # the bench's helper; not needed by the desk itself
    psutil = None


class Tone:
    """Stands in for the line input in the child: a stereo tone with a kick, one block every 21 ms. With a crash
    file, the first child to see it deletes it and dies (as a sound system crash would)."""

    def __init__(self, crash_file: str | None = None):
        self.crash_file = crash_file

    def __call__(self, lst):
        due, k = time.monotonic(), 0
        t = np.arange(audio.BLOCK) / audio.RATE
        while not lst._stop.is_set():
            if self.crash_file and k == 20 and os.path.exists(self.crash_file):
                os.remove(self.crash_file)
                os._exit(3)
            kick = (0.5 if k % 23 < 3 else 0.0) * np.sin(2 * np.pi * 55 * t)
            x = (0.1 * np.sin(2 * np.pi * 440 * (t + k * audio.BLOCK_SECONDS)) + kick).astype(np.float32)
            lst._analyse(x, "line in", np.stack([x, x], axis=1))
            k += 1
            due += audio.BLOCK_SECONDS
            time.sleep(max(0.0, due - time.monotonic()))


def wait_for(cond, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class ListenerProcess(unittest.TestCase):
    def make(self, **kw):
        lst = audio.ListenerProcess(capture=Tone(**kw))
        self.addCleanup(lst.close)
        return lst

    def test_readings_arrive_quickly(self):
        lst = self.make()
        lst.configure("bass", "quick", 0.7)
        lst.start()
        self.assertTrue(wait_for(lambda: lst.features.active, 30), "no readings from the listener process")
        self.assertNotEqual(lst.pid, os.getpid())
        first = lst.features.t
        time.sleep(1.0)
        self.assertTrue(lst.state.active and lst.state.source == "line in")
        self.assertGreater(lst.features.t, first + 0.8)            # still coming, block after block
        self.assertGreater(lst.features.bass + lst.features.mids, 0)
        # Measured to the desk having them, after the child sends each block (the desk's own load included).
        d = np.array(lst.delays[5:]) * 1000
        self.assertGreater(len(d), 30)
        self.assertLess(float(np.median(d)), 5.0, f"median {np.median(d):.2f} ms")
        # Each reading is the time the block was heard: a fresh one, not one from a queue backlog.
        self.assertLess(time.monotonic() - lst.features.t, 0.2)

    def test_stop_and_start_again(self):
        lst = self.make()
        lst.start()
        self.assertTrue(wait_for(lambda: lst.features.active, 30))
        pid = lst.pid
        lst.stop()
        self.assertFalse(lst.features.active)
        time.sleep(0.5)
        self.assertFalse(lst.features.active, "readings kept coming after stop")
        lst.start()
        self.assertTrue(wait_for(lambda: lst.features.active, 5), "no readings after starting again")
        self.assertEqual(lst.pid, pid)                              # the same process, so starting again is quick

    def test_comes_back_after_a_crash(self):
        crash = Path(tempfile.mkdtemp()) / "crash"
        crash.write_text("once")
        lst = self.make(crash_file=str(crash))
        lst.RESTART_SECONDS = 0.2
        lst.start()
        self.assertTrue(wait_for(lambda: not crash.exists(), 30), "the first child never ran")
        first = lst.pid
        self.assertTrue(wait_for(lambda: lst.pid not in (None, first) and lst.features.active, 30),
                        "the listener didn't come back")

    def test_close_ends_the_child(self):
        lst = self.make()
        lst.start()
        self.assertTrue(wait_for(lambda: lst.features.active, 30))
        proc = lst._proc
        lst.close()
        self.assertFalse(proc.is_alive())
        self.assertFalse(lst.features.active)

    @unittest.skipIf(sys.platform == "win32", "systemd's stop signal: Linux (the Pi)")
    def test_a_stop_signal_to_the_child_alone_doesnt_end_it(self):
        """systemd stops the desk by signalling the desk and its listener at once. The listener must not die first
        (the desk took that for a crash and started another listener while it was shutting down): it ends when the
        desk closes it, or when the desk has gone."""
        import signal
        lst = self.make()
        lst.start()
        self.assertTrue(wait_for(lambda: lst.features.active, 30))
        proc = lst._proc
        os.kill(proc.pid, signal.SIGTERM)
        os.kill(proc.pid, signal.SIGINT)
        time.sleep(1.0)
        self.assertTrue(proc.is_alive())
        self.assertIs(lst._proc, proc)                              # no "ended unexpectedly", no new listener
        lst.close()
        self.assertFalse(proc.is_alive())

    def test_a_stop_isnt_undone_by_a_reading_from_before_it(self):
        """A reading checked just before a stop and stored just after it kept the old music in place after the
        stop (until the next start)."""
        import threading

        class StopsWhileChecked(audio.ListenerProcess):
            """The desk stops listening right as the reader checks it's still wanted."""
            armed = False

            @property
            def _want(self):
                if self.armed:
                    self.armed = False
                    self.stopper.start()
                    time.sleep(0.2)
                    return True              # (it was, a moment ago)
                return self.__dict__.get("want", False)

            @_want.setter
            def _want(self, value):
                self.__dict__["want"] = value

        lst = StopsWhileChecked()
        lst._want, lst._session = True, 1
        lst.stopper = threading.Thread(target=lst.stop)
        lst.armed = True
        stale = audio.Features(active=True, energy=0.9)

        class Conn:
            msgs = [("f", 1, time.monotonic(), stale, audio.MusicState(active=True))]

            def recv(self):
                if not self.msgs:
                    raise EOFError
                return self.msgs.pop(0)

            def close(self):
                pass

        lst._read(object(), Conn())
        lst.stopper.join(5)
        self.assertFalse(lst.features.active, "a reading from before the stop was kept")
        self.assertFalse(lst.state.active)

    @unittest.skipIf(psutil is None, "needs psutil")
    def test_never_outlives_a_killed_desk(self):
        """The auto-start loop restarts the desk after its Python is killed: the old listener must go with it,
        so it never holds the line input or keeps running unseen."""
        script = textwrap.dedent(f"""
            import sys, time
            sys.path.insert(0, {str(ROOT)!r})
            from lightdesk import audio
            from tests.test_listener_process import Tone
            if __name__ == "__main__":
                lst = audio.ListenerProcess(capture=Tone())
                lst.start()
                while not lst.features.active:
                    time.sleep(0.05)
                print(lst.pid, flush=True)
                time.sleep(60)
        """)
        path = Path(tempfile.mkdtemp()) / "desk.py"
        path.write_text(script)
        desk = subprocess.Popen([sys.executable, str(path)], stdout=subprocess.PIPE, text=True, cwd=str(ROOT))
        try:
            line = desk.stdout.readline()
            self.assertTrue(line.strip().isdigit(), f"the stand-in desk said {line!r}")
            child = int(line)
            self.assertTrue(psutil.pid_exists(child))
            desk.kill()                                              # as Task Manager or the restart loop would
            desk.wait(10)
            def gone():
                try:
                    return psutil.Process(child).status() == psutil.STATUS_ZOMBIE
                except psutil.NoSuchProcess:                         # it can vanish between any two looks
                    return True
            self.assertTrue(wait_for(gone, 5), "the listener process outlived the desk")
        finally:
            if desk.poll() is None:
                desk.kill()
            desk.stdout.close()


if __name__ == "__main__":
    unittest.main()
