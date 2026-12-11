"""Nothing restarts the desk while it's busy, and one check decides that: scripts/pi/desk_busy.py (round-4 review of
#7, 1 Dec 2026: the laptop and the Pi each had their own copy). Here it runs against a stand-in desk on this computer
(127.0.0.1 only: nothing on the Pi or in the house), and the files are read to make sure every script that restarts
the desk asks it and nothing else in scripts/ decides it a second way."""
import importlib.util
import io
import json
import re
import socket
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PI = ROOT / "scripts" / "pi"
CHECK = PI / "desk_busy.py"

_spec = importlib.util.spec_from_file_location("desk_busy", CHECK)
desk_busy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(desk_busy)
desk_busy.PAUSE = 0.01     # the retries, without the wait
desk_busy.TIMEOUT = 2

IDLE = {
    "/api/colour-test": {"music": False, "running": False, "sunTest": False},
    "/api/follow-sun-test": {"running": False},
    "/api/record-tonight": {"on": False},
}


def with_change(path, **fields):
    answers = json.loads(json.dumps(IDLE))
    answers[path].update(fields)
    return answers


class StandInDesk:
    """Answers each path from a dict (path: JSON, or a (status, raw body) pair). drop: how many requests to close
    unanswered first, as a dropped request."""

    def __init__(self, answers, drop=0):
        self.answers, self.drop, self.asked = answers, drop, []

    def __enter__(self):
        desk = self

        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):
                desk.asked.append(self.path)
                if desk.drop:
                    desk.drop -= 1
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                body = desk.answers.get(self.path)
                status, raw = body if isinstance(body, tuple) else (200 if body is not None else 404,
                                                                    json.dumps(body).encode())
                self.send_response(status)
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def nothing_listening():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def run(*argv):
    """(exit code, printed lines) of desk_busy.py run with argv."""
    out = io.StringIO()
    with redirect_stdout(out):
        code = desk_busy.main(list(argv))
    return code, out.getvalue().splitlines()


class TheBusyCheck(unittest.TestCase):
    def test_an_idle_desk_passes_silently(self):
        with StandInDesk(IDLE) as url:
            self.assertEqual(run(url), (0, []))

    def test_each_kind_of_busy_is_named(self):
        cases = [
            (with_change("/api/colour-test", running=True), "A colour test or calibration is holding the lights."),
            (with_change("/api/follow-sun-test", running=True), "A sun test is running."),
            (with_change("/api/colour-test", sunTest=True), "A sun test is running."),
            (with_change("/api/record-tonight", on=True), '"Record tonight" is on.'),
        ]
        for answers, reason in cases:
            with self.subTest(reason=reason), StandInDesk(answers) as url:
                self.assertEqual(run(url), (1, ["busy: " + reason]))

    def test_music_playing_is_a_notice_not_busy(self):
        # Peter, 1 Dec 2026: a restart only drops the lights out for a few seconds; the music never goes through
        # the desk.
        with StandInDesk(with_change("/api/colour-test", music=True)) as url:
            self.assertEqual(run(url), (0, ["note: Music is playing: the lights will drop out for a few seconds while "
                                            "the desk restarts."]))

    def test_music_playing_alongside_a_real_reason_still_refuses_for_that_reason(self):
        with StandInDesk(with_change("/api/colour-test", music=True, running=True)) as url:
            code, lines = run(url)
        self.assertEqual(code, 1)
        self.assertIn("busy: A colour test or calibration is holding the lights.", lines)
        self.assertNotIn("busy: Music", " ".join(lines))

    def test_an_answer_missing_a_field_counts_as_busy(self):
        # An older desk, or a changed one: never read as "idle".
        answers = json.loads(json.dumps(IDLE))
        del answers["/api/record-tonight"]["on"]
        with StandInDesk(answers) as url:
            code, lines = run(url)
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("busy: Can't read what the desk is doing"), lines)

    def test_a_desk_that_must_answer_and_doesnt_counts_as_busy(self):
        code, lines = run(nothing_listening())
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("busy: Can't read what the desk is doing"), lines)

    def test_a_desk_that_may_be_down_and_is_down_passes_with_a_note(self):
        code, lines = run("--may-be-down", nothing_listening())
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("note: No desk is answering"), lines)

    def test_a_desk_that_may_be_down_but_answers_busy_still_refuses(self):
        for answers in (with_change("/api/colour-test", running=True),
                        {**IDLE, "/api/colour-test": (500, b"oops")},
                        {**IDLE, "/api/colour-test": (200, b"not json")}):
            with self.subTest(answers=answers["/api/colour-test"]), StandInDesk(answers) as url:
                code, lines = run("--may-be-down", url)
                self.assertEqual(code, 1, lines)
                self.assertTrue(all(line.startswith("busy: ") for line in lines), lines)

    def test_one_dropped_request_is_asked_again(self):
        desk = StandInDesk(with_change("/api/colour-test", running=True), drop=1)
        with desk as url:
            code, lines = run(url)
        self.assertEqual((code, lines), (1, ["busy: A colour test or calibration is holding the lights."]))
        self.assertEqual(desk.asked[:2], ["/api/colour-test", "/api/colour-test"])

    def test_a_desk_that_keeps_dropping_counts_as_busy(self):
        with StandInDesk(IDLE, drop=desk_busy.TRIES) as url:
            code, lines = run(url)
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("busy: Can't read what the desk is doing"), lines)

    def test_called_wrongly_counts_as_busy(self):
        for argv in (["--nope"], ["http://a", "http://b"]):
            with self.subTest(argv=argv):
                code, lines = run(*argv)
                self.assertEqual(code, 1)
                self.assertTrue(lines[0].startswith("busy: The busy check was called wrongly"), lines)

    def test_it_runs_on_the_pi_as_sent(self):
        # The laptop sends it and runs it with python3 -I: standard library only, ASCII only.
        text = CHECK.read_bytes()
        self.assertTrue(text.isascii())
        imports = set(re.findall(r"^(?:import|from) (\w+)", text.decode(), re.M))
        self.assertLessEqual(imports, {"json", "os", "sys", "time", "urllib"})


