#!/usr/bin/env python3
"""
Tunnel R.A.T. - Jam / Interference Detector  (uConsole Edition).

Passive RF watch - the DEFENSIVE inverse of a jammer. Emits nothing; it only
listens, then prints a JSON verdict the dashboard JAMMER tab polls. Ported from
the Cardputer Zero jamdet, adapted to the uConsole's hardware:

  * iw WiFi survey  -> noise floor (dBm) + channel busy%. A jam spikes the noise
                       floor and pins busy ~100% while beacons stop decoding.
  * BLE advert rate -> advertisement flood / BT-spam detection (hcitool lescan).
  * HackRF sweep    -> true wideband 2.4 GHz occupancy (if a HackRF is in SDR
                       mode). A broadband jammer lights the WHOLE band at once;
                       normal WiFi/BT is clustered.

  baseline   -> capture a clean-air baseline (do this somewhere you trust)
  scan       -> one reading + verdict, printed as JSON

Verdict: clear | busy | SUSPECT (noise jump / band saturated). Log:
/opt/tunnel-rat/captures/jamdet/events.log
"""
import os, sys, json, re, time, subprocess

INSTALL = "/opt/tunnel-rat"
LOG_DIR = INSTALL + "/captures/jamdet"
BASEF = INSTALL + "/config/jamdet-baseline.json"

NOISE_JUMP = 12     # dB over baseline noise floor = suspicious
BUSY_HI = 70        # wifi busy% considered saturated
HACKRF_HOT = -55    # dB bin power that counts as "occupied"
HACKRF_BAND = 0.55  # fraction of 2.4 GHz bins hot at once -> broadband carrier


def _wifi_iface():
    try:
        out = subprocess.check_output(["iw", "dev"], text=True, timeout=4)
    except Exception:
        return None
    cur = None
    for ln in out.splitlines():
        m = re.search(r"Interface\s+(\S+)", ln)
        if m:
            cur = m.group(1)
        if "type managed" in ln and cur:
            return cur
    m = re.search(r"Interface\s+(\S+)", out)
    return m.group(1) if m else None


def _wifi_survey(iface):
    try:
        out = subprocess.check_output(["iw", "dev", iface, "survey", "dump"],
                                      text=True, timeout=4)
    except Exception:
        return None
    block, inuse = [], None
    for ln in out.splitlines():
        if ln.startswith("Survey data"):
            block = []
        block.append(ln)
        if "[in use]" in ln:
            inuse = block
    if not inuse:
        return None
    txt = "\n".join(inuse)
    mn = re.search(r"noise:\s*(-?\d+)", txt)
    ma = re.search(r"channel active time:\s*(\d+)", txt)
    mb = re.search(r"channel busy time:\s*(\d+)", txt)
    noise = int(mn.group(1)) if mn else None
    active = int(ma.group(1)) if ma else None
    busy = int(mb.group(1)) if mb else None
    busy_pct = None
    if active and busy is not None and active > 0:
        busy_pct = round(100.0 * busy / active, 1)
    return {"noise": noise, "busy_pct": busy_pct}


def _ble_rate(secs=3):
    """Advert packets seen per second via a short passive scan."""
    try:
        subprocess.run(["hciconfig", "hci0", "up"], capture_output=True, timeout=3)
        p = subprocess.Popen(["timeout", str(secs), "hcitool", "lescan", "--duplicates"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        out, _ = p.communicate(timeout=secs + 2)
        n = max(0, len([l for l in out.splitlines() if ":" in l]) - 1)
        return round(n / float(secs), 1)
    except Exception:
        return None


def _hackrf_occupancy():
    """Fraction of 2.4 GHz bins above HACKRF_HOT (needs HackRF in SDR mode)."""
    try:
        r = subprocess.run(["hackrf_sweep", "-f", "2400:2483", "-w", "1000000",
                            "-1", "-l", "32", "-g", "16"],
                           capture_output=True, text=True, timeout=8)
    except Exception:
        return None
    hot = tot = 0
    for ln in r.stdout.splitlines():
        parts = ln.split(",")
        if len(parts) < 7:
            continue
        for v in parts[6:]:
            try:
                db = float(v)
            except Exception:
                continue
            tot += 1
            if db >= HACKRF_HOT:
                hot += 1
    if tot == 0:
        return None
    return round(hot / float(tot), 3)


def scan():
    os.makedirs(LOG_DIR, exist_ok=True)
    base = {}
    try:
        base = json.load(open(BASEF))
    except Exception:
        pass
    iface = _wifi_iface()
    survey = _wifi_survey(iface) if iface else None
    ble = _ble_rate()
    occ = _hackrf_occupancy()

    flags, verdict = [], "clear"
    noise = survey.get("noise") if survey else None
    busy = survey.get("busy_pct") if survey else None
    if noise is not None and base.get("noise") is not None:
        if noise - base["noise"] >= NOISE_JUMP:
            flags.append("noise floor +%ddB" % (noise - base["noise"]))
            verdict = "SUSPECT"
    if busy is not None and busy >= BUSY_HI:
        flags.append("wifi busy %d%%" % busy)
        if verdict != "SUSPECT":
            verdict = "busy"
    if occ is not None and occ >= HACKRF_BAND:
        flags.append("2.4GHz band %d%% occupied" % int(occ * 100))
        verdict = "SUSPECT"
    if ble is not None and base.get("ble") is not None and ble > base["ble"] * 4 + 20:
        flags.append("BLE advert flood %.0f/s" % ble)
        verdict = "SUSPECT"

    res = {"verdict": verdict, "iface": iface, "noise": noise, "busy_pct": busy,
           "ble_rate": ble, "hackrf_occ": occ, "flags": flags,
           "baselined": bool(base), "ts": int(time.time())}
    if verdict == "SUSPECT":
        try:
            with open(os.path.join(LOG_DIR, "events.log"), "a") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "; ".join(flags) + "\n")
        except Exception:
            pass
    return res


def baseline():
    os.makedirs(os.path.dirname(BASEF), exist_ok=True)
    iface = _wifi_iface()
    survey = _wifi_survey(iface) if iface else None
    b = {"noise": survey.get("noise") if survey else None, "ble": _ble_rate(),
         "ts": int(time.time())}
    json.dump(b, open(BASEF, "w"))
    return b


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "scan"
    print(json.dumps(baseline() if cmd == "baseline" else scan()))
