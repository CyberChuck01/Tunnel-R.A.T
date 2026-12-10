#!/usr/bin/env bash
# =====================================================================
#  TUNNEL R.A.T. — uConsole Edition  ::  Installer   (DragonOS build)
#  Device : ClockworkPi uConsole (RPi CM4)
#  Base OS: ak-rex DragonOS on Debian 13 "Trixie"  (akrex 7.1.x kernel)
#  Role   : Portable field command unit for the Tunnel R.A.T. ecosystem
#
#  Dashboard : the NanoPi Zero2 v19 dashboard, ported 1:1 (same UI, rat
#              art, tabs and buttons), now v20 with the RADIO MANAGER:
#              PortaPack/HackRF + NooElec RTL dongles as the SDR companion
#              (P25 trunking via SDRTrunk/OP25, tripwire, Soapy remote
#              share, PortaPack SD pull, firmware backup/flash).
#              Environment differences (user=dragon, /opt/tunnel-rat tree,
#              wlan0, /dev/portapack) handled here.
#
#  Package layout (keep these together beside the installer):
#     tunnel-rat-uconsole-install.sh        <- this file
#     tunnel-rat-uconsole-dashboard.py      <- the dashboard (restore pair)
#     tunnel-rat-icon.png                   <- desktop icon
#     companions/  tr-lib.sh net-defense.sh deauth.sh wardrive-logger.sh
#                  rogue-ap.sh surveillance_ouis.txt payloads/sightings-tracker.sh
#     vendor/      openpgp.min.js xterm.min.js xterm.min.css
#  (drop your own NanoPi companions/ files in to use them verbatim instead)
#
#  This build is DRAGONOS-AWARE and IDEMPOTENT:
#    * It only installs tools that are MISSING — DragonOS already ships
#      kismet / rtl-sdr / hackrf / rtl_433 / gqrx / bluez / gpsd, and
#      those are left untouched (incl. the /usr/local compiled builds).
#    * It NEVER runs a blanket `apt upgrade` (would risk the akrex kernel
#      + the compiled SDR stack).
#    * Defensive IDS is installed but DISABLED (won't kick you offline).
#    * The 'tunnel-rat' AP is staged but OFF (wlan0 is your only radio).
#    * Your LXDE desktop stays. The dashboard runs as a background
#      service + a desktop launcher. Boot-straight-into-dashboard
#      (kiosk) is staged but OPT-IN, not enabled.
#
#  Usage:
#    chmod +x tunnel-rat-uconsole-install.sh
#    sudo ./tunnel-rat-uconsole-install.sh
#  (run it from inside the unzipped package folder so it finds the
#   dashboard, companions/ and vendor/ sitting beside it)
# =====================================================================
set -uo pipefail

# ---------------------------------------------------------------------
# 0. Globals
# ---------------------------------------------------------------------
DEVICE_NAME="uconsole"
PROJECT="Tunnel R.A.T. — uConsole Edition (DragonOS)"
RUN_USER="${SUDO_USER:-$(id -un)}"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
BUILD_DIR="${RUN_HOME}/tunnel-rat-build"
OPT_DIR="/opt/tunnel-rat"
CAP_DIR="${OPT_DIR}/captures"
VENDOR_DIR="${OPT_DIR}/vendor"
CONFIG_DIR="${OPT_DIR}/config"
PAYLOAD_DIR="${OPT_DIR}/payloads"
SCRIPTS_DIR="${OPT_DIR}/scripts"
BG_DIR="${OPT_DIR}/backgrounds"
STATE_DIR="${RUN_HOME}/.tunnel-rat"
DASH_PORT="8080"
# API key the dashboard bakes into the served page and checks on API calls.
# Kept stable across re-runs so saved bookmarks keep working.
API_KEY_FILE="${OPT_DIR}/api-key.txt"
AP_SSID="tunnel-rat"
AP_IFACE="wlan0"          # CM4 onboard WiFi (your uplink @ 10.0.0.146)
AP_ADDR="192.168.50.1"
LOG="/var/log/tunnel-rat-uconsole-install.log"

GREEN='\033[0;32m'; YEL='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
say()  { echo -e "${GREEN}[*]${NC} $*" | tee -a "$LOG"; }
warn() { echo -e "${YEL}[!]${NC} $*" | tee -a "$LOG"; }
die()  { echo -e "${RED}[x]${NC} $*" | tee -a "$LOG"; exit 1; }

have()     { command -v "$1" >/dev/null 2>&1; }
apt_try()  { apt-get install -y "$@" >>"$LOG" 2>&1; }
# ensure <probe-binary> <pkg...> : install pkgs only if the probe is missing
ensure()   {
  local bin="$1"; shift
  if have "$bin"; then
    say "skip: '$bin' already present"
  else
    say "install: $* (provides $bin)"
    apt_try "$@" && say "  ok: $bin" || warn "  failed: $* — check $LOG"
  fi
}

[[ $EUID -eq 0 ]] || die "Run with sudo:  sudo ./tunnel-rat-uconsole-install.sh"
mkdir -p "$(dirname "$LOG")"; : > "$LOG"

cat <<'BANNER'
  ______                     __  ___  ___ ______
 /_  __/_ _____  ___  ___ / / / _ \/ _ /_  __/
  / / / // / _ \/ _ \/ -_) / / , _/ __ |/ /
 /_/  \_,_/_//_/_//_/\__/_/ /_/|_/_/ |_/_/     uConsole · DragonOS
BANNER
say "$PROJECT"
say "User: $RUN_USER   Home: $RUN_HOME"

