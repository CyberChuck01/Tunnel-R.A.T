#!/usr/bin/env python3
# =============================================================================
#  TUNNEL R.A.T. — Local TUI  ·  CardputerZero Edition
#  Runs on the built-in LCD via the M5 APPLaunch launcher (TERM=vt100, mono)
#  or over SSH (color). Self-detecting: only shows actions whose tool is
#  actually installed, and picks whatever WiFi interface exists.
#
#  Controls:  ↑/↓ or j/k move · Enter select · q/Backspace back · Q quit
#  Authorized testing only.
# =============================================================================
import curses, os, re, subprocess, textwrap, shutil, time
from pathlib import Path

INSTALL_DIR = Path(os.environ.get("TR_INSTALL_DIR", "/opt/tunnel-rat"))
SCRIPTS_DIR = INSTALL_DIR / "scripts"
CAPTURES_DIR = INSTALL_DIR / "captures"
CAPTURE_WRAP = INSTALL_DIR / "tr-capture.sh"
DEVICE      = os.environ.get("TR_DEVICE", "cardputerzero")
DASH_PORT   = os.environ.get("TR_PORT", "8080")
AP_ADDR     = os.environ.get("TR_AP_ADDR", "192.168.50.1")
THEME_FILE  = INSTALL_DIR / "config" / "theme"
CONFIRM_FILE = INSTALL_DIR / "config" / "confirm"
RADAR_WRAP   = INSTALL_DIR / "tr-radar.sh"
VENV_PY      = INSTALL_DIR / "venv" / "bin" / "python"
COMMS_CLI    = INSTALL_DIR / f"tr-comms-{DEVICE}.py"
MEDIA_CLI    = INSTALL_DIR / f"tr-media-{DEVICE}.py"
VOICE_CLI    = INSTALL_DIR / f"tr-voice-{DEVICE}.py"
NFC_CLI      = INSTALL_DIR / f"tr-nfc-{DEVICE}.py"
IR_CLI       = INSTALL_DIR / f"tr-ir-{DEVICE}.py"
# M5Stack cap apps (full-screen LCD GUIs that drive the CC1101/NFC + LoRa caps)
CAP_APPS = {
    "nfc":  "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-NFC",
    "subg": "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-CC1101-SubG-Chat",
    "lora": "/usr/share/Cap-LoRa-1262/bin/Cap-LoRa-1262",
    "gps":  "/usr/share/APPLaunch/bin/M5CardputerZero-Cap-LoRa-1262-GPS",
}

BANNER = "TUNNEL R.A.T. · CardputerZero"

def have(cmd):
    return shutil.which(cmd) is not None

def wlan_iface():
    """First WiFi interface present; prefer a USB adapter (wlan1) over onboard."""
    try:
        nets = sorted(os.listdir("/sys/class/net"))
    except Exception:
        nets = []
    wl = [n for n in nets if n.startswith("wlan")]
    for pref in ("wlan1", "wlan0"):
        if pref in wl:
            return pref
    return wl[0] if wl else "wlan0"

WIFI = wlan_iface()

def read_theme():
    try:
        t = THEME_FILE.read_text().strip()
        return t if t in ("red", "green") else "red"
    except Exception:
        return "red"

THEME = read_theme()
def theme_color():
    return curses.COLOR_RED if THEME == "red" else curses.COLOR_GREEN

def read_confirm():
    """Command-confirmation toggle (default ON): ask before each command runs."""
    try:
        return CONFIRM_FILE.read_text().strip() != "off"
    except Exception:
        return True
CONFIRM = read_confirm()

