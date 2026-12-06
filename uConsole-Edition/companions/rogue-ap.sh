#!/usr/bin/env bash
# rogue-ap.sh {start <SSID> <CH>|stop|status|clients}  (Tunnel R.A.T. uConsole)
# Brings up an open test AP on a SPARE adapter using hostapd + dnsmasq.
# Needs a second wireless adapter so it never steals the uConsole's own wlan0
# uplink. For authorised testing only.
set -u
RUN="/tmp/tr_rogue"; mkdir -p "$RUN" 2>/dev/null
HCONF="$RUN/hostapd.conf"; DCONF="$RUN/dnsmasq.conf"
HPID="$RUN/hostapd.pid"; DPID="$RUN/dnsmasq.pid"
AP_IP="10.66.0.1"; AP_NET="10.66.0"
source /opt/tunnel-rat/tr-lib.sh 2>/dev/null || true

_pick_ap_iface(){
  local up; up="$(tr_uplink_iface 2>/dev/null)"
  local d n
  for d in /sys/class/net/*; do
    [ -e "$d/wireless" ] || continue; n=$(basename "$d")
    [ "$n" = "$up" ] && continue
    echo "$n"; return 0
  done
  return 1
}

case "${1:-}" in
  start)
    SSID="${2:-tunnel-rat-test}"; CH="${3:-6}"
    IF="$(_pick_ap_iface)" || { echo "No spare wireless adapter free for an AP (need a 2nd USB adapter)."; exit 1; }
    echo "Rogue AP '$SSID' ch$CH on $IF ($AP_IP)"
    sudo nmcli dev set "$IF" managed no 2>/dev/null || true
    sudo ip addr flush dev "$IF" 2>/dev/null; sudo ip addr add "$AP_IP/24" dev "$IF"; sudo ip link set "$IF" up
    cat > "$HCONF" <<EOF
interface=$IF
driver=nl80211
ssid=$SSID
hw_mode=g
channel=$CH
auth_algs=1
wmm_enabled=0
EOF
    cat > "$DCONF" <<EOF
interface=$IF
bind-interfaces
dhcp-range=$AP_NET.10,$AP_NET.200,255.255.255.0,12h
dhcp-option=3,$AP_IP
dhcp-option=6,$AP_IP
EOF
    sudo dnsmasq -C "$DCONF" -x "$DPID" 2>/dev/null || true
    ( sudo hostapd "$HCONF" >"$RUN/hostapd.log" 2>&1 & echo $! | sudo tee "$HPID" >/dev/null )
    sleep 1; echo "Started. Log: $RUN/hostapd.log" ;;
  stop)
    [ -f "$HPID" ] && sudo kill "$(cat "$HPID")" 2>/dev/null; sudo pkill hostapd 2>/dev/null
    [ -f "$DPID" ] && sudo kill "$(cat "$DPID")" 2>/dev/null; sudo pkill -f "dnsmasq -C $DCONF" 2>/dev/null
    sudo rm -f "$HPID" "$DPID"; echo "Rogue AP stopped." ;;
  status)
    if pgrep hostapd >/dev/null; then echo "hostapd: running"; else echo "hostapd: stopped"; fi
    if pgrep -f "dnsmasq -C $DCONF" >/dev/null; then echo "dnsmasq: running"; else echo "dnsmasq: stopped"; fi ;;
  clients)
    L=$(ls "$RUN"/*.leases 2>/dev/null; echo /var/lib/misc/dnsmasq.leases)
    echo "DHCP leases:"; cat $L 2>/dev/null | awk '{print "  "$2"  "$3"  "$4}' || echo "  (none)" ;;
  *) echo "usage: rogue-ap.sh {start SSID CH|stop|status|clients}"; exit 2 ;;
esac
