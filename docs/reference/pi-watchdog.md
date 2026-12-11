# The desk's watchdog and restarts on the Pi

## What the watchdog does

systemd runs the desk on the Pi (`scripts/pi/lightdesk.service`). Now it also watches it:

- The desk tells systemd it's up once its output loop has gone round once. That loop is the one every light's frames come from.
- After that, the desk pings systemd about every 7.5 s. It only pings while that loop keeps going round without an error.
- If 30 s pass with no ping (`WatchdogSec=30`), systemd kills the desk and starts it again 2 s later (`RestartSec=2`).
  - A stuck desk is one whose loop has hung, or whose every round fails.
  - The log (`journalctl -u lightdesk`) then shows where every thread was stuck.
- Why 30 s: it's about twice the longest stall a healthy desk has had (the SD card's 16 s on 25 Nov). A slow moment never costs a restart, and a real hang is caught within half a minute.
- Off the Pi (a laptop, the tests) none of this does anything.

The code is in `lightdesk/systemd.py`. The pings come from `lightdesk/outputs.py` (`Outputs.run`).

## What a restart looks like on the lights

| What happened | Before | Now |
|---|---|---|
| A deploy or a stop (a graceful restart) | The bulbs held their last look. The light bar held for its realtime timeout, then went dark until the new desk streamed. | Every light holds its last look, the bar included (each LED as it was, frozen). The new desk reads what each light shows and glides on from there. |
| A crash, or a watchdog kill | The bulbs held for their realtime timeout (2.5 s), then eased to their low warm white fallback. The bar went to its own saved state, most likely dark. | The bulbs are the same as before. The bar holds for its realtime timeout, then shows low warm white (the desk keeps that saved on it while the house is lit), and dark while the house is off. |
| Back after a crash or kill | 5 s later. | 2 s later, then it glides from what each light shows. |

The bar's low warm white level is an estimate, not matched by eye to the bulbs yet.

If the house was off, every light stays dark through any restart.

## One-time install

Deploys don't install the service file, so the new file goes in once, after the deploy that makes watchdog code live.
The steps are in docs/reference/pi-onto-main.md; `scripts/pi/lightdesk-service-install.sh` does the install.

**Order matters: deploy this code first, then install the service file.** With `Type=notify`, systemd waits for the desk to say it's up. An older desk never says so, is stopped after 90 s and restarted forever. So the install script refuses while the live version is from before the watchdog, and once the file is installed, `pi-release.sh` refuses to deploy or switch back to any version without `lightdesk/systemd.py`. Going back past the watchdog means putting the old service file back first (needs sudo; the install keeps it at `~/lightdesk/lightdesk.service.before`).
