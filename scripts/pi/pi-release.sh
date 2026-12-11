#!/bin/bash
# Safe deploys on the Pi. pi-deploy.ps1 and pi-rollback.ps1 on the laptop run this; it can also be run by hand on the
# Pi:  bash ~/lightdesk/scripts/pi/pi-release.sh back      (switch back to the version before)
#      (pi-config.ps1 -Push runs its "config": a new room.json, lights.json or house.json, guarded the same way)
#      bash ~/lightdesk/scripts/pi/pi-release.sh list      (the versions kept)
#
# How the folder looks (the unit file points at ~/lightdesk, so a switch never needs it reinstalled; a change to
# scripts/pi/lightdesk.service itself needs pi-setup.sh, as root, once):
#   ~/lightdesk/versions/<date>-<commit>/   a whole version of the code, never changed once it's there (the first 7
#                                           characters of its commit; its DEPLOYED file holds the whole one)
#   ~/lightdesk/current                     symlink to the live version; the one thing a switch changes, in one step
#   ~/lightdesk/lightdesk, web, scripts...  symlinks into current/, so ~/lightdesk/scripts/pi/ is always the live one
#   ~/lightdesk/venvs/<requirements hash>/  the Python packages; a new copy only when requirements.txt changes
#   ~/lightdesk/.venv                       symlink to current/.venv, which points at the version's venvs/<hash>
#   ~/lightdesk/state.json, secrets/, logs/ and the rest of the desk's own data: real files, here, in no version,
#                                           so no deploy or switch-back can ever replace or roll them back
#
# A deploy: unpack the new version beside the old one, try it on a spare port with no lights and a copy of his data
# (the rehearsal: nothing in the room notices), then stop the desk, switch, start it, and check it answers and keeps
# answering. If it doesn't within the time limit, switch back by itself and say so. It runs on by itself if the
# laptop goes away (see "follow").
#
# Exit codes: 0 done. 1 not deployed (the live desk wasn't touched, or was put back as it was).
#             2 the new version failed and the desk is back on the old one, answering.
#             3 the switch back failed too: the desk needs someone now.
set -u

SELF="$(readlink -f "$0")"
DESK_HOME="${LD_HOME:-/home/peter/lightdesk}"
PORT="${LD_PORT:-8000}"                       # where the desk answers
REHEARSAL_PORT="${LD_REHEARSAL_PORT:-18000}"  # the rehearsal's own port, this computer only
REHEARSAL_LIMIT="${LD_REHEARSAL_LIMIT:-90}"   # seconds. It runs at the lowest priority on a Pi 3: slower than the desk
CHECK_LIMIT="${LD_CHECK_LIMIT:-90}"           # seconds the desk gets to answer (it normally takes about 8)
CHECK_STEADY="${LD_CHECK_STEADY:-20}"         # ... and how long it must then keep answering, as the same process
CHECK_EVERY="${LD_CHECK_EVERY:-2}"
REHEARSAL_HOLD="${LD_REHEARSAL_HOLD:-3}"      # seconds it must still answer after its first answer
KEEP_OLD="${LD_KEEP_OLD:-3}"                  # old versions kept, beside the live one
CONFIG_KEEP="${LD_CONFIG_KEEP:-10}"           # room files kept from before a push
MIN_FREE_MB="${LD_MIN_FREE_MB:-200}"
BUSY_CHECK="${LD_BUSY_CHECK:-$(dirname "$SELF")/desk_busy.py}"  # the one busy check (the laptop sends its own copy)
LD_CTL="${LD_CTL:-}"                          # the tests' stand-in for systemd (real deploys use the service)

# The desk's own data: the same list as $DataFiles in pi-common.ps1 (a test keeps the two equal).
DATA_FILES="state.json habits.json looks.json room.json addresses.json lights.json house.json palettes.json votes.json push_tokens.json library.db health.json"
PROTECTED="$DATA_FILES secrets logs"
# What the old all-in-one folder held as code. A new version's own entries are added to this at the cut-over.
FLAT_CODE="lightdesk web tools tests scripts app docs PLAN.md README.md requirements.txt DEPLOYED .claude .github .gitattributes .gitignore"

VERSIONS="$DESK_HOME/versions"
VENVS="$DESK_HOME/venvs"
CURRENT="$DESK_HOME/current"
PREVIOUS="$DESK_HOME/previous"
FLAT_ASIDE="$DESK_HOME/flat-before-cutover"
SNAPSHOTS="$DESK_HOME/data-before-deploy"       # his data before each deploy: what a switch back needs
CONFIG_SNAPSHOTS="$DESK_HOME/config-before-push"  # the room file each pi-config.ps1 -Push replaced, kept apart
LOGS="$DESK_HOME/deploy-logs"
HISTORY="$DESK_HOME/deploy-history.log"
DESK_STOPPED=0

say() { echo "[$(date +%H:%M:%S)] $*"; }

# Under the watchdog unit (Type=notify) a version must tell systemd it is up and alive (lightdesk/systemd.py),
# or the service restarts it forever. $1 is the version's folder.
fits_unit() { [ "$(systemctl show -p Type --value lightdesk 2>/dev/null)" != notify ] || [ -f "$1/lightdesk/systemd.py" ]; }
now() { date +%s; }
history_line() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$HISTORY"; }

