#!/usr/bin/env bash
# sightings-tracker.sh {scan|report|trackers|reset}  (Tunnel R.A.T. uConsole)
# Flags nearby surveillance gear (Flock/Axon/etc.) by OUI across Wi-Fi + BLE.
# OUIs come from /opt/tunnel-rat/config/surveillance_ouis.txt (one "AA:BB:CC name" per line).
set -u
TR="/opt/tunnel-rat"; CFG="$TR/config"; DB="$TR/captures/sightings.tsv"
OUIS="$CFG/surveillance_ouis.txt"
mkdir -p "$CFG" "$TR/captures" 2>/dev/null
[ -f "$DB" ] || printf 'ts\tsource\tmac\tname\tdetail\n' > "$DB"
source "$TR/tr-lib.sh" 2>/dev/null || true

_match(){ # mac -> name if OUI listed, else empty
  local p; p=$(echo "$1" | tr 'a-f' 'A-F' | cut -d: -f1-3)
  awk -v P="$p" 'BEGIN{IGNORECASE=1} toupper($1)==P{$1="";sub(/^ /,"");print;exit}' "$OUIS" 2>/dev/null
}

case "${1:-}" in
  scan)
    [ -f "$OUIS" ] || { echo "No OUI list at $OUIS"; exit 1; }
    echo "Scanning Wi-Fi + BLE for known surveillance OUIs…"; n=0
    # Wi-Fi (managed scan via nmcli, no monitor mode needed).
    # Terse nmcli escapes the colons in a BSSID as "\:" — unescape to a MAC,
    # then the rest of the line is the SSID.
    nmcli -t -f BSSID,SSID device wifi list 2>/dev/null | while IFS= read -r line; do
      mac=$(echo "$line" | sed -E 's/\\:/:/g' | cut -d: -f1-6)
      ssid=$(echo "$line" | sed -E 's/\\:/:/g' | cut -d: -f7-)
      [ -z "$mac" ] && continue
      nm=$(_match "$mac"); [ -z "$nm" ] && continue
      printf '%s\twifi\t%s\t%s\t%s\n' "$(date -Is)" "$mac" "$nm" "${ssid:-}" >> "$DB"; echo "  [WiFi] $mac $nm ($ssid)"; n=$((n+1))
    done
    # BLE (needs bluetooth up)
    if command -v bluetoothctl >/dev/null; then
      timeout 12 bluetoothctl --timeout 10 scan on >/dev/null 2>&1 || true
      while read -r mac nm2; do
        nm=$(_match "$mac"); [ -z "$nm" ] && continue
        printf '%s\tble\t%s\t%s\t%s\n' "$(date -Is)" "$mac" "$nm" "${nm2:-}" >> "$DB"; echo "  [BLE]  $mac $nm"; n=$((n+1))
      done < <(bluetoothctl devices 2>/dev/null | awk '{print $2" "$3}')
    fi
    echo "Scan complete — $n sighting(s) logged to $DB" ;;
  report)
    echo "Sightings (most recent first):"; tail -n +2 "$DB" | tail -40 | tac | awk -F'\t' '{printf "  %s  %-5s %-18s %s %s\n",$1,$2,$3,$4,$5}' ;;
  trackers)
    echo "Monitored surveillance OUIs:"; sed 's/^/  /' "$OUIS" 2>/dev/null || echo "  (list empty)" ;;
  reset)
    printf 'ts\tsource\tmac\tname\tdetail\n' > "$DB"; echo "Sightings log cleared." ;;
  *) echo "usage: sightings-tracker.sh {scan|report|trackers|reset}"; exit 2 ;;
esac
