#!/bin/bash
# Installs the desk's service file (scripts/pi/lightdesk.service: the watchdog) from the LIVE version, then restarts
# the desk under it. Deploys never install it, so this runs once, after the deploy that made a watchdog version live.
# From the laptop: pi-install-service.ps1, which runs the shared checks first (PiPreflight) and then, on the Pi:
#   sudo bash ~/lightdesk/scripts/pi/lightdesk-service-install.sh follow <commit>
# "follow" runs the install by itself on the Pi (setsid -w nohup), logging to ~/lightdesk/deploy-logs/<time>-service-
# install.log with its exit code in <log>.result, and prints the log as it goes. If the connection drops, the install
# carries on, and still puts the old file back if it must; pi-install-service.ps1 -Result shows how it ended.
# <commit> is the live version the laptop checked: if the Pi runs something else by the time it starts, it refuses.
# The whole procedure: docs/reference/pi-onto-main.md. Safe to run again: an unchanged file is left alone only once
# the desk runs under it (systemd has read it, Type=notify, active); otherwise it's reloaded and the desk restarted.
# A fresh Pi gets the file from pi-setup.sh instead, before any desk runs.
# Exit codes: 0 done; 1 refused, or put back with the desk running on the old file; 2 the old service file couldn't
# be put back (fix it by hand now); 3 the desk isn't running; 4 (follow only) it ended without saying how.
# Refuses, changing nothing, while the live version is from before the watchdog: under the new file that code would
# never say it's up, and systemd would restart it forever (docs/reference/pi-watchdog.md). Refuses too while a
# deploy, rollback, room push or switch holds the Pi's release lock: the install takes the same lock.
# Refuses too while the desk is busy (a colour test, a sun test, "record tonight"), asked again on the Pi right
# before it changes anything (a test may have started while sudo waited for the password), by desk_busy.py beside this
# script: the one busy check every Pi script uses.
set -uo pipefail
DESK="${LIGHTDESK_DIR:-/home/peter/lightdesk}"            # the tests point these at scratch folders;
UNIT_DIR="${LIGHTDESK_UNIT_DIR:-/etc/systemd/system}"     # sudo clears them in real use (LIGHTDESK_URL too)
UNIT="$UNIT_DIR/lightdesk.service"
BEFORE="$DESK/lightdesk.service.before"                   # the file from before the watchdog, kept once
BUSY_CHECK="$(dirname "$(readlink -f "$0")")/desk_busy.py"  # the one busy check, from this script's own version

if [ "$(id -u)" != 0 ]; then echo "Run it with sudo:  sudo bash $0"; exit 1; fi

# Files made here as root go to the desk's own user (peter), as everything else in his folder, so his deploys can
# still open the lock and tidy the logs.
as_desk_owner() { chown --reference="$DESK" "$@" 2>/dev/null || true; }

if [ "${1:-}" = follow ]; then
    shift
    logs="$DESK/deploy-logs"
    mkdir -p "$logs" && as_desk_owner "$logs"
    log="$logs/$(date +%Y%m%d-%H%M%S)-service-install.log"; result="$log.result"
    : > "$log" && as_desk_owner "$log"
    # setsid -w: the pid followed below is the install's own wrapper even when setsid has to fork, so it ends with it.
    RESULT_FILE="$result" setsid -w nohup bash -c 'bash "$0" "$@"; echo $? > "$RESULT_FILE"' "$0" "$@" \
        > "$log" 2>&1 < /dev/null &
    pid=$!
    tail -n +1 -f --pid="$pid" "$log"
    code="$(cat "$result" 2>/dev/null)"
    exit "${code:-4}"
fi
expected="${1:-}"

# The Pi's release lock, as pi-release.sh and the laptop's PiLocked take it: one job on the desk at a time. Held to
# the end (fd 9 closes when this script exits).
lock="$DESK/.release.lock"
[ -e "$lock" ] || { : >> "$lock" && as_desk_owner "$lock"; }
if ! { exec 9>>"$lock" && flock -n 9; }; then
    echo "NOT INSTALLED: another deploy, rollback, room push or switch is running on the Pi. Nothing changed."; exit 1
fi

live="$(readlink -f "$DESK/current" 2>/dev/null || true)"
if [ -z "$live" ] || [ ! -d "$live" ]; then
    echo "NOT INSTALLED: there's no live version at $DESK/current. Nothing changed."; exit 1
fi
if [ ! -f "$live/lightdesk/systemd.py" ]; then
    echo "NOT INSTALLED: the live version ($(basename "$live")) is from before the watchdog."
    echo "Deploy main first (pi-deploy.ps1), then run this again. Nothing changed."; exit 1
fi
new="$live/scripts/pi/lightdesk.service"
if [ -n "$expected" ]; then
    now="$(tr -cd 'a-zA-Z0-9' < "$DESK/DEPLOYED" 2>/dev/null)"
    if [ "$now" != "$expected" ]; then
        echo "NOT INSTALLED: the Pi runs ${now:-an unrecorded version} now, not $expected, the one the laptop checked."
        echo "Run pi-install-service.ps1 again. Nothing changed."; exit 1
    fi
fi
if [ ! -f "$new" ]; then echo "NOT INSTALLED: $new is missing. Nothing changed."; exit 1; fi