# --- The desk's service --------------------------------------------------------------------------------------------

desk_ctl() {
    # (9>&- : whatever starts doesn't keep this script's lock.)
    if [ -n "$LD_CTL" ]; then
        "$LD_CTL" "$1" 9>&-
        return
    fi
    case "$1" in
        active) systemctl is-active -q lightdesk ;;
        stop)   sudo -n systemctl stop lightdesk ;;
        start)  sudo -n systemctl start lightdesk ;;
        pid)    systemctl show -p MainPID --value lightdesk ;;
        log)    journalctl -u lightdesk -n 15 --no-pager -o cat ;;
    esac
}

# Is the desk busy? Asked right before each stop, inside the release lock, by desk_busy.py: the one busy check. The
# laptop asked before it sent anything, but a test may have started since. Busy: prints the reasons on one line and
# succeeds. Idle: prints nothing and returns 1. A check that's missing or fails counts as busy. $1: --may-be-down (a desk that doesn't answer is fine).
desk_busy() {
    local answer code busy
    if [ -f "$BUSY_CHECK" ]; then
        answer="$(python3 -I "$BUSY_CHECK" "$@" "http://127.0.0.1:$PORT")"; code=$?
    else
        answer="busy: the busy check ($BUSY_CHECK) is missing, so the desk can't be asked."; code=1
    fi
    sed -n 's/^note: //p' <<< "$answer" | while IFS= read -r note; do say "$note" >&2; done  # stderr: stdout is the answer
    busy="$(sed -n 's/^busy: //p' <<< "$answer" | paste -sd ' ')"
    [ "$code" = 0 ] && [ -z "$busy" ] && return 1
    # Not "${busy:-...can't...}": bash reads a ' inside ${...:-...} as a quote, even within double quotes.
    [ -n "$busy" ] || busy="the busy check failed (exit $code), so the desk can't be asked."
    echo "$busy"
}

desk_stop() {
    desk_ctl stop || return 1
    DESK_STOPPED=1
}

desk_start() {
    desk_ctl start || return 1
    DESK_STOPPED=0
}

# Should anything end this script while the desk is stopped, the desk still comes back.
on_exit() {
    if [ "$DESK_STOPPED" = 1 ]; then
        say "Stopped part way: starting the desk again."
        desk_ctl start
    fi
}
trap on_exit EXIT

# --- Does a desk answer? -------------------------------------------------------------------------------------------

answers() {
    # Its own request (the phone widget's on/off question: changes nothing) and its page.
    local body code
    body="$(curl -s -m 4 "http://127.0.0.1:$1/api/power")" || return 1
    echo "$body" | grep -Eq '"on": ?(true|false)' || return 1
    code="$(curl -s -m 4 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$1/")" || return 1
    [ "$code" = 200 ]
}

code_commit() {
    # The commit a version's code says it is: git archive writes it into lightdesk/commit.txt. Nothing for code from
    # before that, or a checkout (git's placeholder is left in).
    local text
    text="$(tr -cd 'a-zA-Z0-9' < "$1/lightdesk/commit.txt" 2>/dev/null)" || return 0
    case "$text" in *Format*|"") ;; *) echo "$text" ;; esac
}

runs_commit() {
    # The desk on $PORT says it runs the code in version folder $1 (GET /api/version), not only that something answers.
    local stamp body
    stamp="$(code_commit "$1")"
    if [ -z "$stamp" ]; then
        say "(This version is older than the commit check, so which code answers isn't checked.)"
        return 0
    fi
    local try
    for try in 1 2 3; do     # (it has just answered steadily; a busy Pi 3 can still miss one ask)
        body="$(curl -s -m 4 "http://127.0.0.1:$PORT/api/version")"
        if echo "$body" | grep -Eq "\"commit\": ?\"$stamp\""; then
            return 0
        fi
        [ "$try" = 3 ] || sleep 1
    done
    say "The desk answers, but it isn't running ${stamp:0:7} (it says: ${body:0:80})."
    return 1
}

desk_runs() {
    # The desk answers and keeps answering (check_desk), and it's the code in version folder $1.
    check_desk && runs_commit "$1"
}

check_desk() {
    # Answers within the limit, then keeps answering for the steady time, as the same process.
    local start first="" pid="" cur misses=0 told=0
    start="$(now)"
    say "Waiting for the desk to answer (up to $CHECK_LIMIT seconds)..."
    while :; do
        if answers "$PORT"; then
            misses=0
            cur="$(desk_ctl pid)"
            if [ -z "$first" ]; then
                first="$(now)"; pid="$cur"
                say "It answered after $((first - start)) seconds. Watching it for $CHECK_STEADY more..."
            elif [ "$cur" != "$pid" ]; then
                say "It restarted by itself while being watched: that counts as failed."
                return 1
            elif [ $(($(now) - first)) -ge "$CHECK_STEADY" ]; then
                say "It keeps answering."
                return 0
            fi
        elif [ -n "$first" ]; then
            misses=$((misses + 1))
            if [ "$misses" -ge 3 ]; then
                say "It stopped answering while being watched: that counts as failed."
                return 1
            fi
        elif [ $(($(now) - start)) -ge "$CHECK_LIMIT" ]; then
            say "It did not answer within $CHECK_LIMIT seconds."
            return 1
        elif [ $(($(now) - start)) -ge $((told + 15)) ]; then
            told=$((told + 15))
            say "  still waiting ($told seconds)..."
        fi
        sleep "$CHECK_EVERY"
    done
}