# ---------------------------------------------------------------------
# 1. Sanity
# ---------------------------------------------------------------------
have apt-get || die "apt not found — this targets the Debian/DragonOS image."
if grep -qiE 'uconsole|clockwork|compute module 4' /proc/device-tree/model 2>/dev/null; then
  say "Detected: $(tr -d '\0' </proc/device-tree/model)"
else
  warn "Could not confirm uConsole/CM4 from device-tree — continuing anyway."
fi
export DEBIAN_FRONTEND=noninteractive

# ---------------------------------------------------------------------
# 2. Base utilities  (NO system upgrade — update index only)
# ---------------------------------------------------------------------
say "Refreshing package index (no upgrade)…"
apt-get update -y >>"$LOG" 2>&1 || warn "apt update had issues — check $LOG"

say "Ensuring base utilities / build deps…"
apt_try git curl wget ca-certificates gnupg lsb-release \
  build-essential pkg-config libpcap-dev libnetfilter-queue-dev libusb-1.0-0-dev \
  python3 python3-pip python3-flask net-tools iproute2 iw rfkill usbutils \
  pciutils jq figlet tmux unzip xz-utils \
  || warn "Some base utilities failed — check $LOG"

# v22 parity deps: Media (mpv), Voice (numpy), evidence bundle (zip), duress
# vault (cryptsetup), NFC auto-detect (libnfc-bin), BLE jam-rate (bluez).
apt_try mpv zip cryptsetup python3-numpy libnfc-bin bluez \
  || warn "Some parity deps failed — check $LOG"
have yt-dlp || apt_try yt-dlp \
  || warn "yt-dlp not in apt (MEDIA/YouTube) — install later with: pipx install yt-dlp"

# ---------------------------------------------------------------------
# 3. Offensive / recon tooling  (install only what's MISSING)
# ---------------------------------------------------------------------
say "Offensive / recon tooling…"
ensure nmap         nmap
ensure gpg          gnupg        # PGP messaging tab (dashboard)
ensure aircrack-ng  aircrack-ng
ensure hcxdumptool  hcxdumptool
have hcxpcapngtool || apt_try hcxtools || warn "hcxtools failed"
ensure wifite       wifite
ensure reaver       reaver
ensure bully        bully
ensure hostapd      hostapd
# mitmproxy is installed via pipx in section 3b (apt build is broken on Debian 13)
ensure john         john
ensure hydra        hydra
ensure hashcat      hashcat
ensure tshark       tshark
ensure macchanger   macchanger
ensure arpspoof     dsniff
ensure ettercap     ettercap-text-only

# Bettercap — apt first (Debian ships it), fall back to a source build
if have bettercap; then
  say "skip: 'bettercap' already present"
else
  say "install: bettercap (apt)…"
  if apt_try bettercap; then
    say "  ok: bettercap (apt)"
  else
    warn "apt bettercap unavailable — building from source with Go…"
    apt_try golang-go || warn "golang install issue"
    if have go; then
      GOBIN=/usr/local/bin go install github.com/bettercap/bettercap@latest >>"$LOG" 2>&1 \
        && say "  ok: bettercap (source)" || warn "  bettercap build failed — install later"
    fi
  fi
fi

# Responder (not reliably packaged) — git clone, fallback to tarball
if [[ -d "${OPT_DIR}/Responder" && -n "$(ls -A "${OPT_DIR}/Responder" 2>/dev/null)" ]]; then
  say "skip: Responder already present"
else
  say "Installing Responder…"
  mkdir -p "$OPT_DIR"; rm -rf "${OPT_DIR}/Responder"
  if git clone --depth=1 https://github.com/lgandx/Responder "${OPT_DIR}/Responder" >>"$LOG" 2>&1; then
    say "  ok: Responder (git)"
  else
    warn "  git clone failed — trying tarball…"
    TB=/tmp/responder.tgz; rm -f "$TB"
    if curl -fsSL -o "$TB" https://github.com/lgandx/Responder/archive/refs/heads/master.tar.gz 2>>"$LOG" \
       || wget -qO "$TB" https://github.com/lgandx/Responder/archive/refs/heads/master.tar.gz 2>>"$LOG"; then
      mkdir -p "${OPT_DIR}/Responder"
      tar -xzf "$TB" -C "${OPT_DIR}/Responder" --strip-components=1 2>>"$LOG" \
        && say "  ok: Responder (tarball)" || warn "  Responder extract failed — check $LOG"
    else
      warn "  Responder download failed — device may not reach github.com"
    fi
  fi
fi

# ---------------------------------------------------------------------
# 3b. Python tooling that apt can't cleanly provide on Debian 13
#     mitmproxy  -> pipx (system-wide binaries in /usr/local/bin)
#     theHarvester -> own venv + launcher (PyPI build exposes no console app)
# ---------------------------------------------------------------------
say "Python tooling (pipx + venv)…"
have pipx || apt_try pipx || warn "pipx install failed"
export PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin
if have mitmdump; then
  say "skip: mitmproxy present"
else
  pipx install mitmproxy >>"$LOG" 2>&1 && say "  ok: mitmproxy" \
    || warn "  mitmproxy via pipx failed — check $LOG"
fi

if have theHarvester; then
  say "skip: theHarvester present"
