#!/bin/bash
# Installs the cable-first, Wi-Fi-backup switch (net-failover.sh) as a service that starts at boot.
# Run on the Pi as:  sudo bash ~/lightdesk/scripts/pi/net-failover-install.sh
# Safe to run again to update it: the restart keeps whichever link is preferred right now until the next check.
set -e
if [ "$(id -u)" != 0 ]; then echo "Run it with sudo:  sudo bash $0"; exit 1; fi
HERE="$(cd "$(dirname "$0")" && pwd)"
# The house's own facts (the router's address): the desk folder's house.json, two levels up from here.
HOUSE_JSON="$(cd "$HERE/../.." && pwd)/house.json"
[ -f "$HOUSE_JSON" ] || { echo "There's no $HOUSE_JSON: put it on the Pi first (pi-config.ps1 -Push house.json)."; exit 1; }

install -m 755 "$HERE/net-failover.sh" /usr/local/bin/lightdesk-net-failover
cat > /etc/systemd/system/lightdesk-net.service <<EOF
# Cable first, Wi-Fi as the backup: see ~/lightdesk/scripts/pi/net-failover.sh. Log: journalctl -t lightdesk-net
[Unit]
Description=Lighting desk: cable first, Wi-Fi backup
After=NetworkManager.service
Wants=NetworkManager.service

[Service]
Environment=LIGHTDESK_HOUSE_JSON=$HOUSE_JSON
ExecStart=/usr/local/bin/lightdesk-net-failover
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable lightdesk-net.service
systemctl restart lightdesk-net.service   # a re-install picks up the new script (it only changes which link is preferred)
systemctl is-active lightdesk-net.service && echo "Done: cable first, Wi-Fi backup is running."
