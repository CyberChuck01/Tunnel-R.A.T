# Tunnel R.A.T. — Cardputer Zero edition

Full-Linux build of Tunnel R.A.T. for the **M5Stack Cardputer Zero**
(Raspberry Pi Compute Module 0 — BCM2837 quad-A53, 512&nbsp;MB RAM, ST7789
1.9" LCD on `/dev/fb_lcd`, running Raspberry Pi OS / Debian 13 "trixie",
aarch64).

This is the pocket node of the Tunnel R.A.T. ecosystem — the same five-section
toolkit and Flask dashboard as the NanoPi hub, tuned for a 512&nbsp;MB
Compute Module and driven from the built-in keyboard + LCD.

## Install

Copy this folder to the device and run the installer from inside it (it
installs each tool from a fresh flash and pulls the art/scripts that sit
next to it):

```bash
sudo bash tunnel-rat-install-cardputerzero.sh
```

Then start the dashboard and open the on-device UI:

```bash
sudo systemctl start tunnel-rat-dashboard      # http://<device-ip>:8080
# the LCD TUI autostarts; the red CyberChuck splash shows at boot
```

## What's in the box

| File | What it is |
|------|------------|
| `tunnel-rat-install-cardputerzero.sh` | One-shot installer (tools, services, splash, sudoers, venv) |
| `dashboard-cardputerzero.py` | Flask dashboard — Offensive / Defensive / Bluetooth / SDR / Wardriving / System / Comms / Voice, themeable |
| `tunnelrat-tui-cardputerzero.py` | Curses LCD menu (CM0-safe nmap, SDR listen, radar, comms, voice) |
| `tr-radar-cardputerzero.py` | Full-color LCD radar — WiFi + BLE sweep, tracker + surveillance-OUI flagging |
| `tr-comms-cardputerzero.py` | Encrypted contacts vault + E2E text messaging (AES-256-GCM at rest, NaCl Curve25519 in flight) |
| `tr-voice-cardputerzero.py` | Short (<=10s) encrypted push-to-talk voice clips, Opus @16k, riding the same vault |
| `tr-splash-cardputerzero.py` | Framebuffer boot-splash shower for the LCD |
| `tr-selftest-cardputerzero.sh` | Checks every expected tool is present |
| `deploy-voice-cardputerzero.sh` | In-place update helper for the voice feature |
| `tr-splash-fix-cardputerzero.sh` | Diagnose + force the CyberChuck splash over the stock vendor logo |
| `tr-splash-*-cardputerzero.png` | CyberChuck splash art (default red, plus green) |

## Notes

- **Radar** runs through a root wrapper (`tr-radar.sh`, NOPASSWD sudoers),
  WiFi via `nmcli`, BLE via `bleak`, drawn with PIL + numpy straight to the
  framebuffer (geometry self-detected via ioctl).
- **Comms / Voice** share one NaCl keypair kept in an AES-256-GCM vault;
  the dashboard only ever receives ciphertext and never holds the key.
- **Audio** goes out the onboard I2S speaker via PipeWire (ES8389 codec).

Part of the **cyberchuck01** Tunnel R.A.T. project.
