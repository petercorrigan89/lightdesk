#!/bin/bash
# Trial of pi-release.sh with the REAL desk code, on the Pi, in a scratch folder, on a spare port, with no lights. It
# never touches ~/lightdesk (it only copies from it) or the desk's service. About 10 minutes on a Pi 3, at the lowest
# priority. test_safe_deploy.py is the everyday check; this is the proof before a cut-over.
#
#   bash pi_release_trial.sh <scratch folder> <old.tar> <new.tar>
#
# old.tar: `git archive --prefix=./` of what's live now (the code before safe deploys). new.tar: the same of this branch.
set -u
SCRATCH="$1"; OLD_TAR="$2"; NEW_TAR="$3"
LIVE="$HOME/lightdesk"
HOME_DIR="$SCRATCH/lightdesk"
case "$SCRATCH" in
    "$HOME"/safe-deploy-*) ;;
    *) echo "The scratch folder must be ~/safe-deploy-<something>"; exit 1 ;;
esac
export LD_HOME="$HOME_DIR" LD_PORT=18001 LD_REHEARSAL_PORT=18002 LD_CTL="$SCRATCH/ctl.sh" LD_CHECK_LIMIT=120 \
       LD_CHECK_STEADY=20 LD_REHEARSAL_LIMIT=120
RELEASE="$(dirname "$(readlink -f "$0")")/../scripts/pi/pi-release.sh"
failures=0

check() {   # check <what it should show> <command...>
    local what="$1"; shift
    if "$@" >/dev/null 2>&1; then echo "  PASS: $what"; else echo "  FAIL: $what"; failures=$((failures + 1)); fi
}
answers() { curl -s -m 4 http://127.0.0.1:18001/api/power | grep -Eq '"on": ?(true|false)'; }
same_data() { cmp -s "$HOME_DIR/$1" "$SCRATCH/before/$1"; }
live_version() { basename "$(readlink "$HOME_DIR/current")"; }
released() {   # released <expected exit code> <arguments>
    local want="$1" got; shift
    echo; echo "=== pi-release.sh $* (should end with exit code $want)"
    nice -n 15 bash "$RELEASE" "$@" 2>&1 | sed 's/^/    /'
    got="${PIPESTATUS[0]}"
    check "exit code $want (got $got)" [ "$got" = "$want" ]
}
data_checks() {
    for f in habits.json palettes.json looks.json votes.json; do
        [ -f "$SCRATCH/before/$f" ] && check "$f is unchanged, and a real file" sh -c "cmp -s '$HOME_DIR/$f' '$SCRATCH/before/$f' && [ ! -L '$HOME_DIR/$f' ]"
    done
    check "state.json is a real file in the desk's folder, kept up to date" sh -c "[ -f '$HOME_DIR/state.json' ] && [ ! -L '$HOME_DIR/state.json' ]"
    check "the secret stand-in is untouched" sh -c "[ ! -L '$HOME_DIR/secrets' ] && [ \"\$(cat '$HOME_DIR/secrets/stand-in')\" = kept ]"
    check "logs are outside the versions" sh -c "[ ! -L '$HOME_DIR/logs' ] && [ -f '$HOME_DIR/logs/lightdesk.log' ]"
    check "no data in any version folder" sh -c "! ls '$HOME_DIR'/versions/*/state.json '$HOME_DIR'/versions/*/lights.json '$HOME_DIR'/versions/*/logs '$HOME_DIR'/versions/*/secrets 2>/dev/null | grep -q ."
    check "the desk answers" answers
}

# --- The service's stand-in: runs the real desk, this computer only, spare port, no sound -----------------------------
cat > "$LD_CTL" <<'EOF'
#!/bin/bash
PIDS="$LD_HOME/.trial-pid"
case "$1" in
    active) [ -f "$PIDS" ] && kill -0 "$(cat "$PIDS")" 2>/dev/null ;;
    stop)   if [ -f "$PIDS" ]; then
                p="$(cat "$PIDS")"; kill "$p" 2>/dev/null
                for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$p" 2>/dev/null || break; sleep 1; done
                rm -f "$PIDS"
            fi ;;
    start)  cd "$LD_HOME"
            LIGHTDESK_PORT="$LD_PORT" LIGHTDESK_HOST=127.0.0.1 LIGHTDESK_LINE_INPUT=no-such-input \
                PULSE_SERVER=unix:/nonexistent PYTHONUNBUFFERED=1 \
                nice -n 19 setsid nohup .venv/bin/python -m lightdesk --service > .trial-out 2>&1 < /dev/null &
            echo $! > "$PIDS" ;;
    pid)    cat "$PIDS" 2>/dev/null ;;
    log)    tail -n 15 "$LD_HOME/.trial-out" 2>/dev/null ;;
