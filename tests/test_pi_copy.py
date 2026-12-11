"""PiCopy (scripts/pi/pi-common.ps1), the one way the laptop's scripts copy files to and from the Pi with scp.

Windows PowerShell 5.1 hands a tool a path with spaces that ends in a backslash as "...\", and the tool reads that \"
as a quote mark inside the name: pi-backup.ps1 asked scp for "...\2026-12-01-0941"" and failed (1 Dec 2026). PiCopy
gives scp every laptop path in full with forward slashes instead, and leaves the Pi's paths as they are.

Two kinds of test:
- read from the files (nothing run): scp is run only inside PiCopy, so no script can copy round it;
- PiCopy itself, lifted out of pi-common.ps1 (loading the whole file would look for the Pi) and run with a stand-in
  scp that writes down the arguments it was really given, as a Windows program reads them. No network, nothing on
  the Pi. Runs on Windows with PowerShell (the laptop; skipped elsewhere)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMON = ROOT / "scripts" / "pi" / "pi-common.ps1"
SHELL = shutil.which("powershell") or shutil.which("pwsh")

# Lifts PiCopy out of pi-common.ps1 and runs $env:CALL with it.
RUN = r"""
$ErrorActionPreference = 'Stop'
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:PI_COMMON, [ref]$null, [ref]$null)
$fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
                  $n.Name -eq 'PiCopy' }, $true)
if (-not $fn) { 'no PiCopy in pi-common.ps1'; exit 9 }
. ([scriptblock]::Create($fn.Extent.Text))
$PiKey = 'C:\Users\Some One\.ssh\lightpi_ed25519'
. ([scriptblock]::Create($env:CALL))
"""

# A stand-in scp: a Windows program (Python) that writes down its arguments as it read them, the way scp.exe does.
STAND_IN = '@"%PYTHON%" -I -c "import json, os, sys; open(os.environ[\'ARGV_OUT\'], \'w\').write(json.dumps(sys.argv[1:]))" %*\r\n'

PI = "peter@192.0.2.1"


def code_lines(text: str) -> str:
    """The script without its comment lines (so a comment naming scp isn't a call)."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


class OnlyPiCopyRunsScp(unittest.TestCase):
    def test_scp_is_run_only_inside_picopy(self):
        runs = []
        for path in sorted((ROOT / "scripts").rglob("*.ps1")) + sorted((ROOT / "laptop").rglob("*.ps1")):
            for line in code_lines(path.read_text("utf-8")).splitlines():
                if re.search(r"&\s*['\"]?scp\b", line):
                    runs.append(f"{path.name}: {line.strip()}")
        self.assertEqual(len(runs), 1, runs)
        self.assertIn("pi-common.ps1", runs[0])
        self.assertIn("@paths", runs[0])


@unittest.skipUnless(sys.platform == "win32" and SHELL, "needs Windows and PowerShell")
class PiCopyPaths(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="pi copy ")
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()   # (the long name, as PowerShell gives it)
        tools = self.top / "tools"
        tools.mkdir()
        (tools / "scp.cmd").write_text(STAND_IN, encoding="ascii", newline="")
        self.out = self.top / "argv.json"
        self.env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "PI_COMMON": str(COMMON),
                    "PYTHON": sys.executable, "ARGV_OUT": str(self.out)}

    def scp_given(self, call: str) -> list[str]:
        """Runs `call` with PiCopy; returns the arguments the stand-in scp read."""
        result = subprocess.run([SHELL, "-NoProfile", "-NonInteractive", "-Command", RUN],
                                env={**self.env, "CALL": call}, capture_output=True, text=True,
                                stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(self.out.read_text("utf-8"))

    def test_into_a_laptop_folder_with_spaces_ending_in_a_backslash(self):
        # pi-backup.ps1: the Pi's files into "<folder>\".
        folder = self.top / "Lighting desk backups" / "2026-12-01-0941"
        args = self.scp_given(f"PiCopy '{PI}:/home/peter/lightdesk/state.json', '{PI}:/home/peter/lightdesk/looks.json'"
                              f" '{folder}\\'")
        self.assertEqual(args, ["-q", "-i", "C:\\Users\\Some One\\.ssh\\lightpi_ed25519", "-o", "BatchMode=yes", f"{PI}:/home/peter/lightdesk/state.json",
                                f"{PI}:/home/peter/lightdesk/looks.json", folder.as_posix() + "/"])

    def test_from_laptop_paths_with_spaces_and_a_trailing_backslash(self):
        # The pushes: laptop files up to the Pi.
        file = self.top / "Vibe Code" / "Govee" / "room file.json"
        folder = self.top / "Vibe Code" / "Govee" / "data folder"
        args = self.scp_given(f"PiCopy '{file}', '{folder}\\' '{PI}:/home/peter/lightdesk/'")
        self.assertEqual(args[-3:], [file.as_posix(), folder.as_posix() + "/", f"{PI}:/home/peter/lightdesk/"])

    def test_a_relative_laptop_path_is_made_full_from_where_the_script_is(self):
        args = self.scp_given(f"Set-Location -LiteralPath '{self.top}'; PiCopy '{PI}:/home/peter/lightdesk/room.json' 'some folder\\'")
        self.assertEqual(args[-1], (self.top / "some folder").as_posix() + "/")

    def test_nothing_to_copy_stops_before_scp_runs(self):
        # A list of files to copy can be empty (or $null). A blank source would otherwise be read as the current
        # folder.
        for sources in ("@()", "$null", "@($null)", "@('', '  ')"):
            with self.subTest(sources=sources):
                result = subprocess.run([SHELL, "-NoProfile", "-NonInteractive", "-Command", RUN],
                                        env={**self.env, "CALL": f"PiCopy {sources} '{self.top}\\'"},
                                        capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Nothing to copy", result.stdout + result.stderr)
                self.assertFalse(self.out.exists(), "scp ran")

    def test_blank_sources_are_left_out(self):
        args = self.scp_given(f"PiCopy @('', '{PI}:/home/peter/lightdesk/state.json', $null) '{self.top}\\'")
        self.assertEqual(args[-2:], [f"{PI}:/home/peter/lightdesk/state.json", self.top.as_posix() + "/"])

    def test_a_failed_copy_stops_the_script_in_words(self):
        (self.top / "tools" / "scp.cmd").write_text("@exit /b 1\r\n", encoding="ascii", newline="")
        result = subprocess.run([SHELL, "-NoProfile", "-NonInteractive", "-Command", RUN],
                                env={**self.env, "CALL": f"PiCopy '{PI}:/x' '{self.top}\\'"},
                                capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Copying failed", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
