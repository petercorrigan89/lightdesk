#!/bin/bash
# Cable first, Wi-Fi as the backup (installed as /usr/local/bin/lightdesk-net-failover by net-failover-install.sh).
#
# Why: on 13 Nov the mesh node the Pi's cable runs to died while the rest of the mesh (and the Wi-Fi) was fine. The
# cable still showed a link, so the Pi kept sending everything down it (the cable's routes win: metric 100 against
# Wi-Fi's 600) and the whole room went dark until the cable was pulled. On 16 Nov the cable flapped instead: its
# address came and went, and each time it came back NetworkManager put it straight back in front, so the room kept
# hopping between a working Wi-Fi and a cable that dropped again seconds later.
#
# What it does: every 3 s it checks the cable: link up, an address, and the router answering through it.
#   - Moving to Wi-Fi: after 3 misses in a row (~10 s), or at once when the cable's link or address drops and comes
#     back (a flap), it demotes the cable's routes below the Wi-Fi's.
#   - Moving back: only after the cable has passed every check, without a single miss, for STEADY_S (3 minutes,
#     timed by the uptime). Any miss starts that wait again, and so does finding the cable back in front while this
#     script holds it back (a drop too quick to see, or NetworkManager reapplying it).
# Both links stay connected the whole time: it only changes which one is preferred (a live, non-saved change: a
# reboot starts back on the cable as normal, and a cable that works at boot is used straight away).
# While the cable is unplugged NetworkManager already uses the Wi-Fi; once the cable has worked, a replug counts as a
# flap, so the cable is used again once it has been steady for STEADY_S.

IF=${NET_IF:-eth0}
GOOD=100            # the cable's normal metric (NetworkManager's default for wired)
BAD=1000            # demoted: below the Wi-Fi (600)
EVERY=${NET_EVERY:-3}            # seconds between checks
FAILS_TO_SWITCH=3                # misses in a row before moving to Wi-Fi
STEADY_S=${NET_STEADY_S:-180}    # seconds of an unbroken good cable before moving back to it
# The router, for the moments no default route is up to ask: the house's own (its house.json, which the installer
# names; read once at the start, below).
HOUSE_JSON=${LIGHTDESK_HOUSE_JSON:-}
FALLBACK_GW=""

fails=0
steady_since=""     # uptime when the cable's current unbroken run of good checks began (empty: it's in trouble now)
flapped=0           # the link or address dropped, after the cable had worked, and the cable isn't held back yet
seen_working=0      # the router has answered through the cable at least once (so a slow first DHCP at boot is no flap)
chosen=""           # the metric this script last set (empty: none yet, NetworkManager's own)

# Seconds since boot: the Pi 3 has no clock of its own, so the wall clock jumps when it syncs after boot and could cut
# the wait short; uptime never jumps.
now() { cut -d. -f1 /proc/uptime; }

live_metric() {   # the cable's metric right now (empty when it has no route: no address yet)
    ip -4 route show default dev "$IF" | grep -oE 'metric [0-9]+' | awk '{print $2; exit}'
}

gateway() {
    local gw
    gw=$(ip -4 route show default | awk '{print $3; exit}')
    echo "${gw:-$FALLBACK_GW}"
}

carrier() { cat "/sys/class/net/$IF/carrier" 2>/dev/null; }

router_answers() { ping -I "$IF" -c 1 -W 1 -q "$(gateway)" >/dev/null 2>&1; }

prefer() {   # prefer <metric> <message>
    if nmcli device modify "$IF" ipv4.route-metric "$1" >/dev/null 2>&1; then
        logger -t lightdesk-net "$2"
        return 0
    fi
    return 1
}

check() {   # one check, from the live link, address and metric
    local metric t
    t=$(now)
    if [ "$(carrier)" != "1" ]; then
        # Unplugged (or the link dropped): the Wi-Fi carries everything already.
        fails=0; steady_since="" 
        [ "$seen_working" = 1 ] && flapped=1
        return
    fi
    metric=$(live_metric)
    if [ -z "$metric" ]; then
        # Link up but no address (DHCP lost or not back yet): nothing to demote, but it counts against the cable.
        fails=$((fails + 1)); steady_since="" 
        [ "$seen_working" = 1 ] && flapped=1
        return
    fi
    if [ "$chosen" = "$BAD" ] && [ "$metric" != "$BAD" ]; then
        # We held the cable back, but it's in front again: NetworkManager dropped and restored its address between
        # two checks, or reapplied it. A flap we didn't see: hold it back again and start the wait again.
        flapped=1
    fi
    if [ "$flapped" = 1 ] && [ "$metric" != "$BAD" ]; then
        # Held behind the Wi-Fi until it has been steady for STEADY_S. Tried again every check until nmcli manages it.
        steady_since=""
        if prefer "$BAD" "the cable dropped and came back: staying on Wi-Fi until it has been steady for $((STEADY_S / 60)) min"; then
            chosen=$BAD; metric=$BAD; flapped=0
        fi
    fi
    if router_answers; then
        fails=0; seen_working=1
        [ -z "$steady_since" ] && steady_since=$t
        if [ "$metric" = "$BAD" ] && [ "$flapped" = 0 ] && [ $((t - steady_since)) -ge "$STEADY_S" ]; then
            prefer "$GOOD" "the cable has been steady for $((STEADY_S / 60)) min: back on the cable" && chosen=$GOOD
        fi
    else
        fails=$((fails + 1)); steady_since=""
        if [ "$metric" != "$BAD" ] && [ "$fails" -ge "$FAILS_TO_SWITCH" ]; then
            prefer "$BAD" "router not answering through the cable: moved to Wi-Fi" && chosen=$BAD
        fi
    fi
}

# Sourced by the tests (NET_FAILOVER_NO_LOOP=1) to drive check() with stand-ins for the network.
if [ -z "$NET_FAILOVER_NO_LOOP" ]; then
    FALLBACK_GW=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["gateway"])' "$HOUSE_JSON" 2>/dev/null) ||
        logger -t lightdesk-net "No router address in ${HOUSE_JSON:-house.json (LIGHTDESK_HOUSE_JSON is not set)}: while no route is up, the cable can't be checked. Run net-failover-install.sh again once it's there."
    while sleep "$EVERY"; do check; done
fi