esac
EOF
chmod +x "$LD_CTL"

# --- A pretend ~/lightdesk as it is now: old code in one folder, a copy of his data, a copy of the packages -----------
echo "=== Building the scratch folder (old code, a copy of his data, a copy of the packages)"
mkdir -p "$HOME_DIR/secrets" "$HOME_DIR/logs" "$SCRATCH/before"
tar -xf "$OLD_TAR" -C "$HOME_DIR"
# The old code knows only port 8000, where the live desk is. For this trial only, it takes the spare port.
sed -i 's/^PORT = 8000/import os; PORT = int(os.environ["LIGHTDESK_PORT"])/; s/host="0.0.0.0"/host="127.0.0.1"/' \
    "$HOME_DIR/lightdesk/__main__.py"
for f in state.json habits.json looks.json room.json palettes.json votes.json; do
    [ -f "$LIVE/$f" ] && cp -p "$LIVE/$f" "$HOME_DIR/$f"
done
rm -f "$HOME_DIR/push_tokens.json" "$HOME_DIR/addresses.json"
echo '{"lights": [], "tv": "no-such-tv"}' > "$HOME_DIR/lights.json"
echo kept > "$HOME_DIR/secrets/stand-in"
echo oldcommit > "$HOME_DIR/DEPLOYED"
time ionice -c 3 nice -n 19 cp -a "$(readlink -f "$LIVE/.venv")" "$HOME_DIR/.venv"
cp -p "$HOME_DIR"/*.json "$SCRATCH/before/"

# The new code says which commit it is (git archive writes it in); every deploy here passes the commit its code says.
NEW_SHA="$(tar -xOf "$NEW_TAR" ./lightdesk/commit.txt 2>/dev/null | tr -cd '0-9a-f')"
[ "${#NEW_SHA}" = 40 ] || { echo "new.tar has no commit stamp: make it with git archive from a commit"; exit 1; }
# Versions made here from the new code get made-up commits of their own, so their folders can be told apart.
SYNTAX_SHA=5555555555555555555555555555555555555555
LIVE_SHA=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
REQS_SHA=eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee

# Versions that must fail, from the new code.
for kind in syntax live; do
    mkdir "$SCRATCH/$kind"; tar -xf "$NEW_TAR" -C "$SCRATCH/$kind"
done
echo "$SYNTAX_SHA" > "$SCRATCH/syntax/lightdesk/commit.txt"
echo "$LIVE_SHA" > "$SCRATCH/live/lightdesk/commit.txt"
echo 'def oops(:' >> "$SCRATCH/syntax/lightdesk/desk.py"
# Starts in the rehearsal, fails as the live desk: the case only the check after switching can catch.
printf 'import os\nif "LIGHTDESK_HOST" in os.environ and os.environ.get("LIGHTDESK_LINE_INPUT") == "no-such-input" and os.environ.get("LIGHTDESK_PORT") == "18001":\n    raise SystemExit("broken on purpose, only when live")\n' \
    | cat - "$SCRATCH/live/lightdesk/server.py" > "$SCRATCH/live/server.py.new" && mv "$SCRATCH/live/server.py.new" "$SCRATCH/live/lightdesk/server.py"
tar -cf "$SCRATCH/syntax.tar" -C "$SCRATCH/syntax" . && tar -cf "$SCRATCH/live.tar" -C "$SCRATCH/live" .
rm -rf "$SCRATCH/syntax" "$SCRATCH/live"
# A version whose requirements.txt differs (a comment, so pip has nothing to fetch): the second-packages path, for real.
mkdir "$SCRATCH/reqs"; tar -xf "$NEW_TAR" -C "$SCRATCH/reqs"; echo '# changed' >> "$SCRATCH/reqs/requirements.txt"
echo "$REQS_SHA" > "$SCRATCH/reqs/lightdesk/commit.txt"
tar -cf "$SCRATCH/reqs.tar" -C "$SCRATCH/reqs" . && rm -rf "$SCRATCH/reqs"

echo; echo "=== Starting the old code the old way, as the Pi runs it today"
"$LD_CTL" start
for _ in $(seq 60); do answers && break; sleep 2; done
check "the old desk answers from the old folder" answers
sleep 5

released 1 deploy "$NEW_TAR" 0123456
check "code that says it is another commit isn't deployed" [ ! -L "$HOME_DIR/current" ]
released 0 deploy "$NEW_TAR" "$NEW_SHA"
check "the desk's folder is on the new layout" [ -L "$HOME_DIR/current" ]
check "~/lightdesk/scripts/pi/ reaches the live version" [ -f "$HOME_DIR/scripts/pi/pi-release.sh" ]
check "DEPLOYED says the new commit, in full" grep -qx "$NEW_SHA" "$HOME_DIR/DEPLOYED"
check "the live desk says it runs the new commit" sh -c "curl -s -m 4 http://127.0.0.1:18001/api/version | grep -q $NEW_SHA"
check "only one set of packages" [ "$(ls "$HOME_DIR/venvs" | wc -l)" = 1 ]
check "it is the service's python path that's alive" test -x "$HOME_DIR/.venv/bin/python"
data_checks
good="$(live_version)"
sleep 1

released 1 deploy "$SCRATCH/syntax.tar" "$SYNTAX_SHA"
check "a syntax error didn't change what's live" [ "$(live_version)" = "$good" ]
data_checks
sleep 1

released 2 deploy "$SCRATCH/live.tar" "$LIVE_SHA"
check "the desk is back on the good version" [ "$(live_version)" = "$good" ]
check "the broken version is marked" sh -c "ls '$HOME_DIR'/versions/*-${LIVE_SHA:0:7}/FAILED"
data_checks
sleep 1

released 0 back
check "switched by hand to the old code, kept at the cut-over" sh -c "readlink '$HOME_DIR/current' | grep -q was-live"
check "the old code wrote nothing inside its version" sh -c "! ls '$HOME_DIR'/current/state.json 2>/dev/null"
data_checks
released 0 back "$good"
check "and forward again" [ "$(live_version)" = "$good" ]
data_checks
sleep 1

released 0 deploy "$SCRATCH/reqs.tar" "$REQS_SHA"
check "new requirements made a second set of packages" [ "$(ls "$HOME_DIR/venvs" | wc -l)" = 2 ]
check "the failed version was cleared" sh -c "! ls -d '$HOME_DIR'/versions/*-${LIVE_SHA:0:7} 2>/dev/null"
data_checks
released 0 list

echo; echo "=== Space used"
du -sh "$HOME_DIR/versions" "$HOME_DIR/venvs"/* "$HOME_DIR/data-before-deploy"
echo; echo "=== What the real desk printed, last start (no lights, lamps' board or TV; the listener fails, as it has no sound on purpose)"
cut -c1-140 "$HOME_DIR/.trial-out"
"$LD_CTL" stop
echo
if [ "$failures" = 0 ]; then echo "TRIAL PASSED"; else echo "TRIAL FAILED: $failures checks"; exit 1; fi
