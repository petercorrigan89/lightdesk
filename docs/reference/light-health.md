# Light health: flagged on the phone, emailed to Peter

On 16 Nov 2026 the Govee bulbs dropped off the Wi-Fi about 25 times an hour (a flaky Deco node) and nothing told
Peter; he found it by eye. The desk now watches every light (`lightdesk/health.py`):

| Flag | When | Clears |
| --- | --- | --- |
| **Keeps dropping off** (`flaky`) | 4 or more drops off the network in the last hour | when the last hour holds at most 1 drop and it's answering |
| **Missing** (`missing`) | not answering for 10 minutes | when it answers again |

Why 4: a wall switch or a power cut is one drop, and a healthy bulb drops none or one in an hour. The bad bulbs on
16 Nov dropped 15-22 times an hour, so 4 catches that within about a quarter of an hour.
Why 10 minutes: past a blip, a restart, or the desk finding a bulb at a new address (it searches every 15 s while one
is missing).

It counts what the desk already sees (the drivers' `online` flag); it sends nothing on the network, and it runs inside
the desk's existing health check (every 15 s while a light is missing, every 2 min otherwise).

## Where it shows

- **Phone app**: the light's row on the Room page gets an icon and words ("Keeps dropping off · Dropped off the network
  12 times in the last hour", or "Missing · Not answering since 14:10" (a fixed time, so it never goes stale)), and the light's own page
  the same line. Words plus icon, never colour alone.
- **API**: `GET /api/health` lists every light (answering, drops in the last hour, flag). Each light in the
  phone's state snapshot (`/ws`) has `"health": {"state", "why", "dropsLastHour",
  "lastSeen"}` while it's flagged; no `health` key while it's fine.
- **Log**: the journal gets the old "isn't answering" lines, `Health: <subject>` for each email, and once a day
  `Light health 2026-11-16: drops off the network: Ceiling 1 22, ...; the rest steady`. Quick check:
  `journalctl -u lightdesk --since -2d | grep "Light health"`.
- **Email**: one when a problem starts, one when it clears. A change waits 5 minutes first, so lights going one after
  another make one email, and a blip inside that time sends nothing. At most 6 a day; the 6th says so.
- `~/lightdesk/health.json` keeps the last day's drops and what the last email said, so a restart neither forgets the
  hour, nor clears a missing light, nor sends the same email again. It's in the deploy's data list. Tests set
  `LIGHTDESK_NO_ALERTS` (tests/__init__.py), so no test desk ever emails.

## How the email gets to Peter

There's no mail server on the Pi, so it goes the way the backup emails do: through the private backup project
(`backup_repo` in `house.json`) on GitHub. The desk runs `scripts/pi/pi-alert.sh`, which commits `ALERT.md` to that project's
`alerts` branch with the Pi's backup key. The push runs `light-alerts.yml` on that branch, which opens an issue
(labelled `light-health`, cc's the owner) and GitHub emails the issue. A problem's issue stays open until an all-clear
closes it. A send that fails (no network) is tried again 10 minutes later, then 20, 40, 80, and every 2 hours after that.

Until the setup below is done, the desk writes the email to its log instead ("Health email not set up here").

## One-time setup (manager; no sudo)

On the laptop, put the workflow on a new `alerts` branch of the backup project (needs `gh` with the workflow scope):

```bash
git clone git@github.com:<backup_repo>.git /tmp/ldb   # backup_repo from house.json && cd /tmp/ldb
git switch --orphan alerts
mkdir -p .github/workflows && cp "<repo>/scripts/pi/light-alerts.yml" .github/workflows/light-alerts.yml
printf 'Light health notes from the desk (lightdesk/health.py)\n' > ALERT.md
git add -A && git commit -m "Light health alerts" && git push -u origin alerts
```

(That first push runs the workflow once and opens a test issue: a check that the email arrives. Close it.)

Then on the Pi, as peter:

```bash
GIT_SSH_COMMAND="ssh -i ~/.ssh/lightdesk_backup -o IdentitiesOnly=yes" git clone --branch alerts --single-branch "$(git -C ~/lightdesk-backup remote get-url origin)" ~/lightdesk-alerts
```

Test it end to end (sends one email):

```bash
echo "A test from the Pi. Nothing is wrong." | sh ~/lightdesk/scripts/pi/pi-alert.sh clear "Lights: test email"
```

## Journal across restarts (needs sudo, once)

Raspberry Pi OS keeps the journal in memory only, so after a restart the earlier boots are gone (16 Nov). This keeps
it on the card, capped at 50 MB and a month, written every 5 minutes:

```bash
sudo bash ~/lightdesk/scripts/pi/journald-persistent-install.sh
```

Check: `journalctl --list-boots` lists more than one boot after the next restart.
