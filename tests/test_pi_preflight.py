"""Every script that changes the desk on the Pi goes through one shared check first: PiPreflight, in
scripts/pi/pi-common.ps1. It refuses, in words and changing nothing, when the commit isn't on GitHub's main with Desk
checks passed, when the desk is busy (a test, record tonight), when another deploy, rollback, room push or
service install holds the Pi's release lock, or when a tool it needs (git, gh, ssh, scp) is missing. -Emergency goes
on anyway, and logs it, except a missing ssh, scp or git, or another job holding the Pi's lock (going on would fail
partway; a missing gh, which only checks CI, can be gone past).

Two kinds of test:
- read from the files (nothing run): every Pi script calls PiPreflight before it changes anything, and nothing else
  asks GitHub or the desk on its own (one system decides);
- the check itself, lifted out of pi-common.ps1 (loading the whole file would look for the Pi) and run with stand-ins
  for git, gh, ssh and the desk. No network, nothing on the Pi. Runs where PowerShell is installed (the laptop;
  skipped elsewhere)."""
import json
import os
import socket
import sys
import threading
import re
import shutil
import subprocess
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PI = ROOT / "scripts" / "pi"
COMMON = PI / "pi-common.ps1"
SHELL = shutil.which("pwsh") or shutil.which("powershell")

# Scripts that load pi-common.ps1 but only read from the Pi, so they need no preflight. Each is checked below to
# hold nothing that changes the desk. (calibration-capture.ps1 reads the desk's lights.json over ssh; it drives the
# lights only through the desk's own colour-test API, and its one rm is on the phone, over adb.)
READ_ONLY = {"pi-backup.ps1", "calibration-capture.ps1"}
CHANGES_THE_DESK = re.compile(r"\b(PiRelease|PiLocked|systemctl|sudo)\b|\brm -|\bmv ")


def pi_scripts() -> dict[str, str]:
    """Every laptop-side Pi script that loads the shared file, by name, with its text."""
    found = {}
    for path in sorted((ROOT / "scripts").rglob("*.ps1")):
        text = path.read_text("utf-8")
        if path != COMMON and re.search(r"^\.\s.*pi-common\.ps1", text, re.MULTILINE):
            found[path.name] = text
    return found


