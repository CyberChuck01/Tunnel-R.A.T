#!/usr/bin/env python3
# Tunnel R.A.T. - encrypted VOICE messages (CardputerZero)
# Short push-to-talk clips (<=10s) riding on the SAME NaCl vault as text
# comms.  The audio bytes are the ciphertext payload - the relay/dashboard
# only ever sees an opaque blob, never the voice.
#
# Reuses tr-comms-<device>.py for the vault + keys (must be `comms unlock`ed
# first, as the same user).  "Different methods": capture falls back through
# ffmpeg(pulse) -> pw-record -> arecord, and encoding prefers Opus @16k to
# keep a 10s clip around ~20 KB.
#
#   tr-voice send <contact> [sec]   record + encrypt + POST to their device
#   tr-voice inbox                  list received voice clips
#   tr-voice play <n>               decrypt clip #n and play it
#   tr-voice rec <sec>              record a local test clip (no send)
import os, sys, json, time, base64, tempfile, subprocess, shutil, pathlib
import importlib.util, urllib.request

INSTALL_DIR = pathlib.Path(os.environ.get("TR_INSTALL_DIR", "/opt/tunnel-rat"))
DEVICE = os.environ.get("TR_DEVICE", "cardputerzero")
COMMS  = INSTALL_DIR / "comms"
VINBOX = COMMS / "voice-inbox.jsonl"
PORT   = 8080
MAXSEC = 10           # hard cap - conserve data
RATE   = 16000        # mono 16k: fine for speech
BITRATE = "16k"       # opus target


