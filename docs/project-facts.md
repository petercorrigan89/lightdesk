# Project facts

The facts a session needs that aren't obvious from the code: addresses, devices, numbers, gotchas. Moved here from chat
memory on 30 Nov 2026. **Check live state before relying on any number.** Facts marked "(unverified)" couldn't be
checked against the repo when this was written. No passwords, tokens or keys live here, only where key files are.

Rules and why: [CLAUDE.md](../CLAUDE.md) and [adr/](adr/README.md). Parked branches: [salvage.md](salvage.md).
Machines and everyday jobs: [operations.md](operations.md).

## Network

TP-Link Deco mesh, managed in the Deco app (no separate router access). Fixed addresses are set in the Deco app:
**Address Reservation**, then **+**, then **From host** or **Custom**. 11 reservations; the TV isn't reserved
(unverified). The desk follows a WLED light that moves address (`desk._relocate`, 7 Dec). Every look (every 15 s
while one is missing) asks the addresses the Pi's neighbour table (/proc/net/arp) lists for it. A full sweep of the
network comes about a minute after it drops, at once when another light answers at its address (proof it moved), and
then every 5 minutes, steady, while it stays missing. Every check of a WLED light, the start's read included, compares
its MAC, and the app says "Not responding · looking for it" while the desk searches.

The house's own addresses aren't in the repo. The Pi's addresses, the router, the phone and the backup project are in
`house.json`; the lights' addresses and MACs are in `lights.json`, and where they've moved to in `addresses.json`. All
three sit next to the code on the Pi and on this computer, and are never committed (`house.example.json` and
`lights.example.json` show the shape). [reference/room-and-lights-source.md](reference/room-and-lights-source.md) says
which copy wins.

## Lights

- **Bulbs:** 9 Athom WLED 12W bulbs (ESP32-C3) on WLED **0.15.4**. **Never 16.0.1 or later** (they hang on boot).
  Never all channels at full at once. Bulb settings and firmware need Peter's yes.
- **Gotcha:** on WLED 0.15.4, a `/json/cfg` POST without `hw.led.fps` resets fps to 0.
- **Bulb realtime timeout** is 2.5 s (10 s on .126 and .128) against a desk restart of about 12 s, so restarts make
  the bulbs snap. Raising it is a device setting, so it needs his yes (Phase 1 item 7 fixes this) (unverified).
- **Light bar** .123: 108 LEDs, firmware 16.0.1, current limit 1300 mA, renders at 40 fps (unverified). The bar stays as
  it is: no power supply or money talk.
- **Flash rule:** bursts of at most about 1 bar, then at least about 2 bars of rest, never more than 3 flashes a
  second. One flash limit: `lightdesk/safety.py`.
- **Colour profiles** ship with the code (`lightdesk/colour_profiles.json`, measured LEDs). Default white 2700K.
- **Kitchen ceiling** isn't part of the desk. No presence sensor. Audio comes from the Pi's line input; there's no mic.
- **DJ gear:** Pioneer XDJ-RX3 playing from USB sticks (rekordbox export, no laptop). A rekordbox sync task pushes the
  library to the Pi (see [operations.md](operations.md)).

### Signal pulse (needs Peter's yes each time)
`.venv\Scripts\python.exe "C:\Users\<you>\Documents\LightDesk\signal-pulse.py"`, ceilings 1-3 only.
If it's interrupted, send `{"type":"reset_all"}` (unverified: the script isn't in this repo).

## Lamps (Lamp OS) and the wisp

- **7 lamps:** Bounty, Geenie, Foxglove, Striated, Strange, Gatsby, Sphin (new 27 Nov). They sit on
  Govee smart plugs (a separate widget). Lamps are ESP32-WROOM boards: **never flash a lamp**; they update over the
  mesh (Lamp OS 1.3.0).
