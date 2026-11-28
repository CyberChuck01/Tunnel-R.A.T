#!/usr/bin/env python3
# =============================================================================
#  TUNNEL R.A.T. — Raspberry Pi Edition  |  Dashboard
#  cyberchuck01  |  Flask control panel, pairs with tunnel-rat-raspberrypi-install.sh
# -----------------------------------------------------------------------------
#  Five-section layout (Offensive / Defensive / Bluetooth / SDR / Wardriving)
#  plus Live Feeds, CLI, Files, WiFi and Pineapple tabs.
#
#  Tier-aware: reads /opt/tunnel-rat/config/manifest.json (written by the
#  installer) and only shows tools that were actually installed on this board,
#  so the exact same dashboard works on a Pi 3B+ (lite) and a Pi 5 (max).
#
#  Live packet feed is a real SSE stream off tcpdump (not snapshot polling).
#  /api/remote/* is API-key authed for the C5 "field mice" and Pager uploads.
#  Layout rotates with phone orientation (portrait/landscape via CSS).
# =============================================================================
import os, json, shlex, subprocess, threading, time, html, pathlib
from functools import wraps
from flask import (Flask, request, session, redirect, Response,
                   jsonify, stream_with_context)

# ---------------------------------------------------------------------------
#  config
# ---------------------------------------------------------------------------
TR_ROOT      = "/opt/tunnel-rat"
MANIFEST     = os.environ.get("TR_MANIFEST", f"{TR_ROOT}/config/manifest.json")
CAPTURES     = f"{TR_ROOT}/captures"
LOGS         = f"{TR_ROOT}/logs"
PORT         = int(os.environ.get("TR_PORT", "8080"))
ADMIN_USER   = "admin"
ADMIN_PASS   = "changeme"                     # <- change me
REMOTE_KEY   = os.environ.get("TR_REMOTE_KEY", "change-this-remote-key")  # field mice / pager
SECRET       = os.urandom(24)

app = Flask(__name__)
app.secret_key = SECRET

# ---------------------------------------------------------------------------
#  manifest
# ---------------------------------------------------------------------------
def load_manifest():
    try:
        with open(MANIFEST) as f:
            return json.load(f)
    except Exception:
        return {"edition": "Raspberry Pi", "device": "unknown", "tier": "lite",
                "ram_mb": 0, "arch": "?", "ap_ssid": "tunnel-rat",
                "ap_addr": "192.168.50.1", "installed": []}

def has(tool):
    return tool in load_manifest().get("installed", [])

# ---------------------------------------------------------------------------
#  action allowlist  (button -> argv).  Each entry notes the tool it needs so
#  we can hide it when that tool wasn't installed on this tier.
# ---------------------------------------------------------------------------
def cap_path(section, name):
    return f"{CAPTURES}/{section}/{name}-{int(time.time())}"