else
  # theHarvester: the PyPI "theHarvester" is an empty 0.0.1 stub and git
  # master requires Python 3.14. So pin the newest RELEASE tag (4.11.1,
  # requires >=3.12 — runs on DragonOS's 3.13) into its own venv, with a
  # resilient launcher. --retries guards against flaky-WiFi download resets.
  TH_TAG="4.11.1"
  rm -rf "${OPT_DIR}/theHarvester"
  if git clone --depth 1 --branch "$TH_TAG" https://github.com/laramies/theHarvester "${OPT_DIR}/theHarvester" >>"$LOG" 2>&1 \
     && python3 -m venv "${OPT_DIR}/theHarvester/.venv" >>"$LOG" 2>&1 \
     && "${OPT_DIR}/theHarvester/.venv/bin/pip" install --timeout 60 --retries 10 "${OPT_DIR}/theHarvester" >>"$LOG" 2>&1; then
    cat > /usr/local/bin/theHarvester <<'EOF'
#!/usr/bin/env bash
V=/opt/tunnel-rat/theHarvester/.venv
[ -x "$V/bin/theHarvester" ] && exec "$V/bin/theHarvester" "$@"
exec "$V/bin/python" -m theHarvester "$@"
EOF
    chmod +x /usr/local/bin/theHarvester
    have theHarvester && say "  ok: theHarvester ($TH_TAG)" || warn "  theHarvester wrapper not resolving"
  else
    warn "  theHarvester install failed (often just a download reset) — rerun installer or check $LOG"
  fi
fi

# ---------------------------------------------------------------------
# 4. Defensive tooling  (installed, then left DISABLED)
# ---------------------------------------------------------------------
say "Defensive tooling (installed disabled)…"
dpkg --configure -a >>"$LOG" 2>&1 || true   # clear any half-configured state first
ensure suricata  suricata
if ! have suricata; then
  warn "  suricata first try failed — repairing deps (librte/DPDK) and retrying…"
  apt-get -f install -y >>"$LOG" 2>&1 || true
  apt_try suricata && say "  suricata recovered" || warn "  suricata still failing — check $LOG"
fi
systemctl disable --now suricata >/dev/null 2>&1 || true
ensure clamscan  clamav clamav-daemon
systemctl disable --now clamav-freshclam >/dev/null 2>&1 || true
ensure yara      yara
have yara || { apt-get -f install -y >>"$LOG" 2>&1; apt_try yara && say "  yara recovered" || warn "  yara still failing"; }
# Zeek: often not in Debian main — best effort, warn if absent
if have zeek || have zeekctl; then
  say "skip: zeek present"
else
  apt_try zeek || apt_try zeekctl || warn "Zeek not in repo — add the OpenSUSE Zeek repo later if wanted."
fi

# ---------------------------------------------------------------------
# 5. Bluetooth / GPS  (DragonOS already has bluez + gpsd; fill gaps only)
# ---------------------------------------------------------------------
say "Bluetooth / GPS (gap-fill only)…"
have bluetoothctl || ensure bluetoothctl bluez bluez-tools
have gpspipe      || apt_try gpsd-clients gpsd-tools || warn "gpsd-clients fill failed"

# ---------------------------------------------------------------------
# 6. SDR  — DragonOS owns this. Do NOT reinstall rtl-sdr/hackrf/rtl_433/gqrx.
#    Only add dump1090 (ADS-B) if it's missing. Dashboard unlocks SDR
#    features at runtime when a dongle/HackRF/AIO board is attached.
# ---------------------------------------------------------------------
say "SDR: leaving DragonOS stack intact; only filling ADS-B decoder…"
for t in rtl_sdr hackrf_info rtl_433 gqrx; do
  have "$t" && say "  present (kept): $t" || warn "  unexpectedly missing: $t"
done
if have dump1090 || have dump1090-fa; then
  say "skip: dump1090 present"
else
  apt_try dump1090-fa || apt_try dump1090-mutability || warn "dump1090 not in repo — ADS-B decoder optional; add later."
fi

# --- v20 SDR companion stack (PortaPack/HackRF + NooElec dongles) ---------
say "SDR companion: SoapySDR + remote share, rtl tools, audio, python-serial…"
# SoapySDR core + modules (rtl_433 -d driver=hackrf, SoapySDRUtil --find, remote share)
ensure SoapySDRUtil soapysdr-tools
apt_try soapysdr-module-hackrf soapysdr-module-rtlsdr soapysdr-module-all >>"$LOG" 2>&1 \
  || warn "  some SoapySDR modules failed (HackRF/RTL via Soapy may be limited)"
ensure SoapySDRServer soapyremote-server
# Debian auto-enables soapyremote-server (exposes every SDR to the LAN). Keep it
# installed but OFF — the PORTAPACK tab's "Share radios" button toggles it.
systemctl disable --now soapyremote-server >/dev/null 2>&1 || true
# rtl_eeprom / rtl_power / rtl_fm come with rtl-sdr (DragonOS has it; gap-fill)
ensure rtl_eeprom rtl-sdr
ensure rtl_power rtl-sdr
# speaker output for rtl_fm / OP25 (46.460 dispatch listener)
ensure aplay alsa-utils
# PortaPack Mayhem serial shell (SD pull, screen mirror)
python3 -c 'import serial' 2>/dev/null && say "skip: python3-serial present" || apt_try python3-serial || warn "python3-serial failed"
# readsb/dump1090 --write-json consumers + misc
apt_try python3-psutil >>"$LOG" 2>&1 || true

# OP25 (headless P25 trunking) — DragonOS usually ships it; detect, don't build.
OP25_RX="$(ls /usr/src/op25/op25/gr-op25_repeater/apps/rx.py /usr/src/*op25*/op25/gr-op25_repeater/apps/rx.py \
             ${RUN_HOME}/op25/op25/gr-op25_repeater/apps/rx.py /opt/op25/op25/gr-op25_repeater/apps/rx.py 2>/dev/null | head -n1)"
