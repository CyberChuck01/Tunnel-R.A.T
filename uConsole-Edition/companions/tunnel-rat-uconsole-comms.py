#!/usr/bin/env python3
"""
Tunnel R.A.T. - Rat Mail backend  (uConsole Edition)

Headless CLI the dashboard COMMS tab drives (no LCD/curses - the web UI is the
front end). gpg does the crypto; messages travel as PGP ciphertext over HTTP to
each contact's Rat Mail listener (port 8765). Same keyring/paths/wire protocol
as the Cardputer Zero build, so the two interoperate.

Every subcommand prints a single JSON object on stdout.

  status                       -> {name, fpr, haskey, contacts, inbox}
  setname <name>               -> {ok}
  genkey <name>                -> {ok, fpr}      (name = key UID + mail name)
  mypub                        -> {ok, armored}
  contacts                     -> {contacts:[{name,ip,fpr}]}
  addcontact <ip>              -> {ok, name, fpr}  (fetches + imports their pubkey)
  delcontact <fpr>             -> {ok}
  send <fpr> <ip> <<<text      -> {ok}            (plaintext on stdin)
  inbox                        -> {msgs:[{id,from,time}]}
  read <id>                    -> {ok, from, time, text}
  del <id>                     -> {ok}
"""
import os, sys, json, time, glob, subprocess
import urllib.request

GNUPGHOME = os.environ.get("TR_GNUPGHOME", "/opt/tunnel-rat/pgp/gnupg")
COMMS = os.environ.get("TR_COMMS", "/opt/tunnel-rat/comms")
INBOX = os.path.join(COMMS, "inbox")
CONTACTS = os.path.join(COMMS, "contacts.json")
NAMEF = os.path.join(COMMS, "myname")
PORT = int(os.environ.get("TR_MAIL_PORT", "8765"))
for d in (GNUPGHOME, COMMS, INBOX):
    os.makedirs(d, exist_ok=True)
try:
    os.chmod(GNUPGHOME, 0o700)
except Exception:
    pass


def out(d):
    print(json.dumps(d)); sys.exit(0)


def genv():
    return dict(os.environ, GNUPGHOME=GNUPGHOME)


