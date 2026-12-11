"""Safe deploys (scripts/pi/pi-release.sh). No lights, no real service: each test builds a pretend Pi folder in a
temporary place, with a tiny stand-in desk on a spare port and a stand-in for systemd. Needs Linux (links, setsid,
flock, curl): the script tests are skipped on the Windows laptop and run on the Pi and on GitHub."""
import hashlib
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from lightdesk import housefiles

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "pi" / "pi-release.sh"
DATA = ["state.json", "habits.json", "looks.json", "room.json", "addresses.json", "lights.json", "house.json",
        "palettes.json", "votes.json", "push_tokens.json", "library.db", "health.json"]

# The stand-in desk. LIGHTDESK_HOST is only set by the rehearsal. KIND says how this version behaves.
FAKE_DESK = """
import http.server, json, os, sys, threading, time
from pathlib import Path
KIND = %(kind)r
HOME = Path(__file__).absolute().parent.parent
live = "LIGHTDESK_HOST" not in os.environ
if KIND == "crash_always" or (KIND == "crash_live" and live):
    sys.exit("broken on purpose")
for name in ("lights.json", "house.json"):
    if live and (HOME / name).exists() and "breaks_the_desk" in (HOME / name).read_text():
        sys.exit(f"this {name} breaks it")
if KIND == "data_in_version":
    (Path(__file__).resolve().parent.parent / "state.json").write_text("{}")
if live:
    (HOME / "state.json").write_text(json.dumps({"saved_by": %(commit)r}))
STAMP = Path(__file__).absolute().parent / "commit.txt"
# What the desk is doing, as scripts/pi/desk_busy.py asks it: idle, unless a test writes $LD_HOME/.desk-says.json.
IDLE = {"/api/colour-test": {"music": False, "running": False, "sunTest": False},
        "/api/follow-sun-test": {"running": False}, "/api/record-tonight": {"on": False}}
class Answer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = 200
        says = Path(os.environ.get("LD_HOME", HOME)) / ".desk-says.json"
        if self.path in IDLE:
            body = json.dumps({**IDLE, **(json.loads(says.read_text()) if says.exists() else {})}[self.path]).encode()
        elif self.path == "/api/version":     # the commit its code says it is; code from before the check has no such page
            if KIND == "wrong_version" and live:
                body = b'{"commit":"someoneelse"}'
            elif STAMP.exists():
                body = json.dumps({"commit": STAMP.read_text().strip()}).encode()
            else:
                code, body = 404, b'{"detail":"Not Found"}'
        else:
            body = b'{"nope":1}' if KIND == "wrong_answer" and live else b'{"on":true}'
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass
if KIND == "dies_soon" and live:
    threading.Thread(target=lambda: (time.sleep(1.0), os._exit(1)), daemon=True).start()
if KIND == "hangs" and live:
    time.sleep(1000)
http.server.ThreadingHTTPServer(("127.0.0.1", int(os.environ["LIGHTDESK_PORT"])), Answer).serve_forever()
"""

