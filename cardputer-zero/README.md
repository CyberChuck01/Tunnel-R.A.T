# Tunnel R.A.T. — Cardputer Zero edition

Full-Linux build of Tunnel R.A.T. for the **M5Stack Cardputer Zero**
(Raspberry Pi Compute Module 0 — BCM2837 quad-A53, 512&nbsp;MB RAM, ST7789
1.9" LCD on `/dev/fb_lcd`, Raspberry Pi OS / Debian 13 "trixie", aarch64).

The pocket node of the Tunnel R.A.T. ecosystem — a themeable Flask dashboard
plus an on-device curses menu driven from the built-in keyboard + LCD, tuned
for a 512&nbsp;MB Compute Module.

## Install over SSH

The device has internet on your LAN, so install straight from GitHub:

```bash
ssh <user>@<device-ip>

git clone -b cardputer-zero-edition --depth 1 https://github.com/CyberChuck01/Tunnel-R.A.T.git
cd Tunnel-R.A.T/cardputer-zero

sudo bash tunnel-rat-install-cardputerzero.sh
sudo reboot          # applies the IR + splash overlays
```

After reboot the LCD boots into the menu (red CyberChuck splash first) and the
dashboard is on `http://<device-ip>:8080`. Start/stop it with:

```bash
sudo systemctl start tunnel-rat-dashboard
```

Drop audio for Voice playback, tags for NFC, etc. as you use each section.

## Sections

| Section | What it does |
|---|---|
| **Offensive** | nmap recon (CM0-safe timing), bettercap, ARP, your repo scripts |
| **Defensive** | Suricata / Zeek / ClamAV / fail2ban |
| **Bluetooth** | adapter info, LE scan, paired devices |
| **SDR** | rtl_433/rtl_fm scan + listen (NFM/WFM), ADS-B, HackRF |
| **Radar** | full-color LCD radar — WiFi + BLE sweep, tracker + surveillance-OUI flagging |
| **Comms** | encrypted contacts vault + E2E text (AES-256-GCM at rest, NaCl Curve25519 in flight) |
| **Voice** | short (<=10s) encrypted push-to-talk voice clips, Opus @16k, same vault |
| **NFC** | tag read/write + tap-to-exchange-contact *(see hardware note below)* |
| **IR** | onboard IR (TX G12 / RX G13) — learn/replay any remote, NEC send, IR messaging |
| **Wardriving** | Kismet, GPS sampling, wifi scan, monitor mode |
| **System** | self-test, memory, service status, uptime |

## Updating a single feature

Each major feature ships a `deploy-*-cardputerzero.sh` helper for updating it
in place without a full reinstall (scp the 3 runtime files + the deploy script,
then `sudo bash deploy-<feature>-cardputerzero.sh`). Helpers: `deploy-voice`,
`deploy-nfc`, `deploy-ir`. `tr-splash-fix-cardputerzero.sh` diagnoses + forces
the CyberChuck boot splash over the stock vendor logo.

## Hardware notes

- **Audio** goes out the onboard I2S speaker via PipeWire (ES8389 codec).
- **IR** is onboard: TX on GPIO12, RX on GPIO13, via the `gpio-ir`/`gpio-ir-tx`
  overlays → `/dev/lirc*`, driven with `ir-ctl`.
- **NFC / Sub-GHz** come from the **M5Stack Cap CC1101 & NFC** (M5-U219):
  an **ST25R3916** NFC front-end and a **CC1101** sub-GHz radio, both on SPI.
  The committed `tr-nfc` engine targets a USB PN532/ACR122U reader; native
  support for the cap's ST25R3916 over the Cardputer Zero's SPI bus
  (`st25r391x` driver + dual-CS overlay) is **in progress**.
- **LoRa + GPS** (M5 SX1262 GPIO hat) — planned.

Part of the **cyberchuck01** Tunnel R.A.T. project.
