#!/usr/bin/env bash
# =============================================================================
#  TUNNEL R.A.T. — Raspberry Pi Edition  (master installer)
#  cyberchuck01  |  https://github.com/CyberChuck01/Tunnel-R.A.T.
# -----------------------------------------------------------------------------
#  One fresh-flash installer for Raspberry Pi 3B+ through Pi 5.
#  It auto-detects the board + RAM and scales the toolset to a tier so the
#  same file works from a 1GB Pi 3B+ up to a 16GB Pi 5 without OOMing the
#  little ones.
#
#      lite  -> Pi 3B+ / Zero 2 W (1GB): core offense/defense + wardriving
#      full  -> Pi 4 (2-8GB)          : lite + full IDS stack + hashcat
#      max   -> Pi 5 (4-16GB)         : full + Zeek + headroom
#
#  Target OS : Raspberry Pi OS Bookworm (64-bit recommended; 32-bit works for
#              most tools). NetworkManager-based networking assumed (Bookworm
#              default).
#
#  USAGE
#      sudo ./tunnel-rat-raspberrypi-install.sh            # install, scaled to board
#      sudo ./tunnel-rat-raspberrypi-install.sh --tier full   # force a tier
#      sudo ./tunnel-rat-raspberrypi-install.sh --no-ap    # skip the AP setup
#
#  The AP setup only touches wlan0 (onboard). It installs configs + enables
#  services but does NOT restart networking mid-run, so your SSH session over
#  Ethernet / USB-WiFi stays up. Reboot when the script tells you to.
# =============================================================================
set -euo pipefail

# ---------------------------------------------------------------------------
#  constants
# ---------------------------------------------------------------------------
TR_ROOT="/opt/tunnel-rat"
TR_CONFIG="${TR_ROOT}/config"
TR_SCRIPTS="${TR_ROOT}/scripts"
TR_CAPTURES="${TR_ROOT}/captures"
TR_LOGS="${TR_ROOT}/logs"
TR_WEB="${TR_ROOT}/web"
TR_VENV="${TR_ROOT}/venv"
MANIFEST="${TR_CONFIG}/manifest.json"

AP_SSID="tunnel-rat"
AP_PASS="ChangeMe-TunnelRAT"      # <- change this after first boot
AP_IFACE="wlan0"                  # onboard radio = AP
AP_ADDR="192.168.50.1"
AP_CIDR="192.168.50.1/24"
AP_DHCP_LO="192.168.50.10"
AP_DHCP_HI="192.168.50.100"
DASH_PORT="8080"

FORCE_TIER=""
DO_AP="yes"

GREEN='\033[0;32m'; CYAN='\033[0;36m'; YELL='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
log()  { echo -e "${GREEN}[+]${NC} $*"; }
info() { echo -e "${CYAN}[*]${NC} $*"; }
warn() { echo -e "${YELL}[!]${NC} $*"; }
err()  { echo -e "${RED}[x]${NC} $*" >&2; }

# ---------------------------------------------------------------------------
#  arg parsing
# ---------------------------------------------------------------------------
while [ $# -gt 0 ]; do
  case "$1" in
    --tier) FORCE_TIER="${2:-}"; shift 2 ;;
    --no-ap) DO_AP="no"; shift ;;
    -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) err "unknown arg: $1"; exit 1 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { err "run with sudo"; exit 1; }

# the human user (for file ownership + dashboard login hints)
TR_USER="${SUDO_USER:-$(logname 2>/dev/null || echo pi)}"
TR_GROUP="$(id -gn "$TR_USER" 2>/dev/null || echo "$TR_USER")"

# ---------------------------------------------------------------------------
#  banner
# ---------------------------------------------------------------------------
cat <<'BANNER'
   _____                       _   ____      _  _____
  |_   _|   _ _ __  _ __   ___| | |  _ \    / \|_   _|
    | || | | | '_ \| '_ \ / _ \ | | |_) |  / _ \ | |      Raspberry Pi Edition
    | || |_| | | | | | | |  __/ | |  _ <  / ___ \| |      cyberchuck01
    |_| \__,_|_| |_|_| |_|\___|_| |_| \_\/_/   \_\_|      Remote Access Terminal