if [[ -n "$OP25_RX" ]]; then
  say "  OP25 found: $OP25_RX"
else
  warn "  OP25 (rx.py) not found — the P25 tab will use SDRTrunk only. To add OP25 later: git clone https://github.com/boatbod/op25 ~/op25 && cd ~/op25 && ./install.sh"
fi

# SDRTrunk (GUI P25 trunking, bundled JRE) — download the linux-aarch64 release if absent
SDRT_BIN="$(ls /opt/sdrtrunk*/bin/sdr-trunk /opt/sdr-trunk*/bin/sdr-trunk /usr/src/sdr-trunk*/bin/sdr-trunk \
              ${RUN_HOME}/sdr-trunk*/bin/sdr-trunk ${RUN_HOME}/sdrtrunk*/bin/sdr-trunk 2>/dev/null | head -n1)"
if [[ -n "$SDRT_BIN" ]] || have sdrtrunk; then
  say "  SDRTrunk present: ${SDRT_BIN:-$(command -v sdrtrunk)}"
else
  say "  Fetching SDRTrunk (linux-aarch64) from GitHub…"
  SDRT_URL="$(curl -fsSL -H 'User-Agent: tunnel-rat' https://api.github.com/repos/DSheirer/sdrtrunk/releases/latest 2>/dev/null \
             | jq -r '.assets[]? | select(.name|test("linux-aarch64.*\\.zip$")) | .browser_download_url' | head -n1)"
  if [[ -n "$SDRT_URL" && "$SDRT_URL" != "null" ]]; then
    mkdir -p /opt && cd /opt \
      && curl -fsSL -o /tmp/sdrtrunk.zip "$SDRT_URL" \
      && unzip -qo /tmp/sdrtrunk.zip -d /opt \
      && SDRT_BIN="$(ls /opt/sdr-trunk*/bin/sdr-trunk 2>/dev/null | head -n1)" \
      && chmod +x "$SDRT_BIN" && ln -sfn "$SDRT_BIN" /usr/local/bin/sdrtrunk \
      && say "  SDRTrunk installed: $SDRT_BIN (launcher: sdrtrunk)" \
      || warn "  SDRTrunk download/unpack failed — install it by hand under /opt/sdr-trunk-*/"
    rm -f /tmp/sdrtrunk.zip; cd "$OLDPWD" 2>/dev/null || true
  else
    warn "  Could not resolve the SDRTrunk release URL (offline?) — P25 trunking will need SDRTrunk or OP25 installed manually"
  fi
fi
# SDRTrunk / dongles want the RTL kernel DVB driver out of the way (DragonOS already does this; harmless)
# A plain "blacklist" still lets udev modalias-load the DVB driver (seen on the
# CM4: rtl_fm had to "Detach kernel driver" every run and the dongle wedged).
# Use install-to-/bin/false as well, and unload it right now.
printf 'blacklist dvb_usb_rtl28xxu\nblacklist rtl2832\nblacklist rtl2830\nblacklist rtl2832_sdr\ninstall dvb_usb_rtl28xxu /bin/false\ninstall rtl2832 /bin/false\ninstall rtl2832_sdr /bin/false\n' \
  > /etc/modprobe.d/blacklist-rtl-sdr.conf
rmmod dvb_usb_rtl28xxu rtl2832_sdr rtl2832 rtl2830 >/dev/null 2>&1 || true
# HackRF + RTL udev access for the run user (dashboard runs as root, but
# SDRTrunk/gqrx run as the desktop user)
cat > /etc/udev/rules.d/61-tunnel-rat-sdr.rules <<'UDEV'
# HackRF One / PortaPack in SDR mode
SUBSYSTEM=="usb", ATTR{idVendor}=="1d50", ATTR{idProduct}=="6089", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="1d50", ATTR{idProduct}=="cc15", MODE="0666", GROUP="plugdev"
# RTL2832U dongles (NooElec Nano 3 / SMArt v5)
SUBSYSTEM=="usb", ATTR{idVendor}=="0bda", ATTR{idProduct}=="2832", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="0bda", ATTR{idProduct}=="2838", MODE="0666", GROUP="plugdev"
UDEV
usermod -aG plugdev,audio "$RUN_USER" 2>/dev/null || true
udevadm control --reload-rules >/dev/null 2>&1 || true

# Kismet ships with DragonOS
have kismet && say "skip: kismet already present" || ensure kismet kismet

# ---------------------------------------------------------------------
# 6b. Kismet group  (wardrive tab + web UI run without root fuss)
# ---------------------------------------------------------------------
if getent group kismet >/dev/null 2>&1; then
  usermod -aG kismet "$RUN_USER" 2>/dev/null && say "Added $RUN_USER to 'kismet' group" || true
fi

# ---------------------------------------------------------------------
# 7. Project layout  (the /opt/tunnel-rat tree the dashboard expects)
# ---------------------------------------------------------------------
say "Creating project directories…"
mkdir -p "$BUILD_DIR" "$OPT_DIR" "$STATE_DIR" \
         "$VENDOR_DIR" "$CONFIG_DIR" "$PAYLOAD_DIR" "$SCRIPTS_DIR" "$BG_DIR" \
         "$CAP_DIR"/{wifi,bluetooth,sdr,adsb,inline,misc,portapack/sd,logs} \
         "${OPT_DIR}/trunk" "${OPT_DIR}/firmware"