class OneCheckOnly(unittest.TestCase):
    """Read from the files, nothing run."""

    # What only the busy check may say or ask: its questions to the desk and its reasons.
    ITS_OWN = ["/api/record-tonight", "Music is playing", "is holding the lights", "A sun test is running",
               "Record tonight\" is on", "Can't read what the desk is doing"]

    def scripts(self):
        for path in sorted((ROOT / "scripts").rglob("*")):
            if path.suffix in (".ps1", ".sh", ".py") and path != CHECK:
                yield path, path.read_text(encoding="utf-8", errors="replace")

    def test_no_second_copy_of_the_busy_check(self):
        # A second place deciding "is the desk busy" is how the laptop and the Pi drifted apart before.
        copies = [f"{path.relative_to(ROOT)}: {words}" for path, text in self.scripts()
                  for words in self.ITS_OWN if words in text]
        self.assertEqual(copies, [], "only scripts/pi/desk_busy.py may ask or say these")

    def test_no_pi_script_asks_the_desks_state_itself(self):
        # The Pi scripts may only name the check, never ask the desk's colour test or sun test themselves.
        for path in sorted(PI.glob("*")):
            if path.suffix in (".ps1", ".sh") and path != CHECK:
                with self.subTest(script=path.name):
                    text = path.read_text(encoding="utf-8")
                    self.assertNotRegex(text, r"/api/(colour-test|follow-sun-test)")

    def test_every_restart_asks_it_first(self):
        common = (PI / "pi-common.ps1").read_text("utf-8")
        # The check sent is the one in the commit being checked, never the laptop's working tree.
        self.assertIn('show "${From}:scripts/pi/desk_busy.py"', common)
        self.assertNotIn("Join-Path $PSScriptRoot 'desk_busy.py'", common)
        self.assertIn("DeskBusyReasons", common[common.index("function PiPreflight"):])
        for name in ("pi-deploy.ps1", "pi-rollback.ps1", "pi-config.ps1", "pi-install-service.ps1"):
            with self.subTest(script=name):
                self.assertIn("PiPreflight -What", (PI / name).read_text("utf-8"))
        # On the Pi, inside the release lock, right before the stop or restart.
        release = (PI / "pi-release.sh").read_text("utf-8")
        self.assertIn('BUSY_CHECK="${LD_BUSY_CHECK:-$(dirname "$SELF")/desk_busy.py}"', release)
        self.assertEqual(len(re.findall(r'busy="\$\(desk_busy(?: --may-be-down)?\)"', release)), 3)
        install = (PI / "lightdesk-service-install.sh").read_text("utf-8")
        self.assertIn('/desk_busy.py"', install)
        # Asked before the old file is kept, so a busy refusal leaves nothing behind.
        self.assertLess(install.index('python3 -I "$BUSY_CHECK"'), install.index('install -m 644 "$UNIT" "$BEFORE"'))


if __name__ == "__main__":
    unittest.main()
