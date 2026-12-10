#!/usr/bin/env python3
"""
Tunnel R.A.T. - evidence bundle  (uConsole Edition)

Zips everything under captures/ into a timestamped evidence_*.zip with a
MANIFEST: date/time (local + UTC), device info, a one-shot GPS fix (gpsd if
running), file list and a SHA-256 of every file + the manifest itself.
Chain-of-custody-ish: timestamped, geotagged, hashed. Headless - the dashboard
SECURITY tab calls `make` and reads the JSON result.

  tunnel-rat-uconsole-bundle.py make   -> {ok, path, files, bytes, gps}
  tunnel-rat-uconsole-bundle.py list   -> {bundles:[{name,bytes,time}]}
"""
import os, sys, json, glob, hashlib, zipfile, socket, datetime, subprocess

CAPTURES = os.environ.get("TR_CAPTURES", "/opt/tunnel-rat/captures")
OUT = os.environ.get("TR_EVIDENCE", "/opt/tunnel-rat/evidence")


def _device_model():
    for p in ("/proc/device-tree/model", "/sys/firmware/devicetree/base/model"):
        try:
            return open(p).read().strip("\x00").strip()
        except Exception:
            pass
    return socket.gethostname()


def gps_fix(timeout=4.0):
    """One-shot fix from gpsd via gpspipe, if present and locked."""
    try:
        r = subprocess.run(["gpspipe", "-w", "-n", "15"], capture_output=True,
                           text=True, timeout=timeout)
        for ln in r.stdout.splitlines():
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if d.get("class") == "TPV" and d.get("lat") is not None:
                return (float(d["lat"]), float(d["lon"]), int(d.get("mode", 0)))
    except Exception:
        pass
    return None


def make_bundle():
    os.makedirs(OUT, exist_ok=True)
    gps = gps_fix()
    files = [p for p in glob.glob(os.path.join(CAPTURES, "**", "*"), recursive=True)
             if os.path.isfile(p)]
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    zpath = os.path.join(OUT, "evidence_%s.zip" % stamp)

    man = ["TUNNEL R.A.T. EVIDENCE BUNDLE (uConsole)",
           "created   : %s (local)" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S %z"),
           "utc       : %s" % datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
           "device    : %s" % _device_model(),
           "hostname  : %s" % socket.gethostname()]
    if gps:
        lat, lon, fix = gps
        man.append("gps       : %.6f, %.6f  (fix=%d)" % (lat, lon, fix))
        man.append("gps_maps  : https://maps.google.com/?q=%.6f,%.6f" % (lat, lon))
    else:
        man.append("gps       : no fix (indoors / no GPS)")
    man.append("files     : %d" % len(files))
    man.append("")
    man.append("SHA-256                                                           FILE")

    total = 0
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            try:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                rel = os.path.relpath(p, CAPTURES)
                man.append("%s  captures/%s" % (h.hexdigest(), rel))
                z.write(p, "captures/" + rel)
                total += os.path.getsize(p)
            except Exception:
                pass
        manifest = "\n".join(man) + "\n"
        z.writestr("MANIFEST.txt", manifest)
        z.writestr("MANIFEST.sha256",
                   hashlib.sha256(manifest.encode()).hexdigest() + "  MANIFEST.txt\n")
    return zpath, len(files), total, gps


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "make"
    if cmd == "list":
        b = []
        for f in sorted(glob.glob(os.path.join(OUT, "evidence_*.zip")), reverse=True):
            st = os.stat(f)
            b.append({"name": os.path.basename(f), "bytes": st.st_size,
                      "time": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})
        print(json.dumps({"bundles": b})); return
    try:
        path, n, total, gps = make_bundle()
        print(json.dumps({"ok": True, "path": path, "files": n, "bytes": total,
                          "gps": ("%.6f,%.6f" % (gps[0], gps[1])) if gps else None}))
    except Exception as e:
        print(json.dumps({"err": str(e)}))


if __name__ == "__main__":
    main()
