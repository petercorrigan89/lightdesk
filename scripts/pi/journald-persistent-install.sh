#!/bin/bash
# Keeps the journal across restarts (journald-persistent.conf: at most 50 MB on the card, a month at most).
# Run on the Pi as:  sudo bash ~/lightdesk/scripts/pi/journald-persistent-install.sh
# Named 90-... so it comes after Raspberry Pi OS's own 40-rpi-volatile-storage.conf (memory only), and wins.
# Safe to run again. It restarts only the journal service: the desk and the lights carry on.
set -e
if [ "$(id -u)" != 0 ]; then echo "Run it with sudo:  sudo bash $0"; exit 1; fi
HERE="$(cd "$(dirname "$0")" && pwd)"

install -d -m 755 /etc/systemd/journald.conf.d
install -m 644 "$HERE/journald-persistent.conf" /etc/systemd/journald.conf.d/90-lightdesk.conf
# The folder that makes it persistent (systemd's own way to set its owner and rights).
mkdir -p /var/log/journal
systemd-tmpfiles --create --prefix /var/log/journal
systemctl restart systemd-journald
journalctl --flush
journalctl --disk-usage
echo "Done: the journal now keeps earlier boots (journalctl --list-boots), at most 50 MB."