# ---------------------------------------------------------------------------
#  Menu model.  Each entry: (label, argv, need)
#    need = a program that must exist for the entry to show (None = always).
#    argv[0] of "__script__" runs SCRIPTS_DIR/<name>; other __tokens__ are verbs.
#  At launch the menu is filtered to what's installed, so missing tools
#  (kismet/zeek/dump1090/… on repos that lack them) simply don't appear.
# ---------------------------------------------------------------------------
RAW_MENU = {
    "Offensive": [
        ("nmap my subnet (ping)", ["__nmap_self__"], "nmap"),
        ("nmap AP subnet (ping)", ["__nmap_ap__"], "nmap"),
        ("nmap services (1 host)", ["__nmap_host__", "sv"], "nmap"),
        ("nmap top-ports (1 host)", ["__nmap_host__", "ports"], "nmap"),
        ("arp table",      ["arp", "-a"], "arp"),
        ("port-terminator",["__script__", "port-terminator.sh"], "__script__"),
        ("stream-killer",  ["__script__", "stream-killer.sh"], "__script__"),
        ("isolate-regex",  ["__script__", "isolate-regex.sh"], "__script__"),
    ],
    "Defensive": [
        ("suricata start", ["systemctl", "start", "suricata"], "suricata"),
        ("suricata stop",  ["systemctl", "stop", "suricata"], "suricata"),
        ("suricata status",["systemctl", "--no-pager", "status", "suricata"], "suricata"),
        ("zeek start",     ["systemctl", "start", "zeek"], "zeek"),
        ("zeek stop",      ["systemctl", "stop", "zeek"], "zeek"),
        ("clamav scan ~",  ["clamscan", "-r", "-i", os.path.expanduser("~")], "clamscan"),
        ("fail2ban status",["fail2ban-client", "status"], "fail2ban-client"),
    ],
    "Bluetooth": [
        ("controllers",     ["bluetoothctl", "list"], "bluetoothctl"),
        ("adapter info",    ["bluetoothctl", "show"], "bluetoothctl"),
        ("power on",        ["bluetoothctl", "power", "on"], "bluetoothctl"),
        ("scan 15s (all)",  ["__btscan__", "auto"], "bluetoothctl"),
        ("scan 15s (LE)",   ["__btscan__", "le"], "bluetoothctl"),
        ("scan 15s (classic)", ["__btscan__", "bredr"], "bluetoothctl"),
        ("known devices",   ["bluetoothctl", "devices"], "bluetoothctl"),
        ("device info (MAC)", ["__btinfo__"], "bluetoothctl"),
    ],
    "SDR": [
        ("rtl probe",         ["rtl_test", "-t"], "rtl_test"),
        ("scan FM 88-108",    ["__sdr_scan__", "88M", "108M"], "rtl_power"),
        ("scan EMS/PS VHF 150-174", ["__sdr_scan__", "150M", "174M"], "rtl_power"),
        ("scan EMS/PS UHF 450-470", ["__sdr_scan__", "450M", "470M"], "rtl_power"),
        ("scan EMS Med 462-468", ["__sdr_scan__", "462M", "468M"], "rtl_power"),
        ("scan 433 band",     ["__sdr_scan__", "430M", "440M"], "rtl_power"),
        ("scan (enter MHz)",  ["__sdr_scan2__"], "rtl_power"),
        ("listen NFM (enter MHz)", ["__listen__"], "rtl_fm"),
        ("listen WFM broadcast (enter MHz)", ["__listen_wfm__"], "rtl_fm"),
        ("ADS-B start",       ["systemctl", "start", "dump1090-fa"], "dump1090-fa"),
        ("hackrf info",       ["hackrf_info"], "hackrf_info"),
    ],
    "Radar": [
        ("open radar (WiFi+BT)", ["__radar__"], "nmcli"),
        ("radar help",           ["__radarhelp__"], None),
    ],
    "Comms": [
        ("init vault",      ["__comms__", "init"],    "__comms__"),
        ("unlock",          ["__comms__", "unlock"],  "__comms__"),
        ("my key (whoami)", ["__comms__", "whoami"],  "__comms__"),
        ("contacts",        ["__comms__", "contacts"],"__comms__"),
        ("add contact",     ["__comms__", "add"],     "__comms__"),
        ("inbox",           ["__comms__", "inbox"],   "__comms__"),
        ("send message",    ["__comms__", "send"],    "__comms__"),
        ("lock",            ["__comms__", "lock"],    "__comms__"),
    ],
    "Voice": [
        ("record + send (10s)", ["__voice__", "send"],  "__voice__"),
        ("voice inbox",         ["__voice__", "inbox"], "__voice__"),
        ("play a clip",         ["__voice__", "play"],  "__voice__"),
        ("mic test (rec+play)", ["__voice__", "rec"],   "__voice__"),
    ],
    "NFC": [
        ("NFC reader (cap)",    ["__cap__", "nfc"],   "__cap__"),
        ("reader status (USB)", ["__nfc__", "info"],  "__nfc__"),
        ("read a tag (USB)",    ["__nfc__", "poll"],  "__nfc__"),
        ("write text (USB)",    ["__nfc__", "write"], "__nfc__"),
        ("share my contact",    ["__nfc__", "share"], "__nfc__"),
        ("grab contact from tag", ["__nfc__", "grab"], "__nfc__"),
    ],
    "Sub-GHz": [
        ("SubG chat (cap)",     ["__cap__", "subg"],  "__cap__"),
    ],
    "LoRa": [
        ("LoRa (cap)",          ["__cap__", "lora"],  "__cap__"),
    ],
    "GPS": [
        ("GPS (cap)",           ["__cap__", "gps"],   "__cap__"),
    ],
    "IR": [
        ("ir devices (info)",   ["__ir__", "info"],   "__ir__"),
        ("learn a button",      ["__ir__", "learn"],  "__ir__"),
        ("send a button",       ["__ir__", "send"],   "__ir__"),
        ("saved captures",      ["__ir__", "list"],   "__ir__"),
        ("send IR message",     ["__ir__", "msg"],    "__ir__"),
        ("listen for IR",       ["__ir__", "listen"], "__ir__"),
    ],
    "Wardriving": [
        ("kismet start",   ["systemctl", "start", "kismet"], "kismet"),
        ("kismet stop",    ["systemctl", "stop", "kismet"], "kismet"),
        ("gps sample",     ["timeout", "5", "gpspipe", "-w", "-n", "8"], "gpspipe"),
        ("wifi scan",      ["__wifiscan__"], "iw"),
        ("monitor mode",   ["__monitor__"], "airmon-ng"),
    ],
    "Capture": [
        ("tcpdump 30s (iface)",   ["__pcap__"], "tcpdump"),
        ("BT HCI capture 30s",    ["__btcap__", "hci"], "btmon"),
        ("BLE scan+capture 30s",  ["__btcap__", "le"], "btmon"),
        ("wifi monitor (how-to)", ["__wmonhelp__"], None),
        ("list captures",         ["__caps__"], None),
    ],
    "Network": [
        ("ip addr",        ["ip", "-brief", "addr"], None),
        ("show route",     ["ip", "route"], None),
        ("AP on (drops wlan0 wifi!)",  ["__confirm_ap_on__"],  "hostapd"),
        ("AP off",         ["systemctl", "stop", "hostapd", "dnsmasq", "tunnel-rat-ap"], "hostapd"),
    ],
    "System": [
        ("status",         ["__status__"], None),
        ("self-test (all tools)", ["__selftest__"], None),
        ("confirm commands: toggle", ["__toggle_confirm__"], None),
        ("dashboard info", ["__dash__"], None),
        ("start dashboard",["systemctl", "start", "tunnel-rat-dashboard"], None),
        ("shell",          ["__shell__"], None),
        ("reboot",         ["__confirm__", "reboot"], None),
        ("power off",      ["__confirm__", "poweroff"], None),
    ],
}