def code_lines(text: str) -> str:
    """The script without its comment lines (so a comment naming a function isn't a call)."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


class EveryPiScriptUsesTheSharedCheck(unittest.TestCase):
    def test_there_are_pi_scripts_to_check(self):
        # (So a renamed folder can't make every test below pass on nothing.)
        self.assertGreaterEqual(len(pi_scripts()), 5, sorted(pi_scripts()))

    def test_each_calls_the_preflight_before_it_changes_anything(self):
        for name, text in pi_scripts().items():
            if name in READ_ONLY:
                continue
            with self.subTest(script=name):
                code = code_lines(text)
                self.assertIn("PiPreflight", code, f"{name} changes the desk without the shared check")
                # A change: a release, a locked command, a copy onto the Pi (a copy from it only reads), anything run
                # with sudo, or ssh with a terminal (-t: the service install, which asks for sudo's password).
                first_change = min((m.start() for m in re.finditer(
                    r"^\s*(?:\$\w+ = )?(?:PiRelease|PiLocked) |^\s*PiCopy .*\"\$\{PiHost\}:[^\"]*\"\s*$"
                    r"|\bsudo\b|^\s*&\s*ssh\s+-t\b",
                    code, re.MULTILINE)), default=len(code))
                self.assertLess(code.index("PiPreflight"), first_change,
                                f"{name} reaches the Pi before the shared check")

    def test_the_read_only_ones_change_nothing(self):
        for name in READ_ONLY:
            with self.subTest(script=name):
                on_the_pi = "\n".join(line for line in code_lines(pi_scripts()[name]).splitlines()
                                      if "Invoke-Adb" not in line)   # the phone's commands, not the Pi's
                self.assertIsNone(CHANGES_THE_DESK.search(on_the_pi))

    def test_only_the_shared_file_asks_github_or_the_desk(self):
        # One system decides: no script keeps its own "Desk checks passed?" or "is the desk busy?".
        for name, text in pi_scripts().items():
            with self.subTest(script=name):
                code = code_lines(text)
                self.assertNotIn("gh run list", code)
                self.assertNotIn("DeskBusyReasons", code)
                self.assertNotIn("CiRefusals", code)
                self.assertNotIn("/api/colour-test", code)

    def test_what_is_sent_comes_from_the_commit_the_check_passed(self):
        # Not origin/main by name again after the check: a fetch (from another worktree too) could move it between.
        for name in ("pi-rollback.ps1", "pi-config.ps1"):
            with self.subTest(script=name):
                code = code_lines(pi_scripts()[name])
                self.assertRegex(code, r"\$sha = PiPreflight -What")
                self.assertNotIn("show origin/main:", code)
        config = code_lines(pi_scripts()["pi-config.ps1"])
        # The file pushed is this computer's copy (never git's: house files aren't in it), its fingerprint looked up
        # after the check; the release script and busy check come from the commit the check passed.
        self.assertLess(config.index("$sha = PiPreflight"), config.index("(MirrorHashes)[$Push]"))
        self.assertIn("HousePath $Push", config)
        self.assertNotIn("show ${sha}:$Push", config)
        for part in ("scripts/pi/pi-release.sh", "scripts/pi/desk_busy.py"):
            self.assertIn(f"show ${{sha}}:{part}", config)
        rollback = code_lines(pi_scripts()["pi-rollback.ps1"])
        for part in ("scripts/pi/pi-release.sh", "scripts/pi/desk_busy.py"):
            self.assertIn(f"show ${{from}}:{part}", rollback)

    def test_the_desk_is_started_or_stopped_only_inside_the_lock(self):
        # Outside pi-release.sh (which takes the lock itself), systemctl that changes the desk goes through PiLocked.
        for name, text in pi_scripts().items():
            for line in code_lines(text).splitlines():
                if re.search(r"systemctl (start|stop|restart|enable|disable)", line):
                    with self.subTest(script=name, line=line.strip()):
                        self.assertRegex(line, r"^\s*PiLocked ")


# Lifts the named functions out of pi-common.ps1, with stand-ins: Get-Command (tools in $env:MISSING are absent), git,
# gh and ssh (answers from $env:STUB, JSON). The busy check is the real desk_busy.py ($env:DESK_BUSY), which the git
# stand-in gives for `git show <commit>:scripts/pi/desk_busy.py` (or $stub.check, when set, for that commit only).
# The ssh stand-in runs what it's sent with this Python, against a stand-in desk on this computer ($env:DESK_URL; nothing listening there is a desk that isn't there). Then runs
# $env:CALL. Every stand-in call is noted in calls.txt in $env:WORK.
RUN = r"""
$ErrorActionPreference = 'Stop'
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:PI_COMMON, [ref]$null, [ref]$null)
foreach ($name in 'DeskBusyReasons', 'MainFetched', 'CiRefusals', 'PiLockRefusals', 'PiPreflight', 'PiLocked') {
    $fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
                      $n.Name -eq $name }, $true)
    if (-not $fn) { "no $name in pi-common.ps1"; exit 9 }
    . ([scriptblock]::Create($fn.Extent.Text))
}
foreach ($name in 'LockBusy', 'LockHeld') {
    $set = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and
                       "$($n.Left)" -eq "`$$name" }, $true)
    . ([scriptblock]::Create($set.Extent.Text))
}
$stub = $env:STUB | ConvertFrom-Json
$PiHost = 'peter@desk.invalid'; $PiKey = 'none'; $PiDesk = '/nowhere'
$MainCheckout = $env:WORK
$script:fetchedMain = $null
$calls = Join-Path $env:WORK 'calls.txt'
function Note([string]$what) { Add-Content -Path $calls -Value $what }
function Get-Command([string]$Name, $ErrorAction) {
    if (($env:MISSING -split ',') -contains $Name) { return $null }
    return $Name
}
function git {
    Note "git $args"
    $global:LASTEXITCODE = 0
    if ($args -contains 'fetch') { $global:LASTEXITCODE = $stub.fetch; return }
    if ($args -contains 'rev-parse') {
        if ($stub.sha) { return $stub.sha }
        $global:LASTEXITCODE = 1; return
    }
    if ($args -contains 'merge-base') { $global:LASTEXITCODE = $stub.onMain; return }
    if ($args -contains 'show') {
        $what = "$($args[-1])"
        if ($stub.check -and $what -eq "$($stub.checkFrom):scripts/pi/desk_busy.py") { return $stub.check -split "`n" }
        if ($stub.check -or $stub.show) { $global:LASTEXITCODE = 128; return }
        return Get-Content $env:DESK_BUSY
    }
}
function gh { Note "gh $args"; $global:LASTEXITCODE = $stub.gh; if ($stub.gh -eq 0) { return $stub.runs } }
function ssh {
    Note "ssh $args"
    $command = "$($args[-1])"
    if ($command -like 'python3 -I -*' -and $stub.ssh -ne 255) {
        $flags = @($command.Substring(12).Split(' ', [StringSplitOptions]::RemoveEmptyEntries))
        $input | & $env:PYTHON -I - @flags $env:DESK_URL
    }
    $global:LASTEXITCODE = if ($command -like 'python3 -I -*' -and $stub.ssh -ne 255) { $LASTEXITCODE } else { $stub.ssh }
}
. ([scriptblock]::Create($env:CALL))
"""

SHA = "0123456789abcdef0123456789abcdef01234567"
IDLE = {
    "/api/colour-test": {"music": False, "running": False, "sunTest": False},
    "/api/follow-sun-test": {"running": False},
    "/api/record-tonight": {"on": False},
}
PASSED = json.dumps([{"conclusion": "success", "status": "completed"}])
ALL_GOOD = {"fetch": 0, "sha": SHA, "onMain": 0, "gh": 0, "runs": PASSED, "ssh": 0, "desk": IDLE, "show": 0}
# A busy check that can only have come from one commit: it says so, as a refusal.
MARKED = "\n".join(["import sys", 'print("busy: the check in the commit being checked")', "sys.exit(1)"])
DEPLOY = "$sha = PiPreflight -What 'the deploy' -Ref 'origin/main'; \"GOT $sha\""
MAY_BE_DOWN = "$null = PiPreflight -What 'the rollback' -Ref 'origin/main' -DeskMayBeDown; 'GOT past'"


def with_colour(**change) -> dict:
    desk = json.loads(json.dumps(IDLE))
    desk["/api/colour-test"].update(change)
    return desk


def lights_held() -> dict:
    return with_colour(running=True)


class StandInDesk:
    """A desk on this computer answering from a dict of path: JSON; an empty dict is nothing listening at all."""

    def __init__(self, answers: dict):
        self.answers, self.server = answers, None

    def __enter__(self) -> str:
        if not self.answers:
            with socket.socket() as s:      # a port nothing listens on
                s.bind(("127.0.0.1", 0))
                return f"http://127.0.0.1:{s.getsockname()[1]}"
        answers = self.answers

        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):
                body = answers.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                if body is not None:
                    self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc):
        if self.server:
            self.server.shutdown()
            self.server.server_close()


@unittest.skipUnless(SHELL, "needs PowerShell")
class TheSharedCheck(unittest.TestCase):
    def run_check(self, call: str, missing: str = "", throws: bool = False, **changes) -> tuple[int, str, str]:
        """Runs `call` with the stand-ins; returns (exit code, what it printed, the stand-in calls made)."""
        with tempfile.TemporaryDirectory() as work, StandInDesk(changes.get("desk", IDLE)) as desk_url:
            stub = {**ALL_GOOD, **changes}
            out = subprocess.run([SHELL, "-NoProfile", "-NonInteractive", "-Command", RUN],
                                 env={**os.environ, "PI_COMMON": str(COMMON), "WORK": work, "CALL": call,
                                      "STUB": json.dumps(stub), "MISSING": missing, "DESK_URL": desk_url,
                                      "DESK_BUSY": str(PI / "desk_busy.py"), "PYTHON": sys.executable},
                                 capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
            calls = Path(work, "calls.txt")
            log = Path(work, "logs", "deploy-guard.log")
            noted = calls.read_text("utf-8") if calls.exists() else ""
            if log.exists():
                noted += "LOG: " + log.read_text("utf-8")
        if out.returncode == 9 or ("Exception" in out.stderr and not throws):
            raise AssertionError(out.stdout + out.stderr)
        return out.returncode, out.stdout + (out.stderr if throws else ""), noted

    def assert_refused(self, result, reason: str):
        code, printed, _ = result
        self.assertEqual(code, 1, printed)
        self.assertIn(reason, printed)
        self.assertIn("REFUSED: nothing was sent to the Pi.", printed)
        self.assertNotIn("GOT ", printed)

    def test_all_good_passes_and_gives_the_commit(self):
        code, printed, _ = self.run_check(DEPLOY)
        self.assertEqual(code, 0, printed)
        self.assertIn("Checks passed for the deploy.", printed)
        self.assertIn(f"GOT {SHA}", printed)

    def test_lights_held_refuses(self):
        self.assert_refused(self.run_check(DEPLOY, desk=lights_held()), "A colour test or calibration is holding the lights.")

    def test_music_playing_does_not_refuse(self):
        code, printed, _ = self.run_check(DEPLOY, desk=with_colour(music=True))
        self.assertEqual(code, 0, printed)
        # A notice, not a refusal.
        self.assertIn("Music is playing: the lights will drop out for a few seconds", printed)
        self.assertNotIn("REFUSED", printed)

    def test_another_job_holding_the_lock_refuses(self):
        self.assert_refused(self.run_check(DEPLOY, ssh=75), "Another deploy, rollback, room push")

    def test_a_pi_that_cant_be_reached_refuses(self):
        self.assert_refused(self.run_check(DEPLOY, ssh=255), "Can't reach the Pi")

    def test_desk_checks_not_passed_refuses(self):
        failed = json.dumps([{"conclusion": "failure", "status": "completed"}])
        self.assert_refused(self.run_check(DEPLOY, runs=failed), "Desk checks haven't passed")

    def test_not_on_main_refuses(self):
        self.assert_refused(self.run_check(DEPLOY, onMain=1), "isn't on origin/main")

    def test_missing_gh_refuses_in_words_not_a_crash(self):
        result = self.run_check(DEPLOY, missing="gh")
        self.assert_refused(result, "gh isn't installed (or isn't on PATH), and the deploy needs it.")
        self.assertNotIn("gh run", result[2])

    def test_missing_ssh_refuses_in_words(self):
        self.assert_refused(self.run_check(DEPLOY, missing="ssh"), "ssh isn't installed")

    def test_missing_git_refuses_even_in_an_emergency(self):
        # With no git there's no commit to send at all.
        call = "$null = PiPreflight -What 'the deploy' -Ref 'origin/main' -Emergency; 'GOT past'"
        self.assert_refused(self.run_check(call, missing="git"), "git isn't installed")

    def test_a_missing_copy_tool_or_held_lock_refuses_even_in_an_emergency(self):
        # Going on would stop the desk and then fail partway. No bypass is logged.
        call = "$null = PiPreflight -What 'the rollback' -Ref 'origin/main' -DeskMayBeDown -Emergency; 'GOT past'"
        for missing, changes, reason in (("scp", {}, "scp isn't installed"), ("ssh", {}, "ssh isn't installed"),
                                         ("", {"ssh": 75}, "Another deploy, rollback, room push")):
            with self.subTest(missing=missing, changes=changes):
                code, printed, noted = self.run_check(call, missing=missing, **changes)
                self.assertEqual(code, 1, printed)
                self.assertIn(reason, printed)
                self.assertIn("REFUSED, even as an emergency", printed)
                self.assertNotIn("GOT past", printed)
                self.assertNotIn("EMERGENCY", noted)

    def test_an_emergency_goes_past_a_missing_gh_alone(self):
        # gh only checks CI, which an emergency may skip.
        call = "$sha = PiPreflight -What 'the deploy' -Ref 'origin/main' -Emergency; \"GOT $sha\""
        code, printed, noted = self.run_check(call, missing="gh")
        self.assertEqual(code, 0, printed)
        self.assertIn("EMERGENCY: going ahead anyway.", printed)
        self.assertIn(f"GOT {SHA}", printed)
        self.assertIn("gh isn't installed", noted)
        self.assertNotIn("gh run", noted)

    def test_emergency_goes_on_and_logs_it(self):
        call = "$sha = PiPreflight -What 'the rollback' -Ref 'origin/main' -Emergency; \"GOT $sha\""
        code, printed, noted = self.run_check(call, desk=lights_held())
        self.assertEqual(code, 0, printed)
        self.assertIn("EMERGENCY: going ahead anyway.", printed)
        self.assertIn(f"GOT {SHA}", printed)
        self.assertIn("EMERGENCY the rollback of origin/main", noted)
        self.assertIn("A colour test or calibration is holding the lights.", noted)

    def test_check_only_says_it_would_refuse_and_lets_the_script_go_on(self):
        call = "$sha = PiPreflight -What 'the deploy' -Ref 'origin/main' -CheckOnly; \"GOT [$sha]\""
        code, printed, noted = self.run_check(call, desk=lights_held())
        self.assertEqual(code, 0, printed)
        self.assertIn("A check only: the deploy now would be REFUSED (above).", printed)
        self.assertIn("GOT []", printed)
        self.assertNotIn("LOG:", noted)

    def test_a_desk_that_may_be_down_and_is_down_passes(self):
        code, printed, _ = self.run_check(MAY_BE_DOWN, desk={})
        self.assertEqual(code, 0, printed)
        self.assertIn("GOT past", printed)

    def test_a_desk_that_may_be_down_but_is_busy_still_refuses(self):
        self.assert_refused(self.run_check(MAY_BE_DOWN, desk=lights_held()),
                            "A colour test or calibration is holding the lights.")

    def test_a_desk_that_must_answer_and_doesnt_refuses(self):
        self.assert_refused(self.run_check(DEPLOY, desk={}), "Can't read what the desk is doing")

    def test_the_busy_check_is_sent_to_the_pi_not_kept_here(self):
        # The laptop has no busy logic of its own: it sends desk_busy.py over ssh and reads the answer.
        code, printed, noted = self.run_check(DEPLOY, desk=lights_held())
        self.assertIn("ssh -i none -o BatchMode=yes -o ConnectTimeout=8 peter@desk.invalid python3 -I -", noted)
        self.assertIn("A colour test or calibration is holding the lights.", printed)

    def test_the_check_sent_is_the_commits_own_not_the_working_trees(self):
        # Only `git show <the commit>:scripts/pi/desk_busy.py` gives the marked check; any other copy fails.
        result = self.run_check(DEPLOY, check=MARKED, checkFrom=SHA)
        self.assert_refused(result, "the check in the commit being checked")
        self.assertIn(f"show {SHA}:scripts/pi/desk_busy.py", result[2])

    def test_a_commit_without_the_busy_check_refuses(self):
        code, printed, noted = self.run_check(DEPLOY, show=1)
        self.assert_refused((code, printed, noted),
                            f"Can't read the busy check from {SHA}: that commit has no scripts/pi/desk_busy.py")
        self.assertEqual(noted.count(f"show {SHA}:scripts/pi/desk_busy.py"), 1)

    def test_locked_commands_run_whole_inside_the_lock(self):
        call = "PiLocked \"mkdir -p a; for f in x; do echo it's; done\"; 'GOT past'"
        code, printed, noted = self.run_check(call)
        self.assertEqual(code, 0, printed)
        self.assertIn("flock -n -E 75 /nowhere/.release.lock -c 'mkdir -p a; for f in x; do echo it'\\''s; done'",
                      noted)

    def test_a_locked_command_refuses_when_the_lock_is_held(self):
        code, printed, _ = self.run_check("PiLocked 'sudo systemctl disable --now lightdesk'; 'GOT past'",
                                          throws=True, ssh=75)
        self.assertNotEqual(code, 0)
        self.assertIn("Another deploy, rollback, room push", printed)
        self.assertNotIn("GOT past", printed)


if __name__ == "__main__":
    unittest.main()
