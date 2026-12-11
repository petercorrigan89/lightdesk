# Decision notes (ADRs)

Short notes on the rules that must always hold, why they exist, and what checks them. One page each.
If a rule changes, write a new note that replaces the old one and mark the old one "Replaced by".

| No. | Decision | Status |
|---|---|---|
| [0001](0001-one-output-stage.md) | One output stage writes to the lights | Accepted, 30 Nov 2026 |
| [0002](0002-one-builder-done-first.md) | One builder on the core; definition of done first | Accepted, 30 Nov 2026 |
| [0003](0003-deploy-from-green-main.md) | Deploy only from pushed, CI-green main, never during music or a measurement | Replaced by [0008](0008-music-is-a-deploy-notice.md), 1 Dec 2026 |
| [0004](0004-room-files-are-truth.md) | One source of truth for the room files | Accepted as the goal, 30 Nov 2026 (how: Peter's yes); amended 11 Dec (local mirror, house.json) |
| [0005](0005-bugs-become-tests.md) | Every bug becomes a regression test | Accepted, 30 Nov 2026 |
| [0006](0006-gates.md) | Branch protection, CI, pre-commit and the Stop hook are the gates | Accepted, 30 Nov 2026 |
| [0007](0007-accessibility.md) | Dark only, never colour alone, colours named | Accepted, 30 Nov 2026 |
| [0008](0008-music-is-a-deploy-notice.md) | Deploy only from pushed, CI-green main, never during a test or measurement; music playing is only a notice | Accepted, 1 Dec 2026 |
| [0009](0009-flash-log.md) | The house's desk keeps a flash log of sudden bulb changes, on by default | Accepted, 6 Dec 2026 |

Several checks named here are being added by the Phase 0 gates pull request (branch `phase0/gates`). Each note says
which ones.