ACTIONS = {
    # --- Offensive ---
    "arp_recon":   dict(need="nmap",       section="Offensive",
                        label="Network Recon (nmap -sn)",
                        cmd=lambda: ["nmap", "-sn", local_subnet()]),
    "bettercap":   dict(need="bettercap",  section="Offensive",
                        label="Bettercap (net.probe + sniff)",
                        cmd=lambda: ["bettercap", "-eval",
                                     "net.probe on; net.recon on; events.stream off"]),
    "wifi_scan":   dict(need="aircrack-ng",section="Offensive",
                        label="WiFi Scan (iw dev scan)",
                        cmd=lambda: ["bash","-lc","iw dev | awk '/Interface/{print $2}'"]),
    "responder":   dict(need="responder",  section="Offensive",
                        label="Responder (analyze mode)",
                        cmd=lambda: ["python3", f"{TR_ROOT}/Responder/Responder.py",
                                     "-I", uplink_iface(), "-A"]),
    "hashcat_ver": dict(need="hashcat",    section="Offensive",
                        label="hashcat (version/benchmark)",
                        cmd=lambda: ["hashcat", "-V"]),

    # --- Defensive ---
    "suricata":    dict(need="suricata",   section="Defensive",
                        label="Suricata (test config)",
                        cmd=lambda: ["suricata", "-T", "-v"]),
    "clamscan":    dict(need="clamav",     section="Defensive",
                        label="ClamAV scan (captures)",
                        cmd=lambda: ["clamscan", "-r", CAPTURES]),
    "zeek_ver":    dict(need="zeek",       section="Defensive",
                        label="Zeek (version)",
                        cmd=lambda: ["zeek", "--version"]),
    "conns":       dict(need="base",       section="Defensive",
                        label="Active Connections (ss -tunap)",
                        cmd=lambda: ["ss", "-tunap"]),

    # --- Bluetooth ---
    "bt_scan":     dict(need="base",       section="Bluetooth",
                        label="BLE Scan (bluetoothctl)",
                        cmd=lambda: ["bash","-lc",
                                     "timeout 15 bluetoothctl --timeout 12 scan on || true"]),
    "bt_devs":     dict(need="base",       section="Bluetooth",
                        label="Known BT Devices",
                        cmd=lambda: ["bash","-lc","bluetoothctl devices || true"]),

    # --- SDR ---
    "sdr_test":    dict(need="rtl-sdr",    section="SDR",
                        label="RTL-SDR Test (rtl_test)",
                        cmd=lambda: ["bash","-lc","timeout 8 rtl_test -t || true"]),
    "adsb":        dict(need="dump1090",   section="SDR",
                        label="ADS-B (dump1090 10s)",
                        cmd=lambda: ["bash","-lc",
                                     "timeout 10 dump1090-fa --quiet 2>/dev/null || "
                                     "timeout 10 dump1090-mutability --quiet 2>/dev/null || true"]),

    # --- Wardriving ---
    "wardrive":    dict(need="kismet",     section="Wardriving",
                        label="Start Kismet Wardrive",
                        cmd=lambda: ["bash","-lc",
                                     f"nohup kismet -t TunnelRAT --override wardrive "
                                     f"--log-prefix {CAPTURES}/wardrive >/dev/null 2>&1 & echo started"]),
    "gps":         dict(need="gpsd",       section="Wardriving",
                        label="GPS Fix (gpspipe)",
                        cmd=lambda: ["bash","-lc","timeout 6 gpspipe -w -n 5 || true"]),
}

# ---------------------------------------------------------------------------
#  helpers
# ---------------------------------------------------------------------------
def uplink_iface():
    try:
        out = subprocess.check_output(
            ["bash","-lc","ip route show default | awk '/default/{print $5; exit}'"],
            text=True).strip()
        return out or "eth0"
    except Exception:
        return "eth0"

def local_subnet():
    try:
        out = subprocess.check_output(
            ["bash","-lc",
             "ip -o -f inet addr show | awk '/scope global/{print $4; exit}'"],
            text=True).strip()
        return out or "192.168.50.0/24"
    except Exception:
        return "192.168.50.0/24"

def run(argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return "[timed out]"
    except FileNotFoundError:
        return f"[not found: {argv[0]}]"
    except Exception as e:
        return f"[error: {e}]"

# ---------------------------------------------------------------------------
#  auth
# ---------------------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("auth"):
            return redirect("/login")
        return f(*a, **k)
    return w

def remote_key_ok():
    key = request.headers.get("X-TR-Key") or request.args.get("key")
    return key == REMOTE_KEY

# ---------------------------------------------------------------------------
#  routes — auth
# ---------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if (request.form.get("u") == ADMIN_USER and
                request.form.get("p") == ADMIN_PASS):
            session["auth"] = True
            return redirect("/")
        return LOGIN_HTML.replace("{{err}}", "Invalid credentials")
    return LOGIN_HTML.replace("{{err}}", "")

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

# ---------------------------------------------------------------------------
#  routes — main
# ---------------------------------------------------------------------------
@app.route("/")
@login_required
def index():
    return PAGE_HTML

@app.route("/api/manifest")
@login_required
def api_manifest():
    return jsonify(load_manifest())