BANNER
echo

# ---------------------------------------------------------------------------
#  board + tier detection
# ---------------------------------------------------------------------------
MODEL="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo 'unknown')"
RAM_MB=$(( $(awk '/MemTotal/{print $2}' /proc/meminfo) / 1024 ))
ARCH="$(dpkg --print-architecture 2>/dev/null || uname -m)"

detect_tier() {
  case "$MODEL" in
    *"Raspberry Pi 5"*)              echo "max"  ;;
    *"Raspberry Pi 4"*|*"Pi 400"*)   echo "full" ;;
    *"Raspberry Pi 3"*)              echo "lite" ;;
    *"Zero 2"*)                      echo "lite" ;;
    *)  # unknown board -> decide on RAM
        if   [ "$RAM_MB" -ge 3500 ]; then echo "max"
        elif [ "$RAM_MB" -ge 1800 ]; then echo "full"
        else echo "lite"; fi ;;
  esac
}

TIER="${FORCE_TIER:-$(detect_tier)}"
case "$TIER" in lite|full|max) ;; *) err "bad tier: $TIER"; exit 1 ;; esac

info "Board : ${MODEL}"
info "RAM   : ${RAM_MB} MB"
info "Arch  : ${ARCH}"
log  "Tier  : ${TIER}"
echo

if [ "$TIER" = "lite" ] && [ "$RAM_MB" -lt 1200 ]; then
  warn "Low RAM board — heavy IDS stack and hashcat are skipped on this tier."
fi

# tier helper: returns 0 if current tier is >= the given one
tier_ge() {
  local want="$1"; local -A rank=([lite]=1 [full]=2 [max]=3)
  [ "${rank[$TIER]}" -ge "${rank[$want]}" ]
}

# ---------------------------------------------------------------------------
#  manifest tracking (dashboard reads this to show only installed tools)
# ---------------------------------------------------------------------------
declare -a INSTALLED=()
mark() { INSTALLED+=("$1"); }

# ---------------------------------------------------------------------------
#  project tree
# ---------------------------------------------------------------------------
log "Creating project tree under ${TR_ROOT}"
mkdir -p "$TR_CONFIG" "$TR_SCRIPTS" "$TR_CAPTURES" "$TR_LOGS" "$TR_WEB"
for sub in packet wifi bluetooth sdr wardrive suricata bettercap misc; do
  mkdir -p "${TR_CAPTURES}/${sub}"
done

# ---------------------------------------------------------------------------
#  base packages (all tiers)
# ---------------------------------------------------------------------------
log "apt update / base dependencies"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends \
  git curl wget ca-certificates build-essential pkg-config \
  python3 python3-pip python3-venv \
  net-tools iproute2 iw wireless-tools rfkill \
  nmap tcpdump tshark dnsmasq hostapd \
  aircrack-ng macchanger ethtool \
  jq usbutils i2c-tools
mark base; mark nmap; mark tcpdump; mark tshark; mark aircrack-ng; mark hostapd; mark dnsmasq

# ---------------------------------------------------------------------------
#  VPN / remote access (all tiers — LAN Turtle side)
# ---------------------------------------------------------------------------
log "VPN / tunnel tools (WireGuard + OpenVPN)"
apt-get install -y --no-install-recommends wireguard openvpn || warn "VPN install had issues"
mark wireguard; mark openvpn

# ---------------------------------------------------------------------------
#  Bettercap — the core MITM engine
#    lite  : apt binary (avoids a long Go compile that can OOM a 1GB board)
#    full+ : compile from source for the newest caplets (matches the NanoPi)
# ---------------------------------------------------------------------------
install_bettercap_apt() {
  log "Bettercap via apt (lite tier)"
  apt-get install -y --no-install-recommends bettercap && mark bettercap || warn "apt bettercap failed"
}
install_bettercap_src() {
  log "Bettercap from source (this takes a while)"
  apt-get install -y --no-install-recommends golang-go libpcap-dev libusb-1.0-0-dev libnetfilter-queue-dev
  local gobin="/usr/local/go-tunnelrat"
  export GOPATH="$gobin"; mkdir -p "$gobin"
  if go install github.com/bettercap/bettercap@latest; then
    install -m 0755 "${gobin}/bin/bettercap" /usr/local/bin/bettercap
    mark bettercap
    log "Bettercap -> /usr/local/bin/bettercap"
  else
    warn "source build failed, falling back to apt"
    install_bettercap_apt
  fi
}
if tier_ge full; then install_bettercap_src; else install_bettercap_apt; fi

