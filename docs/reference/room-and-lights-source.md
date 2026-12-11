# One source for the house files: room.json, lights.json, house.json (design, 30 Nov 2026, Phase 0; local mirror 11 Dec)

**Summary.** The Pi's own `~/lightdesk/room.json` and `~/lightdesk/lights.json` are the truth: they are what the desk
runs on, the room editor writes there, and deploys never touch them. The copies in this repository have drifted from
them (below). This page says who writes each file, what had drifted, and the design that makes one source. Peter
chose the Pi as the source (30 Nov 2026); the design below is built in the room-files pull request (Phase 0).

Since 11 Dec 2026 the mirror isn't in git: the repository is public. This computer's copies sit next to the code (or
in the folder `LIGHTDESK_HOUSE_DIR` names), gitignored, with `pi-mirror.json` beside them. `house.json` (the Pi's
addresses, the router, the phone, the backup project) is the third house file and follows the same rules. The repo
ships made-up twins (`*.example.json`) for the tests and for a new house. Readers: `lightdesk/housefiles.py` and
`scripts/house.ps1`, nothing else.

## Who writes them

| File | Written by | When |
| --- | --- | --- |
| room.json | `Room.set` (lightdesk/room.py), from the room editor in the app | every time the plan is saved |
| room.json | `Room.__init__` (lightdesk/room.py) | once, at start, only if a plan from before 27 Nov has no heights: it adds them |
| lights.json | nothing in the desk | never at runtime: the desk only reads it (a `"planned"` light is skipped, desk.py) |
| lights.json (this computer's mirror) | `tools/wled_setup.py --switch` | by hand; then `pi-config.ps1 -Push lights.json` |
| any of the three (Pi) | `pi-release.sh config`, run by `pi-config.ps1 -Push` | by hand, guarded (below) |
| lights.json | by hand | e.g. the Pi's `_bar_bluetooth_backup` entry |
| all three | a deploy (`pi-release.sh deploy`) | never: all are in `DATA_FILES`/`PROTECTED`, left out of every unpack, copied into the rehearsal only |

Read-only, not writers: the nightly backup (`pi-nightly-backup.sh`, commits both to the private backup project every
night), the virtual room (fetches the Pi's copies from that backup, adds the repo's planned lights from `planned-lights.json` to its own temp copy).

## What had drifted (Pi read 30 Nov 2026, read-only scp; the first pull ended it)

- **room.json**: the Pi's plan is the measured one (3.785 m by 4.216 m, the measured light positions); the repo's is
  4.5 m by 3.57 m, with different positions for all 8 lights it lists.
- **lights.json**: the Pi has `_bar_bluetooth_backup`, which the repo doesn't. The repo has the planned `vine` light and
  a newer `lamps` entry (`"level": 1.0`, which is the default anyway, and newer placement text), which the Pi doesn't.

The repo copies are what tests, tools (`firelight_table.py`, `fixture_sim.py`, `pi_bench.py`) and the virtual room's
vine entry read, so they matter, but they look like the live files and aren't.

## The design (built)

1. **The Pi's live files stay the only truth.** Nothing about deploys changes: they never write either file.
2. **This computer's copies are a mirror, named as one.** One command, `scripts/pi/pi-config.ps1 -Pull`, copies the
   Pi's files here verbatim (read-only on the Pi), so these copies are the Pi's as of a known date. Tools read them;
   the tests read the made-up examples instead.
3. **Changes for the house go to the Pi through one guarded step.** `pi-config.ps1 -Push lights.json` (e.g. the vine,
   once it's installed) refuses unless the Pi's file still equals the last pull (so nothing the room editor saved is
   lost), the desk is idle (the same check as pi-deploy.ps1), and it snapshots the Pi's file first; then it restarts
   the desk so it reads the change.
4. **Drift is visible.** `pi-deploy.ps1 -Check` also says whether this computer's copies match the Pi's (a line, not a
   refusal: the Pi is allowed to be ahead, it's where the editor saves).
5. **Design-only entries stay out of the mirror.** The vine's planned entry moves to the vine's own file, which the
   `planned-lights.json`. `space.with_planned` adds them in for the virtual room, the bench and the vine tests, so a
   pull can't drop them. The desk never reads that file.

Commands (from the laptop; each prints what it did):
- `scripts/pi/pi-config.ps1 -Status`: does the Pi still match this computer's mirror. Reads only.
- `scripts/pi/pi-config.ps1 -Pull`: the Pi's files onto this computer, byte for byte, plus their fingerprints in
  `pi-mirror.json`. It refuses to overwrite a local copy that was changed since the last pull (push or put it back
  first). A file the Pi doesn't have is noted and skipped.
- `scripts/pi/pi-config.ps1 -Push room.json|lights.json|house.json`: this computer's copy onto the Pi. Needs Peter's
  yes. Refuses (changing nothing) unless Desk checks passed for main, the desk is idle and the Pi's file still
  matches `pi-mirror.json` (for a first `house.json`, that the Pi still has none). On the Pi, `pi-release.sh config` checks the file reads as JSON, stops the desk and
  checks the Pi's file again (refusing if it was saved meanwhile), keeps the old one in
  `config-before-push/<time>-<name>/` (the last 10, apart from the deploys' snapshots), starts the desk and puts the
  old file back (or takes a first one away) by itself if the desk doesn't come back steady. On success the
  fingerprint in `pi-mirror.json` is updated, so the mirror matches.
