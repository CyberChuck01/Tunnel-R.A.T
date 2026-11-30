#!/usr/bin/env python3
"""
Tunnel R.A.T. - CardputerZero full-color LCD radar.

Draws straight to the framebuffer (self-detected via ioctl, so it matches
whatever /dev/fb_lcd reports - RGB565 or 32bpp). Live layers:

  1 WiFi      green    (nmcli scan)
  2 Bluetooth blue     (BLE scan; trackers flip RED + beep + FOLLOWING flag)
  3 sub-GHz   amber    (reserved for the CC1101 cap - dark until wired in)
  4 NFC       purple   (reserved for the CC1101 cap - dark until wired in)

Keys:  1/2/3/4 toggle a layer   r rescan now   q quit
Signal = distance from center (stronger is closer/brighter). Bearing is a
stable per-device angle (NOT a real direction - the hardware can't DF).
"""
import os, sys, time, math, struct, fcntl, select, termios, subprocess, threading, hashlib

# ---------------------------------------------------------------- framebuffer
FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602

class FB:
    def __init__(self):
        dev = "/dev/fb_lcd" if os.path.exists("/dev/fb_lcd") else "/dev/fb0"
        self.dev = dev
        self.fd = os.open(dev, os.O_RDWR)
        v = fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))
        self.w, self.h = struct.unpack_from("II", v, 0)
        self.bpp = struct.unpack_from("I", v, 24)[0]
        self.r_off, self.r_len = struct.unpack_from("II", v, 32)
        self.g_off, self.g_len = struct.unpack_from("II", v, 44)
        self.b_off, self.b_len = struct.unpack_from("II", v, 56)
        f = fcntl.ioctl(self.fd, FBIOGET_FSCREENINFO, bytes(80))
        self.stride = struct.unpack_from("I", f, 48)[0]
        if not self.stride:
            self.stride = self.w * (self.bpp // 8)
        import mmap
        self.size = self.stride * self.h
        self.mm = mmap.mmap(self.fd, self.size, mmap.MAP_SHARED,
                            mmap.PROT_READ | mmap.PROT_WRITE)

    def blit(self, img):
        """img: PIL RGB image sized (w,h). Packs to the detected format."""
        import numpy as np
        a = np.asarray(img, dtype=np.uint32)          # h x w x 3
        r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
        if self.bpp == 16:
            packed = (((r >> (8 - self.r_len)) << self.r_off) |
                      ((g >> (8 - self.g_len)) << self.g_off) |
                      ((b >> (8 - self.b_len)) << self.b_off)).astype('<u2')
            row = packed.tobytes()
            bpr = self.w * 2
        else:  # treat as 32bpp
            packed = (((r >> (8 - self.r_len)) << self.r_off) |
                      ((g >> (8 - self.g_len)) << self.g_off) |
                      ((b >> (8 - self.b_len)) << self.b_off)).astype('<u4')
            row = packed.tobytes()
            bpr = self.w * 4
        if self.stride == bpr:
            self.mm.seek(0); self.mm.write(row)
        else:  # padded stride: write row by row
            mv = memoryview(row)
            for y in range(self.h):
                self.mm.seek(y * self.stride)
                self.mm.write(mv[y * bpr:(y + 1) * bpr])

    def close(self):
        try: self.mm.close()
        except Exception: pass
        try: os.close(self.fd)
        except Exception: pass


# ---------------------------------------------------------------- tracker IDs
# BLE advertising manufacturer company IDs / service UUIDs that mark trackers.
APPLE = 0x004C      # AirTag / Find My
TILE_SVC = "0000feed"     # Tile
SAMSUNG = 0x0075    # SmartTag
CHIPOLO_SVC = "0000fe33"

def classify_ble(name, mfr, svcs):
    name = (name or "").lower()
    svcs = [str(s).lower() for s in (svcs or [])]
    if 0x004C in (mfr or {}):
        # Apple Find My network advertisements use type 0x12/0x07 in the payload
        data = mfr.get(0x004C, b"")
        if data[:1] in (b"\x12", b"\x07", b"\x19") or "airtag" in name:
            return "AirTag/FindMy"
    if SAMSUNG in (mfr or {}) or "smarttag" in name or "galaxy smarttag" in name:
        return "Samsung SmartTag"
    if any(s.startswith(TILE_SVC) for s in svcs) or "tile" in name:
        return "Tile"
    if any(s.startswith(CHIPOLO_SVC) for s in svcs) or "chipolo" in name:
        return "Chipolo"
    return None


# ---- surveillance-gear OUIs (first 3 bytes, upper, no colons) --------------
# Carried over from the T-Pager config. PLACEHOLDERS - validate as you confirm
# them; WiFi BSSIDs carry real OUIs, many BLE MACs are randomized.
OUI_SURV = {
    "FLOCK":    {"F09FC2", "207693", "E0B6F5"},
    "AXON":     {"00257F", "A4F933"},
    "MOTOROLA": {"001563", "00249C", "0023FF"},
}

def classify_oui(key):
    """key is 'w:AA:BB:..' (WiFi BSSID) or 'b:AA:BB:..' (BLE addr)."""
    mac = key[2:] if key[1:2] == ":" else key
    oui = mac.replace(":", "").replace("-", "").upper()[:6]
    for name, prefixes in OUI_SURV.items():
        if oui in prefixes:
            return name
    return None


# ---------------------------------------------------------------- scanners
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.dev = {}     # key -> dict(layer,sig,name,kind,tracker,last,first,sweeps)
        self.run = True
        self.alert = 0.0  # timestamp of last tracker alert

    def upsert(self, key, layer, sig, name="", tracker=None):
        now = time.time()
        with self.lock:
            d = self.dev.get(key)
            if d is None:
                d = {"layer": layer, "first": now, "sweeps": 0,
                     "angle": (int(hashlib.md5(key.encode()).hexdigest(), 16) % 3600) / 10.0}
                self.dev[key] = d
                new = True
            else:
                new = True if (now - d["last"] > 1.0) else False
            d.update(layer=layer, sig=sig, name=name, tracker=tracker, last=now)
            d["sweeps"] += 1
            if tracker and (new or now - self.alert > 8):
                self.alert = now
        return

    def prune(self, ttl=30):
        now = time.time()
        with self.lock:
            for k in [k for k, d in self.dev.items() if now - d["last"] > ttl]:
                del self.dev[k]

    def snapshot(self):
        with self.lock:
            return {k: dict(v) for k, v in self.dev.items()}


def wifi_loop(st):
    while st.run:
        try:
            out = subprocess.run(
                ["nmcli", "-t", "-f", "BSSID,SIGNAL,SSID", "dev", "wifi", "list",
                 "--rescan", "yes"],
                capture_output=True, text=True, timeout=25).stdout
            for line in out.splitlines():
                # BSSID has escaped colons: AA\:BB\:CC...:SIGNAL:SSID
                parts = line.replace("\\:", "§").split(":")
                if len(parts) < 2:
                    continue
                bssid = parts[0].replace("§", ":")
                try: sig = int(parts[1])
                except ValueError: continue
                ssid = parts[2].replace("§", ":") if len(parts) > 2 else ""
                st.upsert("w:" + bssid, "wifi", sig / 100.0, ssid)
        except Exception:
            time.sleep(3)
        st.prune()
        time.sleep(1)


def bt_loop(st):
    try:
        import asyncio
        from bleak import BleakScanner
    except Exception:
        return  # bleak not installed -> BT layer just stays empty
    async def scan():
        def cb(dev, adv):
            kind = classify_ble(adv.local_name, adv.manufacturer_data,
                                adv.service_uuids)
            rssi = adv.rssi if adv.rssi is not None else -100
            sig = max(0.0, min(1.0, (rssi + 100) / 70.0))  # -100..-30 -> 0..1
            st.upsert("b:" + dev.address, "bt", sig,
                      adv.local_name or dev.address, kind)
        scanner = BleakScanner(detection_callback=cb)
        await scanner.start()
        while st.run:
            await asyncio.sleep(1)
        await scanner.stop()
    try:
        asyncio.run(scan())
    except Exception:
        pass


# ---------------------------------------------------------------- rendering
COL = {
    "wifi":  (40, 230, 90),    # green
    "bt":    (60, 150, 255),   # blue
    "subghz":(255, 180, 40),   # amber
    "nfc":   (190, 90, 255),   # purple
    "track": (255, 60, 60),    # red
    "surv":  (255, 0, 200),    # magenta - surveillance gear (Flock/Axon/police)
    "grid":  (0, 90, 40),
    "ring":  (0, 140, 60),
    "sweep": (0, 255, 120),
    "text":  (220, 255, 220),
    "warn":  (255, 70, 70),
    "bg":    (0, 8, 4),
}

def beep():
    try:
        subprocess.Popen(
            "command -v pw-play >/dev/null && "
            "timeout 1 sh -c 'head -c 8000 /dev/zero | "
            "pw-play --rate 8000 --channels 1 --format u8 --raw - ' 2>/dev/null &",
            shell=True)
    except Exception:
        pass


def main():
    from PIL import Image, ImageDraw, ImageFont
    fb = FB()
    W, H = fb.w, fb.h
    try: font = ImageFont.load_default()
    except Exception: font = None

    st = State()
    threading.Thread(target=wifi_loop, args=(st,), daemon=True).start()
    threading.Thread(target=bt_loop, args=(st,), daemon=True).start()

    layers_on = {"wifi": True, "bt": True, "subghz": False, "nfc": False}

    # put the terminal keyboard into raw, non-blocking mode (if we have a tty)
    fd = sys.stdin.fileno()
    old = None
    try:
        old = termios.tcgetattr(fd)
        new = termios.tcgetattr(fd)
        new[3] = new[3] & ~(termios.ICANON | termios.ECHO)
        termios.tcsetattr(fd, termios.TCSANOW, new)
    except Exception:
        old = None

    cx, cy = W // 2, H // 2 + 6
    R = min(W, H) // 2 - 10
    sweep = 0.0
    last_beep = 0.0
    try:
        while True:
            img = Image.new("RGB", (W, H), COL["bg"])
            d = ImageDraw.Draw(img)
            # rings + crosshair
            for i in range(1, 4):
                rr = R * i / 3
                d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=COL["ring"])
            d.line([cx - R, cy, cx + R, cy], fill=COL["grid"])
            d.line([cx, cy - R, cx, cy + R], fill=COL["grid"])
            # sweep line + faint trailing wedge
            sa = math.radians(sweep)
            d.line([cx, cy, cx + R * math.cos(sa), cy + R * math.sin(sa)],
                   fill=COL["sweep"])

            snap = st.snapshot()
            counts = {"wifi": 0, "bt": 0, "subghz": 0, "nfc": 0}
            trackers = []
            surv_hits = []
            strongest = None
            for key, dev in snap.items():
                lyr = dev["layer"]
                counts[lyr] = counts.get(lyr, 0) + 1
                if not layers_on.get(lyr, False):
                    continue
                sig = max(0.02, min(1.0, dev.get("sig", 0.1)))
                rad = R * (1.0 - sig) + 4
                ang = math.radians(dev["angle"])
                x = cx + rad * math.cos(ang)
                y = cy + rad * math.sin(ang)
                surv = classify_oui(key)
                is_track = bool(dev.get("tracker"))
                if surv:
                    col = COL["surv"]
                elif is_track:
                    col = COL["track"]
                else:
                    col = COL[lyr]
                # brighten blips the sweep just passed
                da = (sweep - dev["angle"]) % 360
                hot = da < 40
                sz = (4 if surv else 3 if is_track else 2) + (1 if hot else 0)
                d.ellipse([x - sz, y - sz, x + sz, y + sz], fill=col)
                if surv:
                    d.ellipse([x - 7, y - 7, x + 7, y + 7], outline=col)
                    d.text((x + 8, y - 4), surv[:5], fill=col, font=font)
                    surv_hits.append(surv)
                elif is_track:
                    following = (dev["sweeps"] >= 4 and
                                 time.time() - dev["first"] > 20)
                    ring = 6 if following else 5
                    d.ellipse([x - ring, y - ring, x + ring, y + ring], outline=col)
                    trackers.append((dev.get("tracker"), following,
                                     dev.get("name", "")))
                if strongest is None or sig > strongest[1]:
                    strongest = (dev.get("name") or key, sig, lyr)

            # top strip: counts + strongest + alerts
            def chip(x, label, on, c):
                # bright when the layer is ON, dim grey when OFF
                d.text((x, 0), label, fill=(c if on else (90, 90, 90)), font=font)
            chip(2,   f"1 WiFi:{counts['wifi']}",  layers_on["wifi"],   COL["wifi"])
            chip(62,  f"2 BT:{counts['bt']}",      layers_on["bt"],     COL["bt"])
            chip(112, "3 SubG:-", layers_on["subghz"], COL["subghz"])
            chip(170, "4 NFC:-",  layers_on["nfc"],    COL["nfc"])
            if strongest:
                nm = str(strongest[0])[:12]
                d.text((2, H - 9), f"top:{nm}", fill=COL["text"], font=font)
            d.text((W - 96, H - 9), "1-4 toggle  q quit",
                   fill=(120, 130, 150), font=font)
            following_now = any(t[1] for t in trackers)
            if surv_hits:                       # surveillance gear takes priority
                lbl = f"SURVEIL x{len(surv_hits)}"
                w = 82
                d.rectangle([W - w, 0, W, 10], fill=COL["surv"])
                d.text((W - w + 3, 0), lbl, fill=(255, 255, 255), font=font)
                if time.time() - last_beep > 3:
                    beep(); last_beep = time.time()
            elif trackers:
                lbl = "FOLLOWING!" if following_now else f"TRACKER x{len(trackers)}"
                w = 70
                d.rectangle([W - w, 0, W, 10], fill=COL["warn"])
                d.text((W - w + 3, 0), lbl, fill=(0, 0, 0), font=font)
                if time.time() - last_beep > 4:
                    beep(); last_beep = time.time()

            fb.blit(img)

            # input (non-blocking)
            if old is not None:
                r, _, _ = select.select([fd], [], [], 0)
                if r:
                    ch = os.read(fd, 1).decode(errors="ignore").lower()
                    if ch == "q":
                        break
                    if ch in "1234":
                        k = {"1": "wifi", "2": "bt", "3": "subghz", "4": "nfc"}[ch]
                        layers_on[k] = not layers_on[k]
            sweep = (sweep + 6) % 360
            time.sleep(0.05)
    finally:
        st.run = False
        if old is not None:
            try: termios.tcsetattr(fd, termios.TCSANOW, old)
            except Exception: pass
        # blank the screen on the way out
        try:
            from PIL import Image
            fb.blit(Image.new("RGB", (W, H), (0, 0, 0)))
        except Exception:
            pass
        fb.close()
        os.system("clear")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        sys.stderr.write("radar error:\n" + traceback.format_exc())
        print("\nradar error:", e)
        sys.exit(1)