# ---------------------------------------------------------------------------
#  Wardriving — Kismet (all tiers; 3B+ handles a modest wardrive fine)
# ---------------------------------------------------------------------------
log "Kismet (wardriving)"
if ! command -v kismet >/dev/null 2>&1; then
  install -d /etc/apt/keyrings
  if curl -fsSL https://www.kismetwireless.net/repos/kismet-release.gpg.key \
       | gpg --dearmor -o /etc/apt/keyrings/kismet.gpg 2>/dev/null; then
    CODENAME="$(. /etc/os-release; echo "${VERSION_CODENAME:-bookworm}")"
    echo "deb [signed-by=/etc/apt/keyrings/kismet.gpg] https://www.kismetwireless.net/repos/apt/release/${CODENAME} ${CODENAME} main" \
      > /etc/apt/sources.list.d/kismet.list
    apt-get update -y && apt-get install -y --no-install-recommends kismet \
      && mark kismet || warn "Kismet repo install failed"
  else
    warn "Kismet key fetch failed, trying distro package"
    apt-get install -y --no-install-recommends kismet && mark kismet || warn "no Kismet available"
  fi
else
  mark kismet
fi
# gpsd for GPS tagging during wardrive
apt-get install -y --no-install-recommends gpsd gpsd-clients && mark gpsd || warn "gpsd failed"

# ---------------------------------------------------------------------------
#  SDR / ADS-B (all tiers — RTL-SDR decode is light enough for a 3B+)
# ---------------------------------------------------------------------------
log "RTL-SDR tools + ADS-B"
apt-get install -y --no-install-recommends rtl-sdr librtlsdr-dev && mark rtl-sdr || warn "rtl-sdr failed"
# dump1090 for ADS-B; package name varies, try the common ones
if apt-get install -y --no-install-recommends dump1090-fa 2>/dev/null; then mark dump1090
elif apt-get install -y --no-install-recommends dump1090-mutability 2>/dev/null; then mark dump1090
else warn "no dump1090 package — install readsb/dump1090-fa manually if you want ADS-B decode"; fi

# ---------------------------------------------------------------------------
#  Defensive / IDS  (full + max only — too heavy for a 1GB 3B+)
# ---------------------------------------------------------------------------
if tier_ge full; then
  log "Defensive stack: Suricata + ClamAV"
  apt-get install -y --no-install-recommends suricata && mark suricata || warn "suricata failed"
  apt-get install -y --no-install-recommends clamav clamav-daemon && mark clamav || warn "clamav failed"
  # Snort (optional, can be chunky)
  apt-get install -y --no-install-recommends snort && mark snort || warn "snort skipped"
else
  info "Skipping heavy IDS stack on lite tier (Suricata/Snort/ClamAV)."
fi

# Zeek — max tier only (needs the real headroom of a Pi 5)
if tier_ge max; then
  log "Zeek network analyzer (max tier)"
  apt-get install -y --no-install-recommends zeek && mark zeek \
    || warn "Zeek not in apt for this release — install from the OpenSUSE OBS repo if wanted"
fi

# ---------------------------------------------------------------------------
#  Offensive extras (full + max)
# ---------------------------------------------------------------------------
if tier_ge full; then
  log "Offensive extras: hashcat, hcxtools, reaver, mitmproxy, Responder"
  apt-get install -y --no-install-recommends hashcat hcxtools hcxdumptool reaver \
    && { mark hashcat; mark hcxtools; mark reaver; } || warn "some crack tools failed"
  # mitmproxy via pip into the shared venv later; Responder via git
  if [ ! -d "${TR_ROOT}/Responder" ]; then
    git clone --depth 1 https://github.com/lgandx/Responder "${TR_ROOT}/Responder" \
      && mark responder || warn "Responder clone failed"
  else mark responder; fi
