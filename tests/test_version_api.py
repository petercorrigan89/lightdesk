"""The desk knows which commit it runs (GET /api/version), so a deploy and pi-deploy.ps1 -Check see it rather than
trust the DEPLOYED record. git archive (what a deploy sends) writes the commit into lightdesk/commit.txt; a checkout
keeps git's placeholder, which says "no commit". Also: main's CI keeps a run for every commit (a deploy needs it).
No lights, no sound, no network."""
import asyncio
import io
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lightdesk import server

ROOT = Path(__file__).resolve().parent.parent
SHA = "0f04b13" + "a" * 33


class OwnCommit(unittest.TestCase):
    def stamp(self, text: str | None) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "commit.txt"
        if text is not None:
            path.write_text(text, encoding="ascii")
        return path

    def test_a_stamped_commit_is_read(self):
        self.assertEqual(server.own_commit(self.stamp(SHA + "\n")), SHA)

    def test_the_placeholder_missing_file_or_junk_is_no_commit(self):
        for text in ("$Format:%H$\n", None, "", "not a commit\n", "0F04B13\n", "abc12\n", SHA + " extra\n"):
            with self.subTest(text=text):
                self.assertIsNone(server.own_commit(self.stamp(text)))

    def test_the_repository_keeps_the_placeholder(self):
        # A real sha committed here would make every deploy claim that commit.
        self.assertEqual((ROOT / "lightdesk" / "commit.txt").read_text(encoding="ascii").strip(), "$Format:%H$")


class VersionApi(unittest.TestCase):
    def test_it_answers_the_commit_it_runs(self):
        with mock.patch.object(server, "COMMIT", SHA):
            self.assertEqual(asyncio.run(server.version_get()), {"commit": SHA})

    def test_from_a_checkout_it_answers_none(self):
        with mock.patch.object(server, "COMMIT", None):
            self.assertEqual(asyncio.run(server.version_get()), {"commit": None})


@unittest.skipUnless(shutil.which("git") and (ROOT / ".git").exists(), "needs git and this repository")
class ArchiveStamp(unittest.TestCase):
    def test_git_archive_writes_the_commit_in(self):
        # What pi-deploy.ps1 sends: git archive --prefix=./ of a commit. Its commit.txt must hold that commit.
        def git(*args):
            return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, check=True,
                                  stdin=subprocess.DEVNULL).stdout
        head = git("rev-parse", "HEAD").decode().strip()
        tar = git("archive", "--prefix=./", "HEAD", "lightdesk/commit.txt")
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            stamped = t.extractfile("./lightdesk/commit.txt").read().decode("ascii").strip()
        self.assertEqual(stamped, head)
        self.assertEqual(server.own_commit(self.write(stamped)), head)

    def write(self, text: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "commit.txt"
        path.write_text(text + "\n", encoding="ascii")
        return path


class MainKeepsEveryRun(unittest.TestCase):
    def test_main_runs_are_grouped_by_commit(self):
        # GitHub keeps one waiting run per concurrency group and drops the others, cancel-in-progress or not. On main
        # the group must be the commit, or a quick second merge drops the first one's run and it can never deploy.
        yml = (ROOT / ".github" / "workflows" / "desk-checks.yml").read_text(encoding="utf-8")
        block = re.search(r"^concurrency:\n((?:[ \t]+.*\n)+)", yml, re.M)
        self.assertIsNotNone(block, "desk-checks.yml has no concurrency block")
        group = re.search(r"^\s+group:\s*(.+)$", block.group(1), re.M).group(1)
        self.assertIn("github.ref == 'refs/heads/main' && github.sha", group)
        self.assertRegex(block.group(1), r"cancel-in-progress:\s*\$\{\{ github.ref != 'refs/heads/main' \}\}")


if __name__ == "__main__":
    unittest.main()
