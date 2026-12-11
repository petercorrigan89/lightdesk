#!/bin/sh
# Runs a command with no way out of the computer: only its own "localhost" exists. So a test can't reach
# a real light, the Pi or the internet even by accident, and one that tries fails instead of passing quietly.
# (sudo clears the environment: TZ and TIER_TIMES, the per-class timer in tests/tiers.py, are passed on by hand.)
set -eu
exec sudo unshare --net -- sh -c '
    ip link set lo up
    cd "$1"; user=$2; zone=$3; times=$4; shift 4
    exec sudo -u "$user" env TZ="$zone" TIER_TIMES="$times" PYTHONUNBUFFERED=1 "$@"
' sh "$PWD" "$(id -un)" "${TZ:-UTC}" "${TIER_TIMES:-}" "$@"
