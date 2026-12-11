# Putting the Pi on main (once)

In short: a backup, one deploy that puts the Pi on main's code, then one command with Peter's Pi password that
installs the watchdog's service file, with a read-only check before and after each. About 15 minutes, two short desk
restarts, every light holding its look through each.

Done once already: the Pi has run main's code since (2a14ca4 on 4 Dec 2026; pi-deploy.ps1 -Check gives the live
version). Kept for the record and for a Pi rebuilt from an old backup. When this was written the Pi ran 7e0ea76
(30 Nov 2026), which wasn't on main and was from before the watchdog. The order matters: the code
first, then the service file. Under the new service file, code from before the watchdog never says it's up and gets
restarted forever, so the install script refuses until the live code has the watchdog (docs/reference/pi-watchdog.md).

## Who does what

- The manager (or whoever runs it) runs every command below except one, in PowerShell, in the main checkout (the
  `Govee` folder), and checks each result against the words given. Any other result: stop, and read "If something
  goes wrong".
- Peter sets the house up (no test running; music playing is fine), types his Pi password at step 5, and watches the
  lights at steps 4 and 5. Nothing here needs him at the keyboard otherwise.
- The password step can't be run for him: it needs a real terminal for sudo. Open a terminal tab in the `Govee` folder
  with the step 5 command typed in, and let him press Enter.

## When

- #5 (room files), #6 (deployed record) and #7 (this runbook) are merged into main, and "Desk checks" passed on main's
  newest commit.
- Peter is awake and has set the house up: nothing running that blocks a deploy (the one list is the deploy rule in
  [CLAUDE.md](../../CLAUDE.md), checked by `scripts/pi/desk_busy.py`; music playing is fine).

## 1. Main, up to date

```powershell
git checkout main
git pull --ff-only
```

Pass: `git status` says **Your branch is up to date with 'origin/main'** and nothing to commit.

## 2. The check before

```powershell
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1 -Check
```

Pass, all four:
- **Checks passed for the deploy.**
- **The deploy record says: 7e0ea76** (or the Pi has changed since 30 Nov: stop and find out why).
- **Type=simple: the file from before the watchdog** and **The desk is active**.
- Exit code 0. **A check only: the deploy now would be REFUSED (above).** is a fail: the lines above it say why.

## 3. A backup of his files

```powershell
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-backup.ps1
```

Reads only. Pass: **Backed up to** a new dated folder under `Documents\Lighting desk backups`, then a list of the
files with their sizes, exit code 0.

## 4. The deploy

```powershell
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1
```

About a minute (longer if requirements.txt changed); it prints each step. Pass: **DONE. The desk is running
<commit> and answering.**, exit code 0. Peter: the lights blink at most once and come back to the same look.

Then the check after:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1 -Check
```

Pass: **The desk says it runs: <main's commit>**, **That's origin/main: up to date.**, still **Type=simple** (the
file changes at step 5), **The desk is active**.

## 5. The service file (Peter types the password)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-install-service.ps1
```

1. It runs the same checks as the deploy first (Desk checks passed for the commit the Pi runs, desk not busy,
   nothing else running on the Pi). A refusal changes nothing: see "If something goes wrong".
2. At **[sudo] password for peter:** Peter types the Pi password and presses Enter. Nothing shows as he types.
3. **Restarting the desk under the watchdog**, then nothing for about 10 seconds (at most 90).
4. Pass: **Done: the desk runs under the watchdog (Type=notify, watchdog 30s)**, exit code 0. **Already
   installed** is a pass too (it had been done before). **NOT INSTALLED: the desk is busy** means something that blocks a deploy
   (see `desk_busy.py`) started after the check: nothing changed, put it right and run step 5 again.
   The install's busy check, on the laptop (step 5's own check) and on the Pi, is the one in the version the Pi
   runs. Until that version has the music change, it still refuses on music: a refusal that gives music as the
   reason is that old rule, not a test or "record tonight".

The install runs by itself on the Pi once the password is in, so a dropped connection doesn't stop it halfway.

Peter: the lights blink at most once and come back to the same look.

## 6. The check after, twice

```powershell
powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1 -Check
```

Pass: **That's origin/main: up to date.**, **Type=notify, watchdog 30s: the watchdog's file** and **The desk is
active; systemd restarted it 0 time(s)**.

Wait 5 minutes and run it again. Pass: still **restarted it 0 time(s)**. That proves the desk keeps telling the
watchdog it's alive; a desk that didn't would be restarted within a minute.

Then it's done. The version is "Not tested yet" until Peter has seen the lights through an evening with music.

## If something goes wrong

Exit codes: 0 is a pass. 1 means it refused or put things back, and the desk runs as before. 2 from the deploy means
it switched back by itself and the desk answers. 2 from the install means the old service file couldn't be put back.
3 from either means the desk isn't running. Both of those need someone now. 4 and 255 from the install mean the
laptop doesn't know how it ended: look with `-Result` (below).

