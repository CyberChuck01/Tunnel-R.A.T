#!/usr/bin/env bash
# tunnel-rat-radio.sh — auto radio role switch for the uConsole (Tunnel R.A.T.)
#
# Single onboard radio (wlan0) + an optional USB Wi-Fi adapter, mirroring the
# NanoPi's two-radio behaviour:
#   • no adapter  -> wlan0 = Wi-Fi client (your uplink)
#   • adapter in  -> wlan0 = tunnel-rat AP, the adapter = uplink + scanning
# AP clients get internet NAT-shared through whatever carries the default route
# (the adapter), exactly like the NanoPi. Acts only on transitions, so it won't
# fight a manual AP toggle when no adapter is present.
set -u
AP_IFACE="${TR_AP_IFACE:-wlan0}"
AP_CON="${TR_AP_CON:-tunnel-rat-ap}"
CFG="/opt/tunnel-rat/config"
PREV_WIFI_FILE="$CFG/ap-prev-wifi.txt"
MODE_FILE="$CFG/radio-mode.txt"
mkdir -p "$CFG" 2>/dev/null
STATE=""   # "", "client", "ap"

_ssid(){ cat "$CFG/ap-ssid.txt" 2>/dev/null || echo "tunnel-rat"; }
_pass(){ local p; p=$(cat "$CFG/ap-pass.txt" 2>/dev/null); [ "${#p}" -ge 8 ] && echo "$p" || echo "tunnelrat"; }

find_adapter(){
  # a wireless interface that is NOT the onboard AP interface = the USB adapter
  local d n
  for d in /sys/class/net/*; do
    [ -e "$d/phy80211" ] || continue
    n=$(basename "$d")
    [ "$n" = "$AP_IFACE" ] && continue
    case "$n" in wlan*|wlx*) echo "$n"; return 0;; esac
  done
  return 1
}

_write_mode(){ echo "$1" > "$MODE_FILE" 2>/dev/null; }

go_ap(){
  local adapter="$1"
  logger -t tunnel-rat-radio "adapter $adapter present -> wlan0 becomes the tunnel-rat AP"
  # remember wlan0's current client connection so we can restore it later
  nmcli -t -f NAME,TYPE,DEVICE connection show --active 2>/dev/null \
    | awk -F: -v I="$AP_IFACE" -v A="$AP_CON" '$2 ~ /wireless/ && $3==I && $1!=A {print $1; exit}' \
    > "$PREV_WIFI_FILE" 2>/dev/null
  # make sure the adapter is free to be the uplink (NM autoconnects saved nets)
  nmcli device set "$adapter" managed yes 2>/dev/null
  nmcli device connect "$adapter" 2>/dev/null
  sleep 2
  # bring wlan0 up as the AP; method=shared NATs AP clients out the default route
  nmcli connection delete "$AP_CON" 2>/dev/null
  nmcli device wifi hotspot ifname "$AP_IFACE" con-name "$AP_CON" \
        ssid "$(_ssid)" password "$(_pass)" 2>/dev/null
  _write_mode "ap:$adapter"
  STATE="ap"
}

go_client(){
  logger -t tunnel-rat-radio "no adapter -> wlan0 returns to Wi-Fi client"
  nmcli connection down "$AP_CON" 2>/dev/null
  # only reconnect wlan0 if it isn't already a connected client (avoid a blip)
  if ! nmcli -t -f DEVICE,TYPE,STATE device 2>/dev/null | grep -q "^$AP_IFACE:wifi:connected"; then
    local prev; prev=$(cat "$PREV_WIFI_FILE" 2>/dev/null)
    if [ -n "$prev" ]; then nmcli connection up "$prev" 2>/dev/null
    else nmcli device connect "$AP_IFACE" 2>/dev/null; fi
  fi
  _write_mode "client"
  STATE="client"
}

trap 'logger -t tunnel-rat-radio "stopping"; exit 0' TERM INT
while true; do
  if adapter=$(find_adapter); then
    [ "$STATE" != "ap" ] && go_ap "$adapter"
  else
    [ "$STATE" != "client" ] && go_client
  fi
  sleep 4
done
