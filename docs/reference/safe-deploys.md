# Safe deploys

Deploys used to delete the old code on the Pi and then unpack the new code, so a bad or interrupted one could leave the
lights dead (November audit, item 7). Now the new version goes beside the old one, and the desk only moves over when the
new one has shown it works.

## Before anything reaches the Pi (Phase 0, 30 Nov 2026)

`pi-deploy.ps1` refuses, having sent nothing, unless the commit is on `origin/main`, GitHub's "Desk checks" passed for
that exact commit, and the desk says it's idle: no colour test or calibration holding the lights, no sun test, no
"record tonight". Music playing doesn't stop a deploy (Peter, 1 Dec 2026, [ADR 0008](../adr/0008-music-is-a-deploy-notice.md)): the
lights drop out for a few seconds while the desk restarts, and the music itself never goes through the desk, so the
check only prints a notice saying so. The same goes for every desk restart that uses this check: deploy, service
install, rollback and room push. One
check decides that, `scripts/pi/desk_busy.py`, run on the Pi over ssh; `pi-release.sh` and the service install ask it
again on the Pi, inside the release lock, right before they restart the desk. A desk
that can't be asked (three tries per question) is a refusal too. `-Check` runs only these checks, then says what the Pi runs (below) and whether the room files
match. `-Emergency` deploys past a refusal, except a missing ssh, scp or git, or another job holding the Pi's lock,
says so, and adds a line to `logs\deploy-guard.log` on the laptop.

## Which commit the Pi runs (Phase 0, 30 Nov 2026)

The code knows its own commit. `git archive`, which makes what a deploy sends, writes the commit into
`lightdesk/commit.txt` (`.gitattributes`: `export-subst`); a checkout keeps git's placeholder, which means "no commit".
The desk reads it at start and answers it at `/api/version` (`{"commit": ...}`, or `null` from a checkout).

- `pi-deploy.ps1` sends the whole commit. The release script refuses code that says it's another commit (or a commit
  too short to tell apart, under 7 characters), and writes the whole commit from the code into `DEPLOYED`.
- After every switch (a deploy, switching back by itself, `pi-rollback.ps1`) the desk that answers must say the commit
  of the version just made live. Code from before this can't say, so the check skips it and says so.
- `pi-deploy.ps1 -Check` prints the `DEPLOYED` record, what the live desk says, and whether that's `origin/main`, some
  commits behind it, or not on it at all. If the record and the desk disagree it says so in capitals: the desk is what
  counts.

## What a deploy does

1. Copies the new code to the Pi and unpacks it into its own folder, `~/lightdesk/versions/<date>-<commit>/`. The live
   desk isn't touched.
2. **Rehearsal:** starts the new version's real desk on a spare port (18000, this computer only), at the lowest
   priority, with no lights and no sound, on a copy of his data. It only looks the TV up by a name that does not exist. Most faults show up here. It gets no further, the live
   desk is never restarted, and nothing in the room changes.
3. Stops the desk, moves one link (`~/lightdesk/current`) to the new version, starts the desk. This is the same short
   restart every deploy has always had.
4. **Check:** the desk must answer within 90 seconds, both its own request (`/api/power`) and its page, then keep
   answering for 20 more seconds as the same process. It normally answers in about 8 seconds.
5. If it doesn't, it switches back by itself, checks the old version answers, and says so plainly.

The work happens on the Pi, so it finishes (and still switches back) if the laptop sleeps or the connection drops.

## Where things are

| Path in `~/lightdesk` | What it is |
| --- | --- |
| `versions/<date>-<commit>/` | The code of each version kept (12-13 MB each; no packages, no data): the live one, the one a switch back goes to, and the newest others, 3 old ones in all. One that failed is removed at the next deploy |
| `current`, `previous` | Links: the live version, and where a switch back goes |
| `lightdesk`, `web`, `scripts`, ... | Links into `current/`, so `~/lightdesk/scripts/pi/` is always the live version's |
| `venvs/<hash>/`, `.venv` | Python packages (135 MB). Versions share them; a second copy is made only when `requirements.txt` changes, and removed when no kept version uses it |
| `state.json`, `habits.json`, the rest of `$DataFiles`, `secrets/`, `logs/` | **His data: real files, exactly where they always were, in no version** |
| `data-before-deploy/<version>/` | A copy of his data from just before each switch (the last 4). Nothing restores these by itself |
| `config-before-push/<time>-<name>/` | The room file each `pi-config.ps1 -Push` replaced (the last 10), kept apart so pushes never crowd out the deploys' snapshots |
| `deploy-logs/`, `deploy-history.log` | What each deploy printed, and one line per change |