- If step 2 or step 5 says **REFUSED**: nothing was touched. It says why (something that blocks a deploy is running, as
  `desk_busy.py` reports it; Desk checks not green, the desk can't be asked, another deploy or rollback running, ssh or gh missing). Put that right and run the step again.
- If the install says **The connection to the Pi dropped** (exit 255) or **It ended without saying how** (exit 4): if the
  password was in, the install carries on by itself on the Pi, and still puts the old file back if the desk doesn't
  come up. Don't run the install again yet. Wait two minutes, then:

  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\pi\pi-install-service.ps1 -Result
  ```

  It only reads. It prints when the last install started, its log from the Pi and the exit code it ended with; read
  that code against this list. If **started at** is before you ran step 5, or it says **No service install has run**,
  it dropped before the install started: nothing changed, run step 5 again. **It has no result yet** means still
  running: wait another minute and look again. The logs are in
  `~/lightdesk/deploy-logs/` on the Pi (`*-service-install.log`, with the code in `.result`).
- If the deploy says **SWITCHED BACK**, **NOT DEPLOYED** or **REFUSED**: the live desk and his data are as they were (a switch
  back leaves the failed version's folder until the next deploy, and a line in the history). Read what it printed;
  the deploy log is in `~/lightdesk/deploy-logs/` on the Pi. Don't go on to step 5.
- If the install says **Not installed: see above.** (exit 1): the line starting **NOT INSTALLED** says why. Find it
  here:
  - **NOT INSTALLED: the desk is busy, and installing restarts it:** nothing changed. The lines under it say what's
    running (or that the desk couldn't be asked). Wait until it's done, then run step 5 again.
  - **NOT INSTALLED: another deploy, rollback, room push or switch is running on the Pi.** Nothing changed. Wait for
    it to finish, then run step 5 again.
  - **NOT INSTALLED: the Pi runs** (another version) nothing changed: something deployed in between. Run step 5
    again, so the laptop checks the version the Pi runs now.
  - **NOT INSTALLED: the live version** (is from before the watchdog), **NOT INSTALLED: there's no live version**, or
    a file **is missing**: nothing changed, but step 4 didn't leave main running. Stop and tell Peter.
  - **should be the service file from before the watchdog**: nothing changed. The kept file is wrong: stop and tell
    Peter.
  - **NOT INSTALLED: couldn't keep a copy of the old service file.** or **NOT INSTALLED: couldn't copy the old
    service file.** The service file and the desk weren't touched. The Pi's disk may be full or failing: `df -h ~` on
    the Pi, and tell Peter before trying again.
  - **NOT INSTALLED: couldn't put the new file in place.** or **NOT INSTALLED: the old service file is back and the
    desk is running with it.** The desk runs as after step 4, on its old service file. Look at
    `journalctl -u lightdesk -n 50` on the Pi and tell Peter what it says before trying again.
- If the install says **THE OLD SERVICE FILE COULDN'T BE PUT BACK** (exit 2): it needs someone straight away. On the Pi,
  with the password: `sudo install -m 644 ~/lightdesk/lightdesk.service.before /etc/systemd/system/lightdesk.service`,
  then `sudo systemctl daemon-reload`, then `sudo systemctl restart lightdesk`. Pass: `systemctl is-active lightdesk`
  says **active**.
- If the install says **THE DESK ISN'T RUNNING** (exit 3): it needs someone straight away: `journalctl -u lightdesk -n 50`
  on the Pi. The old file is at `~/lightdesk/lightdesk.service.before`.
- If step 6 shows restarts above 0: the desk isn't keeping the watchdog fed. Look at `journalctl -u lightdesk -n 100`
  on the Pi for "watchdog" and tell Peter; the lights stay on their last frame meanwhile.
- Going back to 7e0ea76 later (or any version from before the watchdog): `pi-rollback.ps1` refuses until the old
  service file is back. On the Pi, with the password:
  `sudo install -m 644 ~/lightdesk/lightdesk.service.before /etc/systemd/system/lightdesk.service`, then
  `sudo systemctl daemon-reload`, then `pi-rollback.ps1` from the laptop.

## What the install script does

`scripts/pi/pi-install-service.ps1` on the laptop runs the shared check every Pi script uses (`PiPreflight` in
`pi-common.ps1`) on the commit the Pi runs, then `scripts/pi/lightdesk-service-install.sh follow <commit>` with sudo
on the Pi:

- `follow` starts the install by itself on the Pi (`setsid -w nohup`), logs it to `~/lightdesk/deploy-logs/`, and shows
  the log as it goes. A dropped connection only stops the showing; `-Result` reads how it ended.
- Takes the Pi's release lock, as deploys, rollbacks and room pushes do, and refuses, changing nothing, while one of
  them holds it. Refuses too if the Pi runs another commit than the one the laptop checked.
- Refuses, changing nothing, unless the live version has the watchdog (`lightdesk/systemd.py`).
- Asks the one busy check again (`scripts/pi/desk_busy.py`, the same one the laptop asked), inside the lock and
  before it keeps or changes any file, and refuses, changing nothing, if the desk is busy or can't be asked: a test
  may have started while sudo waited for the password.
- Leaves an unchanged service file alone only when the desk already runs under it (systemd has read it, `Type=notify`,
  active), so running it twice is harmless. Otherwise it reloads systemd and restarts the desk, as for a new file.
- Keeps the file from before the watchdog at `~/lightdesk/lightdesk.service.before`, the first time only, so a later
  install never replaces it. It never keeps a file that already has the watchdog, and refuses, changing nothing, if
  the kept one has it. Then installs the live version's `scripts/pi/lightdesk.service`, reloads systemd and
  restarts the desk.
- Says "Done" only when the service is `Type=notify` and the desk said it's up. If any step fails it puts back the
  file that was there and starts the desk with it.

Tested by `tests/test_service_install.py` with stand-in folders and a stand-in `systemctl` (Linux only, runs on
GitHub). A fresh Pi gets the same file from `scripts/pi/pi-setup.sh` instead. The "service file" line of
`pi-deploy.ps1 -Check` comes from `systemctl show` on the Pi and only reads.