data_inside() {
    # Any of the desk's own data inside a version folder would be lost or rolled back with it.
    local name
    for name in $PROTECTED; do
        if [ -e "$1/$name" ]; then
            say "$name turned up inside the version folder $(basename "$1")."
            return 0
        fi
    done
    return 1
}

# --- Versions and links --------------------------------------------------------------------------------------------

point_at() {
    # $1 (current or previous) now names version $2, in one step.
    ln -s "versions/$2" "$1.new" && mv -T "$1.new" "$1"
}

version_of() { [ -L "$1" ] && basename "$(readlink "$1")"; }

is_flat() { [ ! -L "$CURRENT" ] && [ -d "$DESK_HOME/lightdesk" ] && [ ! -L "$DESK_HOME/lightdesk" ]; }

link_entries() {
    # Each entry of version $1 reachable as ~/lightdesk/<entry>, through current/. Links left pointing at nothing go.
    local path name
    for path in "$VERSIONS/$1"/*; do
        name="$(basename "$path")"
        if [ -L "$DESK_HOME/$name" ]; then
            continue
        elif [ -e "$DESK_HOME/$name" ]; then
            say "  (left alone: $name is a real file or folder in the desk's folder)"
        else
            ln -s "current/$name" "$DESK_HOME/$name"
        fi
    done
    find "$DESK_HOME" -maxdepth 1 -xtype l -lname 'current/*' -delete
    ln -s current/.venv "$DESK_HOME/.venv.new" && mv -T "$DESK_HOME/.venv.new" "$DESK_HOME/.venv"
}

requirements_hash() { tr -d '\r' < "$1" | sha256sum | cut -c1-12; }

venv_moved_out() {
    # The old folder's real .venv moves to venvs/ (two quick renames: what's running carries on, and a later restart
    # finds the same packages through the link, so this needs no undoing).
    [ -d "$DESK_HOME/.venv" ] && [ ! -L "$DESK_HOME/.venv" ] || return 0
    local hash
    hash="$(requirements_hash "$DESK_HOME/requirements.txt")"
    mkdir -p "$VENVS"
    mv -T "$DESK_HOME/.venv" "$VENVS/$hash" && ln -s "venvs/$hash" "$DESK_HOME/.venv"
}

prepare_venv() {
    # Version $1 gets the packages its requirements.txt asks for: the same folder as other versions unless it changed.
    local dir="$VERSIONS/$1" hash building
    hash="$(requirements_hash "$dir/requirements.txt")"
    building="$VENVS/.building-$hash"
    mkdir -p "$VENVS"
    if [ ! -x "$VENVS/$hash/bin/python" ]; then
        say "requirements.txt changed: making a second copy of the Python packages. This can take several minutes."
        rm -rf "$building"
        if [ -x "$DESK_HOME/.venv/bin/python" ]; then
            cp -a "$DESK_HOME/.venv/." "$building" || return 1
        else
            python3 -m venv "$building" || return 1
        fi
        "$building/bin/python" -m pip install --no-input --disable-pip-version-check --progress-bar off \
            -r "$dir/requirements.txt" 2>&1 | grep -Ev '^(Requirement already satisfied|Ignoring)'
        [ "${PIPESTATUS[0]}" = 0 ] || { rm -rf "$building"; return 1; }
        mv -T "$building" "$VENVS/$hash" || return 1
        say "Packages ready."
    else
        say "Python packages: no change, the new version shares them."
    fi
    ln -sfn "../../venvs/$hash" "$dir/.venv"
}

# --- The rehearsal: the new version's real desk, on a spare port, with no lights and a copy of his data ------------

rehearse() {
    local dir="$VERSIONS/$1" stage pid start ok=1 path name
    if ! grep -q LIGHTDESK_PORT "$dir/lightdesk/__main__.py"; then
        say "This commit is older than safe deploys: it can't run from a version folder."
        say "To go back to a kept version use: pi-rollback.ps1 -List"
        return 1
    fi
    if answers "$REHEARSAL_PORT"; then
        say "Something is already answering on the rehearsal's port $REHEARSAL_PORT."
        return 1
    fi
    rm -rf "$DESK_HOME"/.rehearsal.*
    stage="$(mktemp -d "$DESK_HOME/.rehearsal.XXXXXX")" || return 1
    for path in "$dir"/*; do
        ln -s "$path" "$stage/$(basename "$path")"
    done
    for name in $DATA_FILES; do
        copy_data "$name" "$stage/$name"
    done
    rm -f "$stage/push_tokens.json" "$stage/addresses.json"
    # No lights means nothing to send to, no searching for lights, no lamps' USB board. It looks for a TV by a name
    # that doesn't exist: a search that changes nothing, and it never starts asking the real TV what it's doing. No sound
    # either: the line input is pinned to a name that
    # doesn't exist, and it can't reach the sound server. Lowest priority, so the live desk always goes first.
    echo '{"lights": [], "tv": "no-such-tv"}' > "$stage/lights.json"
    say "Rehearsing the new version on a spare port (no lights, nothing in the room changes)..."
    (cd "$stage" && LIGHTDESK_PORT="$REHEARSAL_PORT" LIGHTDESK_HOST=127.0.0.1 LIGHTDESK_LINE_INPUT=no-such-input \
        PULSE_SERVER=unix:/nonexistent exec nice -n 19 setsid "$dir/.venv/bin/python" -m lightdesk \
        > "$stage/rehearsal.log" 2>&1 9>&-) &
    pid=$!
    start="$(now)"
    while [ $(($(now) - start)) -lt "$REHEARSAL_LIMIT" ]; do
        if answers "$REHEARSAL_PORT"; then
            ok=0
            say "It answered in rehearsal after $(($(now) - start)) seconds."
            sleep "$REHEARSAL_HOLD"
            # At the lowest priority one answer can be slow. Not answering three times running, or ending, is a failure.
            ok=1
            for _ in 1 2 3; do
                if answers "$REHEARSAL_PORT"; then ok=0; break; fi
                kill -0 "$pid" 2>/dev/null || break
                sleep "$CHECK_EVERY"
            done
            [ "$ok" = 0 ] || say "... then it stopped answering."
            break
        fi
        kill -0 "$pid" 2>/dev/null || { say "It stopped by itself during the rehearsal."; break; }
        sleep "$CHECK_EVERY"
    done
    if [ "$ok" = 0 ] && data_inside "$dir"; then ok=1; fi
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
    done
    kill -KILL -- "-$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    if [ "$ok" != 0 ]; then
        # Read once the desk has gone, so its last lines (a crash, the cause of a failed rehearsal) are in the file.
        say "What it printed:"
        tail -n 15 "$stage/rehearsal.log" | sed 's/^/    /'
    fi
    rm -rf "$stage"
    return "$ok"
}

# --- The one-time move from the old all-in-one folder --------------------------------------------------------------

flat_entries() {
    # Everything that counts as code in the old folder, one per line.
    local name
    {
        for name in $FLAT_CODE; do echo "$name"; done
        ls -A "$VERSIONS/$1" | grep -v '^\.venv$'
    } | sort -u | while read -r name; do
        [ -e "$DESK_HOME/$name" ] && [ ! -L "$DESK_HOME/$name" ] && echo "$name"
    done
}

copy_flat_to_version() {
    # The code running now becomes a version, as a copy (the folder itself isn't touched yet). One small change: it
    # must find his data in ~/lightdesk and not follow the links into its version folder (later versions do this
    # themselves). Prints the new version's name.
    local new="$1" commit name dir hash
    commit="$(tr -cd 'a-zA-Z0-9' < "$DESK_HOME/DEPLOYED" 2>/dev/null)"
    name="$(date +%Y%m%d-%H%M%S)-${commit:0:7}-was-live"
    [ -n "$commit" ] || name="$(date +%Y%m%d-%H%M%S)-unknown-was-live"
    dir="$VERSIONS/$name"
    mkdir -p "$dir.incoming" || return 1
    flat_entries "$new" | while read -r entry; do
        cp -a "$DESK_HOME/$entry" "$dir.incoming/" || exit 1
    done || return 1
    sed -i 's/Path(__file__)\.resolve()\.parent\.parent/Path(__file__).absolute().parent.parent/' \
        "$dir.incoming/lightdesk/__main__.py" "$dir.incoming/lightdesk/server.py" || return 1
    if grep -q 'Path(__file__)\.resolve()' "$dir.incoming/lightdesk/__main__.py" "$dir.incoming/lightdesk/server.py" ||
       ! grep -q 'Path(__file__)\.absolute()' "$dir.incoming/lightdesk/server.py"; then
        return 1
    fi
    hash="$(requirements_hash "$dir.incoming/requirements.txt")"
    ln -s "../../venvs/$hash" "$dir.incoming/.venv"
    mv -T "$dir.incoming" "$dir" || return 1
    echo "$name"
}

undo_cutover() {
    # Puts the old all-in-one folder back exactly as it was.
    local path name hash
    say "Putting the old folder back as it was."
    if [ -d "$FLAT_ASIDE" ]; then
        for path in "$FLAT_ASIDE"/* "$FLAT_ASIDE"/.[!.]*; do
            [ -e "$path" ] || continue
            name="$(basename "$path")"
            [ -L "$DESK_HOME/$name" ] && rm -f "$DESK_HOME/$name"
            mv -T "$path" "$DESK_HOME/$name"
        done
        rmdir "$FLAT_ASIDE"
    fi
    rm -f "$CURRENT" "$PREVIOUS" "$CURRENT.new" "$PREVIOUS.new" "$DESK_HOME/.venv.new"
    find "$DESK_HOME" -maxdepth 1 -xtype l -lname 'current/*' -delete
    hash="$(requirements_hash "$DESK_HOME/requirements.txt")"
    ln -sfn "venvs/$hash" "$DESK_HOME/.venv"
}

cutover() {
    # Only while the desk is stopped: renames only, so it takes a moment. $1 the old code's version, $2 the new one.
    local entry
    mkdir -p "$FLAT_ASIDE" || return 1
    point_at "$CURRENT" "$1" || return 1
    for entry in $(flat_entries "$2"); do
        mv -T "$DESK_HOME/$entry" "$FLAT_ASIDE/$entry" || return 1
    done
    link_entries "$1"
    [ -x "$DESK_HOME/.venv/bin/python" ] && [ -d "$DESK_HOME/lightdesk/" ]
}

# --- Tidying -------------------------------------------------------------------------------------------------------

prune() {
    # Keeps the live version, the one a switch back goes to, and the newest others up to the number kept. Packages no
    # kept version uses go too.
    local live before kept=0 path name used
    [ -L "$CURRENT" ] || return 0      # (not on this layout yet: .venv isn't a kept version's, and must stay)
    live="$(version_of "$CURRENT")"
    before="$(version_of "$PREVIOUS")"
    [ -n "$before" ] && kept=1
    for path in $(ls -1d "$VERSIONS"/*/ 2>/dev/null | sort -r); do
        name="$(basename "$path")"
        [ "$name" = "$live" ] && continue
        [ "$name" = "$before" ] && continue
        if [ ! -e "$path/FAILED" ] && [ "$kept" -lt "$KEEP_OLD" ]; then
            kept=$((kept + 1))
        else
            say "  removing old version $name"
            rm -rf "$path"
        fi
    done
    used="$(for path in "$VERSIONS"/*/; do basename "$(readlink "$path.venv")"; done)"
    for path in "$VENVS"/*/; do
        [ -d "$path" ] || continue
        name="$(basename "$path")"
        if ! echo "$used" | grep -qx "$name"; then
            say "  removing Python packages no kept version uses ($name)"
            rm -rf "$path"
        fi
    done
    ls -1d "$SNAPSHOTS"/*/ 2>/dev/null | sort -r | tail -n +$((KEEP_OLD + 2)) | xargs -r rm -rf
    ls -1 "$LOGS"/*.log 2>/dev/null | sort -r | tail -n +21 | while read -r path; do rm -f "$path" "$path.result"; done
}

copy_data() {
    # Copies one of the desk's data files ($1, a name in the desk's folder) to $2. A database (library.db) can be in the
    # middle of a write, so it goes through SQLite's own backup, which reads it whole and consistent. If that can't
    # be done (not a database, damaged), the file is copied as it is, as the others are.
    local from="$DESK_HOME/$1"
    [ -f "$from" ] || return 0
    if [ "${1##*.}" = "db" ] && python3 - "$from" "$2" <<'PY' 2>/dev/null; then
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True, timeout=10)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
PY
        return 0
    fi
    rm -f "$2"
    cp -p "$from" "$2"
}

snapshot_data() {
    # A copy of his data as it was before the switch, in case a bad version damages it. Nothing restores it by itself.
    local to="$SNAPSHOTS/$1" name
    mkdir -p "$to" && chmod 700 "$to"
    for name in $DATA_FILES; do
        copy_data "$name" "$to/$name"
    done
    return 0
}

# --- Commands ------------------------------------------------------------------------------------------------------

not_deployed() {
    say "NOT DEPLOYED: $*"
    say "The live desk is as it was."
    history_line "not deployed: $*"
    exit 1
}

refused_after_stop() {
    # A room push refused after it stopped the desk ($running, the caller's): start the desk again and see it answer
    # before saying it's as it was. If it doesn't answer, that needs someone, as after a failed push.
    if [ "$running" = 1 ]; then
        desk_start || true
        if ! check_desk; then
            say "NOT DEPLOYED: $*"
            say "THE DESK DOESN'T ANSWER after starting it again. It needs someone now."
            history_line "not deployed: $*; and the desk doesn't answer after starting it again"
            exit 3
        fi
    fi
    not_deployed "$*"
}

cmd_deploy() {
    local tar="$1" commit short stamp name dir free running=0 old="" before="" was_flat=0 out=""
    commit="$(echo "$2" | tr -cd 'a-zA-Z0-9')"
    short="${commit:0:7}"
    name="$(date +%Y%m%d-%H%M%S)-$short"
    dir="$VERSIONS/$name"
    say "Deploying $short."
    if [ -d "$FLAT_ASIDE" ]; then
        say "An earlier move from the old folder was cut short."
        undo_cutover
    fi
    mkdir -p "$VERSIONS" "$SNAPSHOTS" || not_deployed "couldn't make the versions folder"
    rm -rf "$VERSIONS"/*.incoming
    prune
    free="$(df -Pm "$DESK_HOME" | awk 'NR==2 {print $4}')"
    [ "$free" -ge "$MIN_FREE_MB" ] || not_deployed "only $free MB free on the Pi, $MIN_FREE_MB needed"

    say "Unpacking beside the old version..."
    mkdir -p "$dir.incoming" || not_deployed "couldn't make the version's folder"
    local excludes=() item
    for item in $PROTECTED; do excludes+=("--exclude=./$item"); done
    if ! tar -xf "$tar" -C "$dir.incoming" "${excludes[@]}"; then
        rm -rf "$dir.incoming"
        not_deployed "the code didn't unpack (bad or partial copy)"
    fi
    if [ ! -f "$dir.incoming/lightdesk/__main__.py" ] || [ ! -f "$dir.incoming/requirements.txt" ] ||
       [ ! -d "$dir.incoming/web" ]; then
        rm -rf "$dir.incoming"
        not_deployed "the unpacked code is missing parts of the desk"
    fi
    if ! fits_unit "$dir.incoming"; then
        rm -rf "$dir.incoming"
        not_deployed "this code is from before the watchdog, and the installed service would keep restarting it"
    fi
    # The code says which commit it is; it must be the one asked for (pi-deploy.ps1 sends the whole commit; at least 7
    # characters, or nearly any commit would match), and then DEPLOYED records the whole commit from the code itself.
    stamp="$(code_commit "$dir.incoming")"
    if [ -n "$stamp" ]; then
        case "$stamp" in
            "$commit"*) [ "${#commit}" -ge 7 ] && commit="$stamp" ;;   # (the whole of it always matches)
        esac
        if [ "$commit" != "$stamp" ]; then
            rm -rf "$dir.incoming"
            not_deployed "this code says it is ${stamp:0:7}, not ${short:-(no commit given)}"
        fi
    fi
    echo "$commit" > "$dir.incoming/DEPLOYED"
    mv -T "$dir.incoming" "$dir" || not_deployed "couldn't put the version in place"

    venv_moved_out || not_deployed "couldn't move the Python packages"
    if ! prepare_venv "$name"; then
        touch "$dir/FAILED"
        not_deployed "the Python packages for it wouldn't install"
    fi
    if ! rehearse "$name"; then
        touch "$dir/FAILED"
        not_deployed "the new version failed its rehearsal"
    fi

    if is_flat; then
        was_flat=1
        say "First deploy with this layout: keeping the code running now as a version to switch back to."
        old="$(copy_flat_to_version "$name")" || not_deployed "couldn't copy the running code to a version"
        say "  kept as $old"
    else
        old="$(version_of "$CURRENT")"
        before="$(version_of "$PREVIOUS")"
    fi
    snapshot_data "$name"

    desk_ctl active && running=1
    if [ "$running" = 1 ]; then
        busy="$(desk_busy)" && not_deployed "the desk is busy: $busy Run it again when the desk is idle."
        say "Switching: stopping the desk..."
        desk_stop || {
            desk_ctl active || desk_start
            not_deployed "the desk wouldn't stop"
        }
    fi
    if [ "$was_flat" = 1 ]; then
        say "Moving the old folder's code aside and linking..."
        if ! cutover "$old" "$name"; then
            undo_cutover
            [ "$running" = 1 ] && desk_start
            not_deployed "the move from the old folder didn't complete; it was put back"
        fi
    fi
    point_at "$CURRENT" "$name" || out="couldn't switch"
    if [ -z "$out" ]; then
        link_entries "$name"
        [ -n "$old" ] && point_at "$PREVIOUS" "$old"
    fi

    if [ "$running" = 0 ]; then
        [ -z "$out" ] || not_deployed "$out"
        rm -rf "$FLAT_ASIDE"
        say "DONE. Code updated to $short (the Pi's desk isn't running, so nothing was started)."
        history_line "deployed $name (desk not running)"
        prune
        return 0
    fi

    say "Starting the desk on the new version..."
    if [ -z "$out" ]; then desk_start || out="the service wouldn't start"; fi
    if [ -z "$out" ] && desk_runs "$dir" && ! data_inside "$dir"; then
        rm -rf "$FLAT_ASIDE"
        say "DONE. The desk is running $short and answering."
        history_line "deployed $name"
        say "Tidying up..."
        prune
        return 0
    fi

    # --- It failed: back to the old version. ---
    say "THE NEW VERSION DID NOT WORK. Switching back by itself."
    say "What the desk printed:"
    desk_ctl log 2>&1 | sed 's/^/    /'
    touch "$dir/FAILED"
    if [ -z "$old" ]; then
        history_line "deploy of $name FAILED, nothing to switch back to"
        say "THERE IS NO OLD VERSION TO SWITCH BACK TO. The desk needs someone now."
        exit 3
    fi
    desk_stop
    point_at "$CURRENT" "$old"
    link_entries "$old"
    if [ -n "$before" ]; then point_at "$PREVIOUS" "$before"; else rm -f "$PREVIOUS"; fi
    desk_start
    if desk_runs "$VERSIONS/$old"; then
        rm -rf "$FLAT_ASIDE"
        say "SWITCHED BACK. The desk is on the old version ($old) and answering. His data wasn't touched."
        say "$short is NOT live. Its folder is kept until the next deploy for a look: $dir"
        history_line "deploy of $name FAILED, switched back to $old"
        exit 2
    fi
    if [ "$was_flat" = 1 ]; then
        say "The old version didn't answer from its new place either."
        desk_stop
        undo_cutover
        desk_start
        if check_desk; then
            say "SWITCHED BACK to the old folder, exactly as it was before this deploy, and the desk answers."
            say "The new layout is NOT in place."
            history_line "deploy of $name FAILED, cut-over undone, old folder restored"
            exit 2
        fi
    fi
    say "THE SWITCH BACK FAILED TOO. The desk isn't answering and needs someone now."
    say "His data is still safe in $DESK_HOME. The kept versions are in $VERSIONS."
    history_line "deploy of $name FAILED and the switch back FAILED"
    exit 3
}

cmd_back() {
    local target="${1:-}" from before running=0
    from="$(version_of "$CURRENT")"
    if [ -z "$from" ]; then
        say "NOT SWITCHED: this Pi isn't on the versions layout yet, so there's nothing to switch back to."
        exit 1
    fi
    [ -n "$target" ] || target="$(version_of "$PREVIOUS")"
    if [ -z "$target" ] || [ ! -d "$VERSIONS/$target" ]; then
        say "NOT SWITCHED: there's no such version to go to (${target:-none kept}). See: list"
        exit 1
    fi
    if [ "$target" = "$from" ]; then
        say "NOT SWITCHED: $target is already live."
        exit 1
    fi
    if ! fits_unit "$VERSIONS/$target"; then
        say "NOT SWITCHED: $target is from before the watchdog, and the installed service would keep restarting it. Put the old service file back first (needs sudo)."
        exit 1
    fi
    before="$(version_of "$PREVIOUS")"
    say "Switching from $from to $target."
    desk_ctl active && running=1
    if [ "$running" = 1 ]; then
        if busy="$(desk_busy --may-be-down)"; then
            say "NOT SWITCHED: the desk is busy: $busy Run it again when the desk is idle."; exit 1
        fi
        desk_stop || { say "NOT SWITCHED: the desk wouldn't stop."; desk_ctl active || desk_start; exit 1; }
    fi
    point_at "$CURRENT" "$target"
    link_entries "$target"
    point_at "$PREVIOUS" "$from"
    if [ "$running" = 0 ]; then
        say "DONE. $target is in place (the desk isn't running, so nothing was started)."
        history_line "switched by hand to $target (desk not running)"
        return 0
    fi
    desk_start
    if desk_runs "$VERSIONS/$target"; then
        say "DONE. The desk is running $target and answering."
        history_line "switched by hand from $from to $target"
        return 0
    fi
    say "$target DID NOT WORK. Going back to $from, as it was."
    desk_ctl log 2>&1 | sed 's/^/    /'
    desk_stop
    point_at "$CURRENT" "$from"
    link_entries "$from"
    if [ -n "$before" ]; then point_at "$PREVIOUS" "$before"; else rm -f "$PREVIOUS"; fi
    desk_start
    if desk_runs "$VERSIONS/$from"; then
        say "SWITCHED BACK. The desk is on $from and answering."
        history_line "switch by hand to $target FAILED, back on $from"
        exit 2
    fi
    say "THE SWITCH BACK FAILED TOO. The desk isn't answering and needs someone now."
    history_line "switch by hand to $target FAILED and going back to $from FAILED"
    exit 3
}

cmd_list() {
    local live before path name mark
    live="$(version_of "$CURRENT")"
    before="$(version_of "$PREVIOUS")"
    if [ -z "$live" ]; then
        echo "This Pi isn't on the versions layout yet (running $(cat "$DESK_HOME/DEPLOYED" 2>/dev/null))."
        return 0
    fi
    for path in $(ls -1d "$VERSIONS"/*/ 2>/dev/null | sort -r); do
        name="$(basename "$path")"
        mark=""
        [ "$name" = "$live" ] && mark=" <- LIVE"
        [ "$name" = "$before" ] && mark=" <- a switch back goes here"
        [ -e "$path/FAILED" ] && mark="$mark (failed)"
        echo "$name$mark"
    done
    if [ -f "$HISTORY" ]; then
        echo
        echo "Last changes:"
        tail -n 8 "$HISTORY"
    fi
}