- **How lamps behave (Peter's call):** claimed lamps hold the palette indefinitely. Out of wisp range they ease back to
  their own colours (Lamp OS, 60 s). On All off they go back to their own colours, not dark.
- **Wisp:** ESP32-C6-WROOM-1 dev board (not a real XIAO), on the Pi at `/dev/ttyACM1`
  (hub 1a86:8091; ttyACM0 unused). Image "sticky" f1cf0329 (lamp-os branch `wisp-sticky-claims` on 1.3.0), file
  `Downloads\wisp-images\sticky-f1cf0329-onboard-antenna\xiao_c6.factory.bin`, written at 0x0. Source
  github.com/wearelamplit/lamp-os (local copy `~/Downloads/lamp-os`). Build with PlatformIO from PowerShell.
  The desk user needs the `dialout` group (`pi-setup.sh` adds it).
- **Desk side:** port "auto" picks a board that answers `eth:show`. On Linux the desk never touches DTR/RTS (273a57d).
  Wisp changes are pins and build only, never paint logic.
- **Spares:** classic ESP32 CP210x (branch `wisp-esp32-classic`, 115200 only); ESP32-ETH01 v1.4
  parked; Laird FlexPIFA U.FL antenna (fits a real XIAO or WROOM-1U only).
- **Range** is fine (5 Nov: the front door follows). Reopen only if lamps lag with everything home: USB extension, a
  real XIAO, or a second wisp on Wi-Fi OSC (UDP 9000).
- **Planned moves (27 Nov, after the event):** Striated to Bounty's spot; Sphin to the top of the record cabinet;
  Geenie 2.0 to the front door; Bounty to the studio (not a room zone). Update `room.json` only after he confirms;
  he gives heights in inches.

## The Pi

- Raspberry Pi 3B "lightpi" (905 MB), user `peter`, ssh key file `~/.ssh/lightpi_ed25519`. Service `lightdesk`
  (systemctl, journalctl), `TimeoutStopSec=45` in `scripts/pi/lightdesk.service`. Installs with sudo are Peter's.
- Web page on port 8000 with **no login**: anyone on the home network or Tailscale can control the lights. Revisit if
  it's ever opened to the internet.
- Load: the desk uses about 56% of one core, the listener about 45% of another (unverified). Logging goes through a
  QueueHandler. Windows-only fixes are guarded by `sys.platform`.
- **Power:** under-voltage flags 0x70000 / 0x70002 and USB NYET errors. Phase 0 item 7 plans a proper supply. The
  watchdog (`WatchdogSec=30`, `RestartSec=2`) is in [reference/pi-watchdog.md](reference/pi-watchdog.md).
- **Data on the Pi:** the desk's own files (`DATA_FILES` in `scripts/pi/pi-release.sh`), `room.json` and
  `lights.json` among them. Deploys never touch them. Back up before editing. The Pi's room files are the source; the
  repo's are a mirror (`pi-config.ps1 -Pull` / `-Push`; [ADR 0004](adr/0004-room-files-are-truth.md), [reference/room-and-lights-source.md](reference/room-and-lights-source.md)).
- **Stalls:** send SIGUSR1 during the stall for a faulthandler stack dump.
- Pacific time. The desk's place (for sunrise and sunset) is the one the phone sends, saved in `state.json`; until then it guesses from the time zone. The laptop is a dual-core i5: one heavy job at a time. Its venv is Python 3.14.

## Deploy

- Commands and the rules for when to deploy: [CLAUDE.md](../CLAUDE.md) and
  [ADR 0008](adr/0008-music-is-a-deploy-notice.md). How it works: [reference/safe-deploys.md](reference/safe-deploys.md).
- Failing or flaky tests seen up to 30 Nov (which ones are fixed or quarantined since is in
  [quarantine.md](quarantine.md)): `test_virtual_room_round2b` `test_the_page_ran` (headless Edge), VineJavaScript,
  `test_switch_on_joins`; timing flakes under load (BarCrossfades `leaving_the_show`, ServiceLog `long_stall`).

## Flash log

- `~/lightdesk/logs/flash_log.jsonl` on the Pi, on by default, off with `logs/flash_log.off`; 4 MB at most, 100 lines a
  minute and 1000 an hour at most ([ADR 0009](adr/0009-flash-log.md), [operations.md](operations.md#the-flash-log)). Its thresholds are
  Claude's picks (40 of 255 a frame, 0.25 s of dark, one line made a frame; basis in `lightdesk/flashlog.py`). Jumps
  music or the colour test made on purpose are only counted (`intended`, once a minute) and never use the caps.

## Backups

- Cron at 03:30 runs `~/lightdesk/scripts/pi/pi-nightly-backup.sh` from `~/lightdesk-backup` to the private repo
  named by `backup_repo` in `house.json`. Key file `~/.ssh/lightdesk_backup`; log `~/lightdesk/logs/backup.log`. It
  leaves out the Firebase key and `push_tokens.json`. `LAST_BACKUP.txt` records `power:`. The backup-watch workflow
  emails after 48 hours with no backup. Details in [operations.md](operations.md).
- Rebuild a Pi: fresh OS, then `scripts/pi/pi-setup.sh`, then `pi-deploy.ps1`.
- GitHub CLI on the laptop: `C:\Program Files\GitHub CLI\gh.exe`.

## Phone app (Flutter)

- Flutter 3.47.7 at `C:\dev\flutter`, JDK 17 at `C:\dev\jdk17`, Android SDK at `C:\dev\android-sdk` (platform 36,
  build-tools 36.0.0), adb at `C:\dev\android-sdk\platform-tools\adb.exe`.
- Design: [design/app-prototype/desk-prototype-v5.html](design/app-prototype/desk-prototype-v5.html). The app talks
  over the websocket in `lightdesk/server.py` (`Desk.snapshot`): home network first, then Tailscale
  (`desk_tailscale` in `house.json`). The web page stays a simple backup.
- **Install:** `scripts\install-app.ps1` (`-NoBuild` to skip the build). Phone via `adb tcpip` at `phone_home`:5555 (`house.json`), then a
  port scan, then USB. Never ask Peter for an IP and port; never type pairing codes.
- **After install:** `adb shell monkey -p com.petercorrigan.lightdesk_remote -c android.intent.category.LAUNCHER 1`,
  then `pidof`, then `logcat -d -b crash` must be empty. The R8 release build must start. Then delete `app/build`
  (about 1 GB; use the absolute path).
- Roles screen: long-press **Music**, then **Shape this vibe**, then **Listening**, then
  **What each kind of light leans towards**.

## Phone captures

- `scripts/calibration-capture.ps1` sets up the S23: stays awake, shutter sound off (streams 1 and 7, restored after),
  RAW+JPEG, ISO 50, 1/15 s, pass 2 at 1 s, white balance 5000K, manual focus. It deletes each shot from the phone
  after a verified pull. Only one capture at a time (lock, 87f8a61).
- Low steps come out black in the JPGs: use the DNGs.
- For phone checks: `svc power stayon usb` (set back to false after). Check `dumpsys` `mCurrentFocus` and
  `isKeyguardShowing` before calling the phone locked.
- Candles and the TV are Peter's to turn off. Delete the `data\calibration-*` copies on the PC once analysed.
- A terminal run that says "cancelled" or "Ctrl-C sent" may still have started: check processes before running again.

## Room numbers

- Ceiling 2.108 m. Wall photo scales: DJ 2.139, dining 2.108, TV 2.108, kitchen back 2.155. Lantern bulbs 2.08.
- Lamps: Bounty 1.041, Geenie 1.905 (Geenie right of the TV, Bounty left). Worktop `island_height` 0.959.
- Hall sconces 1.727 m high. TV 3.48 m; the bar sits under the TV; sconces at 0.08 and 2.02 m.
- **Hallway tape (27 Nov, not applied yet):** from the hallway mouth along the panel-box wall: hall sconce 1 at 30.5 in
  (0.775 m), sconce 2 at 131.5 in (3.340 m), Striated's table centre at 153 in (3.886 m), the lamp 6 in out, about
  1.143 m high. The hallway is off the room plan.
- **Forest frame** taped at 41.9 cm tall (drawn 45.1). The tape is the truth: re-anchor the dining-wall scale and tell
  the vine manager (its PROJECT_PLAN.html still says 1.96).
- Vine outputs 1-4: 643 / 646 / 440 / 412 LEDs (old strip); vinemap 214 px, 23 dark.

## Other pointers

- TV sound never starts Music: a playing video keeps the room on the screen (Living) via `house.py` `_judge`
  (507e9f4), with `tv.py` saying what is playing.
- Research: [research/light-and-colour-research.html](research/light-and-colour-research.html),
  [research/lighting-knowledge.md](research/lighting-knowledge.md), [research/lighting-pros.md](research/lighting-pros.md),
  [design/lighting-design.html](design/lighting-design.html).
- House-colour design notes: `house-colour-design.md` in Peter's side-session notes (folder `local_0c8c2950`)
  (unverified).
- The Claude Docs connector is off.

## Small open bugs (30 Nov)

- The fill-turns `swap_look` guard is missing (`engine.py`).
- `_flow_step` uses the rotated `roles().index` against the unrotated list (`engine.py`).
- The app showed "Morning: Follows the sun" at about 15:00.

## Rules still to turn into checks

Rules that must always hold, with the check proposed for each. "Gates PR" means the Phase 0 gates pull request
(`phase0/gates`) adds it.

| Rule | Proposed check | Status |
|---|---|---|
| Silent tests (nothing Claude runs makes sound) | A fixture forces audio muted (browser `--mute-audio`; desk Demo and Play muted under test); lint for un-muted playback in tests | To do |
| No windows in checks | A fixture mocks `os.startfile`, `webbrowser.open` and explorer; a test fails if the open-photos-folder endpoint fires unmocked | To do |
| Audit before merge | Required CI (tests and ruff), branch protection on main, done hook needs a review note | CI, branch protection, Stop hook: gates PR. Review note: to do |
| One source for the room files | [reference/room-and-lights-source.md](reference/room-and-lights-source.md): one pull, one guarded push, a drift line in `pi-deploy.ps1 -Check` | Built (room-files pull request) |
| The Pi says which commit it runs | The code carries its commit (`/api/version`); a deploy refuses code that's another commit and checks the live desk after every switch; `pi-deploy.ps1 -Check` compares it with main ([reference/safe-deploys.md](reference/safe-deploys.md)) | Built (deployed-record pull request) |
| Open the app after install | `install-app.ps1` launches via monkey, checks `pidof` and an empty crash log, fails otherwise | To do |
| Clear the app build | `install-app.ps1` deletes `app/build` after a good install | To do |
| No deploy while a measurement or test runs | `pi-deploy.ps1` asks the desk whether a colour test or calibration, a sun test or a recording is running, and refuses; music playing only gets a notice ([ADR 0008](adr/0008-music-is-a-deploy-notice.md): the lights drop out for a few seconds) | Gates PR (deploy guards) |
| One capture at a time | System-wide capture lock (87f8a61) checked by the capture script; add a test | Lock exists; test to do |
| Bulb firmware gate | The desk and deploy refuse WLED 16.0.1 or later on bulbs; WLED cfg writes always include `hw.led.fps` | To do |
| The signal pulse puts the lights back | try/finally sends `reset_all`; add a test | To do |
| Only the output stage talks to lights | Structure test `tests/test_single_writer.py` | Gates PR |
| Flash limits (3 a second, burst then rest) | The existing `safety.py` gate and its tests | Exists |
| Music-timed, smooth changes (waits in bars, about 2-beat quantise, no snaps) | Engine tests on change timing and the biggest step per frame | To do |
| Never flash a board without his yes | A hook that blocks esptool and pio upload commands without a confirm flag | To do |