@app.route("/api/actions")
@login_required
def api_actions():
    """Only actions whose required tool is installed on this tier."""
    out = {}
    for key, a in ACTIONS.items():
        if a["need"] == "base" or has(a["need"]):
            out[key] = {"label": a["label"], "section": a["section"]}
    return jsonify(out)

@app.route("/api/run/<action>", methods=["POST"])
@login_required
def api_run(action):
    a = ACTIONS.get(action)
    if not a:
        return jsonify(error="unknown action"), 404
    if a["need"] != "base" and not has(a["need"]):
        return jsonify(error=f"{a['need']} not installed on this tier"), 400
    return jsonify(output=run(a["cmd"]()))

# ---------------------------------------------------------------------------
#  CLI tab — session-authed shell with cwd tracking
# ---------------------------------------------------------------------------
_cli_cwd = {"path": TR_ROOT}

@app.route("/api/cli", methods=["POST"])
@login_required
def api_cli():
    cmd = (request.json or {}).get("cmd", "").strip()
    if not cmd:
        return jsonify(cwd=_cli_cwd["path"], out="")
    if cmd.startswith("cd"):
        target = cmd[2:].strip() or os.path.expanduser("~")
        new = os.path.normpath(os.path.join(_cli_cwd["path"], target)) \
              if not os.path.isabs(target) else target
        if os.path.isdir(new):
            _cli_cwd["path"] = new
            return jsonify(cwd=new, out="")
        return jsonify(cwd=_cli_cwd["path"], out=f"no such dir: {target}")
    out = run(["bash", "-lc", f"cd {shlex.quote(_cli_cwd['path'])} && {cmd}"], timeout=120)
    return jsonify(cwd=_cli_cwd["path"], out=out)

# ---------------------------------------------------------------------------
#  Live packet SSE stream  (true stream off tcpdump)
# ---------------------------------------------------------------------------
@app.route("/stream/packets")
@login_required
def stream_packets():
    iface = request.args.get("iface", uplink_iface())
    iface = "".join(c for c in iface if c.isalnum() or c in "._-")  # sanitize
    @stream_with_context
    def gen():
        try:
            p = subprocess.Popen(["tcpdump", "-l", "-n", "-i", iface],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, bufsize=1)
        except Exception as e:
            yield f"data: [tcpdump error: {e}]\n\n"; return
        try:
            for line in iter(p.stdout.readline, ""):
                yield f"data: {html.escape(line.rstrip())}\n\n"
        finally:
            p.terminate()
    return Response(gen(), mimetype="text/event-stream")

# ---------------------------------------------------------------------------
#  Generic Live Feeds SSE  (tail any known log source)
# ---------------------------------------------------------------------------
FEEDS = {
    "suricata": "/var/log/suricata/fast.log",
    "syslog":   "/var/log/syslog",
    "kismet":   f"{LOGS}/kismet.log",
    "dashboard":f"{LOGS}/dashboard.log",
}
@app.route("/stream/feed")
@login_required
def stream_feed():
    src = request.args.get("src", "syslog")
    path = FEEDS.get(src)
    @stream_with_context
    def gen():
        if not path or not os.path.exists(path):
            yield f"data: [no feed: {src}]\n\n"; return
        p = subprocess.Popen(["tail", "-n", "20", "-F", path],
                             stdout=subprocess.PIPE, text=True, bufsize=1)
        try:
            for line in iter(p.stdout.readline, ""):
                yield f"data: {html.escape(line.rstrip())}\n\n"
        finally:
            p.terminate()
    return Response(gen(), mimetype="text/event-stream")

# ---------------------------------------------------------------------------
#  Files tab — browse captures tree
# ---------------------------------------------------------------------------
@app.route("/api/files")
@login_required
def api_files():
    tree = {}
    base = pathlib.Path(CAPTURES)
    for sub in sorted(base.iterdir()) if base.exists() else []:
        if sub.is_dir():
            files = []
            for f in sorted(sub.glob("*")):
                if f.is_file():
                    files.append({"name": f.name, "size": f.stat().st_size,
                                  "path": str(f)})
            tree[sub.name] = files
    return jsonify(tree)

