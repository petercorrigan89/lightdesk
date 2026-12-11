# 0004: One source of truth for the room files

**Status:** Accepted, 30 Nov 2026 (fix plan, Phase 0 item 3). Peter chose the Pi's files as the source; built in the room-files pull request.
Amended 11 Dec 2026 for the public repository: the mirror moved out of git into local files on this computer, and
`house.json` (the house's network) joined the room files.

## Context
`room.json` (where everything sits) and `lights.json` (every light and its settings) on the Pi drifted from the copies
in the repo. Tests, tools and the virtual room read one version while the house ran another.

How it works today (30 Nov 2026):
- A deploy never sends either file. Both are on the Pi's protected list (`DATA_FILES` in `scripts/pi/pi-release.sh`
  and `pi-common.ps1`), so the Pi keeps its own copies.
- The desk writes `room.json` itself: the app's room editor saves the plan there (`Room.set` in `lightdesk/room.py`).
- So the Pi's copies are what the house runs, and the repo's are an older, different version.

## Decision
- There is one source of truth for the house files, `room.json`, `lights.json` and `house.json`, and every other copy
  is a named, dated copy of it.
- The source is the Pi's own copies. This computer keeps a mirror of them next to the code (or in the folder
  `LIGHTDESK_HOUSE_DIR` names), pulled byte for byte by `scripts/pi/pi-config.ps1 -Pull`, with each file's
  fingerprint and date in `pi-mirror.json`. None of these four files is in git: the repository is public, and they
  describe one particular house. It ships made-up twins instead (`lights.example.json`, `room.example.json`,
  `house.example.json`), which the tests read (`tests/__init__.py`) and a new house starts from.
- One loader per language reads them: `lightdesk/housefiles.py` (Python) and `scripts/house.ps1` (PowerShell). A
  missing `house.json` stops with what to do, never a quiet fall back to the examples.
- A change for the house reaches the Pi only through `pi-config.ps1 -Push` (guarded, below). Never edit either copy
  by hand without Peter's yes.
- Lights that are designed but not installed (the vine) live in `planned-lights.json`, never in the mirror.
- Planned moves go in only after Peter confirms them. He gives heights in inches; the files store metres.

Why the Pi and not the repo (the fix plan first said the repo): the app's room editor saves to the Pi, so a repo source
would either lose those saves or need a second writer. Why local files and not git (11 Dec): the repository is
public, and the files hold the house's addresses, hardware IDs and floor plan. How it works:
[reference/room-and-lights-source.md](../reference/room-and-lights-source.md).

## Consequences
- Once built, what the tests see is what the house runs, and nothing the room editor saves is lost.
- The other files the desk writes (`state.json`, `habits.json`, `looks.json`, `palettes.json`, `votes.json`,
  `addresses.json`, `health.json`, `library.db`, `push_tokens.json`) stay on the Pi only. A deploy never touches them,
  and the nightly backup copies most of them (not `library.db`, `health.json` or `push_tokens.json`).

## How it's enforced
- `pi-deploy.ps1 -Check` and `pi-config.ps1 -Status` say, per file, whether the Pi still matches this computer's
  mirror (information, not a refusal: the Pi may be ahead, it's where the editor saves).
- `pi-deploy.ps1` refuses to deploy while the Pi has no `house.json` (the desk needs it to start).
- `pi-release.sh config` refuses a push if the Pi's file changed since the pull, or if the new file isn't JSON, and
  puts the old file back (or takes a first one away) if the desk doesn't come back with the new one
  (`tests/test_safe_deploy.py`).