else
  info "Skipping hashcat/Responder on lite tier."
fi

# ---------------------------------------------------------------------------
#  Python venv for the dashboard + mitmproxy
# ---------------------------------------------------------------------------
log "Python venv at ${TR_VENV}"
python3 -m venv "$TR_VENV"
"${TR_VENV}/bin/pip" install --upgrade pip wheel >/dev/null
"${TR_VENV}/bin/pip" install flask >/dev/null && mark dashboard
if tier_ge full; then
  "${TR_VENV}/bin/pip" install mitmproxy >/dev/null 2>&1 && mark mitmproxy || warn "mitmproxy pip failed"
fi

# ---------------------------------------------------------------------------
#  Feature scripts (all tiers)
# ---------------------------------------------------------------------------
log "Deploying feature scripts"

cat > "${TR_SCRIPTS}/port-terminator.sh" <<'EOS'
#!/usr/bin/env bash
# Kill every connection on a TCP port and block it.  usage: port-terminator.sh <port>
set -euo pipefail
PORT="${1:?usage: port-terminator.sh <port>}"
echo "[port-terminator] dropping + blocking tcp/${PORT}"
ss -K dport = ":${PORT}" 2>/dev/null || true
ss -K sport = ":${PORT}" 2>/dev/null || true
iptables -I INPUT  -p tcp --dport "${PORT}" -j DROP
iptables -I OUTPUT -p tcp --sport "${PORT}" -j DROP
echo "[port-terminator] done (remove with: iptables -D INPUT -p tcp --dport ${PORT} -j DROP)"
EOS

cat > "${TR_SCRIPTS}/stream-killer.sh" <<'EOS'
#!/usr/bin/env bash
# Reset all connections to/from a host.  usage: stream-killer.sh <ip> [iface]
set -euo pipefail
TARGET="${1:?usage: stream-killer.sh <ip> [iface]}"; IFACE="${2:-}"
echo "[stream-killer] resetting connections for ${TARGET}"
ss -K dst "${TARGET}" 2>/dev/null || true
if command -v tcpkill >/dev/null 2>&1 && [ -n "$IFACE" ]; then
  timeout 20 tcpkill -i "$IFACE" host "${TARGET}" || true
fi
iptables -I FORWARD -s "${TARGET}" -j DROP
iptables -I FORWARD -d "${TARGET}" -j DROP
echo "[stream-killer] ${TARGET} isolated"
EOS

cat > "${TR_SCRIPTS}/mass-exfil.sh" <<'EOS'
#!/usr/bin/env bash
# Bundle all captures into a single tarball.  usage: mass-exfil.sh [dest-dir]
set -euo pipefail
DEST="${1:-/opt/tunnel-rat/logs}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="${DEST}/tunnel-rat-captures-${STAMP}.tar.gz"
tar -czf "$OUT" -C /opt/tunnel-rat captures 2>/dev/null
echo "[mass-exfil] wrote ${OUT} ($(du -h "$OUT" | cut -f1))"
echo "[mass-exfil] transfer it off-box yourself (scp/rsync) — no auto-upload."
EOS

cat > "${TR_SCRIPTS}/self-destruct.sh" <<'EOS'
#!/usr/bin/env bash
# Wipe all Tunnel R.A.T. capture + log data. Requires typed confirmation.
set -euo pipefail
echo "[self-destruct] This wipes /opt/tunnel-rat/captures and /opt/tunnel-rat/logs."
read -r -p "Type ERASE to continue: " c
[ "$c" = "ERASE" ] || { echo "aborted"; exit 1; }
find /opt/tunnel-rat/captures -mindepth 1 -delete 2>/dev/null || true
find /opt/tunnel-rat/logs -mindepth 1 -delete 2>/dev/null || true
echo "[self-destruct] capture + log data erased."
EOS