chown -R "$RUN_USER":"$RUN_USER" "$BUILD_DIR" "$STATE_DIR" "$OPT_DIR"

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

# --- dashboard (ported 1:1 from the NanoPi v19) ---
if [[ -f "${SRC_DIR}/tunnel-rat-uconsole-dashboard.py" ]]; then
  install -m 0755 -o "$RUN_USER" -g "$RUN_USER" \
    "${SRC_DIR}/tunnel-rat-uconsole-dashboard.py" \
    "${BUILD_DIR}/tunnel-rat-uconsole-dashboard.py"
  say "Dashboard installed -> ${BUILD_DIR}/"
else
  die "tunnel-rat-uconsole-dashboard.py not found next to the installer. Keep the package folder together and re-run."
fi

# --- companion scripts (the dashboard buttons shell out to these) ---
# Prefer the user's own NanoPi copies if they dropped them in companions/,
# otherwise install the uConsole defaults shipped in the package.
_put() {  # _put <path-under-companions> <dest> <owner>
  local src="${SRC_DIR}/companions/$1" dst="$2" own="$3"
  if [[ -f "$src" ]]; then
    install -m 0755 -o "$own" -g "$own" "$src" "$dst" && say "  companion: $(basename "$dst")"
  else
    warn "  companion missing from package: $1 (that button will not work)"
  fi
}
# /opt/tunnel-rat/  (shared helper lib + payloads + auto radio watcher)
_put tr-lib.sh                      "${OPT_DIR}/tr-lib.sh"                 "$RUN_USER"
_put tunnel-rat-radio.sh            "${OPT_DIR}/tunnel-rat-radio.sh"       "$RUN_USER"
_put payloads/sightings-tracker.sh  "${PAYLOAD_DIR}/sightings-tracker.sh" "$RUN_USER"
# ~/tunnel-rat-build/  (dashboard calls these as ~/tunnel-rat-build/*.sh)
_put net-defense.sh                 "${BUILD_DIR}/net-defense.sh"          "$RUN_USER"
_put deauth.sh                      "${BUILD_DIR}/deauth.sh"               "$RUN_USER"
_put wardrive-logger.sh             "${BUILD_DIR}/wardrive-logger.sh"      "$RUN_USER"
_put rogue-ap.sh                    "${BUILD_DIR}/rogue-ap.sh"             "$RUN_USER"

# v22 parity companions — the dashboard (root) calls these directly from /opt.
_put tunnel-rat-uconsole-comms.py            "${OPT_DIR}/tunnel-rat-uconsole-comms.py"            "$RUN_USER"
_put tunnel-rat-uconsole-ratmail-listener.py "${OPT_DIR}/tunnel-rat-uconsole-ratmail-listener.py" "$RUN_USER"
_put tunnel-rat-uconsole-burn.sh             "${OPT_DIR}/tunnel-rat-uconsole-burn.sh"             "$RUN_USER"
_put tunnel-rat-uconsole-bundle.py           "${OPT_DIR}/tunnel-rat-uconsole-bundle.py"           "$RUN_USER"
_put tunnel-rat-uconsole-sched.py            "${OPT_DIR}/tunnel-rat-uconsole-sched.py"            "$RUN_USER"
_put tunnel-rat-uconsole-jamdet.py           "${OPT_DIR}/tunnel-rat-uconsole-jamdet.py"           "$RUN_USER"
_put tunnel-rat-uconsole-voice.py            "${OPT_DIR}/tunnel-rat-uconsole-voice.py"            "$RUN_USER"
_put tunnel-rat-uconsole-youtube.py          "${OPT_DIR}/tunnel-rat-uconsole-youtube.py"          "$RUN_USER"
_put tunnel-rat-uconsole-pipack.py           "${OPT_DIR}/tunnel-rat-uconsole-pipack.py"           "$RUN_USER"
_put tunnel-rat-uconsole-games.sh            "${OPT_DIR}/tunnel-rat-uconsole-games.sh"            "$RUN_USER"
chmod +x "${OPT_DIR}"/tunnel-rat-uconsole-*.sh "${OPT_DIR}"/tunnel-rat-uconsole-*.py 2>/dev/null || true

# The dashboard shells to ~/tunnel-rat-build/*.sh. The service sets HOME to
# the run user above, but if the dashboard is ever launched as root (HOME=/root),
# mirror the build dir there too so those buttons still resolve.
if [[ "$RUN_HOME" != "/root" ]]; then
  ln -sfn "$BUILD_DIR" /root/tunnel-rat-build 2>/dev/null || true
fi

# --- vendor libs (make PGP tab + web terminal work fully offline) ---
for v in openpgp.min.js xterm.min.js xterm.min.css; do
  if [[ -f "${SRC_DIR}/vendor/$v" ]]; then
    install -m 0644 -o "$RUN_USER" -g "$RUN_USER" "${SRC_DIR}/vendor/$v" "${VENDOR_DIR}/$v" && say "  vendor: $v"
  else
    warn "  vendor lib missing from package: $v"
  fi
done

# --- theme background art (per-theme tinted rats; served by /bg/<name>) ---
if [[ -d "${SRC_DIR}/backgrounds" ]]; then
  for bg in "${SRC_DIR}/backgrounds/"*.jpg; do
    [[ -f "$bg" ]] || continue
    install -m 0644 -o "$RUN_USER" -g "$RUN_USER" "$bg" "${BG_DIR}/$(basename "$bg")" \
      && say "  background: $(basename "$bg")"
  done
fi

