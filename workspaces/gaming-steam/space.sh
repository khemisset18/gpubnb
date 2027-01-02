#!/bin/bash
# Starts the desktop. The browser reaches it through the GPUbnb relay on port 3000 only.
set -eu
export DISPLAY=:1 XDG_RUNTIME_DIR=/tmp/run
mkdir -p "$XDG_RUNTIME_DIR" /tmp/.X11-unix; chmod 700 "$XDG_RUNTIME_DIR"
Xvnc :1 -geometry "${GPUBNB_SCREEN:-1280x720}" -depth 24 -SecurityTypes None -localhost -AlwaysShared \
  -FrameRate "${GPUBNB_FPS:-60}" -nolisten tcp >/tmp/xvnc.log 2>&1 &
for _ in $(seq 50); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
xdpyinfo >/dev/null
if [ "${1:-}" = --check ]; then
  # Refuses the space when the processor draws instead of the leased card.
  drawn=$(glxinfo -B)
  grep -q 'OpenGL renderer string: D3D12 (NVIDIA' <<<"$drawn" || { echo "gpubnb_space_card_missing" >&2; exit 1; }
  grep 'renderer string' <<<"$drawn"; echo gpubnb_space_ok:gaming; exit 0
fi
xset s off -dpms || true
# Office and creation programs open on the whole screen; the window with the list stays as it is.
RULES=/etc/xdg/openbox/rc.xml
if [ "${GPUBNB_SPACE:-gaming}" != gaming ]; then
  # The page's own buttons lie over the top of the picture: windows start below them.
  sed -e 's#<top>0</top>#<top>34</top>#' -e 's#</applications>#<application type="normal"><maximized>yes</maximized></application><application class="Tk"><maximized>no</maximized></application></applications>#' "$RULES" >/tmp/openbox.xml && RULES=/tmp/openbox.xml
fi
openbox --config-file "$RULES" >/tmp/openbox.log 2>&1 &
# A window that asks to be shown while openbox starts can be forgotten: the renter then saw a black screen.
for _ in $(seq 50); do xprop -root _NET_SUPPORTING_WM_CHECK 2>/dev/null | grep -q 'window id' && break; sleep 0.1; done
pulseaudio --daemonize=yes --exit-idle-time=-1 -n --load="module-native-protocol-unix" \
  --load="module-null-sink sink_name=jeu rate=48000" >/tmp/pulse.log 2>&1 || true
keep() { while true; do "$@" >>"/tmp/$(basename "$1").log" 2>&1 || true; sleep 1; done; }
keep gpubnb-sound-and-mouse &
keep gpubnb-picture &
keep gpubnb-files &
[ "${GPUBNB_SPACE:-gaming}" != mobile ] || keep gpubnb-phone &
# The bar at the bottom. In the Gaming space it stays under the windows: a game that fills the screen covers it.
cp /usr/local/share/gpubnb-taskbar.tint2 /tmp/taskbar.tint2
[ "${GPUBNB_SPACE:-gaming}" != gaming ] || sed -i 's/^panel_layer = .*/panel_layer = bottom/' /tmp/taskbar.tint2
keep tint2 -c /tmp/taskbar.tint2 &
# One image for every space with a screen: the owner's computer says which one was rented.
if [ "${GPUBNB_SPACE:-gaming}" = gaming ]; then
  keep gpubnb-launcher &
  keep gpubnb-quiet-steam &
else
  # Every program offers this folder first; the window of the space sends what it holds to the renter's computer.
  mkdir -p "$HOME/Enregistrer" "$HOME/.config/gtk-3.0"
  for kind in DESKTOP DOWNLOAD TEMPLATES PUBLICSHARE DOCUMENTS MUSIC PICTURES VIDEOS; do printf 'XDG_%s_DIR="$HOME/Enregistrer"\n' "$kind"; done >"$HOME/.config/user-dirs.dirs"
  echo 'enabled=False' >"$HOME/.config/user-dirs.conf"
  echo "file://$HOME/Enregistrer Enregistrer" >"$HOME/.config/gtk-3.0/bookmarks"
  # Several programs, Kdenlive among them, close at once without a session bus.
  keep dbus-run-session -- gpubnb-desk &
fi
printf 'ecran: 127.0.0.1:5901\nson: 127.0.0.1:5902\nsouris: 127.0.0.1:5903\nimage: 127.0.0.1:5904\nfichiers: 127.0.0.1:5905\ntelephone: 127.0.0.1:5906\n' >/tmp/liaisons
exec websockify --web /usr/share/novnc --token-plugin TokenFile --token-source /tmp/liaisons 0.0.0.0:3000