cat > "${TR_SCRIPTS}/isolate-regex.sh" <<'EOS'
#!/usr/bin/env bash
# Block any forwarded host whose hostname matches a regex (DNS-based isolation).
# usage: isolate-regex.sh <regex>
set -euo pipefail
RE="${1:?usage: isolate-regex.sh <regex>}"
echo "[isolate-regex] string-matching forwarded traffic against: ${RE}"
iptables -I FORWARD -m string --string "${RE}" --algo bm -j DROP
echo "[isolate-regex] rule added (remove with: iptables -D FORWARD -m string --string '${RE}' --algo bm -j DROP)"
EOS

chmod +x "${TR_SCRIPTS}"/*.sh
# symlink feature scripts onto PATH without extensions
for s in port-terminator stream-killer mass-exfil self-destruct isolate-regex; do
  ln -sf "${TR_SCRIPTS}/${s}.sh" "/usr/local/bin/tr-${s}"
done
mark feature-scripts

# ---------------------------------------------------------------------------
#  AP bring-up (wlan0 = tunnel-rat) — configs only, no live network restart
# ---------------------------------------------------------------------------
setup_ap() {
  log "Configuring AP '${AP_SSID}' on ${AP_IFACE} (${AP_ADDR})"

  # stop NetworkManager from fighting us over wlan0
  install -d /etc/NetworkManager/conf.d
  cat > /etc/NetworkManager/conf.d/99-tunnel-rat-ap.conf <<EOF
[keyfile]
unmanaged-devices=interface-name:${AP_IFACE}
EOF

  # hostapd config
  cat > "${TR_CONFIG}/hostapd.conf" <<EOF
interface=${AP_IFACE}
driver=nl80211
ssid=${AP_SSID}
hw_mode=g
channel=6
wmm_enabled=1
auth_algs=1
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase=${AP_PASS}
EOF
  chmod 600 "${TR_CONFIG}/hostapd.conf"

  # dnsmasq config (own file; bind-dynamic so it won't clobber system DNS)
  cat > /etc/dnsmasq.d/tunnel-rat.conf <<EOF
interface=${AP_IFACE}
bind-dynamic
dhcp-range=${AP_DHCP_LO},${AP_DHCP_HI},255.255.255.0,12h
dhcp-option=3,${AP_ADDR}
dhcp-option=6,${AP_ADDR}
EOF

  # ap-up: static IP + NAT to whatever the default route uses (eth0 / wlan1)
  cat > "${TR_SCRIPTS}/ap-up.sh" <<EOF
#!/usr/bin/env bash
set -e
rfkill unblock wifi || true
ip link set ${AP_IFACE} up || true
ip addr flush dev ${AP_IFACE} || true
ip addr add ${AP_CIDR} dev ${AP_IFACE} || true
sysctl -w net.ipv4.ip_forward=1 >/dev/null
UP="\$(ip route show default | awk '/default/{print \$5; exit}')"
if [ -n "\$UP" ] && [ "\$UP" != "${AP_IFACE}" ]; then
  iptables -t nat -C POSTROUTING -o "\$UP" -j MASQUERADE 2>/dev/null || \
    iptables -t nat -A POSTROUTING -o "\$UP" -j MASQUERADE
  iptables -C FORWARD -i ${AP_IFACE} -o "\$UP" -j ACCEPT 2>/dev/null || \
    iptables -A FORWARD -i ${AP_IFACE} -o "\$UP" -j ACCEPT
  iptables -C FORWARD -i "\$UP" -o ${AP_IFACE} -m state --state RELATED,ESTABLISHED -j ACCEPT 2>/dev/null || \
    iptables -A FORWARD -i "\$UP" -o ${AP_IFACE} -m state --state RELATED,ESTABLISHED -j ACCEPT
fi
EOF
  chmod +x "${TR_SCRIPTS}/ap-up.sh"

  # systemd units
  cat > /etc/systemd/system/tunnel-rat-ap.service <<EOF
[Unit]
Description=Tunnel R.A.T. AP bring-up (wlan0 static IP + NAT)
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
ExecStart=${TR_SCRIPTS}/ap-up.sh
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
EOF

  cat > /etc/systemd/system/tunnel-rat-hostapd.service <<EOF
[Unit]
Description=Tunnel R.A.T. hostapd (${AP_SSID})
After=tunnel-rat-ap.service
Requires=tunnel-rat-ap.service
[Service]
ExecStart=/usr/sbin/hostapd ${TR_CONFIG}/hostapd.conf
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF

  systemctl unmask hostapd 2>/dev/null || true
  systemctl disable hostapd 2>/dev/null || true   # we run our own unit
  systemctl daemon-reload
  systemctl enable tunnel-rat-ap.service tunnel-rat-hostapd.service dnsmasq >/dev/null 2>&1 || true
  mark ap
  warn "AP services enabled but NOT started. They come up on next reboot so your"
  warn "current SSH session isn't dropped. Change AP_PASS in ${TR_CONFIG}/hostapd.conf first!"
}
if [ "$DO_AP" = "yes" ]; then setup_ap; else info "Skipping AP setup (--no-ap)."; fi

# ---------------------------------------------------------------------------
#  Dashboard install + service
# ---------------------------------------------------------------------------
log "Installing dashboard"
SRC_DASH="$(dirname "$(readlink -f "$0")")/dashboard-raspberrypi.py"
if [ -f "$SRC_DASH" ]; then
  install -m 0755 "$SRC_DASH" "${TR_ROOT}/dashboard.py"
else
  warn "dashboard-raspberrypi.py not found next to the installer."
  warn "Copy it to ${TR_ROOT}/dashboard.py before starting the service."
fi

cat > /etc/systemd/system/tunnel-rat-dashboard.service <<EOF
[Unit]
Description=Tunnel R.A.T. Dashboard (Raspberry Pi Edition)
After=network.target
[Service]
WorkingDirectory=${TR_ROOT}
ExecStart=${TR_VENV}/bin/python ${TR_ROOT}/dashboard.py
Environment=TR_PORT=${DASH_PORT}
Environment=TR_MANIFEST=${MANIFEST}
Restart=on-failure
User=root
[Install]
WantedBy=multi-user.target
EOF

# ---------------------------------------------------------------------------
#  write the manifest the dashboard reads
# ---------------------------------------------------------------------------
log "Writing manifest -> ${MANIFEST}"
TOOLS_JSON="$(printf '%s\n' "${INSTALLED[@]}" | sort -u | jq -R . | jq -s .)"
cat > "$MANIFEST" <<EOF
{
  "edition": "Raspberry Pi",
  "device": $(echo "$MODEL" | jq -R .),
  "tier": "${TIER}",
  "ram_mb": ${RAM_MB},
  "arch": "${ARCH}",
  "ap_ssid": "${AP_SSID}",
  "ap_addr": "${AP_ADDR}",
  "dashboard_port": ${DASH_PORT},
  "installed": ${TOOLS_JSON},
  "generated": "$(date -Is)"
}
EOF

# ---------------------------------------------------------------------------
#  ownership + enable services
# ---------------------------------------------------------------------------
chown -R "${TR_USER}:${TR_GROUP}" "$TR_CAPTURES" "$TR_LOGS" 2>/dev/null || true
systemctl daemon-reload
systemctl enable tunnel-rat-dashboard.service >/dev/null 2>&1 || true
systemctl restart tunnel-rat-dashboard.service >/dev/null 2>&1 || warn "dashboard didn't start (is dashboard.py present?)"

# ---------------------------------------------------------------------------
#  done
# ---------------------------------------------------------------------------
echo
log  "Tunnel R.A.T. (Raspberry Pi Edition) install complete"
info "Board / tier : ${MODEL}  ->  ${TIER}"
info "Dashboard    : http://${AP_ADDR}:${DASH_PORT}  (and http://<this-pi-ip>:${DASH_PORT})"
info "Login        : admin / changeme   (change it in dashboard.py)"
info "AP SSID      : ${AP_SSID}  (pass in ${TR_CONFIG}/hostapd.conf — CHANGE IT)"
info "Installed    : $(printf '%s ' "${INSTALLED[@]}" | fold -s -w 60 | sed '2,$s/^/               /')"
echo
warn "Reboot to bring up the '${AP_SSID}' AP:  sudo reboot"
