#!/usr/bin/env python3
# Tunnel R.A.T. - NFC (CardputerZero)
# Tag read/write + tap-to-exchange-contact, wired into the Comms vault.
# Reader: PN532 (usb or tty) or ACR122U (usb) via nfcpy.
#
#   tr-nfc-cardputerzero.py info            is a reader present? which path?
#   tr-nfc-cardputerzero.py poll            wait for a tag, show UID + any text
#   tr-nfc-cardputerzero.py read            dump all NDEF records on a tag
#   tr-nfc-cardputerzero.py write <text>    write a Text NDEF record
#   tr-nfc-cardputerzero.py share           write YOUR comms contact to a tag
#   tr-nfc-cardputerzero.py grab            read a TR contact tag -> add to vault
#   tr-nfc-cardputerzero.py path [value]    show/set reader path (usb | tty:USB0:pn532)
import os, sys, json, time, socket, importlib.util, pathlib

INSTALL_DIR = pathlib.Path(os.environ.get("TR_INSTALL_DIR", "/opt/tunnel-rat"))
DEVICE = os.environ.get("TR_DEVICE", "cardputerzero")
CFG    = INSTALL_DIR / "config" / "nfc.path"
DEFAULT_PATH = "usb"
POLL_SECS = 15


# --- reader path -------------------------------------------------------------
def reader_path():
    try:
        v = CFG.read_text().strip()
        if v:
            return v
    except Exception:
        pass
    return os.environ.get("TR_NFC_PATH", DEFAULT_PATH)


def _nfc():
    try:
        import nfc, ndef  # noqa
        return nfc, ndef
    except Exception:
        sys.exit("nfcpy not installed - run: sudo /opt/tunnel-rat/venv/bin/pip "
                 "install nfcpy ndeflib")


def open_clf(quiet=False):
    nfc, _ = _nfc()
    path = reader_path()
    try:
        return nfc.ContactlessFrontend(path)
    except Exception as e:
        if quiet:
            return None
        sys.exit(f"no NFC reader on '{path}' ({e}).\n"
                 f"plug in a PN532/ACR122U, or set the path:  nfc path tty:USB0:pn532")


def _connect(clf):
    """Block until a tag taps (or POLL_SECS elapses). Returns tag or None."""
    deadline = time.time() + POLL_SECS
    return clf.connect(rdwr={"on-connect": lambda tag: False},
                       terminate=lambda: time.time() > deadline)


# --- comms vault reuse (same keys as text/voice) -----------------------------
def _load_comms():
    p = INSTALL_DIR / f"tr-comms-{DEVICE}.py"
    if not p.exists():
        sys.exit("comms engine missing - NFC contact exchange needs the vault")
    spec = importlib.util.spec_from_file_location("trcomms", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def own_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return ""


# --- commands ----------------------------------------------------------------
def cmd_info(_):
    path = reader_path()
    clf = open_clf(quiet=True)
    if clf:
        print(f"NFC reader: FOUND  (path: {path})")
        try:
            print("  " + str(clf.device))
        except Exception:
            pass
        clf.close()
    else:
        print(f"NFC reader: not found on '{path}'")
        print("  plug in a PN532 or ACR122U, then try again.")
        print("  UART PN532?  nfc path tty:USB0:pn532")


def _show_tag(tag, ndef):
    uid = getattr(tag, "identifier", b"")
    print(f"tag: {tag}")
    if uid:
        print("UID: " + uid.hex().upper())
    if getattr(tag, "ndef", None) and tag.ndef.records:
        for i, rec in enumerate(tag.ndef.records, 1):
            if isinstance(rec, ndef.TextRecord):
                print(f"  [{i}] text: {rec.text}")
            elif isinstance(rec, ndef.UriRecord):
                print(f"  [{i}] uri : {rec.iri}")
            else:
                print(f"  [{i}] {rec.type}")
    else:
        print("  (no NDEF data)")


def cmd_poll(_):
    nfc, ndef = _nfc()
    clf = open_clf()
    print(f"hold a tag to the reader ... ({POLL_SECS}s)")
    try:
        tag = _connect(clf)
    finally:
        clf.close()
    if not tag:
        print("no tag (timed out)"); return
    _show_tag(tag, ndef)


cmd_read = cmd_poll


def cmd_write(args):
    nfc, ndef = _nfc()
    text = " ".join(args) if args else input("text to write: ")
    clf = open_clf()
    print(f"hold a writable tag to the reader ... ({POLL_SECS}s)")
    try:
        tag = _connect(clf)
        if not tag:
            print("no tag (timed out)"); return
        if not getattr(tag, "ndef", None):
            print("tag isn't NDEF-formatted / not writable"); return
        tag.ndef.records = [ndef.TextRecord(text)]
        print("written:", text)
    except Exception as e:
        print("write failed:", e)
    finally:
        clf.close()


def cmd_share(_):
    nfc, ndef = _nfc()
    cm = _load_comms()
    c = cm.need_unlocked()
    name = socket.gethostname()
    payload = json.dumps({"tr": "contact", "name": name,
                          "pub": c["own"]["pub"], "host": own_ip()})
    clf = open_clf()
    print(f"hold a writable tag to share YOUR key ... ({POLL_SECS}s)")
    try:
        tag = _connect(clf)
        if not tag:
            print("no tag (timed out)"); return
        if not getattr(tag, "ndef", None):
            print("tag isn't NDEF-formatted / not writable"); return
        tag.ndef.records = [ndef.TextRecord(payload)]
        print(f"shared contact '{name}' to tag.")
    except Exception as e:
        print("write failed:", e)
    finally:
        clf.close()


def cmd_grab(_):
    nfc, ndef = _nfc()
    cm = _load_comms()
    clf = open_clf()
    print(f"tap a TR contact tag to import ... ({POLL_SECS}s)")
    try:
        tag = _connect(clf)
    finally:
        clf.close()
    if not tag:
        print("no tag (timed out)"); return
    rec_text = None
    if getattr(tag, "ndef", None) and tag.ndef.records:
        for rec in tag.ndef.records:
            if isinstance(rec, ndef.TextRecord):
                rec_text = rec.text
                break
    if not rec_text:
        print("no text record on that tag"); return
    try:
        info = json.loads(rec_text)
        assert info.get("tr") == "contact" and info.get("pub")
    except Exception:
        print("not a Tunnel R.A.T. contact tag"); return
    try:
        cm.PublicKey(cm.ub(info["pub"]))
    except Exception:
        print("contact tag has an invalid key"); return
    # persist into the vault (needs the passphrase, like `comms add`)
    p = cm.getpass.getpass("vault passphrase to save this contact: ")
    try:
        data = cm.vault_read(p)
    except Exception:
        print("wrong passphrase"); return
    name = info.get("name") or ("tag-" + info["pub"][:6])
    data["contacts"] = [k for k in data["contacts"] if k["name"] != name]
    data["contacts"].append({"name": name, "pub": info["pub"],
                             "host": info.get("host", "")})
    cm.vault_write(data, p)
    cm.cache_write(data)
    print(f"added contact '{name}' ({info.get('host', 'no host')}).")


def cmd_path(args):
    if args:
        CFG.parent.mkdir(parents=True, exist_ok=True)
        CFG.write_text(args[0].strip())
        print("reader path set to:", args[0].strip())
    else:
        print("reader path:", reader_path())


CMDS = {"info": cmd_info, "poll": cmd_poll, "read": cmd_read, "write": cmd_write,
        "share": cmd_share, "grab": cmd_grab, "path": cmd_path}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "info"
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
