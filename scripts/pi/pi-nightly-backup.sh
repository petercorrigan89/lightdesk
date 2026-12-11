#!/bin/sh
# The Pi backs itself up to a private GitHub project every night (Peter, 5 Nov 2026): what he has made, chosen and taught
# the desk, and the light bar's own settings. Every night is a commit, so any night can be got back, and the steady
# nightly commit is what lets GitHub notice when the backups stop (backup-watch.yml, in that project).
# Only the files named here go in. The Firebase key (secrets/) and the phones' push addresses (push_tokens.json) stay out.
# It only reads the desk and the bar: nothing in the room changes.
# It also notes whether the Pi has seen low power since its last restart (Peter is holding off on a stronger supply until
# it's needed, 5 Nov 2026). backup-watch.yml emails him the first time a night says so.
#   Cron, 03:30: sh ~/lightdesk/scripts/pi/pi-nightly-backup.sh
set -eu

DESK=${DESK:-$HOME/lightdesk}
REPO=${REPO:-$HOME/lightdesk-backup}
KEY=${KEY:-$HOME/.ssh/lightdesk_backup}
export GIT_SSH_COMMAND="ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20"

say() { echo "$(date '+%F %T') $*"; }

# Where the bar is now, the way the desk works it out: where it has moved to (addresses.json), or else where it was first
# set up (lights.json). A file that's missing or damaged just means the next place to look.
bar_address() {
    python3 - "$DESK" 2>/dev/null <<'PY' || true
import json, re, sys
from pathlib import Path

def read(name):
    try:
        return json.loads((Path(sys.argv[1]) / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def good(ip):
    return isinstance(ip, str) and re.fullmatch(r"[0-9A-Za-z.:-]+", ip)

moved, lights = read("addresses.json"), read("lights.json")
ips = [moved.get("bar")] if isinstance(moved, dict) else []
listed = lights.get("lights") if isinstance(lights, dict) else None
ips += [c.get("ip") for c in listed if isinstance(c, dict) and c.get("id") == "bar"] if isinstance(listed, list) else []
print(next((ip for ip in ips if good(ip)), ""))
PY
}
BAR=${BAR:-$(bar_address)}

[ -d "$REPO/.git" ] || { say "FAILED: no backup folder at $REPO"; exit 1; }
cd "$REPO"
git pull -q --ff-only

found=0
for f in state.json habits.json looks.json room.json addresses.json lights.json house.json palettes.json votes.json; do
    if [ -f "$DESK/$f" ]; then
        cp "$DESK/$f" "$REPO/$f"
        found=$((found + 1))
    fi
done
[ "$found" -gt 0 ] || { say "FAILED: none of the desk's files are in $DESK"; exit 1; }

# The bar's settings and presets: a bar that's off or not answering keeps last night's copy, and the night says so. A
# house whose files name no bar skips it, and says that.
bar_note="bar: saved"
[ -n "$BAR" ] || bar_note="bar: no address in addresses.json or lights.json, skipped"
for name in $([ -n "$BAR" ] && echo cfg presets); do
    tmp="$REPO/.wled-$name.tmp"
    if curl -sf -m 8 "http://$BAR/$name.json" -o "$tmp" && python3 -m json.tool "$tmp" >/dev/null 2>&1; then
        mv "$tmp" "$REPO/wled-$name.json"
    else
        rm -f "$tmp"
        bar_note="bar: not answering, last copy kept"
    fi
done

# The Pi's own record since its last restart. Bits 0 and 16 of get_throttled: low power now, and low power at some point.
reading=$(vcgencmd get_throttled 2>/dev/null || true)
value=${reading#throttled=}
case "$value" in
    0x|0x*[!0-9a-fA-F]*) power_note="power: not known" ;;
    0x*)
        if [ $(( $value & 0x10001 )) -ne 0 ]; then
            power_note="power: LOW-POWER WARNING since the last restart ($value)"
        else
            power_note="power: ok"
        fi
        ;;
    *) power_note="power: not known" ;;
esac

deployed=$(cat "$DESK/DEPLOYED" 2>/dev/null || echo unknown)
printf 'Backed up: %s\nDesk version: %s\nFiles from the desk: %s\n%s\n%s\n' "$(date '+%F %T %Z')" "$deployed" "$found" "$bar_note" "$power_note" > LAST_BACKUP.txt

git add -A

# Nothing new since the last backup (two runs in the same second): the last commit already holds it all, and that's fine.
if git diff --cached --quiet; then
    say "OK: nothing new since $(git rev-parse --short HEAD), $found desk files, $bar_note, $power_note"
    exit 0
fi

# Nothing secret may leave the Pi, whatever a future file comes to hold: stop here rather than send it.
if git diff --cached --name-only -z | xargs -0 -r grep -l -E 'private_key|PRIVATE KEY|APA91|ghp_|github_pat_' -- ; then
    git reset -q
    say "FAILED: a file looks like it holds a secret (listed above). Nothing was sent."
    exit 1
fi

git commit -q -m "Backup $(date '+%F')" -m "$bar_note" -m "$power_note"
git push -q
say "OK: $(git rev-parse --short HEAD), $found desk files, $bar_note, $power_note"