# A file from before the watchdog: no Type=notify, no WatchdogSec. Going back past the watchdog needs one.
pre_watchdog() { ! grep -Eq '^[[:space:]]*(Type[[:space:]]*=[[:space:]]*notify|WatchdogSec[[:space:]]*=)' "$1"; }
# The desk runs under the file in $UNIT, as systemd has read it, with the watchdog, and is up.
runs_under_it() {
    [ "$(systemctl show -p FragmentPath --value lightdesk)" = "$UNIT" ] \
        && [ "$(systemctl show -p NeedDaemonReload --value lightdesk)" != yes ] \
        && [ "$(systemctl show -p Type --value lightdesk)" = notify ] \
        && systemctl is-active --quiet lightdesk
}

if [ -f "$BEFORE" ] && ! pre_watchdog "$BEFORE"; then
    echo "NOT INSTALLED: $BEFORE should be the service file from before the watchdog, but it has Type=notify or"
    echo "WatchdogSec. Going back past the watchdog with it would restart the old desk forever. Move it aside, put the"
    echo "real old file there if there is one, and run this again. Nothing changed."; exit 1
fi

# The file in place is already the live version's: leave it if the desk runs under it, else restart under it.
unchanged=""
if [ -f "$UNIT" ] && cmp -s "$new" "$UNIT"; then
    if runs_under_it; then
        echo "Already installed: the desk's service file is the live version's and the desk runs under it" \
             "(Type=notify, watchdog $(systemctl show -p WatchdogUSec --value lightdesk)). Nothing changed."; exit 0
    fi
    echo "The service file is already the live version's, but the desk isn't running under it yet."
    unchanged=1
fi

# Is the desk busy? Asked here, inside the lock and before anything is written, so a refusal changes nothing. A check
# that's missing or fails counts as busy.
if [ -f "$BUSY_CHECK" ]; then
    answer="$(python3 -I "$BUSY_CHECK")"; code=$?
else
    answer="busy: The busy check ($BUSY_CHECK) is missing, so the desk can't be asked."; code=1
fi
# Notes (music playing, say) are never a refusal: shown, and the install goes on.
sed -n 's/^note: //p' <<< "$answer" | while IFS= read -r note; do echo "Note: $note"; done
busy="$(sed -n 's/^busy: //p' <<< "$answer")"
if [ "$code" != 0 ] && [ -z "$busy" ]; then busy="The busy check failed (exit $code), so the desk can't be asked."; fi
if [ -n "$busy" ]; then
    echo "NOT INSTALLED: the desk is busy, and installing restarts it:"
    while IFS= read -r reason; do echo "  - $reason"; done <<< "$busy"
    echo "The service file and the desk weren't touched. Run it again when the desk is idle."; exit 1
fi

# What to put back if the desk doesn't come up: a copy of the file in place now, "" (none was: remove the new one),
# or "-" (the file in place is already the new one and nothing from before the watchdog is kept: leave it).
restore=""
if [ -n "$unchanged" ]; then
    if [ -f "$BEFORE" ]; then restore="$BEFORE"; else restore="-"; fi
else
    # The file from before the watchdog is kept once, for going back past it. A later install never replaces it, and a
    # file that already has the watchdog isn't one.
    if [ -f "$UNIT" ] && [ ! -f "$BEFORE" ] && pre_watchdog "$UNIT"; then
        install -m 644 "$UNIT" "$BEFORE" || { echo "NOT INSTALLED: couldn't keep a copy of the old service file. Nothing changed."; exit 1; }
    fi
    if [ -f "$UNIT" ]; then
        restore="$(mktemp)" && cp "$UNIT" "$restore" || { echo "NOT INSTALLED: couldn't copy the old service file. The service file and the desk weren't touched."; exit 1; }
        trap 'rm -f "$restore"' EXIT
    fi
fi
put_back() {
    if [ -n "$restore" ]; then install -m 644 "$restore" "$UNIT"; else rm -f "$UNIT"; fi && systemctl daemon-reload
}

if ! { install -m 644 "$new" "$UNIT" && systemctl daemon-reload; }; then
    if [ "$restore" != "-" ] && put_back; then
        echo "NOT INSTALLED: couldn't put the new file in place. The old one is back; the desk wasn't restarted."; exit 1
    fi
    echo "NOT INSTALLED, AND THE OLD SERVICE FILE COULDN'T BE PUT BACK. It needs someone now: $UNIT"; exit 2
fi
echo "Restarting the desk under the watchdog. This waits until the desk says it's up:"
echo "about 10 seconds, at most 90. Nothing shows meanwhile."

if systemctl restart lightdesk && runs_under_it; then
    echo "Done: the desk runs under the watchdog (Type=$(systemctl show -p Type --value lightdesk)," \
         "watchdog $(systemctl show -p WatchdogUSec --value lightdesk)) and says it's up."
    [ -f "$BEFORE" ] && echo "The service file from before the watchdog is kept at $BEFORE."
    exit 0
fi

# It didn't come up under the new file: put the old one back and start the desk with it, as a deploy switches back.
echo "The desk didn't come up under the new service file."
if [ "$restore" != "-" ]; then
    if ! put_back; then
        echo "NOT INSTALLED, AND THE OLD SERVICE FILE COULDN'T BE PUT BACK. It needs someone now: $UNIT"; exit 2
    fi
    if [ -n "$restore" ] && systemctl restart lightdesk && systemctl is-active --quiet lightdesk; then
        echo "NOT INSTALLED: the old service file is back and the desk is running with it."; exit 1
    fi
fi
echo "THE DESK ISN'T RUNNING. It needs someone now: journalctl -u lightdesk -n 50"
exit 3