# --- reuse the comms module (vault + crypto + API key) -----------------------
def _load_comms():
    p = INSTALL_DIR / f"tr-comms-{DEVICE}.py"
    if not p.exists():
        sys.exit("comms engine missing - voice needs the Comms vault")
    spec = importlib.util.spec_from_file_location("trcomms", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def have(c):
    return shutil.which(c) is not None


def clamp(sec):
    try:
        s = int(sec)
    except Exception:
        s = MAXSEC
    return max(1, min(MAXSEC, s))


# --- capture: try several methods, newest-compact first ----------------------
def record(sec):
    """Record `sec` seconds of mic audio. Returns (path, fmt) or (None, None)."""
    sec = clamp(sec)
    tmpd = tempfile.mkdtemp(prefix="trvoice-")
    opus = os.path.join(tmpd, "clip.opus")
    wav  = os.path.join(tmpd, "clip.wav")

    # method 1: ffmpeg straight off the PipeWire/Pulse default source -> opus
    if have("ffmpeg"):
        r = subprocess.run(
            ["ffmpeg", "-y", "-f", "pulse", "-i", "default", "-t", str(sec),
             "-ac", "1", "-ar", str(RATE), "-c:a", "libopus", "-b:a", BITRATE,
             opus],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and os.path.getsize(opus) > 0:
            return opus, "opus"

    # method 2: pw-record -> wav, then ffmpeg -> opus if we can
    if have("pw-record"):
        # pw-record has no duration flag; cap it with a timed terminate
        try:
            p = subprocess.Popen(["pw-record", "--rate", str(RATE),
                                  "--channels", "1", "--", wav],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(sec)
            p.terminate()
            try: p.wait(timeout=2)
            except Exception: p.kill()
        except Exception:
            pass
        if os.path.exists(wav) and os.path.getsize(wav) > 0:
            if have("ffmpeg"):
                r = subprocess.run(["ffmpeg", "-y", "-i", wav, "-ac", "1",
                                    "-ar", str(RATE), "-c:a", "libopus",
                                    "-b:a", BITRATE, opus],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if r.returncode == 0 and os.path.getsize(opus) > 0:
                    return opus, "opus"
            return wav, "wav"

    # method 3: arecord (ALSA) -> wav
    if have("arecord"):
        r = subprocess.run(["arecord", "-q", "-d", str(sec), "-f", "S16_LE",
                            "-c", "1", "-r", str(RATE), wav],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and os.path.exists(wav) and os.path.getsize(wav) > 0:
            if have("ffmpeg"):
                subprocess.run(["ffmpeg", "-y", "-i", wav, "-c:a", "libopus",
                                "-b:a", BITRATE, opus],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if os.path.exists(opus) and os.path.getsize(opus) > 0:
                    return opus, "opus"
            return wav, "wav"

    return None, None


def play_file(path, fmt):
    if have("ffplay"):
        subprocess.run(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path])
        return True
    if fmt == "opus" and have("ffmpeg") and have("pw-play"):
        wav = path + ".wav"
        subprocess.run(["ffmpeg", "-y", "-i", path, wav],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["pw-play", wav]); return True
    if have("pw-play"):
        subprocess.run(["pw-play", path]); return True
    if have("mpg123"):
        subprocess.run(["mpg123", "-q", path]); return True
    print("no audio player available"); return False


# --- commands ----------------------------------------------------------------
def cmd_send(args):
    cm = _load_comms()
    c = cm.need_unlocked()
    name = args[0] if args else input("send voice to (contact): ").strip()
    con = next((k for k in c["contacts"] if k["name"] == name), None)
    if not con:
        sys.exit("no such contact (add them in Comms first)")
    if not con.get("host"):
        sys.exit(f"{name} has no host/IP set")
    sec = clamp(args[1]) if len(args) > 1 else MAXSEC
    print(f"recording {sec}s ... speak now")
    path, fmt = record(sec)
    if not path:
        sys.exit("capture failed - no mic/recorder (ffmpeg/pw-record/arecord)")
    raw = pathlib.Path(path).read_bytes()
    print(f"captured {len(raw)} bytes ({fmt}), encrypting ...")
    box = cm.Box(cm.PrivateKey(cm.ub(c["own"]["priv"])),
                 cm.PublicKey(cm.ub(con["pub"])))
    enc = box.encrypt(raw)
    body = json.dumps({"from": c["own"]["pub"], "nonce": cm.b(enc.nonce),
                       "cipher": cm.b(enc.ciphertext), "fmt": fmt,
                       "kind": "voice", "ts": int(time.time())}).encode()
    url = f"http://{con['host']}:{PORT}/api/voice"
    req = urllib.request.Request(url, data=body, method="POST",
            headers={"Content-Type": "application/json", "X-API-Key": cm.API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            print(f"voice sent to {name} ({r.status}, {len(enc.ciphertext)} enc bytes)")
    except Exception as e:
        sys.exit(f"send failed: {e}")


def _entries():
    if not VINBOX.exists():
        return []
    out = []
    for line in open(VINBOX):
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def cmd_inbox(_):
    cm = _load_comms()
    c = cm.need_unlocked()
    by_pub = {k["pub"]: k["name"] for k in c["contacts"]}
    es = _entries()
    if not es:
        print("no voice clips yet"); return
    for i, m in enumerate(es, 1):
        who = by_pub.get(m.get("from"), (m.get("from", "?")[:12] + ".."))
        t = time.strftime("%m-%d %H:%M", time.localtime(m.get("ts", 0)))
        print(f"{i:>2}. [{t}] {who}   ({m.get('fmt', '?')})")
    print("\nplay one:  Voice -> play, enter the number")


def cmd_play(args):
    cm = _load_comms()
    c = cm.need_unlocked()
    es = _entries()
    if not es:
        print("no voice clips"); return
    try:
        n = int(args[0]) if args else int(input("play clip #: "))
    except Exception:
        print("need a number"); return
    if not (1 <= n <= len(es)):
        print("out of range"); return
    m = es[n - 1]
    priv = cm.PrivateKey(cm.ub(c["own"]["priv"]))
    try:
        box = cm.Box(priv, cm.PublicKey(cm.ub(m["from"])))
        raw = box.decrypt(cm.ub(m["cipher"]), cm.ub(m["nonce"]))
    except Exception:
        print("can't decrypt this clip (not addressed to your key)"); return
    fmt = m.get("fmt", "opus")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix="." + fmt)
    tmp.write(raw); tmp.close()
    print(f"playing clip {n} ({len(raw)} bytes) ...")
    play_file(tmp.name, fmt)
    try: os.unlink(tmp.name)
    except Exception: pass


def cmd_rec(args):
    sec = clamp(args[0]) if args else MAXSEC
    print(f"recording {sec}s local test ... speak now")
    path, fmt = record(sec)
    if not path:
        sys.exit("capture failed - no mic/recorder found")
    print(f"captured {os.path.getsize(path)} bytes ({fmt}) - playing back")
    play_file(path, fmt)


CMDS = {"send": cmd_send, "inbox": cmd_inbox, "play": cmd_play, "rec": cmd_rec}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "inbox"
    fn = CMDS.get(cmd)
    if not fn:
        sys.exit(f"unknown '{cmd}'. one of: {', '.join(CMDS)}")
    try:
        fn(sys.argv[2:])
    except KeyboardInterrupt:
        print()
    except SystemExit:
        raise
    except Exception as e:
        sys.exit(f"error: {e}")