@app.route("/api/file")
@login_required
def api_file():
    path = request.args.get("path", "")
    rp = os.path.realpath(path)
    if not rp.startswith(os.path.realpath(CAPTURES)):
        return "access denied", 403
    try:
        return Response(open(rp, "rb").read(), mimetype="application/octet-stream",
                        headers={"Content-Disposition":
                                 f'attachment; filename="{os.path.basename(rp)}"'})
    except Exception as e:
        return f"[error: {e}]", 500

# ---------------------------------------------------------------------------
#  WiFi tab — scan / join networks on the USB uplink adapter (nmcli)
# ---------------------------------------------------------------------------
@app.route("/api/wifi/scan")
@login_required
def wifi_scan():
    return jsonify(out=run(["bash","-lc",
        "nmcli -t -f SSID,SIGNAL,SECURITY dev wifi list --rescan yes | sort -u"], 30))

@app.route("/api/wifi/connect", methods=["POST"])
@login_required
def wifi_connect():
    d = request.json or {}
    ssid, pw = d.get("ssid",""), d.get("pw","")
    if not ssid:
        return jsonify(error="ssid required"), 400
    argv = ["nmcli","dev","wifi","connect", ssid]
    if pw: argv += ["password", pw]
    return jsonify(out=run(argv, 45))

# ---------------------------------------------------------------------------
#  Pineapple tab — recon uploads from the WiFi Pineapple Pager payload
# ---------------------------------------------------------------------------
@app.route("/api/pineapple/uploads")
@login_required
def pineapple_uploads():
    d = os.path.join(CAPTURES, "misc")
    items = []
    if os.path.isdir(d):
        for f in sorted(pathlib.Path(d).glob("pager-*.json")):
            items.append({"name": f.name, "size": f.stat().st_size})
    return jsonify(items=items)

# ---------------------------------------------------------------------------
#  /api/remote/*  — API-key authed endpoints for field mice + Pager
# ---------------------------------------------------------------------------
@app.route("/api/remote/status")
def remote_status():
    if not remote_key_ok(): return jsonify(error="bad key"), 401
    m = load_manifest()
    return jsonify(ok=True, device=m.get("device"), tier=m.get("tier"),
                   ap=m.get("ap_ssid"))

@app.route("/api/remote/ble-audit-log", methods=["POST"])
def remote_ble():
    if not remote_key_ok(): return jsonify(error="bad key"), 401
    data = request.get_data(as_text=True)
    out = os.path.join(CAPTURES, "bluetooth",
                       f"mouse-ble-{int(time.time())}.jsonl")
    with open(out, "a") as f:
        f.write(data.rstrip() + "\n")
    return jsonify(ok=True, stored=os.path.basename(out))

@app.route("/api/remote/wardrive-hit", methods=["POST"])
def remote_hit():
    """Field-mouse hit: WiFi/BLE/Flock/Axon/Motorola/Meshtastic, GPS-tagged on this side."""
    if not remote_key_ok(): return jsonify(error="bad key"), 401
    data = request.get_data(as_text=True)
    out = os.path.join(CAPTURES, "wardrive",
                       f"mouse-hits-{time.strftime('%Y%m%d')}.jsonl")
    with open(out, "a") as f:
        f.write(data.rstrip() + "\n")
    return jsonify(ok=True)

@app.route("/api/remote/pager-upload", methods=["POST"])
def remote_pager():
    if not remote_key_ok(): return jsonify(error="bad key"), 401
    data = request.get_data(as_text=True)
    out = os.path.join(CAPTURES, "misc", f"pager-{int(time.time())}.json")
    with open(out, "w") as f:
        f.write(data)
    return jsonify(ok=True, stored=os.path.basename(out))

