#!/usr/bin/env bash
# Tunnel R.A.T. - Games  (uConsole Edition)
# Classic DOS/retro games as standalone apps - same set as the Cardputer Zero
# Games wheel: Wolfenstein 3D, Doom (Freedoom), Catacomb Abyss, Prince of
# Persia, Xargon. All legit free/shareware data. Lives under /opt/tunnel-rat/games.
#   install        install DOSBox + ports + fetch the free game data
#   list           JSON of installed games (dashboard GAMES tab reads this)
#   play <id>      launch a game on the uConsole display
set -u
GAMES=/opt/tunnel-rat/games
DOS="$GAMES/dos"; DL="$GAMES/downloads"
mkdir -p "$DOS" "$DL"
DISPLAY_ENV="${DISPLAY:-:0}"
DOSBOX="$(command -v dosbox-staging || command -v dosbox || echo dosbox)"

fetch(){ local url="$1" out="$DL/$2"; [ -s "$out" ] || wget -q -O "$out" "$url" || { rm -f "$out"; return 1; }; printf '%s' "$out"; }
unpack(){ unzip -o -q "$1" -d "$2"; local s; while IFS= read -r -d '' s; do unzip -o -q "$s" -d "$2" 2>/dev/null && rm -f "$s"; done < <(find "$2" -maxdepth 1 -iname '*.shr' -print0); }
exe(){ find "$1" -maxdepth 1 -iname "$2.exe" -printf '%f\n' 2>/dev/null | head -n1; }

do_install(){
  export DEBIAN_FRONTEND=noninteractive
  apt-get install -y dosbox-staging 2>/dev/null || apt-get install -y dosbox || true
  apt-get install -y unzip wget git build-essential libsdl2-dev libsdl2-image-dev \
    libsdl2-mixer-dev chocolate-doom freedoom 2>/dev/null || true
  # Wolfenstein 3D (shareware ep.1)
  if z=$(fetch "https://classicdosgames.com/files/games/id/1wolf14.zip" 1wolf14.zip); then unpack "$z" "$DOS/wolf3d"; fi
  # Catacomb Abyss (shareware v1.13 = full game)
  if z=$(fetch "https://classicdosgames.com/files/games/softdisk/catabs13.zip" catabs13.zip); then unpack "$z" "$DOS/catabyss"; fi
  # Xargon (full trilogy, freeware)
  if z=$(fetch "https://classicdosgames.com/files/games/epic/Xargon_Commercial.zip" xargon.zip); then unpack "$z" "$DOS/xargon"; fi
  # Prince of Persia (SDLPoP, native, data included)
  if [ -d "$GAMES/SDLPoP/.git" ]; then git -C "$GAMES/SDLPoP" pull -q || true
  else git clone -q --depth 1 https://github.com/NagyD/SDLPoP.git "$GAMES/SDLPoP"; fi
  ( cd "$GAMES/SDLPoP/src" && make -s -j"$(nproc)" ) 2>/dev/null || true
  # shared DOSBox config sized for the 1280x720 panel
  cat > "$GAMES/uconsole.conf" <<'CONF'
[sdl]
fullscreen=true
fullresolution=desktop
output=opengl
[render]
aspect=true
[cpu]
core=auto
cycles=auto
CONF
  echo "games installed under $GAMES"
}

dos_launch(){ # dos_launch <dir> <exe>
  local conf="$GAMES/${3:-run}.conf"
  cat > "$conf" <<EOF
[autoexec]
@echo off
mount c "$1"
c:
$2
exit
EOF
  DISPLAY="$DISPLAY_ENV" "$DOSBOX" -conf "$GAMES/uconsole.conf" -conf "$conf" >/dev/null 2>&1 &
}

do_list(){
  local out="[" first=1
  add(){ [ $first = 1 ] || out+=","; out+="{\"id\":\"$1\",\"name\":\"$2\",\"ready\":$3}"; first=0; }
  add wolf3d  "Wolfenstein 3D" "$( [ -n "$(exe "$DOS/wolf3d" wolf3d)" ] && echo true || echo false )"
  add doom    "Doom (Freedoom)" "$( command -v chocolate-doom >/dev/null && echo true || echo false )"
  add catabyss "Catacomb Abyss" "$( [ -n "$(exe "$DOS/catabyss" catabyss)$(exe "$DOS/catabyss" start)" ] && echo true || echo false )"
  add xargon  "Xargon" "$( [ -n "$(exe "$DOS/xargon" xargon)" ] && echo true || echo false )"
  add prince  "Prince of Persia" "$( [ -x "$GAMES/SDLPoP/prince" ] && echo true || echo false )"
  out+="]"; echo "{\"games\":$out}"
}

do_play(){
  case "$1" in
    wolf3d)   dos_launch "$DOS/wolf3d"   "$(exe "$DOS/wolf3d" wolf3d)"   wolf3d ;;
    catabyss) dos_launch "$DOS/catabyss" "$(exe "$DOS/catabyss" catabyss)$(exe "$DOS/catabyss" start)" catabyss ;;
    xargon)   dos_launch "$DOS/xargon"   "$(exe "$DOS/xargon" xargon)"   xargon ;;
    prince)   ( cd "$GAMES/SDLPoP" && DISPLAY="$DISPLAY_ENV" ./prince >/dev/null 2>&1 & ) ;;
    doom)     DISPLAY="$DISPLAY_ENV" chocolate-doom -iwad /usr/share/games/doom/freedoom1.wad >/dev/null 2>&1 & ;;
    *) echo '{"err":"unknown game"}'; exit 1 ;;
  esac
  echo "{\"ok\":true,\"playing\":\"$1\"}"
}

case "${1:-list}" in
  install) do_install ;;
  list)    do_list ;;
  play)    do_play "${2:-}" ;;
  *) echo '{"err":"usage: install|list|play <id>"}'; exit 2 ;;
esac
