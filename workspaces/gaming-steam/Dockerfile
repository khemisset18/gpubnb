# Private Gaming space: a desktop in the browser, a free game, and a button with which the
# renter downloads Steam from Valve. Steam and its games are never part of this image.
# The 3D drivers come from the owner's Windows (WSL) at run time and are not copied here.
FROM ubuntu:24.04
RUN dpkg --add-architecture i386 \
 && apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl dbus-x11 file fonts-dejavu-core fonts-liberation locales nftables openbox \
    novnc procps python3-tk tigervnc-standalone-server tigervnc-tools websockify x11-utils x11-xserver-utils xdg-user-dirs xdg-utils \
    xterm xz-utils zenity mesa-utils libegl1 libgbm1 libgl1 libgl1-mesa-dri libasound2t64 libnss3 libpulse0 pulseaudio \
    libc6:i386 libgcc-s1:i386 libstdc++6:i386 libgl1:i386 libgl1-mesa-dri:i386 libegl1:i386 libgbm1:i386 libdrm2:i386 \
    libx11-6:i386 libxext6:i386 libxinerama1:i386 libxrandr2:i386 libxtst6:i386 libpulse0:i386 \
    extremetuxracer \
 && rm -rf /var/lib/apt/lists/* \
 && locale-gen fr_FR.UTF-8 en_US.UTF-8 \
 && useradd --uid 1001 --create-home --shell /bin/bash player
COPY --chmod=755 space.sh /usr/local/bin/gpubnb-gaming
COPY --chmod=755 network-guard.sh /usr/local/bin/gpubnb-network-guard
COPY --chmod=755 install-steam.sh /usr/local/bin/gpubnb-install-steam
COPY --chmod=755 launcher.py /usr/local/bin/gpubnb-launcher
COPY index.html /usr/share/novnc/index.html
USER player
ENV HOME=/home/player LANG=fr_FR.UTF-8 GALLIUM_DRIVER=d3d12 MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA LD_LIBRARY_PATH=/usr/lib/wsl/lib
ENTRYPOINT ["gpubnb-gaming"]
