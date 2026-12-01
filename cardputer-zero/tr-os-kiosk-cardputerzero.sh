#!/usr/bin/env bash
# Tunnel R.A.T. OS - Phase 1: boot as Tunnel R.A.T. (Cardputer Zero)
#   * rat boot splash via M5's fb_load (the DRM-correct way)
#   * kiosk: LightDM auto-logs into a TR session that launches the TUI
#     fullscreen instead of M5's APPLaunch grid
#   * disables the broken tunnel-rat-splash.service
# Keeps M5's kernel/drivers/caps intact. Fully reversible: --revert.
#
#   sudo bash tr-os-kiosk-cardputerzero.sh          # apply
#   sudo bash tr-os-kiosk-cardputerzero.sh --revert # undo (back to M5 desktop)
set -e
U="${SUDO_USER:-pi}"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
KIOSK="$INSTALL_DIR/kiosk"
SESSION=/usr/share/wayland-sessions/tunnelrat.desktop
LIGHTDM_DROPIN=/etc/lightdm/lightdm.conf.d/99-tunnel-rat.conf
FBLOAD_DROPIN=/etc/systemd/system/fb_load.service.d/tunnel-rat.conf

if [ "${1:-}" = "--revert" ]; then
  echo "[*] reverting to the M5 desktop session ..."
  rm -f "$LIGHTDM_DROPIN" "$FBLOAD_DROPIN" "$SESSION"
  systemctl daemon-reload 2>/dev/null || true
  systemctl enable tunnel-rat-splash.service 2>/dev/null || true
  echo "[done] reverted. Reboot: the M5 HOME + stock logo come back."
  exit 0
fi

# --- 1. boot splash via fb_load --------------------------------------------
install -d "$INSTALL_DIR/web"
if [ -f "/home/$U/tr-splash-${DEV}.bmp" ]; then
  install -m0644 "/home/$U/tr-splash-${DEV}.bmp" "$INSTALL_DIR/web/tr-splash-${DEV}.bmp"
fi
if [ -f "$INSTALL_DIR/web/tr-splash-${DEV}.bmp" ]; then
  install -d /etc/systemd/system/fb_load.service.d
  cat > "$FBLOAD_DROPIN" <<EOF
[Service]
ExecStart=
ExecStart=/usr/sbin/fb_load --keep-open $INSTALL_DIR/web/tr-splash-${DEV}.bmp
EOF
  systemctl daemon-reload
  echo "[ok] fb_load boot splash -> rat BMP"
else
  echo "[warn] tr-splash-${DEV}.bmp not found - splash left as M5's logo"
fi
# the old framebuffer-write splash never worked under the compositor; retire it
systemctl disable --now tunnel-rat-splash.service 2>/dev/null || true
echo "[ok] disabled the dead tunnel-rat-splash.service"

# --- 2. TR kiosk session ----------------------------------------------------
install -d "$KIOSK/config/labwc"

# the session entry LightDM can select
cat > "$SESSION" <<EOF
[Desktop Entry]
Type=Application
Name=Tunnel R.A.T. OS
Comment=Boot straight into Tunnel R.A.T.
Exec=$KIOSK/tr-kiosk.sh
DesktopNames=TunnelRAT
EOF

# session launcher: labwc with a TR-only config dir (no M5 desktop/panel/grid)
cat > "$KIOSK/tr-kiosk.sh" <<EOF
#!/bin/sh
export XDG_CONFIG_HOME="$KIOSK/config"
exec labwc
EOF
chmod +x "$KIOSK/tr-kiosk.sh"

# labwc autostart: fullscreen terminal running the TUI, respawn on exit
cat > "$KIOSK/config/labwc/autostart" <<EOF
#!/bin/sh
TUI="$INSTALL_DIR/tr-launch.sh"
[ -x "\$TUI" ] || TUI="$INSTALL_DIR/venv/bin/python $INSTALL_DIR/tunnelrat-tui-${DEV}.py"
while : ; do
  lxterminal -e sh -c "\$TUI"
  sleep 1
done &
EOF
chmod +x "$KIOSK/config/labwc/autostart"

# labwc rc: no gaps, fullscreen the terminal, no titlebar
cat > "$KIOSK/config/labwc/rc.xml" <<'EOF'
<?xml version="1.0"?>
<labwc_config>
  <core><gap>0</gap></core>
  <windowRules>
    <windowRule identifier="lxterminal" serverDecoration="no">
      <action name="ToggleFullscreen"/>
    </windowRule>
  </windowRules>
</labwc_config>
EOF
chown -R "$U":"$U" "$KIOSK"
echo "[ok] TR kiosk session created"

# point LightDM autologin at the TR session
install -d /etc/lightdm/lightdm.conf.d
cat > "$LIGHTDM_DROPIN" <<EOF
[Seat:*]
autologin-user=$U
autologin-session=tunnelrat
EOF
echo "[ok] LightDM will auto-log into the Tunnel R.A.T. session"

# keep a copy at a known path so --revert is always available
install -m0755 "$0" "$INSTALL_DIR/tr-os-kiosk-${DEV}.sh" 2>/dev/null || true

echo
echo "[done] Phase 1 applied. Reboot to boot into Tunnel R.A.T. OS:"
echo "         sudo reboot"
echo
echo "   If the screen comes up wrong, SSH in and run:"
echo "         sudo bash $INSTALL_DIR/tr-os-kiosk-${DEV}.sh --revert && sudo reboot"
