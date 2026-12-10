#!/usr/bin/env python3
"""
Tunnel R.A.T. - YouTube  (uConsole Edition)

Search or play public YouTube videos straight on the uConsole's own screen via
yt-dlp + mpv (no browser, no sign-in). The dashboard MEDIA tab drives it:

  search <query>   -> {results:[{title,url}]}   (JSON)
  play <url>       -> launches mpv on the uConsole display, returns {ok}
  stop             -> kills any playing mpv

Capped at <=480p so the CM4 keeps up. Plays on DISPLAY :0 (LXDE desktop);
falls back to the DRM video output if no X display is available.
"""
import json, os, shutil, subprocess, sys

FMT = "bestvideo[height<=480]+bestaudio/best[height<=480]/best"


def out(d):
    print(json.dumps(d)); sys.exit(0)


def search(query, n=10):
    if not shutil.which("yt-dlp"):
        out({"err": "yt-dlp not installed"})
    try:
        r = subprocess.run(["yt-dlp", "ytsearch%d:%s" % (n, query),
                            "--flat-playlist", "--no-warnings", "-J"],
                           capture_output=True, text=True, timeout=45)
        data = json.loads(r.stdout or "{}")
        res = []
        for e in data.get("entries", []) or []:
            vid = e.get("id") or ""
            if vid:
                res.append({"title": e.get("title") or "(untitled)",
                            "url": "https://www.youtube.com/watch?v=" + vid})
        out({"results": res})
    except Exception as e:
        out({"err": str(e)})


def play(url):
    if not shutil.which("mpv"):
        out({"err": "mpv not installed"})
    subprocess.run(["pkill", "-f", "mpv --"], capture_output=True)
    env = dict(os.environ)
    if os.path.exists("/tmp/.X11-unix/X0"):
        env.setdefault("DISPLAY", ":0")
        vo = ["--vo=gpu", "--fs"]
    else:
        vo = ["--vo=drm", "--drm-device=/dev/dri/card1"]
    cmd = ["mpv"] + vo + ["--ytdl-format=" + FMT, "--really-quiet", url]
    subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out({"ok": True, "playing": url})


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        out({"err": "usage: search <q> | play <url> | stop"})
    if a[0] == "search":
        search(" ".join(a[1:]) or "tunnel rat")
    elif a[0] == "play" and len(a) > 1:
        play(a[1])
    elif a[0] == "stop":
        subprocess.run(["pkill", "-f", "mpv --"], capture_output=True)
        out({"ok": True})
    else:
        out({"err": "bad args"})