# Stands in for systemd.
FAKE_CTL = """#!/bin/bash
PIDS="$LD_HOME/.fake-pid"
case "$1" in
    active) [ -f "$PIDS" ] && kill -0 "$(cat "$PIDS")" 2>/dev/null ;;
    stop)   if [ -f "$PIDS" ]; then kill "$(cat "$PIDS")" 2>/dev/null; rm -f "$PIDS"; fi; echo stop >> "$LD_HOME/.fake-calls"
            if [ -f "$LD_HOME/.on-stop" ]; then bash "$LD_HOME/.on-stop"; fi ;;   # a desk saving as it stops
    start)  echo start >> "$LD_HOME/.fake-calls"
            cd "$LD_HOME"; LIGHTDESK_PORT="$LD_PORT" setsid nohup .venv/bin/python -m lightdesk --service \\
                > .fake-out 2>&1 < /dev/null &
            echo $! > "$PIDS" ;;
    pid)    cat "$PIDS" 2>/dev/null ;;
    log)    cat "$LD_HOME/.fake-out" 2>/dev/null ;;
esac
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Lists(unittest.TestCase):
    def test_the_data_list_is_the_same_on_both_sides(self):
        ps1 = (ROOT / "scripts" / "pi" / "pi-common.ps1").read_text(encoding="utf-8")
        block = ps1.split("$DataFiles =", 1)[1].split("function", 1)[0]
        names = [w.strip("'") for w in block.replace(",", " ").split() if w.startswith("'")]
        self.assertEqual(sorted(names), sorted(DATA))
        sh = SCRIPT.read_text(encoding="utf-8")
        line = next(l for l in sh.splitlines() if l.startswith("DATA_FILES="))
        self.assertEqual(sorted(line.split('"')[1].split()), sorted(DATA))

    def test_the_script_has_linux_line_endings(self):
        self.assertNotIn(b"\r", SCRIPT.read_bytes())

    def test_the_desk_does_not_follow_links_to_find_its_data(self):
        for name in ("__main__.py", "server.py"):
            self.assertNotIn("Path(__file__).resolve()", (ROOT / "lightdesk" / name).read_text(encoding="utf-8"))


@unittest.skipUnless(os.name == "posix" and shutil.which("flock") and shutil.which("setsid") and shutil.which("curl"),
                     "needs Linux")
class Release(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="safe-deploy-"))
        self.home = self.tmp / "lightdesk"
        self.home.mkdir()
        self.ctl = self.tmp / "ctl.sh"
        self.ctl.write_text(FAKE_CTL)
        self.ctl.chmod(self.ctl.stat().st_mode | stat.S_IEXEC)
        self.port, self.rehearsal = free_port(), free_port()
        self.env = dict(os.environ, LD_HOME=str(self.home), LD_CTL=str(self.ctl), LD_PORT=str(self.port),
                        LD_REHEARSAL_PORT=str(self.rehearsal), LD_CHECK_LIMIT="6", LD_CHECK_STEADY="2",
                        LD_CHECK_EVERY="0.3", LD_REHEARSAL_LIMIT="8", LD_REHEARSAL_HOLD="0.3", LD_MIN_FREE_MB="1")
        self.addCleanup(self.clean)
        self.make_flat()
        self.ctl_call("start")
        self.wait_answers()

    def clean(self):
        try:
            self.ctl_call("stop")
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)

    # --- building the pretend Pi ---

    def package(self, into: Path, kind="ok", commit="abc", requirements="# nothing\n", stamp=""):
        """stamp: what git archive wrote into lightdesk/commit.txt ("" means the commit itself, None no file)."""
        (into / "lightdesk").mkdir(parents=True)
        text = "# LIGHTDESK_PORT\n" + FAKE_DESK % {"kind": kind, "commit": commit}
        (into / "lightdesk" / "__main__.py").write_text(text)
        if stamp is not None:
            (into / "lightdesk" / "commit.txt").write_text((stamp or commit) + "\n")
        (into / "lightdesk" / "server.py").write_text("ROOT = Path(__file__).absolute().parent.parent\n")
        (into / "web").mkdir()
        (into / "web" / "index.html").write_text("page")
        (into / "scripts" / "pi").mkdir(parents=True)
        (into / "scripts" / "pi" / "marker.sh").write_text(commit)
        (into / "requirements.txt").write_text(requirements, newline="")

    def make_flat(self):
        """The Pi's folder as it is before the cut-over."""
        self.package(self.home, commit="flat", stamp=None)    # the Pi's code is from before the commit stamp
        # As the old code really reads: follows the links to find its data, until the cut-over changes that.
        for name in ("__main__.py", "server.py"):
            p = self.home / "lightdesk" / name
            p.write_text(p.read_text().replace("Path(__file__).absolute().parent.parent",
                                               "Path(__file__).resolve().parent.parent"))
        (self.home / "DEPLOYED").write_text("flat123\n")
        (self.home / ".gitignore").write_text("x")
        venv = self.home / ".venv" / "bin"
        venv.mkdir(parents=True)
        (venv / "python").symlink_to(sys.executable)
        for name in DATA:
            (self.home / name).write_text(json.dumps({"his": name}))
        (self.home / "secrets").mkdir()
        (self.home / "secrets" / "key.json").write_text("secret")
        (self.home / "logs").mkdir()
        (self.home / "logs" / "lightdesk.log").write_text("log")

    def tar(self, kind="ok", commit="new1", requirements="# nothing\n", change=None, stamp="") -> Path:
        src = self.tmp / f"src-{commit}"
        self.package(src, kind, commit, requirements, stamp)
        for name in DATA:                   # a version in git carries some of these: they must not land
            (src / name).write_text("from git")
        if change:
            change(src)
        out = self.tmp / f"{commit}.tar"
        with tarfile.open(out, "w") as t:
            t.add(src, arcname=".")
        return out

    # --- running it ---

    def run_script(self, *args, timeout=90):
        return subprocess.run(["bash", str(SCRIPT), *args], env=self.env, capture_output=True, text=True,
                              timeout=timeout)

    def deploy(self, kind="ok", commit="new1", **kw):
        return self.run_script("deploy", str(self.tar(kind, commit, **kw)), commit)

    def ctl_call(self, what):
        return subprocess.run([str(self.ctl), what], env=self.env, capture_output=True, text=True)

    def answer(self):
        import urllib.request
        try:
            return urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/power", timeout=2).read().decode()
        except OSError:
            return None

    def wait_answers(self, limit=8.0):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if self.answer():
                return True
            time.sleep(0.1)
        self.fail("the stand-in desk never answered")

    def live(self):
        return os.path.basename(os.readlink(self.home / "current"))

    def previous(self):
        return os.path.basename(os.readlink(self.home / "previous"))

    def saved_by(self):
        return json.loads((self.home / "state.json").read_text()).get("saved_by")

    def assert_data_safe(self):
        """His files are real files in the desk's folder, unchanged (state.json is the running desk's), none in a
        version."""
        for name in DATA:
            path = self.home / name
            self.assertTrue(path.is_file() and not path.is_symlink(), name)
            if name != "state.json":
                self.assertEqual(json.loads(path.read_text()), {"his": name})
        self.assertEqual((self.home / "secrets" / "key.json").read_text(), "secret")
        self.assertFalse((self.home / "secrets").is_symlink())
        self.assertEqual((self.home / "logs" / "lightdesk.log").read_text(), "log")
        self.assertFalse((self.home / "logs").is_symlink())
        versions = self.home / "versions"
        if versions.exists():
            for version in versions.iterdir():
                for name in DATA + ["secrets", "logs"]:
                    self.assertFalse((version / name).exists(), f"{name} in {version.name}")

    # --- the first deploy, from the old folder ---

    def test_first_deploy_moves_to_the_new_layout(self):
        r = self.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DONE", r.stdout)
        self.assertTrue(self.live().endswith("-new1"))
        self.assertTrue(self.previous().endswith("-flat123-was-live"))
        self.assertEqual(self.answer(), '{"on":true}')
        self.assertEqual(self.saved_by(), "new1")
        self.assert_data_safe()
        for name in ("lightdesk", "web", "scripts", "requirements.txt", "DEPLOYED", ".venv"):
            self.assertTrue((self.home / name).is_symlink(), name)
        self.assertEqual((self.home / "scripts" / "pi" / "marker.sh").read_text(), "new1")   # the backup job's path
        self.assertEqual((self.home / "DEPLOYED").read_text().strip(), "new1")
        self.assertFalse((self.home / "flat-before-cutover").exists())
        self.assertTrue((self.home / "venvs").is_dir())
        self.assertEqual(len(list((self.home / "venvs").iterdir())), 1, "no second copy of the packages")

    def test_the_old_code_is_kept_finding_its_data_outside_the_version(self):
        self.deploy()
        kept = self.home / "versions" / self.previous() / "lightdesk"
        for name in ("__main__.py", "server.py"):
            self.assertNotIn("Path(__file__).resolve().parent.parent", (kept / name).read_text())

    def test_a_copy_of_his_data_is_taken_before_the_switch(self):
        self.deploy()
        snaps = list((self.home / "data-before-deploy").iterdir())
        self.assertEqual(len(snaps), 1)
        self.assertEqual(json.loads((snaps[0] / "habits.json").read_text()), {"his": "habits.json"})
        self.assertFalse((snaps[0] / "secrets").exists())

    # --- broken versions ---

    def test_a_version_that_will_not_start_never_reaches_the_live_desk(self):
        pid = self.ctl_call("pid").stdout
        r = self.deploy("crash_always")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NOT DEPLOYED", r.stdout)
        self.assertEqual(self.ctl_call("pid").stdout, pid, "the live desk was restarted")
        self.assertFalse((self.home / "current").exists(), "the old folder is still as it was")
        self.assertFalse((self.home / "lightdesk").is_symlink())
        self.assertEqual(self.answer(), '{"on":true}')
        self.assert_data_safe()

    def test_one_slow_answer_in_the_rehearsal_is_not_a_failure(self):
        def slow_once(src):
            p = src / "lightdesk" / "__main__.py"
            p.write_text(p.read_text().replace(
                "class Answer(", "calls = []\nclass Answer(").replace(
                "    def do_GET(self):\n", "    def do_GET(self):\n"
                "        calls.append(1)\n"
                "        if len(calls) == 3: time.sleep(6)\n"))
        r = self.deploy(commit="slow", change=slow_once)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_syntax_error_never_reaches_the_live_desk(self):
        self.deploy()
        live = self.live()

        def break_it(src):
            (src / "lightdesk" / "__main__.py").write_text("# LIGHTDESK_PORT\ndef oops(:\n")
        r = self.deploy(commit="syntax", change=break_it)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(self.live(), live)
        self.assertIn("oops", r.stdout, "what it printed is shown")

    def test_failing_only_when_live_switches_back_by_itself(self):
        self.deploy(commit="good")
        live = self.live()
        before = self.previous()
        r = self.deploy("crash_live", "bad")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("THE NEW VERSION DID NOT WORK", r.stdout)
        self.assertIn("SWITCHED BACK", r.stdout)
        self.assertEqual(self.live(), live)
        self.assertEqual(self.previous(), before)
        self.assertEqual(self.answer(), '{"on":true}')
        self.assertEqual(self.saved_by(), "good")
        self.assert_data_safe()

    def test_wrong_answer_never_answering_and_dying_soon_all_switch_back(self):
        self.deploy(commit="good")
        live = self.live()
        for kind in ("wrong_answer", "wrong_version", "hangs", "dies_soon"):
            with self.subTest(kind):
                r = self.deploy(kind, kind.replace("_", ""))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertEqual(self.live(), live)
                self.assertEqual(self.answer(), '{"on":true}')
                self.assert_data_safe()

    def test_the_very_first_deploy_failing_goes_back_to_the_running_code(self):
        r = self.deploy("crash_live", "bad")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("SWITCHED BACK", r.stdout)
        self.assertTrue(self.live().endswith("-flat123-was-live"))
        self.assertEqual(self.answer(), '{"on":true}')
        self.assert_data_safe()

    def test_data_turning_up_in_a_version_folder_is_refused(self):
        self.deploy(commit="good")
        live = self.live()
        r = self.deploy("data_in_version", "leaky")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("inside the version folder", r.stdout)
        self.assertEqual(self.live(), live)

    def test_a_bad_copy_changes_nothing(self):
        self.deploy(commit="good")
        live = self.live()
        pid = self.ctl_call("pid").stdout
        bad = self.tmp / "bad.tar"
        bad.write_bytes(self.tar(commit="cut").read_bytes()[:700])
        r = self.run_script("deploy", str(bad), "cut")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NOT DEPLOYED", r.stdout)
        self.assertEqual(self.live(), live)
        self.assertEqual(self.ctl_call("pid").stdout, pid)
        self.assertFalse(list((self.home / "versions").glob("*cut*")))

    # --- the code says which commit it is ---

    def test_deployed_holds_the_whole_commit_the_code_says(self):
        whole = "0f04b13" + "a" * 33
        r = self.deploy(commit="0f04b13", stamp=whole)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.live().endswith("-0f04b13"))
        self.assertEqual((self.home / "DEPLOYED").read_text().strip(), whole)
        self.assertIn("Deploying 0f04b13.", r.stdout)

    def test_code_that_is_another_commit_is_refused(self):
        # The bug this guards: DEPLOYED said one commit while the Pi ran another.
        self.deploy(commit="good")
        live = self.live()
        r = self.deploy(commit="7e0ea76", stamp="0f04b13" + "a" * 33)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NOT DEPLOYED: this code says it is 0f04b13, not 7e0ea76", r.stdout)
        self.assertEqual(self.live(), live)
        self.assertFalse(list((self.home / "versions").glob("*7e0ea76*")))
        self.assertFalse(list((self.home / "versions").glob("*0f04b13*")))
        for asked in ("0f0", "--"):     # too short to tell commits apart, or nothing left once cleaned up
            with self.subTest(asked):
                r = self.deploy(commit=asked, stamp="0f04b13" + "a" * 33)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("NOT DEPLOYED: this code says it is 0f04b13", r.stdout)
                self.assertEqual(self.live(), live)

    def test_code_from_before_the_stamp_still_deploys(self):
        for stamp, commit in ((None, "nostamp"), ("$Format:%H$", "checkout")):
            with self.subTest(commit):
                r = self.deploy(commit=commit, stamp=stamp)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.home / "DEPLOYED").read_text().strip(), commit)
                self.assertIn("older than the commit check", r.stdout)

    def test_switching_by_hand_to_a_version_that_runs_other_code_returns(self):
        self.deploy(commit="one")
        self.deploy(commit="two")
        two, one = self.live(), self.previous()
        # Its stamp still says "one", but its code now answers "someoneelse". (Editing commit.txt instead changed both
        # sides at once, since the stand-in answers from that same file, so the test passed nothing: CI, 30 Nov.)
        main = self.home / "versions" / one / "lightdesk" / "__main__.py"
        main.write_text(main.read_text().replace("KIND = 'ok'", "KIND = 'wrong_version'"))
        self.assertIn("wrong_version", main.read_text())
        r = self.run_script("back")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("isn't running one", r.stdout)
        self.assertIn("someoneelse", r.stdout)
        self.assertEqual(self.live(), two)

    def test_too_old_a_commit_is_refused(self):
        def old_code(src):
            p = src / "lightdesk" / "__main__.py"
            p.write_text(p.read_text().replace("LIGHTDESK_PORT", "PORT"))
        r = self.deploy(commit="ancient", change=old_code)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("older than safe deploys", r.stdout)

    def test_when_the_switch_back_fails_too_it_says_so(self):
        self.deploy(commit="good")
        # The old version stops working behind its back.
        old = self.home / "versions" / self.live() / "lightdesk" / "__main__.py"
        old.write_text("raise SystemExit('gone')\n")
        r = self.deploy("crash_live", "bad")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("THE SWITCH BACK FAILED TOO", r.stdout)
        self.assert_data_safe()

    def test_when_the_new_place_fails_too_the_old_folder_comes_back(self):
        """The first deploy fails, and so does the copy of the old code: the old folder returns as it was."""
        p = self.home / "lightdesk" / "__main__.py"
        # (the copy made at the cut-over won't run; the original, once restored, has to)
        p.write_text("import os, sys\n"
                     "if 'versions' in os.path.realpath(__file__): sys.exit('not from a version')\n" + p.read_text())
        self.ctl_call("stop")
        self.ctl_call("start")
        self.wait_answers()
        r = self.deploy("crash_live", "bad")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("exactly as it was", r.stdout)
        self.assertFalse((self.home / "current").exists())
        self.assertFalse((self.home / "lightdesk").is_symlink())
        self.assertFalse((self.home / "flat-before-cutover").exists())
        self.assertEqual(self.answer(), '{"on":true}')
        self.assert_data_safe()

    def test_a_cut_over_left_half_done_is_undone_first(self):
        aside = self.home / "flat-before-cutover"
        aside.mkdir()
        os.rename(self.home / "web", aside / "web")
        (self.home / "web").symlink_to("current/web")
        r = self.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("cut short", r.stdout)
        self.assertEqual(self.answer(), '{"on":true}')
        kept = self.home / "versions" / self.previous()
        self.assertTrue((kept / "web" / "index.html").exists(), "the old code is whole again")

    # --- switching back by hand ---

    def test_switching_back_by_hand_and_forward_again(self):
        self.deploy(commit="one")
        self.deploy(commit="two")
        two = self.live()
        one = self.previous()
        self.assertTrue(one.endswith("-one"))
        r = self.run_script("back")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.live(), one)
        self.assertEqual(self.previous(), two)
        self.assertEqual(self.saved_by(), "one")
        self.assertEqual((self.home / "DEPLOYED").read_text().strip(), "one")
        self.assert_data_safe()
        self.run_script("back")
        self.assertEqual(self.live(), two)

    def test_switching_by_hand_to_a_named_version(self):
        self.deploy(commit="one")
        was_live = self.previous()
        self.deploy(commit="two")
        r = self.run_script("back", was_live)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.live(), was_live)
        self.assertEqual(self.run_script("back", "no-such-version").returncode, 1)

    def test_switching_by_hand_to_a_bad_version_returns(self):
        self.deploy(commit="one")
        self.deploy(commit="two")
        two, one = self.live(), self.previous()
        (self.home / "versions" / one / "lightdesk" / "__main__.py").write_text("raise SystemExit('gone')\n")
        r = self.run_script("back")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.live(), two)
        self.assertEqual(self.answer(), '{"on":true}')

    def test_no_layout_yet_nothing_to_switch_to(self):
        r = self.run_script("back")
        self.assertEqual(r.returncode, 1)
        self.assertIn("NOT SWITCHED", r.stdout)
        self.assertFalse((self.home / "current").exists())

    def test_the_list_shows_what_is_live(self):
        self.deploy(commit="one")
        out = self.run_script("list").stdout
        self.assertRegex(out, r"-one <- LIVE")
        self.assertRegex(out, r"-was-live <- a switch back goes here")

    # --- how much is kept ---

    def test_only_a_few_versions_are_kept(self):
        for n in range(6):
            self.assertEqual(self.deploy(commit=f"v{n}").returncode, 0)
            time.sleep(1.01)     # (the folders are named to the second)
        names = sorted(p.name for p in (self.home / "versions").iterdir())
        self.assertEqual([n.rsplit("-", 1)[1] for n in names], ["v2", "v3", "v4", "v5"], "live + 3 old")
        self.assertEqual(self.live(), names[-1])
        self.assertEqual(self.previous(), names[-2])
        self.assertLessEqual(len(list((self.home / "data-before-deploy").iterdir())), 4)
        self.assert_data_safe()

    def test_a_failed_version_goes_at_the_next_deploy(self):
        self.deploy(commit="good")
        self.deploy("crash_live", "bad")
        self.assertTrue(list((self.home / "versions").glob("*-bad")))
        time.sleep(1.01)
        self.deploy(commit="better")
        self.assertFalse(list((self.home / "versions").glob("*-bad")))

    def fake_pip(self, code=0):
        """python -m pip finds this one: what pip really does needs the internet, and pip itself isn't under test."""
        folder = self.tmp / "fakepip" / "pip"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "__init__.py").write_text("")   # (a real package, or an installed pip would win)
        (folder / "__main__.py").write_text(f"raise SystemExit({code})\n")
        self.env["PYTHONPATH"] = str(folder.parent)

    def test_packages_that_will_not_install_change_nothing(self):
        self.deploy(commit="one")
        live = self.live()
        self.fake_pip(1)
        r = self.deploy(commit="two", requirements="# nothing, changed\n")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("wouldn't install", r.stdout)
        self.assertEqual(self.live(), live)
        self.assertEqual(len(os.listdir(self.home / "venvs")), 1, "the half-made copy is gone")

    def test_new_requirements_get_their_own_packages_and_going_back_uses_the_old(self):
        self.fake_pip()
        self.deploy(commit="one")
        first = {p.name for p in (self.home / "venvs").iterdir()}
        r = self.deploy(commit="two", requirements="# nothing, changed\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        both = {p.name for p in (self.home / "venvs").iterdir()}
        self.assertEqual(len(both), 2, r.stdout)
        self.assertTrue(first < both)
        wanted = hashlib.sha256(b"# nothing, changed\n").hexdigest()[:12]
        self.assertEqual(os.path.basename(os.readlink(self.home / "versions" / self.live() / ".venv")), wanted)
        self.assertEqual(self.run_script("back").returncode, 0)
        self.assertEqual(os.path.basename(os.readlink(self.home / "versions" / self.live() / ".venv")), first.pop())

    def test_windows_line_endings_in_requirements_are_the_same_requirements(self):
        self.deploy(commit="one")
        self.deploy(commit="two", requirements="# nothing\r\n")
        self.assertEqual(len(list((self.home / "venvs").iterdir())), 1)

    # --- going away half way ---

    def test_it_finishes_on_its_own_if_the_laptop_goes_away(self):
        tar = self.tar(commit="alone")
        p = subprocess.Popen(["bash", str(SCRIPT), "follow", "deploy", str(tar), "alone"], env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        p.stdout.readline()                                # it has started
        os.killpg(p.pid, signal.SIGKILL)                   # the connection is gone
        p.stdout.close()
        p.wait()
        end = time.monotonic() + 30
        while time.monotonic() < end and not list((self.home / "deploy-logs").glob("*.result")):
            time.sleep(0.2)
        self.assertEqual(next((self.home / "deploy-logs").glob("*.result")).read_text().strip(), "0")
        self.assertTrue(self.live().endswith("-alone"))
        self.assertEqual(self.answer(), '{"on":true}')

    def test_follow_shows_the_progress_and_the_real_result(self):
        r = self.run_script("follow", "deploy", str(self.tar("crash_live", "bad")), "bad")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("SWITCHED BACK", r.stdout)

    def test_two_at_once_are_refused(self):
        lock = subprocess.Popen(["flock", str(self.home / ".release.lock"), "sleep", "20"])
        self.addCleanup(lock.wait)
        self.addCleanup(lock.kill)
        time.sleep(0.5)
        r = self.deploy()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Another deploy", r.stdout)

    def test_with_the_desk_not_running_it_only_swaps(self):
        self.ctl_call("stop")
        (self.home / ".fake-calls").unlink(missing_ok=True)
        r = self.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("isn't running", r.stdout)
        self.assertTrue(self.live().endswith("-new1"))
        self.assertFalse((self.home / ".fake-calls").exists(), "the desk must not be started or stopped")

    def test_a_stop_that_fails_changes_nothing(self):
        self.deploy(commit="good")
        live = self.live()
        text = self.ctl.read_text().replace('stop)   if', 'stop)   exit 1; if')
        self.ctl.write_text(text)
        r = self.deploy(commit="next")
        self.ctl.write_text(FAKE_CTL)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.live(), live)
        self.assertEqual(self.answer(), '{"on":true}')

    # Round-4 review of #7, 1 Dec 2026: the stop went ahead on the laptop's earlier answer. Now the Pi asks
    # scripts/pi/desk_busy.py (the one busy check) inside the lock, right before each stop. Each failed before.
    def desk_says(self, **answers):
        (self.home / ".desk-says.json").write_text(json.dumps({f"/api/{k}": v for k, v in answers.items()}))

    def assert_refused_busy(self, r, reason, live):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the desk is busy", r.stdout)
        self.assertIn(reason, r.stdout)
        self.assertEqual(self.live(), live)
        self.assertNotIn("stop", (self.home / ".fake-calls").read_text() if (self.home / ".fake-calls").exists()
                         else "")
        self.assertEqual(self.answer(), '{"on":true}', "the live desk still answers")

    def test_a_deploy_refuses_when_a_colour_test_started_after_the_laptops_check(self):
        self.deploy(commit="good")
        live = self.live()
        (self.home / ".fake-calls").unlink(missing_ok=True)
        self.desk_says(**{"colour-test": {"music": False, "running": True, "sunTest": False}})
        self.assert_refused_busy(self.deploy(commit="next"), "A colour test or calibration is holding the lights.", live)

    def test_a_deploy_goes_ahead_with_music_playing_and_says_so(self):
        # Peter, 1 Dec 2026 (reconfirmed 4 Dec): music is a notice, never a refusal.
        self.deploy(commit="good")
        live = self.live()
        self.desk_says(**{"colour-test": {"music": True, "running": False, "sunTest": False}})
        r = self.deploy(commit="next")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Music is playing: the lights will drop out for a few seconds", r.stdout + r.stderr)
        self.assertNotIn("the desk is busy", r.stdout + r.stderr)
        self.assertNotEqual(self.live(), live)
        self.assertTrue(self.live().endswith("-next"))

    def test_a_switch_back_refuses_when_a_sun_test_is_running(self):
        self.deploy(commit="one")
        self.deploy(commit="two")
        live = self.live()
        (self.home / ".fake-calls").unlink(missing_ok=True)
        self.desk_says(**{"follow-sun-test": {"running": True}})
        self.assert_refused_busy(self.run_script("back"), "A sun test is running.", live)

    def test_a_room_push_refuses_when_record_tonight_is_on(self):
        self.deploy(commit="good")
        old = (self.home / "lights.json").read_text()
        live = self.live()
        (self.home / ".fake-calls").unlink(missing_ok=True)
        self.desk_says(**{"record-tonight": {"on": True}})
        r = self.push_config(json.dumps({"lights": [{"id": "bar", "driver": "wled"}]}))
        self.assert_refused_busy(r, '"Record tonight" is on.', live)
        self.assertEqual((self.home / "lights.json").read_text(), old)

    def test_a_deploy_refuses_when_the_busy_check_is_missing(self):
        self.deploy(commit="good")
        live = self.live()
        (self.home / ".fake-calls").unlink(missing_ok=True)
        self.env["LD_BUSY_CHECK"] = str(self.tmp / "no-such-check.py")
        self.assert_refused_busy(self.deploy(commit="next"), "is missing, so the desk can't be asked", live)


    # --- a new room.json, lights.json or house.json (pi-config.ps1 -Push) ---

    def push_config(self, text, name="lights.json", expected=None):
        new = self.tmp / f"new-{name}"
        new.write_text(text)
        if expected is None:
            expected = hashlib.sha256((self.home / name).read_bytes()).hexdigest()
        return self.run_script("config", name, str(new), expected)

    def test_config_puts_the_new_file_in_restarts_the_desk_and_keeps_the_old(self):
        old = (self.home / "lights.json").read_text()
        new = json.dumps({"lights": [{"id": "bar", "driver": "wled"}]})
        r = self.push_config(new)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.home / "lights.json").read_text(), new)
        self.assertIn("stop", (self.home / ".fake-calls").read_text())
        self.assertEqual(self.answer(), '{"on":true}')
        kept = list((self.home / "config-before-push").glob("*-lights.json/lights.json"))
        self.assertEqual([k.read_text() for k in kept], [old])
        self.assertRegex(kept[0].parent.name, r"^\d{8}-\d{6}-lights\.json$")

    def test_config_a_save_while_the_desk_stops_is_not_overwritten(self):
        # Regression (review, 30 Nov 2026): the file was swapped while the desk ran, so a desk writing its room as it
        # stopped (or an editor save) was lost under the push. Now: stop, look again, refuse if it changed.
        saved = json.dumps({"lights": [{"id": "saved-by-the-desk", "driver": "wled"}]})
        (self.home / ".on-stop").write_text(f"printf '%s' '{saved}' > \"$LD_HOME/lights.json\"\n")
        r = self.push_config(json.dumps({"lights": [{"id": "bar", "driver": "wled"}]}))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("changed while it was stopping", r.stdout)
        self.assertEqual((self.home / "lights.json").read_text(), saved)
        self.assertEqual(self.answer(), '{"on":true}')

    def test_config_refused_after_the_stop_says_when_the_desk_doesnt_come_back(self):
        # Regression (CI, 1 Dec 2026): a push refused after stopping the desk started it again without waiting for it
        # to answer, and said "the live desk is as it was" either way. Now it waits, and a desk that doesn't answer
        # needs someone (exit 3).
        saved = json.dumps({"lights": [{"id": "saved-by-the-desk", "driver": "wled"}]})
        (self.home / ".on-stop").write_text(
            f"printf '%s' '{saved}' > \"$LD_HOME/lights.json\"\n"
            "printf '%s' \"raise SystemExit('gone')\" > \"$LD_HOME/lightdesk/__main__.py\"\n")
        r = self.push_config(json.dumps({"lights": [{"id": "bar", "driver": "wled"}]}))
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("THE DESK DOESN'T ANSWER after starting it again", r.stdout)
        self.assertNotIn("The live desk is as it was", r.stdout)
        self.assertEqual((self.home / "lights.json").read_text(), saved)

    def test_config_pushes_never_remove_the_deploys_snapshots(self):
        # Regression (review, 30 Nov 2026): room pushes kept their copies among the deploys' snapshots and prune
        # counted them together, so a few pushes removed the snapshots a switch back relies on.
        self.assertEqual(self.deploy(commit="one").returncode, 0)
        deploys = sorted(p.name for p in (self.home / "data-before-deploy").iterdir())
        self.assertTrue(deploys)
        for n in range(12):
            r = self.push_config(json.dumps({"lights": [{"id": f"bar{n}", "driver": "wled"}]}))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            time.sleep(1.01)     # (the folders are named to the second)
        self.assertEqual(sorted(p.name for p in (self.home / "data-before-deploy").iterdir()), deploys)
        self.assertEqual(len(list((self.home / "config-before-push").iterdir())), 10)

    def test_config_refuses_when_the_pi_saved_a_change_since_the_pull(self):
        before = (self.home / "room.json").read_text()
        r = self.push_config(json.dumps({"lights": {}}), name="room.json", expected="0" * 64)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("changed since the last pull", r.stdout)
        self.assertEqual((self.home / "room.json").read_text(), before)
        self.assertNotIn("stop", (self.home / ".fake-calls").read_text())

    def test_config_refuses_a_file_the_desk_cannot_read(self):
        before = (self.home / "lights.json").read_text()
        for bad in ("{not json", json.dumps({"lights": [{"name": "no id or driver"}]}), "[]"):
            with self.subTest(bad=bad):
                r = self.push_config(bad)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual((self.home / "lights.json").read_text(), before)

    def test_config_only_takes_the_house_files(self):
        r = self.push_config("{}", name="state.json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not room.json, lights.json or house.json", r.stdout)

    def test_config_puts_in_a_house_json_the_desk_never_had(self):
        # The first push of house.json: the Pi had none, so the laptop's fingerprint is "none" and there's no old copy.
        (self.home / "house.json").unlink(missing_ok=True)
        new = json.dumps({"gateway": "192.168.1.1"})
        r = self.push_config(new, name="house.json", expected="none")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.home / "house.json").read_text(), new)
        self.assertIn("had none before", r.stdout)
        self.assertEqual(list((self.home / "config-before-push").glob("*/house.json")), [])

    def test_config_a_first_house_json_that_breaks_the_desk_is_taken_away(self):
        (self.home / "house.json").unlink(missing_ok=True)
        r = self.push_config(json.dumps({"x": "breaks_the_desk"}), name="house.json", expected="none")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertFalse((self.home / "house.json").exists())
        self.assertEqual(self.answer(), '{"on":true}')

    def test_config_refuses_a_first_push_when_the_desk_has_one_after_all(self):
        before = (self.home / "house.json").read_text()
        r = self.push_config(json.dumps({"gateway": "192.168.1.1"}), name="house.json", expected="none")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("changed since the last pull", r.stdout)
        self.assertEqual((self.home / "house.json").read_text(), before)

    def test_config_a_file_that_breaks_the_desk_is_put_back(self):
        old = (self.home / "lights.json").read_text()
        r = self.push_config(json.dumps({"lights": [], "x": "breaks_the_desk"}))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual((self.home / "lights.json").read_text(), old)
        self.assertEqual(self.answer(), '{"on":true}')

    def test_config_already_there_does_nothing(self):
        # A valid file: the pretend home's {"his": ...} placeholder is refused before the "already there" check.
        same = json.dumps({"lights": [{"id": "bar", "driver": "wled"}]})
        (self.home / "lights.json").write_text(same)
        r = self.push_config(same, expected="0" * 64)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("already", r.stdout)
        self.assertNotIn("stop", (self.home / ".fake-calls").read_text())

@unittest.skipUnless(os.name == "posix", "needs links")
class RealDeskPaths(unittest.TestCase):
    def test_the_real_desk_reached_through_a_link_keeps_its_data_outside_the_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / "lightdesk").symlink_to(ROOT / "lightdesk", target_is_directory=True)
            (home / "web").symlink_to(ROOT / "web", target_is_directory=True)
            (home / "lights.json").write_text('{"lights": []}')
            out = subprocess.run(
                [sys.executable, "-c",
                 "import lightdesk.__main__ as m, lightdesk.server as s;"
                 "print(s.ROOT); print(s.desk.state_path); print(m.LOG_DIR); print(m.PORT, m.HOST)"],
                cwd=home, capture_output=True, text=True, timeout=120,
                env={**{k: v for k, v in os.environ.items() if k != housefiles.ENV},   # the real desk: its own folder, not the test house
                     "LIGHTDESK_PORT": "18999", "LIGHTDESK_HOST": "127.0.0.1"})
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(out.stdout.split("\n")[:4], [str(home), str(home / "state.json"), str(home / "logs"),
                                                          "18999 127.0.0.1"])


if __name__ == "__main__":
    unittest.main()
