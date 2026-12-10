# Tunnel R.A.T. — uConsole Edition (NanoPi v19 port)

A faithful port of the NanoPi Zero2 **Tunnel R.A.T. v19** dashboard to the
**ClockworkPi uConsole (CM4)** running **ak-rex DragonOS** (Debian 13 "Trixie").
Same UI, same rat artwork, same tabs and buttons as the NanoPi — the environment
differences (user `dragon`, the `/opt/tunnel-rat` tree, `wlan0`, `/dev/portapack`)
are handled by the installer and the systemd service.

## What's in the package

```
tunnel-rat-uconsole/
  tunnel-rat-uconsole-install.sh     installer (DragonOS-aware, idempotent)
  tunnel-rat-uconsole-dashboard.py   the dashboard (Flask, port 8080)
  tunnel-rat-icon.png                desktop launcher icon
  companions/                        scripts the dashboard buttons call
    tr-lib.sh                        shared helpers (adapter / subnet detection)
    net-defense.sh                   DEFENSIVE tab: device watch + MAC blocking
    deauth.sh                        DEFENSIVE tab: targeted deauth (needs monitor-mode adapter)
    rogue-ap.sh                      OFFENSIVE tab: test AP (needs a 2nd adapter)
    wardrive-logger.sh               WARDRIVE tab: kismet/airodump logging
    surveillance_ouis.txt            sightings watchlist seed (Flock/Axon/…)
    payloads/sightings-tracker.sh    RECON: scan Wi-Fi+BLE for surveillance OUIs
    tunnel-rat-uconsole-comms.py             COMMS: Rat Mail PGP messaging backend
    tunnel-rat-uconsole-ratmail-listener.py  COMMS: inbound mail listener (:8765 service)
    tunnel-rat-uconsole-burn.sh              SECURITY: duress "burn the house down" wipe + LUKS vault
    tunnel-rat-uconsole-bundle.py            SECURITY: hashed, GPS-tagged evidence bundles
    tunnel-rat-uconsole-sched.py             SECURITY: unattended scheduled scans (systemd timer)
    tunnel-rat-uconsole-jamdet.py            JAMMER: passive interference detector (iw/BLE/HackRF)
    tunnel-rat-uconsole-voice.py             MEDIA: voice-passphrase unlock (numpy DTW)
    tunnel-rat-uconsole-youtube.py           MEDIA: YouTube on the screen (yt-dlp + mpv)
    tunnel-rat-uconsole-games.sh             MEDIA: DOS games (Wolf3D/Doom/Catacomb/PoP/Xargon)
    tunnel-rat-uconsole-pipack.py            PIPACK: remote control of the PiPack wardrive rig

## v22 — parity with the Cardputer Zero + T-Embed CC1101

The uConsole web dashboard already matched the Cardputer Zero's hub tab-for-tab;
v22 adds the on-device features the Cardputer/T-Embed had gained:

| Tab | What it does |
|-----|--------------|
| **COMMS** | Rat Mail — PGP messages between Tunnel R.A.T. devices over WiFi (same wire protocol/port 8765 as the Cardputer, so they interoperate). |
| **SECURITY** | Unattended scan scheduler, hashed + GPS-tagged evidence bundles, and the code-gated duress wipe (scorched earth, optional LUKS vault). |
| **JAMMER** | Passive interference/jam detector — WiFi noise floor + busy%, BLE advert rate, and HackRF 2.4 GHz wideband occupancy. |
| **MEDIA** | YouTube on the uConsole screen, voice-passphrase unlock, and the DOS games. |
| **PIPACK** | Remote control of the PiPack wardrive rig over its hotspot. |
| **CC1101 / NFC / NRF24 / IR / CAMERA / LORA** | Stub tabs that stay greyed out until the matching hardware is attached (auto-detected via `/api/hw/detect`). The uConsole covers sub-GHz through the HackRF/PortaPack instead. |
  vendor/                            bundled so PGP + terminal work OFFLINE
    openpgp.min.js  xterm.min.js  xterm.min.css
```

> Want byte-identical helpers from your NanoPi? Drop your real
> `tr-lib.sh`, `net-defense.sh`, etc. into `companions/` before installing —
> the installer prefers your copies over the bundled defaults.

## Install

```bash
unzip tunnel-rat-uconsole.zip
cd tunnel-rat-uconsole
chmod +x tunnel-rat-uconsole-install.sh
sudo ./tunnel-rat-uconsole-install.sh
```

Run it from **inside** the unzipped folder so it finds the dashboard,
`companions/` and `vendor/` beside it. It is **idempotent** — it only installs
tools that are missing (DragonOS already ships kismet / rtl-sdr / hackrf /
rtl_433 / gqrx / bluez / gpsd, left untouched), never runs a blanket
`apt upgrade`, and is safe to re-run.

## After install

- **Dashboard:** `http://127.0.0.1:8080` on the uConsole, or
  `http://<device-ip>:8080` from another machine, or the **Tunnel R.A.T.**
  desktop icon.
- **Service:** `sudo systemctl {status|restart|stop} tunnel-rat`
  (logs: `journalctl -u tunnel-rat -n 50`).
- **PortaPack:** plug in over USB-C in **Mayhem mode** → it appears at
  `/dev/portapack` → the **PORTAPACK** tab mirrors/controls the screen.
- **Kismet:** the **WARDRIVE** tab drives it; `dragon` is added to the
  `kismet` group.
- **PGP + web terminal:** work offline (libraries bundled under
  `/opt/tunnel-rat/vendor`).

## Defaults & safety

- The **`tunnel-rat` AP is staged but OFF** — `wlan0` is the uConsole's only
  radio/uplink, so enabling the AP would drop its internet. Attach a second
  USB Wi-Fi adapter to use the AP / rogue-AP / deauth features.
- Defensive IDS (suricata/clamav/yara) is installed but **disabled**.
- Your **LXDE desktop is kept**. A boot-straight-into-dashboard **kiosk** is
  staged but not enabled (command shown at the end of the installer).

## Notes

- Monitor-mode features (deauth, rogue-AP, airodump wardriving) need an
  external adapter that supports monitor mode; the onboard CM4 card usually
  does not.
- The page background and rat emblem are embedded in the dashboard itself —
  no separate image files to manage.

*Device project: ClockworkPi uConsole · Tunnel R.A.T. ecosystem*
