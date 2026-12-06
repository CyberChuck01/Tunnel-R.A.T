#!/usr/bin/env bash
# tr-lib.sh — shared helpers for Tunnel R.A.T. (uConsole edition)
# Sourced by the dashboard and the companion scripts. Keep POSIX-ish bash.

# tr_find_adapter: name of the wireless adapter to use for scans/attacks.
# Prefers an external USB adapter (wlx*/wlan1+) over the onboard CM4 card
# (wlan0), so putting one in monitor mode never drops the uConsole's own link.
tr_find_adapter() {
  local onboard="" ext=""
  local d
  for d in /sys/class/net/*; do
    [ -e "$d/wireless" ] || continue
    local n; n=$(basename "$d")
    case "$n" in
      wlx*|wlan[1-9]*) ext="$n"; break ;;
      wlan0|wlp*)      [ -z "$onboard" ] && onboard="$n" ;;
    esac
  done
  echo "${ext:-$onboard}"
}

# tr_target_subnet: CIDR of the primary LAN, e.g. 192.168.1.0/24.
# Used by host-scan buttons as the default scan range.
tr_target_subnet() {
  local cidr
  cidr=$(ip -o -f inet addr show 2>/dev/null \
          | awk '$2!="lo"{print $4}' \
          | grep -vE '^169\.254|^127\.' | head -n1)
  [ -z "$cidr" ] && { echo "192.168.1.0/24"; return; }
  # normalise host address to network address
  python3 - "$cidr" <<'PY' 2>/dev/null || echo "$cidr"
import ipaddress,sys
print(ipaddress.ip_network(sys.argv[1],strict=False))
PY
}

# tr_uplink_iface: the interface carrying the default route (internet uplink).
tr_uplink_iface() {
  ip route 2>/dev/null | awk '/^default/{print $5; exit}'
}
