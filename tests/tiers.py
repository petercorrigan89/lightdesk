"""The two tiers of the desk's tests: fast (the quick one) and slow (the long simulations), run side by side on every
push; a merge or a deploy waits on both. Every test is in exactly one: the ones listed in SLOW below are slow, every other test is
fast, so a new test is fast unless it is moved here on purpose.

    .venv/Scripts/python.exe -m tests.tiers fast     # the fast tier (a few minutes)
    .venv/Scripts/python.exe -m tests.tiers slow     # the slow tier
    .venv/Scripts/python.exe -m tests.tiers all      # both, one after the other: the whole suite
    .venv/Scripts/python.exe -m tests.tiers check    # only the split: counts, and a SLOW entry that matches nothing

Every run first checks the SLOW list (each entry still names a test) and prints the counts, then runs quietly: nothing per passing test, each failure in full at the end, then the one-line total. What a
passing test prints (the desk's own warnings, as a test makes it warn on purpose) is held back and shown only if that
test fails.

With TIER_TIMES=1 set, a run also prints each class's time (its set-up included), slowest first: how the split below
was chosen, and how to check it again.

Moving a test: put its module, class or single test (dotted, as unittest names it) in SLOW with why it is slow.
"""
import os
import sys
import time
import unittest

# Each entry: a module, class or test, by unittest's dotted name, and what makes it slow (local times, Dec 2026, unless
# it says CI). Which tests are here is Claude's pick (3 Dec), from timed runs (TIER_TIMES=1) of the whole suite: every
# class taking 25 s or more on the desktop PC (1808 tests, 16-18 min there) or on GitHub's runner, set-up included.
# The two places differ: the simulations are about 5x quicker on GitHub, and the deploy-script tests only run on Linux.
SLOW = {
    "tests.test_reference_day": "a whole day fast-forwarded through the real desk, 8640 ticks (~130 s)",
    "tests.test_reference_show.ReferenceShow": "a two-minute song played through the real desk and output path, about 59,000 sends (~70 s)",
    "tests.test_music_keeps_level": "songs played through the real desk, frame by frame, minutes each, every colour palette on a fresh desk "
                                     "(~15 min on the laptop, 4 Dec 2026)",
    "tests.test_vibe_any_palette.AnyPaletteAnyVibe": "every palette through every vibe on the engine (~80 s)",
    "tests.test_colour_follows_energy": "two dozen songs simulated through the engine (~75 s)",
    "tests.test_pi_preflight.TheSharedCheck": "starts PowerShell once per check, 22 tests (50 s measured 6 Dec 2026 on the laptop)",
    "tests.test_tension_and_drops_round2.OnTheDesk": "drops and builds played through the real desk (~30 s)",
    "tests.test_firelight.ContinuousFlame": "ten minutes of flame at 80 fps for four torches, one call a frame (~30 s)",
    "tests.test_virtual_room_round2b.VineJavaScript": "serves the vine page and runs its JavaScript (~25 s)",
    "tests.test_safe_deploy.Release": "45 real deploys of the Pi's release script, each waiting for a pretend desk to "
                                      "answer and keep answering (Linux only; ~390 s on CI, skipped on Windows)",
}


def _flat(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _flat(t)
        else:
            yield t


FAILED_IMPORT = "unittest.loader._FailedTest."   # a module that failed to import shows as this plus its name


def _hits(test) -> list[str]:
    """The SLOW entries this test is in. A module that failed to import is one stand-in test named after the module:
    it counts for every entry in that module (so none is taken for a stale one) but split() keeps it in the fast tier,
    so a broken import fails the fast job, which every push waits on, even when some of the module is slow."""
    tid = test.id()
    if tid.startswith(FAILED_IMPORT):
        module = tid[len(FAILED_IMPORT):]
        return [e for e in SLOW if e == module or e.startswith(module + ".") or module.startswith(e + ".")]
    return [e for e in SLOW if tid == e or tid.startswith(e + ".")]


def split(top: str = "."):
    """(fast, slow, every, problems): every discovered test, in discovery order, goes in exactly one of fast and slow
    (one append each, so there is nothing to check there); problems are SLOW entries that match no test."""
    every = list(_flat(unittest.TestLoader().discover("tests", top_level_dir=top)))
    fast, slow, used = [], [], set()
    for t in every:
        hits = _hits(t)
        used.update(hits)
        (slow if hits and not t.id().startswith(FAILED_IMPORT) else fast).append(t)
    problems = [f"SLOW entry {e!r} matches no test (renamed or removed? fix tests/tiers.py)"
                for e in SLOW if e not in used]
    return fast, slow, every, problems


class _Timed(unittest.TextTestResult):
    """Each class's time: from the end of the test before to the end of each of its own, so its set-up is in it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.times, self.last = {}, time.perf_counter()

    def stopTest(self, test):
        super().stopTest(test)
        now, cls = time.perf_counter(), test.id().rsplit(".", 1)[0]
        self.times[cls] = self.times.get(cls, 0.0) + now - self.last
        self.last = now


def main(argv) -> int:
    tier = argv[1] if len(argv) > 1 else ""
    if tier not in ("fast", "slow", "all", "check"):
        print(__doc__)
        return 2
    fast, slow, every, problems = split()
    print(f"Tests: {len(fast)} fast + {len(slow)} slow = {len(every)}", flush=True)
    for p in problems:
        print(f"Tier check FAILED: {p}", flush=True)
    if problems:
        return 1
    if tier == "check":
        return 0
    chosen = {"fast": fast, "slow": slow, "all": fast + slow}[tier]
    # (one flat suite in discovery order: unittest still runs each class's and module's set-up once, around its tests)
    timed = bool(os.environ.get("TIER_TIMES"))
    runner = unittest.TextTestRunner(verbosity=0, buffer=True, resultclass=_Timed if timed else None)
    result = runner.run(unittest.TestSuite(chosen))
    if timed:
        print("Time per class, set-up included (seconds):")
        for cls, secs in sorted(result.times.items(), key=lambda kv: -kv[1])[:40]:
            print(f"  {secs:7.1f}  {cls}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
