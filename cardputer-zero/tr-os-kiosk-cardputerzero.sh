#!/usr/bin/env bash
# Tunnel R.A.T. OS - Phase 1: boot into the TR TUI (Cardputer Zero)
# Rides M5's own labwc-pi session (correct LCD seat setup) instead of a custom
# one. Disables M5's APPLaunch HOME (a user service) and points pi's labwc
# autostart at the TUI fullscreen. Rat boot splash via fb_load. Reversible.
#
#   sudo bash tr-os-kiosk-cardputerzero.sh            # apply
#   sudo bash tr-os-kiosk-cardputerzero.sh --revert   # back to M5 HOME
set -e
U="${SUDO_USER:-pi}"
UID_="$(id -u "$U")"
HOME_="$(getent passwd "$U" | cut -d: -f6)"
INSTALL_DIR=/opt/tunnel-rat
DEV=cardputerzero
RUN="sudo -u $U XDG_RUNTIME_DIR=/run/user/$UID_"
FBLOAD_DROPIN=/etc/systemd/system/fb_load.service.d/tunnel-rat.conf

# always clean up the earlier custom-session attempt (harmless if absent)
rm -f /etc/lightdm/lightdm.conf.d/99-tunnel-rat.conf /usr/share/wayland-sessions/tunnelrat.desktop
rm -rf "$INSTALL_DIR/kiosk" 2>/dev/null || true

if [ "${1:-}" = "--revert" ]; then
  echo "[*] reverting to M5 HOME ..."
  rm -f "$HOME_/.config/labwc/autostart" "$HOME_/.config/labwc/rc.xml"
  $RUN systemctl --user enable --now APPLaunch.service 2>/dev/null || true
  rm -f "$FBLOAD_DROPIN"; systemctl daemon-reload 2>/dev/null || true
  systemctl enable tunnel-rat-splash.service 2>/dev/null || true
  echo "[done] reverted. Reboot: M5 HOME + stock logo return."
  exit 0
fi

# --- 1. rat boot splash via fb_load (idempotent) ---------------------------
[ -f "$HOME_/tr-splash-${DEV}.bmp" ] && install -D -m0644 "$HOME_/tr-splash-${DEV}.bmp" "$INSTALL_DIR/web/tr-splash-${DEV}.bmp"
if [ -f "$INSTALL_DIR/web/tr-splash-${DEV}.bmp" ]; then
  install -d /etc/systemd/system/fb_load.service.d
  cat > "$FBLOAD_DROPIN" <<EOF
[Service]
ExecStart=
ExecStart=/usr/sbin/fb_load --keep-open $INSTALL_DIR/web/tr-splash-${DEV}.bmp
EOF
  systemctl daemon-reload
  echo "[ok] boot splash -> rat BMP"
fi
systemctl disable --now tunnel-rat-splash.service 2>/dev/null || true

# --- 2. stop M5's HOME grid (user service) ---------------------------------
if $RUN systemctl --user disable --now APPLaunch.service 2>/dev/null; then
  echo "[ok] disabled M5 APPLaunch HOME"
else
  echo "[warn] couldn't reach pi's user systemd from here (that's fine - it"
  echo "       still won't launch once the TR autostart replaces the session)"
fi

# --- 3. labwc autostart -> TR TUI fullscreen (M5's labwc-pi reads this) -----
install -d -o "$U" -g "$U" "$HOME_/.config/labwc"
cat > "$HOME_/.config/labwc/autostart" <<EOF
#!/bin/sh
/usr/bin/kanshi &
/usr/bin/lxsession-xdg-autostart
# Tunnel R.A.T. kiosk: fullscreen terminal running the TUI, respawn on exit
while : ; do
  lxterminal -e sh -c 'T="$INSTALL_DIR/tr-launch.sh"; [ -x "\$T" ] || T="$INSTALL_DIR/venv/bin/python $INSTALL_DIR/tunnelrat-tui-${DEV}.py"; \$T'
  sleep 1
done &
EOF
cat > "$HOME_/.config/labwc/rc.xml" <<'EOF'
<?xml version="1.0"?>
<labwc_config>
  <core><gap>0</gap></core>
  <windowRules>
    <windowRule identifier="lxterminal">
      <action name="ToggleFullscreen"/>
    </windowRule>
  </windowRules>
</labwc_config>
EOF
chmod +x "$HOME_/.config/labwc/autostart"
chown -R "$U":"$U" "$HOME_/.config/labwc"
echo "[ok] labwc autostart -> TR TUI"

install -m0755 "$0" "$INSTALL_DIR/tr-os-kiosk-${DEV}.sh" 2>/dev/null || true
echo
echo "[done] Reboot to boot into Tunnel R.A.T.:  sudo reboot"
echo "   Revert:  sudo bash $INSTALL_DIR/tr-os-kiosk-${DEV}.sh --revert && sudo reboot"
