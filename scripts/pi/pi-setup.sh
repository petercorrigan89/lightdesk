#!/bin/bash
# One-time setup of the Raspberry Pi for the lighting desk: the parts that need the Pi's admin password.
# Run on the Pi as:  sudo bash ~/lightdesk/scripts/pi/pi-setup.sh
# Safe to run again. It installs the desk's service but does NOT start or enable it: on a new Pi that's done by hand,
# once the code and the desk's files are on it (sudo systemctl enable --now lightdesk). On a Pi already running the
# desk it leaves the running desk as it is. The code itself gets here with pi-deploy.ps1 (docs/reference/safe-deploys.md).
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run it with sudo:  sudo bash $0"
    exit 1
fi
DESK_USER=peter
DESK_DIR=/home/$DESK_USER/lightdesk

echo "== Sound: PipeWire with its PulseAudio part (the sound library hears the line input through it)"
apt-get update -q
apt-get install -y -q pipewire pipewire-pulse wireplumber libpulse0

echo "== Tailscale (remote access), from Tailscale's own package store"
if ! command -v tailscale >/dev/null; then
    curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg \
        -o /usr/share/keyrings/tailscale-archive-keyring.gpg
    curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.tailscale-keyring.list \
        -o /etc/apt/sources.list.d/tailscale.list
    apt-get update -q
    apt-get install -y -q tailscale
fi
systemctl enable --now tailscaled
# Lets peter sign in and share the desk over Tailscale without sudo (no account details are stored here).
tailscale set --operator="$DESK_USER" || echo "(operator is set at sign-in instead)"

echo "== Peter's session (and PipeWire with it) runs from boot, without anyone logging in"
loginctl enable-linger "$DESK_USER"

echo "== The lamps' USB board: serial ports belong to the dialout group"
usermod -aG dialout,audio "$DESK_USER"

echo "== Wi-Fi power saving off (it delays packets by up to 100 ms or more: the light bar would stutter)"
mkdir -p /etc/NetworkManager/conf.d
cat > /etc/NetworkManager/conf.d/lightdesk-wifi-powersave.conf <<'EOF'
# Lighting desk: keep the Wi-Fi awake (2 = power saving off), so the 40 fps light bar arrives evenly.
[connection]
wifi.powersave = 2
EOF
systemctl reload NetworkManager || true

# A fresh Pi only, before any desk runs. On a running Pi a changed service file goes in with
# lightdesk-service-install.sh, which checks the live code can run under it first (docs/reference/pi-onto-main.md).
echo "== The desk's service (installed, not started)"
install -m 644 "$DESK_DIR/scripts/pi/lightdesk.service" /etc/systemd/system/lightdesk.service
systemctl daemon-reload

echo "== Starting, stopping and restarting the desk without the password (only those, only for the desk)"
cat > /etc/sudoers.d/lightdesk <<EOF
# Lighting desk: $DESK_USER may start, stop, restart, enable and disable the desk's service without a password.
$DESK_USER ALL=(root) NOPASSWD: /usr/bin/systemctl start lightdesk, /usr/bin/systemctl stop lightdesk, \\
    /usr/bin/systemctl restart lightdesk, /usr/bin/systemctl enable lightdesk, /usr/bin/systemctl disable lightdesk, \\
    /usr/bin/systemctl enable --now lightdesk, /usr/bin/systemctl disable --now lightdesk
EOF
chmod 440 /etc/sudoers.d/lightdesk
visudo -cf /etc/sudoers.d/lightdesk

echo "== Cable first, Wi-Fi backup (a dead mesh node on the cable moves the desk to Wi-Fi in ~10 s)"
bash "$DESK_DIR/scripts/pi/net-failover-install.sh"

echo
echo "All done. The desk is installed but not running (on a new Pi: sudo systemctl enable --now lightdesk)."
