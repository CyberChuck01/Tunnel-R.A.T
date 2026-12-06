#!/usr/bin/env bash
# wardrive-logger.sh {start|stop|status}  (Tunnel R.A.T. uConsole)
# Logs Wi-Fi APs (with GPS if a dongle/gpsd is present) to a timestamped
# capture using kismet if available, else airodump-ng.
set -u
OUT="$HOME/tunnel-rat-build/captures"; mkdir -p "$OUT" 2>/dev/null
PIDF="/tmp/tr_wardrive.pid"
source /opt/tunnel-rat/tr-lib.sh 2>/dev/null || true
IFACE="$(tr_find_adapter 2>/dev/null)"; IFACE="${IFACE:-wlan0}"
case "${1:-}" in
  start)
    if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then echo "Already running (pid $(cat "$PIDF"))"; exit 0; fi
    TS=$(date +%Y%m%d-%H%M%S)
    if command -v kismet >/dev/null; then
      ( sudo kismet -c "$IFACE" --no-ncurses --log-prefix "$OUT" --log-title "wardrive-$TS" >/dev/null 2>&1 & echo $! > "$PIDF" )
      echo "kismet wardrive started on $IFACE -> $OUT/wardrive-$TS*"
    elif command -v airodump-ng >/dev/null; then
      sudo airmon-ng start "$IFACE" >/dev/null 2>&1 || true
      MON="${IFACE}mon"; [ -e "/sys/class/net/$MON" ] || MON="$IFACE"
      ( sudo airodump-ng --gpsd -w "$OUT/wardrive-$TS" --output-format csv,kismet "$MON" >/dev/null 2>&1 & echo $! > "$PIDF" )
      echo "airodump wardrive started on $MON -> $OUT/wardrive-$TS*"
    else
      echo "Neither kismet nor airodump-ng installed"; exit 1
    fi ;;
  stop)
    if [ -f "$PIDF" ]; then sudo kill "$(cat "$PIDF")" 2>/dev/null; rm -f "$PIDF"; fi
    sudo pkill -f airodump-ng 2>/dev/null; sudo pkill -f kismet 2>/dev/null
    MON="${IFACE}mon"; [ -e "/sys/class/net/$MON" ] && sudo airmon-ng stop "$MON" >/dev/null 2>&1
    sudo systemctl restart NetworkManager 2>/dev/null || true
    echo "Wardrive stopped." ;;
  status)
    if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then echo "Running (pid $(cat "$PIDF"))"; else echo "Not running"; fi
    echo "Captures in $OUT:"; ls -1t "$OUT" 2>/dev/null | head -8 ;;
  *) echo "usage: wardrive-logger.sh {start|stop|status}"; exit 2 ;;
esac