live_hash() {
    # The sha256 of one of the desk's files, or "none" if it has no such file.
    if [ -e "$1" ]; then sha256sum "$1" | cut -c1-64; else echo none; fi
}

cmd_config() {
    # Puts a new room.json, lights.json or house.json ($1, the name; $2, the new copy) in place of the desk's own, then
    # restarts the desk so it reads it (pi-config.ps1 -Push runs this). Only if the desk's file is still the one the
    # laptop last pulled ($3, its sha256, or "none" if the desk had none): otherwise something on the Pi (the room
    # editor) saved a change since, and it would be lost. A copy of the old file is kept first (if there was one). If the desk doesn't answer with the new file, the old one
    # goes back and the desk is started again.
    local name="$1" new="$2" expected="$3" live="$DESK_HOME/$1" now_hash keep stamp running
    case "$name" in room.json|lights.json|house.json) ;; *) not_deployed "$name is not room.json, lights.json or house.json" ;; esac
    [ -f "$new" ] || not_deployed "no new copy at $new"
    python3 - "$new" "$name" <<'PY' || not_deployed "the new $name isn't a valid file for the desk"
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assert isinstance(data, dict)
if sys.argv[2] == "lights.json":
    assert isinstance(data.get("lights"), list) and all("id" in lc and "driver" in lc for lc in data["lights"])