A deploy never changes the service's unit file, so it never needs his password. The one time the unit file changes (the
watchdog) has its own step after the deploy: docs/reference/pi-onto-main.md. The nightly backup carries on untouched: cron
runs `~/lightdesk/scripts/pi/pi-nightly-backup.sh`, which is now a link to the live version's copy, it reads his data
from `~/lightdesk`, and it logs to `~/lightdesk/logs/`, none of which moves.

## Commands (from the laptop)

```bash
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1
```

```bash
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-rollback.ps1
```

```bash
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-rollback.ps1 -List
```

`pi-deploy.ps1` takes `-Ref some-branch`. `pi-rollback.ps1` goes back one version and takes `-To <name>` for any kept
version; running it again returns.
On the Pi itself: `bash ~/lightdesk/scripts/pi/pi-release.sh back` (or `list`).

## The cut-over (the first deploy, once)

There's no separate step. The first `pi-deploy.ps1` finds the old all-in-one folder and moves it to the new layout:

1. **While the desk runs:** moves `.venv` to `venvs/` and leaves a link (two renames; the desk carries on and finds the
   same packages), then unpacks and rehearses the new version.
2. Copies the running code into `versions/<date>-<commit>-was-live/`, so there's something to switch back to. That copy
   gets one small change, to find his data in `~/lightdesk` and not follow the links into its own folder.
3. **Desk stopped, a moment:** moves the old code folders aside into `flat-before-cutover/`, leaves links in their place,
   switches to the new version and starts the desk.
4. Checks it. If it fails: back to the `was-live` copy. If that fails too: `flat-before-cutover/` goes back exactly as
   it was, and the desk starts from there.
5. Once the desk is answering, `flat-before-cutover/` is deleted.

Expect one normal desk restart, about a minute in total, and the deploy prints each step. Nothing should change in the
room beyond what any deploy does: the restart gap of a few seconds, with every light holding its last look through it
(the bar too, since the watchdog release; docs/reference/pi-watchdog.md). Watch this first
one and check `journalctl -u lightdesk` afterwards. There's no need for him to be there.

One side effect: the desk's test suite no longer runs on the Pi from `~/lightdesk`, because many tests look for
`lights.json` beside the code and it isn't in a version folder. The tests run on the laptop and on GitHub, so nothing
regular is affected. `tools/` are fine.

## What could go wrong

- **A fault that only shows up later.** The check covers start-up plus 20 seconds. A desk that answers but misbehaves an
  hour on, or sends the wrong thing to a light, isn't noticed. `pi-rollback.ps1` is for that.
- **A new version that changes the format of his data.** Going back keeps his data as the new version left it, by design:
  it isn't rolled back, so the old code reads the newer format. Today's data files have no such change, and any version
  that plans one should be read with this in mind. `data-before-deploy/` has the copy from before if it's ever needed.
- **A power cut in the few seconds of the cut-over's step 3.** The folder could be left half moved and the desk wouldn't
  start. The next deploy puts it back by itself first, or by hand: move everything in `flat-before-cutover/` back. A
  power cut during a later deploy is safer: the single link is either the old or the new version, though an unchecked
  new version would then be what boots.
- **The Pi's card is nearly full.** A deploy refuses below 200 MB free. It had 3.1 GB free on 30 Nov 2026 and the layout adds about
  50 MB (4 versions of 12-13 MB each), plus 135 MB for a while if `requirements.txt` changes.
- **The rehearsal uses a little of the Pi** for 10-20 seconds, at the lowest priority, while the live desk runs. The trial
  on the Pi is the evidence that it's harmless, but the bar's frame timing wasn't recorded during it.
- **Going back to a commit from before this work** with `-Ref` is refused, because that code can't run from a version
  folder. The kept `was-live` version, which has the small change, is the way back to it.

## How it was proved

`tests/test_version_api.py`: the commit stamp, `/api/version`, and that `git archive` really writes the commit in.
`tests/test_safe_deploy.py` (34 tests, passing on the Pi on 5 Nov 2026; the commit checks were added on 30 Nov and run
on GitHub): pretend Pi folders with a stand-in desk: first move, the kinds of broken version, switching
by hand, how much is kept, the laptop going away, his data checked throughout. Linux only, so it's skipped on the laptop
and runs on GitHub. `tests/pi_release_trial.sh`: the same story with the real desk code on the Pi, in a scratch folder on
a spare port with no lights. It passed on 5 Nov 2026, with the live desk's process unchanged and no restarts throughout:
the move from the old folder, a syntax error stopped at the rehearsal, a version failing only when live switched back in
the time limit, switching by hand to the kept old code and forward again, and a real second set of packages. The laptop's PowerShell side was checked separately
(`pi-rollback.ps1 -List`, progress and exit codes). A whole deploy through `pi-deploy.ps1` and the real service first
happens together at the cut-over, so that one needs watching.
