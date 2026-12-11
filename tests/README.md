# Tests and checks

Run them from the repo root with `.venv/Scripts/python.exe` (`.venv/bin/python` on Linux). None of them touch a real light.

```bash
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
```

```bash
.venv/Scripts/python.exe -m tests.tiers fast     # the quick tier (about 7 minutes on the desktop PC)
.venv/Scripts/python.exe -m tests.tiers slow     # the long simulations and the deploy-script runs (about 9 minutes; the deploy-script runs are Linux-only)
```

Each prints how many tests are in each tier, then only failures and a one-line total. `all` runs both;
`tests/tiers.py` lists which tests are slow and why.

```bash
.venv/Scripts/ruff.exe check .
```

Git hooks: `powershell -ExecutionPolicy Bypass -File scripts/setup-hooks.ps1` (once per checkout) makes every commit run ruff on its Python files and the quick structure tests (`.githooks/quick-tests`, about 10 s; Claude Code's Stop hook runs them too, when Python files have uncommitted changes). The hook checks the files as they are on disk, so commit whole files: a half-staged file is checked as the whole file. Flaky tests: [docs/quarantine.md](../docs/quarantine.md).

The tests should end with OK and ruff with "All checks passed!". `requirements-dev.txt` is the desk's own libraries plus
the two test tools, pinned. A few tests skip themselves outside Linux, most of `test_safe_deploy.py` and all of
`test_backup_script.py` among them, so those really run on GitHub and on the Pi. What the test files share, such as a
real desk in a temporary folder, is in `helpers.py`; a fake light for every kind, recording what each light of a
real desk puts on the wire, is in `fakelights.py`.

## How the tests are laid out

There is no list of files here to fall out of date: each test file's docstring says what it covers, and
`python -m tests.tiers fast` names every test it runs. The conventions:

- **One file per part of the desk**, named after it: `test_<module>.py` for `lightdesk/<module>.py`, or after the
  behaviour it pins down (`test_robustness.py`, `test_house_restart.py`, `test_transitions.py`). Every bug fixed gets a
  test that fails without the fix (ADR 0005).
- **Tiers** (`tiers.py`): everything is in the quick tier unless `tiers.py` names it as slow, with why and roughly how
  long.
- **Structure tests** keep one system per job, and are the quick tests the git hook runs (`.githooks/quick-tests`):
  `test_single_writer.py` (only the output tick sends to a light), `test_one_clock.py`, `test_one_director_guard.py`,
  `test_one_palette.py`, `test_output_stage.py` and `test_server_guard.py`.
- **Shared help:** `helpers.py` (a real desk in a temporary folder), `fakelights.py` (a fake light of every kind,
  recording what each puts on the wire), `reference_pixels.py` (the bar's patterns one LED at a time, the reference
  for the numpy ones).
- **References**, played through the real desk and compared against a recording in `data/`: `test_reference_day.py`
  (24 hours of Follows the sun, `data/reference_day.json`) and `test_reference_show.py` (a two-minute song from house
  mode into Music, through the engine, the boss and the output path, `data/reference_show.json.gz`). The playing and
  comparing is shared, in `reference.py`; a meant change writes the reference again with
  `python -m tests.reference show --write` (the day: see its file). The show records, per frame and per light, the
  boss's answer before the output stage and the commands on the wire, plus every answer of the flash limit's
  retrigger booking, and a difference is reported by light, layer and time.
- **Fixtures:** `data/` (references and saved rooms), `fixtures/` (design files), `js/` (the web page's test page).
- **Pi-only:** `pi_release_trial.sh` tries `pi-release.sh` with the real desk code in a scratch folder on the Pi.

## Checks by hand

- `tools/fixture_sim.py <vibe>`: runs the engine on simulated songs and reports how the bulbs in each fixture differ. The
  engine uses chance, so results vary a little from run to run.
- `tools/firelight_table.py`: what each light should show through a day of Follows the sun.
- `tools/wled_check.py --ip <address>`: first-light check for a new or replaced WLED bar (direction, sections, colour
  order). It changes the room, so run it with someone watching.
- `tools/wled_setup.py`: finds the WLED bar, sets it up (`--configure`) and makes it the desk's bar in this computer's mirror of `lights.json` (`--switch`; then `pi-config.ps1 -Push`).
- `tools/reel_render.py --reel <name>`: renders a demo reel ahead of time, the same every run (the scorecard uses it).
- `python -m tools.movement_score --reel <name> --src here --src git:<commit>`: how much a rendered reel's bar
  light travels, pulses in place and varies, bar by bar, for each source (the director plan's movement score).
- `tools/line_check.py [seconds]`: is music arriving on the line input, at what level and balance (`--silence`, with
  the music paused: is the line quiet enough). Listens only; see docs/reference/line-in-setup.md.
- `tools/pi_bench.py`: can this computer run the whole desk? Fake lights only. About 3 minutes; `--quick` about 1.
- `python -m tests.reference show --bench [--seconds N]`: the reference show as a benchmark: how much faster than
  real time this computer plays it, and the cost of each stage of a tick (no lights, no sound, the same every run).
- `python -m tools.hpss_lag`: how long the listener takes to hear a new note, and to class it as held (MUS-08).
- Live smoothness, while the desk is running:
  - Bar: create `logs/bar_capture.on`, wait, delete it, then run `tools/bar_smoothness.py logs/bar_frames.bin`. While
    recording, stalls over 80 ms are logged in `logs/lightdesk.log` as "Bar stall".
  - Bulbs: create `logs/bulb_capture.on`, wait, delete it, then run `tools/bulb_smoothness.py logs/bulb_commands.jsonl`.
  - Each recording stops by itself at 200 MB (delete it, or the flag, to record again).
- Record tonight (off by default): `python tools/record_tonight.py on|off|status` (or POST `/api/record-tonight`
  `{"on": true}`) records the bulbs, the bar and the line input until 06:00 (the line input caps at 2 GB). Copy `logs/`
  to the laptop and score the night with `python -m tools.scorecard replay <logs folder>`.
- Scorecard (silent, any song files): `python -m tools.scorecard run [songs...] --list <file>`, then
  `python -m tools.scorecard compare <a.json> <b.json>` to compare two runs.

## Automatic checks on GitHub

These run by themselves (`.github/workflows/`), and all of them again every Monday morning:

- **Desk checks:** ruff and the whole Python suite on 64-bit ARM, Python 3.13.5 and the Pacific clock (America/Los_Angeles), as on
  the Pi, with the network cut off (`.github/no-network.sh`). On every commit on `main` (docs too: a deploy needs it
  passed on the commit it ships), each commit of a pull request into `main`, and by hand.
- **App checks:** `flutter analyze` and `flutter test`, on the same triggers but only when `app/` changes. Nothing is built, so no Firebase file is
  needed.
- **Secret check:** on every push to any branch, gitleaks over the history, plus a list of files that must never be saved. The log
  names the file and commit, never the value.

To re-run after a failure, open the run on GitHub and press **Re-run failed jobs**.
