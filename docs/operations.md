# Running the real system

For whoever looks after the desk in the house. Commands run from the repo folder on the laptop.

## The machines

- **The Pi:** Raspberry Pi 3 at `desk_wifi` (Wi-Fi) and `desk_cable` (cable) in `house.json`, service `lightdesk`, code in
  `~/lightdesk`, logs with `journalctl -u lightdesk` or in `~/lightdesk/logs`.
- **The wisp:** an ESP32-C6-WROOM-1 dev board on the Pi's USB, which reaches the Lamp OS lamps by radio. It has a printed
  antenna and no antenna socket. It shows up as `/dev/ttyACM1`; `/dev/ttyACM0` is the board's other USB chip and isn't used.
- **The laptop:** builds and deploys. It has run no lights since the move to the Pi on 18 Oct 2026. Don't start a desk on
  it while the Pi's is running: two desks fight over the lights. There's no laptop stand-in: if the Pi fails, a new
  Pi is set up (`scripts/pi/pi-setup.sh`) and the desk's files come from the latest backup (`pi-backup.ps1`).

## Everyday jobs

Run the checks. It should finish without a failure:

```bash
.venv/Scripts/python.exe -m tests.tiers fast     # the quick tier (about 7 minutes on the desktop PC)
.venv/Scripts/python.exe -m tests.tiers slow     # the long simulations and the deploy-script runs (about 9 minutes; the deploy-script runs are Linux-only)
```

Each prints how many tests are in each tier, then only failures and a one-line total. `all` runs both;
`tests/tiers.py` lists which tests are slow and why.

Put GitHub's `main` on the Pi, safely: it's tried first, checked, and switched back by itself if it doesn't answer
([reference/safe-deploys.md](reference/safe-deploys.md)). It refuses, sending nothing, unless the commit is on
`origin/main`, GitHub's Desk checks passed for it, and the desk is idle (no colour test, sun test or "record
tonight"; music playing only gets a notice). `-Check` runs only those checks:

```bash
powershell -ExecutionPolicy Bypass -File scripts/pi/pi-deploy.ps1
```

Switch the Pi back to the version before (add `-List` to see the versions kept and change nothing):

```bash
powershell -ExecutionPolicy Bypass -File scripts/pi/pi-rollback.ps1
```

Copy the Pi's data to the laptop (reads only, changes nothing):

```bash
powershell -ExecutionPolicy Bypass -File scripts/pi/pi-backup.ps1
```

Build the app and put it on the phone (Wireless debugging on):

```bash
powershell -ExecutionPolicy Bypass -File scripts/install-app.ps1
```

## The flash log

The Pi notes every sudden colour change it sends a bulb in `~/lightdesk/logs/flash_log.jsonl` (rolls at 1 MB, three old
files kept as `.1` to `.3`; [ADR 0009](adr/0009-flash-log.md)). After a flash, note the time, then look at the lines
near it: `why` says what jumped, `ring` the bulb's last 2 s of frames (ms before, dimmer, red, green, blue, warm,
cool), `desk` what the desk was doing, `asked` whether the desk asked that change. Lines with `event` are changes of
power, mode, look and the like; `intended` lines count, once a minute, the jumps music or the colour test made on
purpose (those get no line of their own).

```bash
ssh -i ~/.ssh/lightpi_ed25519 peter@<desk_cable> "tail -n 20 ~/lightdesk/logs/flash_log.jsonl"
```

Turn it off with `touch ~/lightdesk/logs/flash_log.off` on the Pi (seen within a second), on again by deleting that
file. A Unix time written in the file turns it back on at that time.

## The music library (rekordbox on the laptop)

rekordbox 6 on the laptop already knows every track's beat grid, cues and, where phrase analysis was on, its phrases.
`laptop/rekordbox_sync.py` sends that to the desk by itself: a Windows scheduled task, "LightDesk rekordbox sync", runs
it hidden at the lowest priority every 10 minutes. A run where rekordbox saved nothing takes milliseconds, and so does
one away from home (the desk doesn't answer); while rekordbox is open it looks at most every 30 minutes. Otherwise it
copies rekordbox's database, reads the copy and any analysis files that changed, and sends only the tracks that changed.
It never writes to rekordbox's files, and a track whose audio can't be found (a drive unplugged) stays on the desk. The
desk keeps the library in `~/lightdesk/library.db`, one of the desk's own files (in no version; not in the nightly
backup, as the laptop can send it all again). `GET /api/library` answers the summary: tracks, how many have
phrases, the last sync and the laptop's counts.

Set it up once, or again after `laptop/` changes (it makes its own Python in `%LOCALAPPDATA%\LightDesk\rekordbox-sync`
and runs a first full sync while you watch, a few minutes):

```bash
powershell -ExecutionPolicy Bypass -File laptop/setup-rekordbox-sync.ps1
```

Its log and the last run's result are `sync.log` and `last.json` in that folder, and each setup's output is in
`setup.log`; if Python itself won't start, Task Scheduler's "Last Run Result" for the task shows it. `-Remove` takes the
task away again.

## Setting up a new Pi

`scripts/pi/pi-setup.sh` installs PipeWire (the sound library hears the line input through it), Tailscale and the systemd
service, and turns Wi-Fi power saving off. `scripts/pi/pi-auto-updates.sh` turns on automatic security updates.

## What isn't in git

Never saved here, on purpose:

- The Firebase key (`secrets/` on the Pi) and `app/android/app/google-services.json`.
- The desk's living data on the Pi: `state.json`, `habits.json`, `palettes.json`, `addresses.json`, `votes.json` and
  `push_tokens.json`.

## Backups

The Pi sends a copy of its data, all but the push addresses, to the private project `lighting-desk-backup` every night at
03:30 (`scripts/pi/pi-nightly-backup.sh`). GitHub emails the owner if two days pass without one, or the first day a backup says the Pi saw low power
(`scripts/pi/backup-watch.yml`). `pi-backup.ps1` makes a copy on the laptop when run by hand.