def gpg(args, stdin=None, timeout=60):
    try:
        r = subprocess.run(["gpg", "--batch", "--yes"] + args, env=genv(),
                           input=stdin, capture_output=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return 1, b"", str(e).encode()


def my_fpr():
    _, o, _ = gpg(["--list-secret-keys", "--with-colons"])
    for ln in o.decode("utf-8", "replace").splitlines():
        if ln.startswith("fpr:"):
            return ln.split(":")[9]
    return ""


def load_contacts():
    try:
        return json.load(open(CONTACTS))
    except Exception:
        return []


def save_contacts(c):
    json.dump(c, open(CONTACTS, "w"), indent=1)


def myname():
    try:
        return open(NAMEF).read().strip() or "TunnelRat"
    except Exception:
        return "TunnelRat"


def main():
    a = sys.argv[1:]
    if not a:
        out({"err": "no command"})
    cmd = a[0]

    if cmd == "status":
        out({"name": myname(), "fpr": my_fpr(), "haskey": bool(my_fpr()),
             "contacts": len(load_contacts()),
             "inbox": len(glob.glob(os.path.join(INBOX, "*.asc")))})

    if cmd == "setname":
        open(NAMEF, "w").write((a[1] if len(a) > 1 else "TunnelRat")[:40])
        out({"ok": True, "name": myname()})

    if cmd == "genkey":
        name = (a[1] if len(a) > 1 else "TunnelRat")[:40]
        if my_fpr():
            out({"ok": True, "fpr": my_fpr(), "note": "key already exists"})
        batch = ("%no-protection\nKey-Type: eddsa\nKey-Curve: ed25519\n"
                 "Subkey-Type: ecdh\nSubkey-Curve: cv25519\n"
                 "Name-Real: %s\nExpire-Date: 0\n%%commit\n" % name)
        rc, o, e = gpg(["--gen-key"], stdin=batch.encode(), timeout=120)
        if rc != 0:
            out({"err": e.decode("utf-8", "replace")[-300:]})
        open(NAMEF, "w").write(name)
        out({"ok": True, "fpr": my_fpr()})

    if cmd == "mypub":
        f = my_fpr()
        if not f:
            out({"err": "no key - generate one first"})
        rc, o, e = gpg(["--armor", "--export", f])
        out({"ok": True, "armored": o.decode("utf-8", "replace")})

    if cmd == "contacts":
        out({"contacts": load_contacts()})

    if cmd == "addcontact":
        ip = a[1]
        try:
            pub = urllib.request.urlopen("http://%s:%d/pubkey" % (ip, PORT), timeout=8).read()
            name = urllib.request.urlopen("http://%s:%d/ping" % (ip, PORT), timeout=8).read().decode("utf-8", "replace")
            name = name.replace("pong", "").strip() or ip
        except Exception as ex:
            out({"err": "could not reach %s: %s" % (ip, ex)})
        if b"BEGIN PGP PUBLIC KEY" not in pub:
            out({"err": "no public key at that address (did they generate one?)"})
        rc, o, e = gpg(["--import"], stdin=pub)
        fpr = ""
        for ln in (e or b"").decode("utf-8", "replace").splitlines():
            if "key " in ln and ":" in ln:
                pass
        # re-derive the imported fpr from the armored block
        rc2, o2, _ = gpg(["--show-keys", "--with-colons"], stdin=pub)
        for ln in o2.decode("utf-8", "replace").splitlines():
            if ln.startswith("fpr:"):
                fpr = ln.split(":")[9]; break
        c = [x for x in load_contacts() if x.get("fpr") != fpr and x.get("ip") != ip]
        c.append({"name": name, "ip": ip, "fpr": fpr})
        save_contacts(c)
        out({"ok": True, "name": name, "fpr": fpr})

    if cmd == "delcontact":
        fpr = a[1]
        save_contacts([x for x in load_contacts() if x.get("fpr") != fpr])
        out({"ok": True})

    if cmd == "send":
        fpr, ip = a[1], a[2]
        text = sys.stdin.read()
        rc, o, e = gpg(["--armor", "--trust-model", "always", "--encrypt",
                        "--recipient", fpr], stdin=text.encode())
        if rc != 0 or b"BEGIN PGP MESSAGE" not in o:
            out({"err": "encrypt failed: " + e.decode("utf-8", "replace")[-200:]})
        payload = json.dumps({"from": myname(), "armored": o.decode()}).encode()
        try:
            req = urllib.request.Request("http://%s:%d/msg" % (ip, PORT),
                                         data=payload,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
        except Exception as ex:
            out({"err": "sent-to-self (saved) but delivery failed: %s" % ex})
        out({"ok": True})

    if cmd == "inbox":
        msgs = []
        for f in sorted(glob.glob(os.path.join(INBOX, "*.asc")), reverse=True):
            frm, tm = "?", ""
            try:
                for ln in open(f):
                    if ln.startswith("X-From:"):
                        frm = ln.split(":", 1)[1].strip()
                    elif ln.startswith("X-Time:"):
                        tm = ln.split(":", 1)[1].strip()
                    elif ln.startswith("-----BEGIN"):
                        break
            except Exception:
                pass
            msgs.append({"id": os.path.basename(f), "from": frm, "time": tm})
        out({"msgs": msgs})

    if cmd == "read":
        f = os.path.join(INBOX, os.path.basename(a[1]))
        if not os.path.isfile(f):
            out({"err": "no such message"})
        frm, tm, body = "?", "", []
        inbody = False
        for ln in open(f):
            if ln.startswith("X-From:"):
                frm = ln.split(":", 1)[1].strip()
            elif ln.startswith("X-Time:"):
                tm = ln.split(":", 1)[1].strip()
            elif ln.startswith("-----BEGIN"):
                inbody = True
            if inbody:
                body.append(ln)
        rc, o, e = gpg(["--decrypt"], stdin="".join(body).encode())
        txt = o.decode("utf-8", "replace") if rc == 0 else "(could not decrypt: %s)" % e.decode("utf-8", "replace")[-200:]
        out({"ok": True, "from": frm, "time": tm, "text": txt})

    if cmd == "del":
        f = os.path.join(INBOX, os.path.basename(a[1]))
        try:
            os.remove(f)
        except Exception:
            pass
        out({"ok": True})

    out({"err": "unknown command: " + cmd})


if __name__ == "__main__":
    main()
