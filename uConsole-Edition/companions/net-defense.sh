#!/usr/bin/env bash
# net-defense.sh — LAN watch + MAC blocking for Tunnel R.A.T. (uConsole)
# Subcommands used by the dashboard DEFENSIVE tab:
#   devices | unknown | known | alerts | blocked
#   block <MAC> | unblock <MAC> | unblock-all | allow <MAC> <name>
set -u
TR="/opt/tunnel-rat"
CFG="$TR/config"; mkdir -p "$CFG" 2>/dev/null
KNOWN="$CFG/known-devices.txt"      # "MAC  name" per line
[ -f "$KNOWN" ] || : > "$KNOWN"
CHAIN="TR_DEFENSE"
source "$TR/tr-lib.sh" 2>/dev/null || true

_norm(){ echo "$1" | tr 'A-F' 'a-f'; }
_ensure_chain(){
  sudo iptables -N "$CHAIN" 2>/dev/null || true
  sudo iptables -C FORWARD -j "$CHAIN" 2>/dev/null || sudo iptables -I FORWARD -j "$CHAIN" 2>/dev/null || true
  sudo iptables -C INPUT   -j "$CHAIN" 2>/dev/null || sudo iptables -I INPUT   -j "$CHAIN" 2>/dev/null || true
}
_neigh(){ ip neigh show 2>/dev/null | awk '$1!~/:/ && $5!=""{print $5" "$1}'; }   # mac ip

_is_known(){ local m; m=$(_norm "$1"); grep -iq "^$m" "$KNOWN"; }
_name_for(){ local m; m=$(_norm "$1"); awk -v M="$m" 'tolower($1)==M{$1="";sub(/^ /,"");print;exit}' "$KNOWN"; }

case "${1:-}" in
  devices)
    printf '%-18s %-16s %-8s %s\n' MAC IP STATE NAME
    _neigh | while read -r mac ip; do
      if _is_known "$mac"; then st="known"; nm=$(_name_for "$mac"); else st="UNKNOWN"; nm="-"; fi
      printf '%-18s %-16s %-8s %s\n' "$mac" "$ip" "$st" "$nm"
    done ;;
  unknown)
    echo "Unknown devices on the LAN:"
    _neigh | while read -r mac ip; do _is_known "$mac" || printf '  %-18s %s\n' "$mac" "$ip"; done ;;
  known)
    echo "Known/allowed devices:"; column -t "$KNOWN" 2>/dev/null || cat "$KNOWN" ;;
  alerts)
    echo "New/unknown devices seen (treat as alerts):"
    _neigh | while read -r mac ip; do _is_known "$mac" || printf '  [!] %-18s %s\n' "$mac" "$ip"; done ;;
  allow)
    m=$(_norm "${2:?usage: allow <MAC> <name>}"); shift 2; nm="${*:-device}"
    grep -iq "^$m" "$KNOWN" || echo "$m  $nm" >> "$KNOWN"
    echo "Allowed $m ($nm)" ;;
  block)
    m="${2:?usage: block <MAC>}"; _ensure_chain
    sudo iptables -C "$CHAIN" -m mac --mac-source "$m" -j DROP 2>/dev/null \
      || sudo iptables -A "$CHAIN" -m mac --mac-source "$m" -j DROP
    echo "Blocked $m" ;;
  unblock)
    m="${2:?usage: unblock <MAC>}"
    sudo iptables -D "$CHAIN" -m mac --mac-source "$m" -j DROP 2>/dev/null && echo "Unblocked $m" || echo "No rule for $m" ;;
  unblock-all)
    sudo iptables -F "$CHAIN" 2>/dev/null; echo "Cleared all blocks" ;;
  blocked)
    echo "Currently blocked MACs:"; sudo iptables -S "$CHAIN" 2>/dev/null | awk '/--mac-source/{print "  "$0}' || echo "  (none)" ;;
  *) echo "usage: net-defense.sh {devices|unknown|known|alerts|blocked|block MAC|unblock MAC|unblock-all|allow MAC name}"; exit 2 ;;
esac