PY
    now_hash="$(live_hash "$live")"
    if [ "$now_hash" = "$(sha256sum "$new" | cut -c1-64)" ]; then
        say "The desk's $name is already this one. Nothing to do."
        exit 0
    fi
    [ "$now_hash" = "$expected" ] || not_deployed "the desk's $name has changed since the last pull (something on the Pi saved it). Pull it first (pi-config.ps1 -Pull), make the change on top, and push that."
    # Stop the desk before the swap, then look again: while it runs, the room editor can save, and a desk stopping can
    # write its old room back, either of which would undo the new file or be lost under it (review, 30 Nov 2026).
    running=0
    if desk_ctl active; then
        running=1
        busy="$(desk_busy)" && not_deployed "the desk is busy, so $name wasn't changed: $busy Run it again when the desk is idle."
        desk_stop || not_deployed "the desk wouldn't stop, so $name wasn't changed"
        say "Stopped the desk."
    fi
    now_hash="$(live_hash "$live")"
    if [ "$now_hash" != "$expected" ]; then
        refused_after_stop "the desk's $name changed while it was stopping (it saved its own). Pull it first (pi-config.ps1 -Pull), make the change on top, and push that."
    fi
    stamp="$(date +%Y%m%d-%H%M%S)"
    keep="$CONFIG_SNAPSHOTS/$stamp-$name"     # its own folder: deploys' snapshots are what a switch back needs
    if ! { mkdir -p "$keep" && chmod 700 "$CONFIG_SNAPSHOTS" "$keep" && { [ "$now_hash" = none ] || cp -p "$live" "$keep/$name"; }; }; then
        refused_after_stop "couldn't keep a copy of the old $name"
    fi
    if ! { cp "$new" "$live.new" && mv -f "$live.new" "$live"; }; then
        rm -f "$live.new"
        refused_after_stop "couldn't write the new $name"
    fi
    ls -1d "$CONFIG_SNAPSHOTS"/*/ 2>/dev/null | sort -r | tail -n +$((CONFIG_KEEP + 1)) | xargs -r rm -rf
    if [ "$now_hash" = none ]; then say "New $name in place (the desk had none before)."; else say "New $name in place (the old one is kept in $keep)."; fi
    if [ "$running" = 0 ]; then
        history_line "config: new $name, desk not running (the old one in $keep)"
        say "The desk isn't running: it reads the new $name when it starts."
        exit 0
    fi
    desk_start || true
    say "Started the desk so it reads it."
    if check_desk; then
        history_line "config: new $name (the old one in $keep)"
        say "Done: the desk runs with the new $name."
        exit 0
    fi
    say "The desk didn't answer with the new $name: putting the old one back."
    desk_stop || true          # (desk_stop, so should this script die now, the desk is still started again)
    # (no old copy kept: the desk had none, so going back means taking the new one away)
    if ! { if [ -e "$keep/$name" ]; then cp -p "$keep/$name" "$live.new" && mv -f "$live.new" "$live"; else rm -f "$live"; fi; }; then
        rm -f "$live.new"
        desk_start || true
        history_line "config: new $name failed, and the old one couldn't be put back (it's in $keep)"
        say "COULDN'T PUT THE OLD $name BACK: the desk has the new one, which it didn't answer with. The old one is in $keep."
        say "It needs someone now."
        exit 3
    fi
    desk_start || true
    if check_desk; then
        history_line "config: new $name failed, the old one is back"
        say "The old $name is back and the desk answers."
        exit 2
    fi
    history_line "config: new $name failed, and the desk doesn't answer with the old one either"
    say "THE DESK DOESN'T ANSWER with the old $name either. It needs someone now."
    exit 3
}

cmd_follow() {
    # Runs the command in its own session, on its own, and shows its progress. If the laptop or its connection goes,
    # only the showing stops: the command carries on, and still switches back if it must.
    local log result pid code
    mkdir -p "$LOGS"
    log="$LOGS/$(date +%Y%m%d-%H%M%S)-$1.log"
    result="$log.result"
    RESULT_FILE="$result" setsid nohup bash -c 'bash "$0" "$@"; echo $? > "$RESULT_FILE"' "$SELF" "$@" \
        > "$log" 2>&1 < /dev/null &
    pid=$!
    tail -n +1 -f --pid="$pid" "$log"
    code="$(cat "$result" 2>/dev/null)"
    exit "${code:-4}"
}

case "${1:-}" in
    deploy|back|config)
        action="$1"; shift
        mkdir -p "$DESK_HOME"
        exec 9>"$DESK_HOME/.release.lock"
        if ! flock -n 9; then
            say "Another deploy or switch is running on the Pi right now. Nothing done."
            exit 1
        fi
        if [ "$action" = deploy ]; then
            [ $# -eq 2 ] || { echo "Use: pi-release.sh deploy <tar file> <commit>"; exit 1; }
            cmd_deploy "$1" "$2"
        elif [ "$action" = config ]; then
            [ $# -eq 3 ] || { echo "Use: pi-release.sh config <room.json|lights.json|house.json> <new copy> <sha256 of the last pull, or none>"; exit 1; }
            cmd_config "$1" "$2" "$3"
        else
            cmd_back "${1:-}"
        fi
        ;;
    list)
        cmd_list
        ;;
    follow)
        shift
        cmd_follow "$@"
        ;;
    *)
        echo "Use: pi-release.sh deploy <tar file> <commit> | back [version] | config <file> <new copy> <sha256> | list | follow <any of those>"
        exit 1
        ;;
esac