# --- config seeds (never clobber the user's own edits on a re-run) ---
if [[ -f "${SRC_DIR}/companions/surveillance_ouis.txt" && ! -f "${CONFIG_DIR}/surveillance_ouis.txt" ]]; then
  install -m 0644 -o "$RUN_USER" -g "$RUN_USER" \
    "${SRC_DIR}/companions/surveillance_ouis.txt" "${CONFIG_DIR}/surveillance_ouis.txt"
fi
if [[ ! -f "${CONFIG_DIR}/radios.json" ]]; then
  # Radio Manager defaults: nothing assigned yet; the dashboard fills this
  # as you give the NooElec dongles jobs. (Keyed by dongle serial.)
  printf '{\n  "assign": {},\n  "names": {}\n}\n' > "${CONFIG_DIR}/radios.json"
fi
if [[ ! -f "${CONFIG_DIR}/surveillance_aircraft.txt" ]]; then
  # RADAR tab aircraft watchlist: ICAO hex or callsign/N-number, then a label.
  printf '# ICAO hex or callsign/N-number, then a label. One per line.\n# Seed it from community law-enforcement / surveillance aircraft lists.\n' \
    > "${CONFIG_DIR}/surveillance_aircraft.txt"
fi
if [[ ! -f "${CONFIG_DIR}/known-devices.txt" ]]; then
  : > "${CONFIG_DIR}/known-devices.txt"
  chown "$RUN_USER":"$RUN_USER" "${CONFIG_DIR}/known-devices.txt"
fi
chown -R "$RUN_USER":"$RUN_USER" "$OPT_DIR"

# --- API key the dashboard bakes into its page (stable across re-runs) ---
if [[ ! -f "$API_KEY_FILE" ]]; then
  { tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 40; echo; } > "$API_KEY_FILE" 2>/dev/null \
    || echo "tunnelrat-$(date +%s)" > "$API_KEY_FILE"
  chmod 600 "$API_KEY_FILE"; chown "$RUN_USER":"$RUN_USER" "$API_KEY_FILE"
fi
API_KEY="$(cat "$API_KEY_FILE" 2>/dev/null)"; API_KEY="${API_KEY:-tunnelrat-change-me}"

# ---------------------------------------------------------------------
# 8. SSH login banner (ecosystem branding)
# ---------------------------------------------------------------------
say "Installing SSH login banner…"
cat > /etc/update-motd.d/00-tunnel-rat <<'MOTD'
#!/bin/sh
printf '\033[0;32m'
figlet -w 120 "TUNNEL RAT" 2>/dev/null || echo "TUNNEL R.A.T."
printf '   uConsole Edition (DragonOS) - field command unit\033[0m\n\n'
MOTD
chmod +x /etc/update-motd.d/00-tunnel-rat

# ---------------------------------------------------------------------
# 9. PortaPack (Mayhem) udev rule -> stable /dev/portapack, ModemManager off
#    Matches the NanoPi rule so the PORTAPACK tab works the same way.
# ---------------------------------------------------------------------
say "Installing PortaPack udev rule (/dev/portapack)…"
cat > /etc/udev/rules.d/60-tunnel-rat-portapack.rules <<'UDEV'
# H4M PortaPack / HackRF (OpenMoko VID 1d50). In Mayhem mode the device shows
# a USB serial console (ttyACM*); give it a stable name and keep ModemManager
# from grabbing it so the dashboard can drive it.
SUBSYSTEM=="tty", ATTRS{idVendor}=="1d50", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", KERNEL=="ttyACM*", ATTRS{idVendor}=="1d50", MODE="0660", GROUP="dialout", SYMLINK+="portapack"
UDEV
udevadm control --reload-rules >/dev/null 2>&1 || true
udevadm trigger >/dev/null 2>&1 || true
if [[ -e /dev/portapack ]]; then say "  PortaPack present at /dev/portapack (Mayhem mode)"; else warn "  No PortaPack now — it'll appear at /dev/portapack when plugged in (Mayhem mode)"; fi

# ---------------------------------------------------------------------
# 10. hostapd AP staged but DISABLED (wlan0 is your only radio/uplink)
# ---------------------------------------------------------------------
say "Staging '${AP_SSID}' AP (disabled by default)…"
mkdir -p /etc/hostapd
cat > /etc/hostapd/tunnel-rat-ap.conf <<EOF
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
wpa_passphrase=tunnelrat
EOF
chmod 600 /etc/hostapd/tunnel-rat-ap.conf
cat > /etc/systemd/system/tunnel-rat-ap.service <<EOF
[Unit]
Description=Tunnel R.A.T. uConsole access point (hostapd)
After=network.target
[Service]
ExecStartPre=/sbin/ip addr add ${AP_ADDR}/24 dev ${AP_IFACE}
ExecStart=/usr/sbin/hostapd /etc/hostapd/tunnel-rat-ap.conf
ExecStopPost=/sbin/ip addr del ${AP_ADDR}/24 dev ${AP_IFACE}
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl disable tunnel-rat-ap >/dev/null 2>&1 || true
warn "AP '${AP_SSID}' is OFF. Enabling it will take wlan0 off your home WiFi."

