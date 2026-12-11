# 0006: The gates: branch protection, CI, pre-commit and the Stop hook

**Status:** Accepted, 30 Nov 2026.

## Context
Written rules didn't stop bad work. Main got 14 commits ahead of GitHub, branches were deployed without being merged,
and tests were skipped. Rules need checks that block, not more notes.

## Decision
- **Branches and pull requests only.** Nobody commits or pushes to main directly.
- **CI on every pull request:** the full test suite and ruff ("Desk checks", two jobs: the fast and slow tiers).
  GitHub can't enforce it here (branch protection needs a paid plan), so whoever merges checks that the whole run is
  green, both jobs, first. A deploy refuses any commit whose whole run hasn't passed (`pi-common.ps1`).
- **Code review at high and a rules check** against the north star before every merge, plus the structure check:
  no second system deciding the same thing, the new replaces the old, no patch undoing an earlier tweak.
- **Pre-commit check** in `.githooks/pre-commit`: ruff on the staged Python files, then the quick structure tests
  (`.githooks/quick-tests`, about 10 s). `scripts/setup-hooks.ps1` turns it on once per checkout.
- **Stop hook** in `.claude/settings.json`: runs the same quick structure tests before a session can say "done",
  whenever Python files have uncommitted changes.
- **Tests are muted and never touch real lights:** no sound, no windows, no network to the house.

## Consequences
- Merging takes a little longer. Half-done work can't reach main or the house.

## How it's enforced
CI on pull requests, branch protection, `.githooks/pre-commit`, the Stop hook, the deploy guards and
`tests/test_single_writer.py` are all being added by the gates pull request (`phase0/gates`). CI already cuts tests off
from the network (`.github/no-network.sh`). Muting sound and blocking windows in tests are still to be added (see
"Rules still to turn into checks" in [project-facts.md](../project-facts.md)).
