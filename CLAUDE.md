# Lighting desk: rules for Claude sessions

Peter's home lighting system. A Raspberry Pi ("lightpi") runs the desk: it follows the sun and fire through the day,
plays light to music, and drives the bar, the WLED bulbs and the Lamp OS lamps. The phone app and web page control it.
The target is the north star (`Lighting Desk/target/north-star.md` in Peter's notes): one system decides what each light
does, through one priority order, one colour pipeline and one output stage.

Peter owns this project. He is colour blind and not a programmer: plain words, short sentences, no jargon.

## Running the checks

- Tests come in two tiers (`tests/tiers.py` says which test is in which, and why). Each run prints the counts, then
  only failures and the one-line total:
  `.venv/Scripts/python.exe -m tests.tiers fast` (about 7 minutes on the desktop PC), `... slow` (about 9 minutes),
  `... all` (both).
  Run one file while working (`-m unittest -q -b tests.test_x`), both tiers before a pull request.
- Lint: `.venv/Scripts/ruff check .` (rules in `ruff.toml`). CI ("Desk checks") runs lint and the fast tier as
  `python-tests` and the slow tier as `python-tests-slow`, side by side, on every push and every pull request into
  main. GitHub enforces no required checks here (branch protection needs a paid plan), so merge only when the whole
  "Desk checks" run is green, both jobs, checked by whoever merges. A deploy refuses a commit without that.
- Never let a full pass list into the chat. Filter to failures and the one-line total.

## Hard rules

Each rule has a short decision note (ADR) in `docs/adr/` saying why and how it's enforced.

- **One writer.** Only the output path talks to the lights: `lightdesk/boss.py` decides which layer has each light
  (safety, manual, scenes/music, the default) and puts every frame through the one flash limit, `output_stage.py`
  decides every per-light rule, `outputs.py` hands each light its frame, `drivers.py` puts it on the wire. `tests/test_single_writer.py` (gates pull
  request) fails if anything else does; its list of known exceptions only shrinks, to zero by Phase 3. [ADR 0001]
- **One builder on the core at a time.** Other sessions are read-only or work outside the core. [ADR 0002]
- **Definition of done first.** Every piece of work starts with a filled-in `docs/definition-of-done.md`. [ADR 0002]
- **Every bug becomes a regression test** that fails before the fix and passes after it. [ADR 0005]
- **Branches and pull requests only.** Never commit or push to main. CI must pass and a code review (at high) must be
  done before merge. [ADR 0006]
- **Deploy only pushed main that passed CI**, with `scripts/pi/pi-deploy.ps1`, never while a test, calibration,
  measurement or "record tonight" is running. This is the one list; `scripts/pi/desk_busy.py` checks it. Music
  playing is only a notice (the lights drop out for a few seconds while the desk restarts), for a deploy and for the
  other desk restarts that use the same check: install, rollback and room push.
  [ADR 0008]
- **Tests are muted and never touch real lights.** No sound, no windows opened, no network to the house. CI blocks
  the network; muting and windows aren't checked automatically yet, so keep to it by hand. [ADR 0006]
- **One source for the house files: the Pi's.** The Pi's `room.json`, `lights.json` and `house.json` are the real
  ones (the room editor saves there; a deploy never sends them). This computer keeps a gitignored mirror, pulled with
  `scripts/pi/pi-config.ps1 -Pull` (fingerprints in `pi-mirror.json`); changes reach the Pi only by
  `pi-config.ps1 -Push`, with Peter's yes. No house fact (address, MAC, place, name) goes in a tracked file: code
  reads them through `lightdesk/housefiles.py` or `scripts/house.ps1`; tests use the `*.example.json` twins. Planned lights go in `planned-lights.json`. Never edit either copy by
  hand without Peter's yes. [ADR 0004]
- **Dark interfaces only, never colour alone.** Every screen is dark. Anything shown by colour also has a name, a
  number, a shape or a lightness difference. [ADR 0007]
- **Device changes need Peter's yes:** bulb settings or firmware, flashing any board, the signal pulse.
  Bulbs stay on WLED 0.15.4 (never 16.0.1 or later). Never flash a lamp.
- **Structure check on every change:** no second system deciding what another already decides; a new system retires
  the old one; no patch that undoes an earlier tweak instead of fixing the cause.

## How work flows

1. Write the definition of done. Peter approves the goal for anything new or visual.
2. Branch from `origin/main`. Build, with a failing test first for any bug.
3. Quiet test run, ruff, code review at high, rules check against the north star.
4. Pull request. CI green. Peter's OK for look changes. Merge.
5. Deploy from main when nothing in the deploy rule above is running (music playing is fine: the lights drop out
   for a few seconds). Mark it "Not tested yet" until Peter has seen it.

## Where things are

- [docs/README.md](docs/README.md): every document, with what it's for.
- [docs/project-facts.md](docs/project-facts.md): network, lights, Pi, deploy, backups, room numbers, open bugs.
- [docs/adr/](docs/adr/README.md): the decision notes behind the hard rules.
- [docs/definition-of-done.md](docs/definition-of-done.md): the template to copy for each piece of work.
- [docs/salvage.md](docs/salvage.md): parked branches kept for later phases. Never merge them blind.
- [docs/architecture.md](docs/architecture.md) and [docs/operations.md](docs/operations.md): how it's built and run.
- [tests/README.md](tests/README.md): what each test covers.
