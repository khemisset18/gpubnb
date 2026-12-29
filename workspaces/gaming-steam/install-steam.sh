#!/bin/bash
# Pressed by the renter: downloads Steam from Valve's own server into their space only.
set -eu
dir="$HOME/steam-valve"; deb="$HOME/steam.deb"
if [ ! -x "$dir/usr/bin/steam" ]; then
  echo "Téléchargement de Steam depuis le site officiel de Valve..."
  curl -fL --proto '=https' --retry 3 --progress-bar -o "$deb" https://repo.steampowered.com/steam/archive/stable/steam_latest.deb
  [ "$(dpkg-deb -f "$deb" Package)" = steam-launcher ]
  mkdir -p "$dir"; dpkg-deb -x "$deb" "$dir"; rm -f "$deb"
fi
# Steam leaves its shared memory behind each time it closes; once that is full, it can never open again.
clean() { pgrep -x steam >/dev/null || rm -f /dev/shm/u"$(id -u)"-* /dev/shm/.com.valvesoftware.Steam.*; }
clean
echo "Ouverture de Steam. La première fois, il se met à jour : cela prend plusieurs minutes."
# Steam closes itself after its first update: open it once more, so that the renter has nothing to press.
fresh=; [ -e "$HOME/.local/share/Steam/steamrt64" ] || fresh=1
"$dir/usr/bin/steam" "$@" || true
if [ -n "$fresh" ] && ! pgrep -x steamwebhelper >/dev/null; then sleep 3; clean; "$dir/usr/bin/steam" "$@"; fi
