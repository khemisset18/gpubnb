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
echo "Ouverture de Steam. La première fois, il se met à jour : cela prend plusieurs minutes."
# Only 32-bit programs load this: see steam32-driver.c.
export LD_PRELOAD="/opt/gpubnb/steam32-driver.so${LD_PRELOAD:+:$LD_PRELOAD}"
exec "$dir/usr/bin/steam" "$@"