# ---------------------------------------------------------------------
# 11. sudoers for the dashboard user (buttons that need root)
# ---------------------------------------------------------------------
say "Writing sudoers rules…"
cat > /etc/sudoers.d/tunnel-rat <<EOF
${RUN_USER} ALL=(root) NOPASSWD: /usr/bin/systemctl, /usr/sbin/hostapd, /usr/bin/kismet, /usr/bin/bettercap, /usr/local/bin/bettercap, /usr/bin/suricata, /usr/bin/tcpdump, /usr/bin/nmap, /usr/sbin/airmon-ng, /usr/sbin/aireplay-ng, /usr/sbin/airodump-ng, /usr/bin/hcxdumptool, /usr/bin/rtl_test, /usr/bin/rtl_433, /usr/local/bin/hackrf_info, /usr/bin/hackrf_info, /sbin/ip, /usr/sbin/rfkill, /usr/sbin/iptables, /usr/sbin/dnsmasq, /usr/bin/tcpkill, /usr/sbin/shutdown, /usr/sbin/reboot, /usr/bin/bash ${BUILD_DIR}/*.sh, /usr/bin/bash ${PAYLOAD_DIR}/*.sh
EOF
chmod 440 /etc/sudoers.d/tunnel-rat
visudo -cf /etc/sudoers.d/tunnel-rat >/dev/null 2>&1 || die "sudoers syntax error."

# PortaPack (Mayhem) serial control needs the dashboard user in 'dialout'
usermod -aG dialout "$RUN_USER" 2>/dev/null || true

# ---------------------------------------------------------------------
# 11b. Auto radio-role service  (NanoPi-style dual-radio behaviour)
#      No USB adapter -> wlan0 = Wi-Fi client. Adapter plugged in -> wlan0
#      becomes the tunnel-rat AP and the adapter is uplink + scanning.
# ---------------------------------------------------------------------
if [[ -f "${OPT_DIR}/tunnel-rat-radio.sh" ]]; then
  say "Installing auto radio-role watcher (tunnel-rat-radio.service)…"
  chmod +x "${OPT_DIR}/tunnel-rat-radio.sh"
  cat > /etc/systemd/system/tunnel-rat-radio.service <<EOF
[Unit]
Description=Tunnel R.A.T. auto radio role (wlan0 client, or AP when a USB Wi-Fi adapter is present)
After=NetworkManager.service
Wants=NetworkManager.service
[Service]
Environment=TR_AP_IFACE=${AP_IFACE}
Environment=TR_AP_CON=tunnel-rat-ap
ExecStart=${OPT_DIR}/tunnel-rat-radio.sh
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  # Installed OFF by default — wlan0 stays a Wi-Fi client; the user turns the
  # auto radio-role switch (and thus the tunnel-rat AP) on from the WiFi tab.
  systemctl disable --now tunnel-rat-radio >/dev/null 2>&1 || true
  say "  auto radio watcher installed (OFF by default — toggle on from the WiFi tab)"
fi

# ---------------------------------------------------------------------
# 12. Dashboard systemd service  ->  tunnel-rat.service  (NanoPi parity)
#     The dashboard's own "services" button checks `systemctl is-active
#     tunnel-rat`, so the unit is named tunnel-rat (not -dashboard).
# ---------------------------------------------------------------------
say "Installing dashboard service (tunnel-rat.service)…"
# retire the old name from earlier uConsole builds
systemctl disable --now tunnel-rat-dashboard >/dev/null 2>&1 || true
rm -f /etc/systemd/system/tunnel-rat-dashboard.service
cat > /etc/systemd/system/tunnel-rat.service <<EOF
[Unit]
Description=Tunnel R.A.T. Dashboard (uConsole / DragonOS)
After=network.target
[Service]
# Runs as root, like the NanoPi build: the tool buttons (bettercap, Responder,
# aircrack, hcxdumptool, deauth, …) open raw sockets and need root — running as
# a normal user gives "permission denied". HOME is pinned below so
# ~/tunnel-rat-build/*.sh and captures still resolve in the user's home.
User=root
WorkingDirectory=${BUILD_DIR}
ExecStart=/usr/bin/python3 ${BUILD_DIR}/tunnel-rat-uconsole-dashboard.py
Restart=on-failure
RestartSec=3
Environment=HOME=${RUN_HOME}
Environment=TR_DEVICE=${DEVICE_NAME}
Environment=TR_AP_IFACE=${AP_IFACE}
Environment=TR_RUN_USER=${RUN_USER}
Environment=TR_DISPLAY=:0
Environment=TUNNEL_RAT_API_KEY=${API_KEY}
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable tunnel-rat >/dev/null 2>&1 || true

# ---------------------------------------------------------------------
# 12b. Parity services — Rat Mail listener (port 8765) + unattended scheduler
# ---------------------------------------------------------------------
say "Parity services (Rat Mail listener + scheduler)…"
mkdir -p "${OPT_DIR}/comms/inbox" "${OPT_DIR}/pgp/gnupg" "${OPT_DIR}/sched" \
         "${OPT_DIR}/evidence" "${CAP_DIR}/jamdet"
chmod 700 "${OPT_DIR}/pgp/gnupg" 2>/dev/null || true
chown -R "$RUN_USER":"$RUN_USER" "${OPT_DIR}/comms" "${OPT_DIR}/sched" \
         "${OPT_DIR}/evidence" 2>/dev/null || true

cat > /etc/systemd/system/tunnel-rat-ratmail.service <<EOF
[Unit]
Description=Tunnel R.A.T. Rat Mail listener (uConsole)
After=network.target
[Service]
ExecStart=/usr/bin/python3 ${OPT_DIR}/tunnel-rat-uconsole-ratmail-listener.py
Restart=on-failure
RestartSec=4
Environment=TR_GNUPGHOME=${OPT_DIR}/pgp/gnupg
Environment=TR_MAIL_INBOX=${OPT_DIR}/comms/inbox
Environment=TR_MAIL_NAME=${OPT_DIR}/comms/myname
[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/tunnel-rat-sched.service <<EOF
[Unit]
Description=Tunnel R.A.T. scheduled-scan dispatcher (uConsole)
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 ${OPT_DIR}/tunnel-rat-uconsole-sched.py run
EOF
cat > /etc/systemd/system/tunnel-rat-sched.timer <<EOF
[Unit]
Description=Run Tunnel R.A.T. scheduled scans every 5 minutes
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now tunnel-rat-ratmail >/dev/null 2>&1 || true
systemctl enable --now tunnel-rat-sched.timer >/dev/null 2>&1 || true

# ---------------------------------------------------------------------
# 13. Desktop launcher (keeps your LXDE desktop; opens the dashboard)
# ---------------------------------------------------------------------
say "Adding desktop launcher…"
TR_ICON="${BUILD_DIR}/tunnel-rat-icon.png"
if [[ -f "${SRC_DIR}/tunnel-rat-icon.png" ]]; then
  install -m 0644 -o "$RUN_USER" -g "$RUN_USER" "${SRC_DIR}/tunnel-rat-icon.png" "$TR_ICON"
fi
mkdir -p "${RUN_HOME}/.local/share/applications" "${RUN_HOME}/Desktop"
LAUNCH="[Desktop Entry]
Type=Application
Name=Tunnel R.A.T.
Comment=Open the Tunnel R.A.T. dashboard
Exec=chromium --app=http://127.0.0.1:${DASH_PORT}
Icon=${TR_ICON}
Terminal=false
Categories=Network;Security;"
printf '%s\n' "$LAUNCH" > "${RUN_HOME}/.local/share/applications/tunnel-rat.desktop"
printf '%s\n' "$LAUNCH" > "${RUN_HOME}/Desktop/tunnel-rat.desktop"
chmod +x "${RUN_HOME}/Desktop/tunnel-rat.desktop" 2>/dev/null || true
chown -R "$RUN_USER":"$RUN_USER" "${RUN_HOME}/.local/share/applications/tunnel-rat.desktop" \
         "${RUN_HOME}/Desktop/tunnel-rat.desktop" 2>/dev/null || true

# ---------------------------------------------------------------------
# 14. Boot-straight-into-dashboard KIOSK — staged but NOT enabled.
# ---------------------------------------------------------------------
say "Staging optional kiosk (disabled)…"
cat > /usr/local/bin/tunnel-rat-kiosk <<EOF
#!/usr/bin/env bash
URL="http://127.0.0.1:${DASH_PORT}"
exec chromium --kiosk --noerrdialogs --disable-infobars --app="\$URL" --ozone-platform=wayland
EOF
chmod +x /usr/local/bin/tunnel-rat-kiosk
cat > /etc/systemd/system/tunnel-rat-kiosk.service <<EOF
[Unit]
Description=Tunnel R.A.T. uConsole kiosk (boot into dashboard)
After=tunnel-rat.service
Wants=tunnel-rat.service
Conflicts=lightdm.service
[Service]
User=${RUN_USER}
PAMName=login
TTYPath=/dev/tty1
ExecStart=/usr/bin/cage -- /usr/local/bin/tunnel-rat-kiosk
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl disable tunnel-rat-kiosk >/dev/null 2>&1 || true

# ---------------------------------------------------------------------
# 15. Start the dashboard now
# ---------------------------------------------------------------------
if [[ -f "${BUILD_DIR}/tunnel-rat-uconsole-dashboard.py" ]]; then
  systemctl restart tunnel-rat >/dev/null 2>&1 || true
  sleep 2
  if systemctl is-active --quiet tunnel-rat; then
    say "Dashboard service is RUNNING."
  else
    warn "Dashboard did not start — check: journalctl -u tunnel-rat -n 40"
  fi
fi

IP="$(ip -o -f inet addr show 2>/dev/null | awk '$2!="lo"{print $4}' | cut -d/ -f1 | head -n1)"
echo
say "=============================================================="
say " TUNNEL R.A.T. — uConsole Edition installed."
say " Dashboard : http://127.0.0.1:${DASH_PORT}   (also http://${IP:-<device-ip>}:${DASH_PORT})"
say "             or the 'Tunnel R.A.T.' desktop icon on the uConsole"
say " Service   : sudo systemctl {status|restart} tunnel-rat"
say " Desktop   : KEPT (LXDE). No kiosk takeover."
say " PortaPack : plug in via USB-C in Mayhem mode -> PORTAPACK tab (SD pull, firmware, Soapy share)"
say " Radios    : RADIO tab -> Radio Manager: give the NooElec dongles jobs (radar/adsb/ism/trunk/tripwire/fm)"
say " Radar     : RADAR tab -> SDR layers: sub-GHz devices (TPMS), aircraft overhead (orbit flag), RF tripwire, RF hunt"
say " P25/EMS   : RADIO tab -> CC HUNT, then SDRTrunk / OP25; or one-tap 46.460 MHz BCo dispatch"
say " Kismet    : WARDRIVE tab (kismet) + terminal; $RUN_USER is in the kismet group"
say " PGP / term: work offline (openpgp + xterm bundled in /opt/tunnel-rat/vendor)"
say "--------------------------------------------------------------"
say " Optional — boot straight into the dashboard (replaces desktop boot):"
say "   sudo systemctl disable lightdm && sudo systemctl enable tunnel-rat-kiosk && sudo reboot"
say " Undo kiosk:  sudo systemctl disable tunnel-rat-kiosk && sudo systemctl enable lightdm && sudo reboot"
say "=============================================================="
