#!/bin/sh
# Turns on automatic security updates for the Pi (Peter, 5 Nov 2026). Run once, on the Pi, as root.
# Security updates only, at 04:30, and the Pi never reboots by itself: a restart stays his or a deploy's to choose,
# as nothing should change in the room while the lights are on.
set -e
apt-get update -qq
apt-get install -y -qq unattended-upgrades

cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

cat > /etc/apt/apt.conf.d/52lightdesk-upgrades <<'EOF'
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
EOF

mkdir -p /etc/systemd/system/apt-daily-upgrade.timer.d
cat > /etc/systemd/system/apt-daily-upgrade.timer.d/lightdesk.conf <<'EOF'
[Timer]
OnCalendar=
OnCalendar=*-*-* 04:30
RandomizedDelaySec=0
EOF

systemctl daemon-reload
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer
unattended-upgrade --dry-run >/dev/null
echo "Automatic security updates are on: every night at 04:30, no automatic reboots."