def build_menu():
    out = {}
    for sec, items in RAW_MENU.items():
        keep = []
        for label, argv, need in items:
            if need is None:
                keep.append((label, argv))
            elif need == "__script__":
                if (SCRIPTS_DIR / argv[1]).exists():
                    keep.append((label, argv))
            elif need == "__comms__":
                if COMMS_CLI.exists():
                    keep.append((label, argv))
            elif need == "__media__":
                if MEDIA_CLI.exists():
                    keep.append((label, argv))
            elif need == "__voice__":
                if VOICE_CLI.exists():
                    keep.append((label, argv))
            elif need == "__cap__":
                if Path(CAP_APPS.get(argv[1], "")).exists():
                    keep.append((label, argv))
            elif need == "__nfc__":
                if NFC_CLI.exists():
                    keep.append((label, argv))
            elif need == "__ir__":
                if IR_CLI.exists():
                    keep.append((label, argv))
            elif have(need):
                keep.append((label, argv))
        if keep:
            out[sec] = keep
    return out

MENU = build_menu()
TOP = list(MENU.keys())

# --- exec --------------------------------------------------------------------
def run_and_show(stdscr, label, argv):
    global CONFIRM
    tok = argv[0] if argv else ""
    if tok == "__script__":
        p = SCRIPTS_DIR / argv[1]
        if not p.exists():
            return pager(stdscr, label, f"{argv[1]} isn't present.\nPull it from your "
                         f"Tunnel-R.A.T. repo into\n{SCRIPTS_DIR}")
        argv = [str(p)]
    elif tok == "__nmap_self__":
        net = _my_subnet()
        if not net:
            return pager(stdscr, label, "couldn't determine your subnet")
        # host-discovery only (-sn) + capped parallelism = light on the CM0
        argv = ["nmap", "-sn", "-T3", "--max-parallelism", "24",
                "--max-retries", "1", net]
    elif tok == "__nmap_ap__":
        argv = ["nmap", "-sn", "-T3", "--max-parallelism", "24",
                "--max-retries", "1", "192.168.50.0/24"]
    elif tok == "__wifiscan__":
        argv = ["iw", "dev", WIFI, "scan"]
    elif tok == "__nmap_host__":
        host = ask(stdscr, "host/IP:")
        if not host: return
        # CM0-safe single-host scan: slow timing, top-100 ports, capped
        # parallelism. Full/-T4 scans balloon RAM on 512MB and lock the board
        # up via swap thrash — that's what was freezing it.
        base = ["nmap", "-T2", "-F", "--max-parallelism", "16",
                "--max-retries", "1", "--host-timeout", "90s"]
        argv = base + (["-sV", "--version-intensity", "2", host]
                       if argv[1] == "sv" else [host])
    elif tok == "__sdr_scan__":
        argv = ["timeout", "12", "rtl_power", "-f", f"{argv[1]}:{argv[2]}:50k",
                "-g", "25", "-1", "/dev/stdout"]
    elif tok == "__sdr_scan2__":
        rng = ask(stdscr, "range MHz e.g. 300-350:")
        if "-" not in rng: return
        a, b = rng.split("-", 1)
        argv = ["timeout", "12", "rtl_power", "-f", f"{a.strip()}M:{b.strip()}M:50k",
                "-g", "25", "-1", "/dev/stdout"]
    elif tok == "__listen__":
        return do_listen(stdscr, wide=False)
    elif tok == "__listen_wfm__":
        return do_listen(stdscr, wide=True)
    elif tok == "__radar__":
        if not RADAR_WRAP.exists():
            return pager(stdscr, "radar", "radar helper missing.\nre-run the installer "
                         "or push tr-radar.sh + tr-radar-cardputerzero.py")
        curses.endwin(); os.system("clear")
        print("Starting radar - 1/2/3/4 toggle layers, q to quit.\n")
        os.system("sudo -n " + str(RADAR_WRAP))
        return
    elif tok == "__comms__":
        sub = argv[1] if len(argv) > 1 else "status"
        if not COMMS_CLI.exists():
            return pager(stdscr, "comms", "comms engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {COMMS_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__media__":
        sub = " ".join(argv[1:]) if len(argv) > 1 else "menu"
        if not MEDIA_CLI.exists():
            return pager(stdscr, "media", "media engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        # 'menu' is its own interactive loop; one-shot subs get a return prompt
        if argv[1] == "menu":
            os.system(f"{VENV_PY} {MEDIA_CLI} menu")
        else:
            os.system(f"sh -c '{VENV_PY} {MEDIA_CLI} {sub}; "
                      f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__voice__":
        sub = argv[1] if len(argv) > 1 else "inbox"
        if not VOICE_CLI.exists():
            return pager(stdscr, "voice", "voice engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {VOICE_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__cap__":
        key = argv[1] if len(argv) > 1 else "nfc"
        binp = CAP_APPS.get(key, "")
        if not binp or not Path(binp).exists():
            return pager(stdscr, "cap", "cap app not installed - needs the M5 cap package")
        curses.endwin(); os.system("clear")
        # M5 cap apps are full-screen LCD GUIs, run as root via the gpio sudoers
        os.system(f'sudo -n "{binp}" "" 2>/tmp/tr-cap.log || '
                  f'(printf "cap app exited (see /tmp/tr-cap.log)\\n[enter] "; read _)')
        os.system("clear")
        return
    elif tok == "__nfc__":
        sub = argv[1] if len(argv) > 1 else "info"
        if not NFC_CLI.exists():
            return pager(stdscr, "nfc", "nfc engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {NFC_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__ir__":
        sub = argv[1] if len(argv) > 1 else "info"
        if not IR_CLI.exists():
            return pager(stdscr, "ir", "ir engine missing - re-run installer")
        curses.endwin(); os.system("clear")
        os.system(f"sh -c '{VENV_PY} {IR_CLI} {sub}; "
                  f"printf \"\\n[enter to return] \"; read _'")
        return
    elif tok == "__radarhelp__":
        return pager(stdscr, "radar",
            "Full-color radar on the LCD.\n\n"
            "Layers:\n 1 WiFi (green)\n 2 Bluetooth (blue)\n"
            " 3 sub-GHz (amber) - needs CC1101 cap\n 4 NFC (purple) - needs cap\n\n"
            "Trackers (AirTag/Tile/SmartTag) show RED with a beep;\n"
            "one that sticks around flips to FOLLOWING!.\n\n"
            "Signal = distance from center. Bearing is a stable\n"
            "per-device angle, not a real direction.\n\n"
            "Keys: 1-4 toggle layers, q quit.")
    elif tok == "__toggle_confirm__":
        CONFIRM = not CONFIRM
        try:
            CONFIRM_FILE.parent.mkdir(parents=True, exist_ok=True)
            CONFIRM_FILE.write_text("on" if CONFIRM else "off")
        except Exception:
            pass
        return pager(stdscr, "confirm",
                     f"command confirmation is now {'ON' if CONFIRM else 'OFF'}.\n\n"
                     "ON  = show each command and ask before it runs\n"
                     "OFF = run menu actions immediately")
    elif tok == "__btscan__":
        mode = {"le": "le", "bredr": "bredr", "auto": "on"}.get(argv[1], "on")
        subprocess.run(["bluetoothctl", "--timeout", "15", "scan", mode],
                       capture_output=True, text=True)
        r = subprocess.run(["bluetoothctl", "devices"], capture_output=True, text=True)
        return pager(stdscr, f"bt scan ({argv[1]})", r.stdout or "(nothing found)")
    elif tok == "__btinfo__":
        mac = ask(stdscr, "device MAC:")
        if not mac: return
        argv = ["bluetoothctl", "info", mac]
    elif tok == "__monitor__":
        return pager(stdscr, label, f"To put {WIFI} in monitor mode:\n\n"
                     f"  sudo airmon-ng start {WIFI}\n\nNeeds a USB adapter that supports\n"
                     f"monitor mode — the onboard radio usually doesn't.")
    elif tok == "__pcap__":
        iface = ask(stdscr, "iface e.g. eth0/wlan0:")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", iface or ""):
            return pager(stdscr, "capture", "enter an interface name")
        return _cap(stdscr, "tcpdump", iface,
                    f"{CAPTURES_DIR}/tcpdump/cap-{time.strftime('%Y%m%d-%H%M%S')}.pcap")
    elif tok == "__btcap__":
        if argv[1] == "le":
            subprocess.Popen(["bluetoothctl", "--timeout", "30", "scan", "le"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return _cap(stdscr, "btmon", "-",
                    f"{CAPTURES_DIR}/bluetooth/bt-{argv[1]}-{time.strftime('%Y%m%d-%H%M%S')}.pcap")
    elif tok == "__wmonhelp__":
        return pager(stdscr, "wifi monitor",
            f"Capturing ALL wifi frames over the air needs a monitor-capable\n"
            f"adapter (the onboard radio usually can't). With a USB adapter:\n\n"
            f"  sudo airmon-ng start {WIFI}\n"
            f"  then Capture > tcpdump on {WIFI}mon\n\n"
            f"That .pcap opens in Wireshark with all 802.11 frames.")
    elif tok == "__caps__":
        r = subprocess.run(["sh", "-c",
            f"find '{CAPTURES_DIR}' -type f -printf '%f  %sb\\n' 2>/dev/null | tail -40"],
            capture_output=True, text=True)
        return pager(stdscr, "captures", r.stdout or "(none yet)")
    elif tok == "__status__":
        return pager(stdscr, "status", status_text())
    elif tok == "__selftest__":
        script = INSTALL_DIR / f"tr-selftest-{DEVICE}.sh"
        if script.exists():
            try:
                r = subprocess.run(["bash", str(script)], capture_output=True,
                                   text=True, timeout=60)
                return pager(stdscr, "self-test", (r.stdout or "") + (r.stderr or ""))
            except Exception as e:
                return pager(stdscr, "self-test", f"[error: {e}]")
        return pager(stdscr, "self-test", selftest_text())
    elif tok == "__dash__":
        return pager(stdscr, "dashboard",
                     f"Dashboard (color + themes live here):\n  http://{AP_ADDR}:{DASH_PORT}\n\n"
                     f"Reachable from any device on the same network.\nStart it: System > start dashboard")
    elif tok == "__shell__":
        curses.endwin(); os.system("clear"); os.system(os.environ.get("SHELL", "/bin/bash")); return
    elif tok == "__confirm__":
        if confirm(stdscr, f"{argv[1]}?  (y/n)"):
            curses.endwin(); subprocess.run([argv[1]])
        return
    elif tok == "__confirm_ap_on__":
        if confirm(stdscr, "AP will drop wlan0 wifi. continue? (y/n)"):
            argv = ["systemctl", "start", "tunnel-rat-ap", "hostapd", "dnsmasq"]
        else:
            return
    if CONFIRM and not confirm_run(stdscr, argv):
        return
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        out = (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError: out = f"[not installed: {argv[0]}]"
    except subprocess.TimeoutExpired: out = "[timed out]"
    except Exception as e: out = f"[error: {e}]"
    pager(stdscr, label, out or "(no output)")

def _my_subnet():
    try:
        r = subprocess.run(["ip", "-o", "-f", "inet", "addr", "show"],
                           capture_output=True, text=True)
        for line in r.stdout.splitlines():
            if "127.0.0.1" in line: continue
            parts = line.split()
            if len(parts) >= 4 and "/" in parts[3]:
                import ipaddress
                return str(ipaddress.ip_network(parts[3], strict=False))
    except Exception:
        pass
    return None

def status_text():
    lines = [f"wifi iface: {WIFI}"]
    try:
        with open("/proc/loadavg") as f: lines.append("load " + f.read().split()[0])
    except Exception: pass
    try:
        mem = {}
        for l in open("/proc/meminfo"):
            k, v = l.split(":"); mem[k] = int(v.strip().split()[0])
        used = (mem["MemTotal"] - mem["MemAvailable"]) // 1024
        lines.append(f"ram {used}/{mem['MemTotal']//1024}MB")
        if mem.get("SwapTotal"):
            lines.append(f"swap {(mem['SwapTotal']-mem['SwapFree'])//1024}/{mem['SwapTotal']//1024}MB")
    except Exception: pass
    t = Path("/sys/class/thermal/thermal_zone0/temp")
    if t.exists():
        try: lines.append(f"temp {int(t.read_text())/1000:.0f}C")
        except Exception: pass
    for s in ("tunnel-rat-dashboard", "hostapd", "suricata"):
        r = subprocess.run(["systemctl", "is-active", s], capture_output=True, text=True)
        lines.append(f"{s}: {r.stdout.strip() or '?'}")
    return "\n".join(lines)

def selftest_text():
    """Inline fallback if the tr-selftest script isn't installed."""
    tools = ["nmap", "tcpdump", "tshark", "bluetoothctl", "rtl_test", "rtl_fm",
             "rtl_power", "hackrf_info", "kismet", "gpspipe", "aircrack-ng",
             "hcxdumptool", "iw", "pw-play"]
    lines = ["Tunnel R.A.T. self-test (fallback)", "-" * 34, "Tools:"]
    for t in tools:
        lines.append(f"  {'PASS' if have(t) else 'FAIL'}  {t}")
    lines.append("Capture helper:")
    lines.append(f"  {'PASS' if CAPTURE_WRAP.exists() else 'FAIL'}  {CAPTURE_WRAP}")
    lines.append(f"WiFi iface: {WIFI}")
    return "\n".join(lines)

def do_listen(stdscr, wide):
    """Tune rtl_fm and play out the speaker (PipeWire ES8389). wide=broadcast FM."""
    f = ask(stdscr, "listen WFM MHz e.g. 101.1:" if wide else "listen NFM MHz e.g. 155.34:")
    if not re.fullmatch(r"[0-9.]+", f or ""):
        return pager(stdscr, "listen", "numbers only (e.g. 101.1)")
    if wide:
        demod, rate = "-M wbfm -g 40", "32000"      # broadcast FM; rtl_fm sets 32k out
    else:
        demod, rate = "-M fm -s 24k -g 40 -l 0", "24000"
    if have("pw-play"):
        sink = (f"rtl_fm -f {{f}}M {demod} - | "
                f"pw-play --rate {rate} --channels 1 --format s16 --raw - 2>/dev/null")
    elif have("aplay"):
        sink = (f"rtl_fm -f {{f}}M {demod} - | "
                f"aplay -r {rate} -f S16_LE -t raw -c 1 2>/dev/null")
    else:
        return pager(stdscr, "listen", "no audio player (pw-play/aplay) found")
    os.system("wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.85 2>/dev/null")
    curses.endwin(); os.system("clear")
    kind = "wide FM / broadcast" if wide else "narrow FM"
    print(f"Listening {f} MHz ({kind}) on the speaker — Ctrl-C to stop.\n")
    os.system(sink.format(f=f))
    return

def _cap(stdscr, mode, arg, out):
    """Run the root capture helper (scoped sudoers rule) -> pcap, then summarize."""
    os.makedirs(os.path.dirname(out), exist_ok=True)
    try:
        r = subprocess.run(["sudo", "-n", str(CAPTURE_WRAP), mode, arg, "30", out],
                           capture_output=True, text=True, timeout=55)
    except Exception as e:
        return pager(stdscr, "capture", f"[error: {e}]")
    err = (r.stderr or "")
    if "password is required" in err or "No such file" in err or r.returncode == 127:
        return pager(stdscr, "capture", "capture helper/root rule missing.\n"
                     "Re-run the installer, or run the TUI with sudo over SSH.")
    cnt = subprocess.run(["sh", "-c", f"tcpdump -r '{out}' -nn 2>/dev/null | wc -l"],
                         capture_output=True, text=True).stdout.strip() or "?"
    return pager(stdscr, mode, f"saved: {out}\npackets: {cnt}\n\n"
                 "Open in Wireshark, or download it from the dashboard Files tab.\n\n"
                 + (r.stdout or err).strip()[:300])

# --- curses helpers ----------------------------------------------------------
def apply_colors():
    try:
        if not curses.has_colors():
            return                      # M5 launcher terminal (TERM=vt100) — mono
        curses.start_color()
        try:
            curses.use_default_colors(); bg = -1
        except Exception:
            bg = curses.COLOR_BLACK
        curses.init_pair(1, theme_color(), bg)
        curses.init_pair(2, theme_color(), bg)
    except Exception:
        pass

def draw_menu(stdscr, title, items, sel):
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(0, 0, BANNER[:w-1], w-1, curses.A_BOLD | curses.color_pair(1))
    stdscr.addnstr(1, 0, ("─"*(w-1))[:w-1], w-1, curses.color_pair(2))
    stdscr.addnstr(1, 1, f" {title} "[:w-2], w-2, curses.A_BOLD | curses.color_pair(1))
    top = 2; view = h - top - 1
    start = max(0, min(sel - view // 2, max(0, len(items) - view)))
    for i in range(start, min(len(items), start + view)):
        label = items[i][0] if isinstance(items[i], tuple) else items[i]
        y = top + (i - start)
        if i == sel:
            stdscr.addnstr(y, 0, ("> " + label).ljust(w-1)[:w-1], w-1,
                           curses.A_REVERSE | curses.A_BOLD | curses.color_pair(1))
        else:
            stdscr.addnstr(y, 2, label[:w-3], w-3, curses.color_pair(1))
    stdscr.addnstr(h-1, 0, "up/dn Enter  q:back Q:quit"[:w-1], w-1, curses.color_pair(2))
    stdscr.refresh()

def pager(stdscr, title, text):
    h, w = stdscr.getmaxyx(); lines = []
    for raw in text.splitlines() or [""]:
        lines.extend(textwrap.wrap(raw, max(1, w-1)) or [""])
    pos = 0
    while True:
        stdscr.erase()
        stdscr.addnstr(0, 0, f"[{title}]"[:w-1], w-1, curses.A_BOLD | curses.color_pair(1))
        for i in range(1, h-1):
            idx = pos + i - 1
            if idx < len(lines): stdscr.addnstr(i, 0, lines[idx][:w-1], w-1, curses.color_pair(1))
        stdscr.addnstr(h-1, 0, "up/dn scroll  q:back"[:w-1], w-1, curses.color_pair(2))
        stdscr.refresh()
        c = stdscr.getch()
        if c in (ord('q'), ord('Q'), 27, curses.KEY_BACKSPACE, 127): return
        if c in (curses.KEY_DOWN, ord('j')) and pos < max(0, len(lines)-(h-2)): pos += 1
        if c in (curses.KEY_UP, ord('k')) and pos > 0: pos -= 1
        if c == ord(' '): pos = min(pos + (h-3), max(0, len(lines)-(h-2)))

def confirm(stdscr, q):
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(h-1, 0, q.ljust(w-1)[:w-1], w-1, curses.A_REVERSE | curses.color_pair(1))
    stdscr.refresh()
    while True:
        c = stdscr.getch()
        if c in (ord('y'), ord('Y')): return True
        if c in (ord('n'), ord('N'), 27, ord('q')): return False

def confirm_run(stdscr, argv):
    """Show the resolved command and ask before running it (Enter=run, q=cancel)."""
    h, w = stdscr.getmaxyx()
    stdscr.erase()
    stdscr.addnstr(0, 0, "About to run:"[:w-1], w-1, curses.A_BOLD | curses.color_pair(1))
    y = 2
    for line in textwrap.wrap(" ".join(argv), max(1, w-2)) or [""]:
        if y < h-2:
            stdscr.addnstr(y, 1, line[:w-2], w-2, curses.color_pair(1)); y += 1
    stdscr.addnstr(h-1, 0, "Enter=run   q=cancel"[:w-1], w-1,
                   curses.A_REVERSE | curses.A_BOLD | curses.color_pair(1))
    stdscr.refresh()
    while True:
        c = stdscr.getch()
        if c in (curses.KEY_ENTER, 10, 13, ord('y'), ord('Y')): return True
        if c in (ord('q'), ord('n'), ord('N'), 27, curses.KEY_BACKSPACE, 127): return False

def ask(stdscr, prompt):
    """Prompt for a line of text at the bottom of the screen."""
    h, w = stdscr.getmaxyx()
    curses.echo()
    try: curses.curs_set(1)
    except Exception: pass
    stdscr.addnstr(h-1, 0, (prompt + " ").ljust(w-1)[:w-1], w-1, curses.A_REVERSE)
    stdscr.refresh()
    try:
        s = stdscr.getstr(h-1, min(len(prompt) + 1, w-2), 48).decode("utf-8", "replace").strip()
    except Exception:
        s = ""
    curses.noecho()
    try: curses.curs_set(0)
    except Exception: pass
    return s

def nav(stdscr, title, items):
    sel = 0
    while True:
        draw_menu(stdscr, title, items, sel)
        c = stdscr.getch()
        if c in (curses.KEY_DOWN, ord('j')): sel = (sel + 1) % len(items)
        elif c in (curses.KEY_UP, ord('k')): sel = (sel - 1) % len(items)
        elif c in (ord('q'), 27, curses.KEY_BACKSPACE, 127): return
        elif c in (curses.KEY_ENTER, 10, 13): return ("select", sel)

def main(stdscr):
    try: curses.curs_set(0)
    except Exception: pass
    apply_colors()
    stdscr.keypad(True)
    if not TOP:
        pager(stdscr, "Tunnel R.A.T.", "No tools detected under /opt/tunnel-rat.\n"
              "Run the installer first."); return
    sel = 0
    while True:
        draw_menu(stdscr, "main", [(t, True) for t in TOP], sel)
        c = stdscr.getch()
        if c in (curses.KEY_DOWN, ord('j')): sel = (sel + 1) % len(TOP)
        elif c in (curses.KEY_UP, ord('k')): sel = (sel - 1) % len(TOP)
        elif c == ord('Q'): return
        elif c in (curses.KEY_ENTER, 10, 13):
            section = TOP[sel]; items = MENU[section]
            while True:
                r = nav(stdscr, section, items)
                if not r: break
                _, idx = r
                label, argv = items[idx]
                run_and_show(stdscr, label, argv)

if __name__ == "__main__":
    try: curses.wrapper(main)
    except KeyboardInterrupt: pass