# ===========================================================================
#  HTML  (single-file; orientation-aware CSS)
# ===========================================================================
LOGIN_HTML = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Tunnel R.A.T. — login</title>
<style>
 body{background:#0a0e0a;color:#39ff14;font-family:ui-monospace,monospace;
      display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
 .box{border:1px solid #1f3d1f;border-radius:10px;padding:28px;width:280px;
      background:#0d120d;box-shadow:0 0 30px #0f2a0f}
 h1{font-size:18px;letter-spacing:2px;margin:0 0 4px} .sub{color:#2f7d2f;font-size:11px;margin-bottom:18px}
 input{width:100%;box-sizing:border-box;margin:6px 0;padding:10px;background:#071007;
       border:1px solid #1f3d1f;color:#39ff14;border-radius:6px;font-family:inherit}
 button{width:100%;margin-top:10px;padding:10px;background:#123d12;color:#39ff14;
        border:1px solid #39ff14;border-radius:6px;cursor:pointer;font-family:inherit}
 .err{color:#ff5555;font-size:12px;min-height:16px}
</style></head><body>
<form class=box method=post>
 <h1>TUNNEL R.A.T.</h1><div class=sub>Raspberry Pi Edition</div>
 <div class=err>{{err}}</div>
 <input name=u placeholder=user autocomplete=off>
 <input name=p type=password placeholder=pass>
 <button>ACCESS</button>
</form></body></html>"""

PAGE_HTML = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Tunnel R.A.T. — Raspberry Pi</title>
<style>
 :root{--bg:#0a0e0a;--panel:#0d120d;--line:#1f3d1f;--fg:#39ff14;--dim:#2f7d2f}
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--fg);font-family:ui-monospace,monospace}
 header{display:flex;align-items:center;gap:12px;padding:10px 14px;border-bottom:1px solid var(--line);
        background:var(--panel);position:sticky;top:0;z-index:5;flex-wrap:wrap}
 header h1{font-size:16px;letter-spacing:2px;margin:0}
 .chip{font-size:11px;color:var(--dim);border:1px solid var(--line);padding:2px 8px;border-radius:12px}
 .sp{flex:1}
 a.out{color:var(--dim);font-size:12px;text-decoration:none}
 nav{display:flex;flex-wrap:wrap;gap:6px;padding:8px 12px;border-bottom:1px solid var(--line)}
 nav button{background:#071007;color:var(--dim);border:1px solid var(--line);border-radius:14px;
            padding:6px 12px;cursor:pointer;font-family:inherit;font-size:12px}
 nav button.active{color:var(--fg);border-color:var(--fg);box-shadow:0 0 8px #124d12}
 main{padding:14px;display:grid;gap:10px}
 .tab{display:none} .tab.on{display:grid;gap:10px}
 .card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:8px}
 button.act{background:#102810;color:var(--fg);border:1px solid var(--line);border-radius:8px;
            padding:10px;cursor:pointer;font-family:inherit;font-size:12px;text-align:left}
 button.act:hover{border-color:var(--fg)}
 pre{background:#060a06;border:1px solid var(--line);border-radius:8px;padding:10px;
     max-height:46vh;overflow:auto;white-space:pre-wrap;font-size:12px;margin:0}
 input,select{background:#071007;border:1px solid var(--line);color:var(--fg);
              border-radius:6px;padding:8px;font-family:inherit}
 .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px}
 .mice{color:var(--dim);font-size:11px}
 /* ---- orientation: phone portrait stacks nav, landscape keeps it inline ---- */
 @media (orientation:portrait) and (max-width:640px){
   nav{flex-direction:row;overflow-x:auto}
   .grid{grid-template-columns:1fr 1fr}
 }
 @media (orientation:landscape) and (max-width:900px){
   main{grid-template-columns:1fr;max-width:none}
   .grid{grid-template-columns:repeat(auto-fill,minmax(180px,1fr))}
 }
</style></head><body>
<header>
 <h1>TUNNEL&nbsp;R.A.T.</h1>
 <span class=chip id=dev>…</span><span class=chip id=tier>…</span>
 <span class=sp></span><a class=out href=/logout>logout ⏻</a>
</header>
<nav id=nav></nav>
<main id=main></main>

<script>
const SECTIONS = ["Offensive","Defensive","Bluetooth","SDR","Wardriving",
                  "Live Feeds","Files","WiFi","Pineapple","CLI"];
let ACTIONS = {};
const $ = s => document.querySelector(s);

async function boot(){
  const m = await (await fetch('/api/manifest')).json();
  $('#dev').textContent  = (m.device||'Pi').replace('Raspberry Pi','Pi');
  $('#tier').textContent = 'tier: '+(m.tier||'?');
  ACTIONS = await (await fetch('/api/actions')).json();
  buildNav(); show('Offensive');
}
function buildNav(){
  const nav=$('#nav'); nav.innerHTML='';
  SECTIONS.forEach(s=>{
    const b=document.createElement('button'); b.textContent=s;
    b.onclick=()=>show(s); b.dataset.s=s; nav.appendChild(b);
  });
}
function show(s){
  document.querySelectorAll('#nav button').forEach(b=>
     b.classList.toggle('active', b.dataset.s===s));
  const main=$('#main'); main.innerHTML='';
  const t=document.createElement('div'); t.className='tab on'; main.appendChild(t);
  if(["Offensive","Defensive","Bluetooth","SDR","Wardriving"].includes(s)) toolSection(t,s);
  else if(s==="Live Feeds") liveFeeds(t);
  else if(s==="Files") filesTab(t);
  else if(s==="WiFi") wifiTab(t);
  else if(s==="Pineapple") pineappleTab(t);
  else if(s==="CLI") cliTab(t);
}

function card(parent,title){
  const c=document.createElement('div'); c.className='card';
  if(title){const h=document.createElement('div');h.style.marginBottom='8px';
            h.style.color='var(--dim)';h.textContent=title;c.appendChild(h);}
  parent.appendChild(c); return c;
}

function toolSection(t,section){
  const c=card(t,section+' tools');
  const g=document.createElement('div'); g.className='grid'; c.appendChild(g);
  const out=document.createElement('pre'); out.textContent='ready.';
  let any=false;
  for(const [k,a] of Object.entries(ACTIONS)){
    if(a.section!==section) continue; any=true;
    const b=document.createElement('button'); b.className='act'; b.textContent='▶ '+a.label;
    b.onclick=async()=>{out.textContent='running…';
      const r=await (await fetch('/api/run/'+k,{method:'POST'})).json();
      out.textContent=r.output||r.error||'(no output)';};
    g.appendChild(b);
  }
  if(!any){const p=document.createElement('div');p.className='mice';
    p.textContent='No '+section+' tools on this tier.';c.appendChild(p);}
  const oc=card(t,'output'); oc.appendChild(out);
}

function liveFeeds(t){
  const c=card(t,'Live packet stream');
  const row=document.createElement('div'); row.className='row';
  const inp=document.createElement('input'); inp.placeholder='iface (blank = uplink)';
  const btn=document.createElement('button'); btn.className='act'; btn.style.width='auto'; btn.textContent='▶ start';
  const stop=document.createElement('button'); stop.className='act'; stop.style.width='auto'; stop.textContent='■ stop';
  row.append(inp,btn,stop); c.appendChild(row);
  const pre=document.createElement('pre'); pre.textContent='idle'; c.appendChild(pre);
  let es=null;
  btn.onclick=()=>{ if(es)es.close();
    pre.textContent='';
    es=new EventSource('/stream/packets?iface='+encodeURIComponent(inp.value||''));
    es.onmessage=e=>{pre.textContent+=e.data+'\\n';pre.scrollTop=pre.scrollHeight;};};
  stop.onclick=()=>{if(es){es.close();es=null;pre.textContent+='\\n[stopped]';}};

  const c2=card(t,'Tail a feed');
  const sel=document.createElement('select');
  ['suricata','syslog','kismet','dashboard'].forEach(s=>{
    const o=document.createElement('option');o.value=s;o.textContent=s;sel.appendChild(o);});
  const b2=document.createElement('button');b2.className='act';b2.style.width='auto';b2.textContent='▶ tail';
  const r2=document.createElement('div');r2.className='row';r2.append(sel,b2);c2.appendChild(r2);
  const p2=document.createElement('pre');p2.textContent='idle';c2.appendChild(p2);
  let es2=null;
  b2.onclick=()=>{if(es2)es2.close();p2.textContent='';
    es2=new EventSource('/stream/feed?src='+sel.value);
    es2.onmessage=e=>{p2.textContent+=e.data+'\\n';p2.scrollTop=p2.scrollHeight;};};
}

async function filesTab(t){
  const c=card(t,'Captures');
  const tree=await (await fetch('/api/files')).json();
  for(const [sub,files] of Object.entries(tree)){
    const h=document.createElement('div');h.style.color='var(--fg)';h.style.margin='8px 0 4px';
    h.textContent=sub+'  ('+files.length+')';c.appendChild(h);
    if(!files.length){const e=document.createElement('div');e.className='mice';e.textContent='  empty';c.appendChild(e);}
    files.forEach(f=>{const a=document.createElement('a');a.className='mice';
      a.href='/api/file?path='+encodeURIComponent(f.path);a.textContent='  ↓ '+f.name+' ('+f.size+'b)';
      a.style.display='block';a.style.textDecoration='none';c.appendChild(a);});
  }
}

function wifiTab(t){
  const c=card(t,'Uplink WiFi (USB adapter)');
  const b=document.createElement('button');b.className='act';b.style.width='auto';b.textContent='⟳ scan';
  c.appendChild(b);
  const pre=document.createElement('pre');pre.textContent='scan to list networks';pre.style.marginTop='8px';c.appendChild(pre);
  const row=document.createElement('div');row.className='row';row.style.marginTop='8px';
  const ssid=document.createElement('input');ssid.placeholder='SSID';
  const pw=document.createElement('input');pw.placeholder='password';pw.type='password';
  const j=document.createElement('button');j.className='act';j.style.width='auto';j.textContent='join';
  row.append(ssid,pw,j);c.appendChild(row);
  b.onclick=async()=>{pre.textContent='scanning…';
    pre.textContent=(await (await fetch('/api/wifi/scan')).json()).out||'(none)';};
  j.onclick=async()=>{pre.textContent='connecting…';
    const r=await (await fetch('/api/wifi/connect',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ssid:ssid.value,pw:pw.value})})).json();
    pre.textContent=r.out||r.error;};
}

async function pineappleTab(t){
  const c=card(t,'WiFi Pineapple Pager — recon uploads');
  const r=await (await fetch('/api/pineapple/uploads')).json();
  if(!r.items.length){const e=document.createElement('div');e.className='mice';
    e.textContent='No pager uploads yet. Payload posts to /api/remote/pager-upload.';c.appendChild(e);return;}
  r.items.forEach(i=>{const d=document.createElement('div');d.className='mice';
    d.textContent='• '+i.name+' ('+i.size+'b)';c.appendChild(d);});
}

function cliTab(t){
  const c=card(t,'CLI');
  const pre=document.createElement('pre');pre.textContent='Tunnel R.A.T. shell';pre.style.maxHeight='54vh';c.appendChild(pre);
  const row=document.createElement('div');row.className='row';row.style.marginTop='8px';
  const ps=document.createElement('span');ps.className='mice';ps.textContent='$';
  const inp=document.createElement('input');inp.style.flex='1';inp.placeholder='command…';inp.autofocus=true;
  row.append(ps,inp);c.appendChild(row);
  const send=async()=>{const cmd=inp.value;if(!cmd.trim())return;
    pre.textContent+='\\n'+ps.textContent+' '+cmd;inp.value='';
    const r=await (await fetch('/api/cli',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({cmd})})).json();
    ps.textContent=r.cwd.replace('/opt/tunnel-rat','~')+' $';
    if(r.out)pre.textContent+='\\n'+r.out;
    pre.scrollTop=pre.scrollHeight;};
  inp.addEventListener('keydown',e=>{if(e.key==='Enter')send();});
}
boot();
</script></body></html>"""

# ---------------------------------------------------------------------------
if __name__ == "__main__":
    os.makedirs(LOGS, exist_ok=True)
    print(f"[tunnel-rat] dashboard on :{PORT}  (manifest: {MANIFEST})")
    app.run(host="0.0.0.0", port=PORT, threaded=True)
