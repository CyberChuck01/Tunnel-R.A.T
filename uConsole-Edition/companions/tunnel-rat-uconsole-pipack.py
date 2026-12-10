#!/usr/bin/env python3
"""
Tunnel R.A.T. - PiPack remote  (uConsole Edition)

Headless client to the PiPack's PiPack_remote_server.py (over its hotspot,
default 10.3.141.1:8787, X-API-Key) - nothing changes on the PiPack side.
The dashboard PIPACK tab drives this; each subcommand prints JSON.

  config [host port key ssid pass]   -> {ok, cfg}   (no args = show cfg)
  status / live / adapters / files / wigle / orbic  -> proxied PiPack JSON
  wardrive on|off                    -> start/stop a wardrive
  upload                             -> push wiglecsv to WiGLE
  wigle-refresh                      -> refresh WiGLE me/team stats
  power reboot|shutdown              -> PiPack power control
  join                               -> join the PiPack hotspot (nmcli)
"""
import os, sys, json, urllib.request, urllib.error, subprocess

CFG_PATH = os.environ.get("TR_PIPACK_CFG", "/opt/tunnel-rat/config/pipack.json")
CFG = {"host": "10.3.141.1", "port": 8787, "api_key": "", "ssid": "PiPack", "pass": ""}


def load_cfg():
    try:
        CFG.update(json.load(open(CFG_PATH)))
    except Exception:
        pass


def save_cfg():
    try:
        os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
        json.dump(CFG, open(CFG_PATH, "w"), indent=1)
    except Exception:
        pass


def api(method, path, body=None, timeout=6):
    url = "http://%s:%d%s" % (CFG["host"], int(CFG["port"]), path)
    data = json.dumps(body or {}).encode() if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"X-API-Key": CFG["api_key"],
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            j = json.loads(r.read().decode() or "{}")
            return bool(j.get("ok", True)), j
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode() or "{}")
        except Exception:
            j = {}
        return False, {"msg": j.get("msg") or ("HTTP %d" % e.code)}
    except Exception as e:
        return False, {"msg": "no link: %s" % (str(e).split("]")[-1].strip()[:50] or e.__class__.__name__)}


def join_hotspot():
    if not CFG.get("ssid"):
        return False, "no hotspot SSID in settings"
    cmd = ["nmcli", "dev", "wifi", "connect", CFG["ssid"]] + \
          (["password", CFG["pass"]] if CFG.get("pass") else [])
    for pre in ([], ["sudo", "-n"]):
        try:
            r = subprocess.run(pre + cmd, capture_output=True, text=True, timeout=25)
            if r.returncode == 0:
                return True, "joined " + CFG["ssid"]
        except Exception:
            pass
    return False, "could not join " + CFG["ssid"]


def out(d):
    print(json.dumps(d)); sys.exit(0)


def main():
    load_cfg()
    a = sys.argv[1:]
    cmd = a[0] if a else "status"

    if cmd == "config":
        if len(a) >= 2:
            keys = ["host", "port", "api_key", "ssid", "pass"]
            for i, v in enumerate(a[1:]):
                if i < len(keys):
                    CFG[keys[i]] = int(v) if keys[i] == "port" else v
            save_cfg()
        out({"ok": True, "cfg": {k: CFG[k] for k in ("host", "port", "ssid")}})

    gets = {"status": "/status", "live": "/live", "adapters": "/adapters",
            "files": "/files", "wigle": "/wigle", "orbic": "/orbic", "ping": "/ping"}
    if cmd in gets:
        ok, j = api("GET", gets[cmd])
        j["ok"] = ok; out(j)

    if cmd == "wardrive":
        on = (len(a) > 1 and a[1] == "on")
        ok, j = api("POST", "/wardrive/start" if on else "/wardrive/stop")
        j["ok"] = ok; out(j)

    if cmd == "upload":
        ok, j = api("POST", "/upload"); j["ok"] = ok; out(j)

    if cmd == "wigle-refresh":
        ok, j = api("POST", "/wigle/refresh"); j["ok"] = ok; out(j)

    if cmd == "power":
        ok, j = api("POST", "/system/power", {"action": a[1] if len(a) > 1 else "reboot"})
        j["ok"] = ok; out(j)

    if cmd == "join":
        ok, msg = join_hotspot(); out({"ok": ok, "msg": msg})

    out({"err": "unknown command: " + cmd})


if __name__ == "__main__":
    main()
