# Private Gaming space: a desktop in the browser, a free game, and a button with which the
# renter downloads Steam from Valve. Steam and its games are never part of this image.
# The 3D drivers come from the owner's Windows (WSL) at run time and are not copied here.
# PulseAudio asks for a plugin that brings the H.264 and H.265 codecs, which carry royalties: they are
# removed, and the build stops if one comes back.
#
# Free drivers (Mesa, MIT) that draw through the owner's Windows driver: Vulkan (dzn) and OpenGL (d3d12).
# A development commit of December 2026: it reads pictures back from the card in parallel, which the releases do not
# do yet. The first patch keeps glFenceSync from sending work to the card each time: FPS Chess did so 62 times per picture.
# The second one shows Windows games the previous picture while the card draws the next. The third one locks the list of
# textures when one is removed: without it two textures could share a place, and the picture turned black or white.
# The fourth one removes a second wait for the card, which came before each picture was shown, and extends the second
# patch to the Linux games that Steam installed.
FROM ubuntu:24.04@sha256:33ceb71981b602c1a7443a53469e4dba065f7503eab3078a2d7a57a2ab987517 AS mesa
RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources && apt-get update -qq \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ca-certificates curl xz-utils git build-essential gcc-multilib python3-pip python3-mako python3-packaging python3-yaml ninja-build pkg-config bison flex glslang-tools \
    libdrm-dev libexpat1-dev zlib1g-dev libzstd-dev libelf-dev libudev-dev libx11-dev libx11-xcb-dev libxcb1-dev libxcb-dri3-dev libxcb-present-dev libxcb-randr0-dev libxcb-shm0-dev libxcb-sync-dev libxcb-xfixes0-dev libxcb-keysyms1-dev libxcb-dri2-0-dev libxcb-glx0-dev libglvnd-dev libxrandr-dev libxshmfence-dev libxext-dev libxfixes-dev libxxf86vm-dev >/dev/null \
 && pip3 install -q --break-system-packages meson==1.8.2
# The workflow keeps a copy (mesa.tar.gz) for the days when Mesa's own site refuses; the same check holds for both.
COPY Dockerfile mesa.tar.g[z] /tmp/
RUN { [ -f /tmp/mesa.tar.gz ] || curl -fsSL --retry 5 --retry-all-errors --speed-limit 20000 --speed-time 30 https://gitlab.freedesktop.org/mesa/mesa/-/archive/5ebfd870b9c3fd5b1abe573ad9e7e99df1d08346/mesa-5ebfd870b9c3fd5b1abe573ad9e7e99df1d08346.tar.gz -o /tmp/mesa.tar.gz; } && echo "5ec61e39a1f5c617e7752bc2845ec219fe7ac5794d0da3009075b0778a57ed5c  /tmp/mesa.tar.gz" | sha256sum -c - && mkdir /mesa && tar -xzf /tmp/mesa.tar.gz -C /mesa --strip-components=1
COPY mesa-deferred-fences.patch mesa-delayed-present.patch mesa-descriptor-lock.patch mesa-no-swap-wait.patch /tmp/
RUN cd /mesa && patch -p1 < /tmp/mesa-deferred-fences.patch && patch -p1 < /tmp/mesa-delayed-present.patch && patch -p1 < /tmp/mesa-descriptor-lock.patch && patch -p1 < /tmp/mesa-no-swap-wait.patch \
 && meson setup build --prefix=/opt/mesa-vulkan --libdir=lib --buildtype=release -Dplatforms=x11 -Dgallium-drivers=d3d12,softpipe -Dvulkan-drivers=microsoft-experimental -Dvulkan-layers= -Dglx=dri -Degl=enabled -Dgbm=enabled -Dglvnd=enabled -Dopengl=true -Dgles1=enabled -Dgles2=enabled -Dllvm=disabled -Dgallium-va=disabled -Dvideo-codecs= -Dtools=
RUN cd /mesa && ninja -j6 -C build install >/dev/null && cp docs/license.rst /opt/mesa-vulkan/ && rm -rf /opt/mesa-vulkan/include /opt/mesa-vulkan/lib/pkgconfig \
 && mkdir /opt/mesa-gl && cd /opt/mesa-vulkan/lib && mv libgallium-*.so libGLX_mesa.so* libEGL_mesa.so* libgbm.so* gbm /opt/mesa-gl/

FROM ubuntu:24.04@sha256:33ceb71981b602c1a7443a53469e4dba065f7503eab3078a2d7a57a2ab987517
RUN dpkg --add-architecture i386 \
 && apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl dbus-x11 file fonts-dejavu-core fonts-liberation locales nftables openbox \
    novnc procps python3-tk tint2 tzdata tigervnc-standalone-server tigervnc-tools websockify x11-utils x11-xserver-utils xdg-user-dirs xdg-utils \
    xterm xz-utils zenity libopus0 pulseaudio-utils libxtst6 libyuv0 mesa-utils vulkan-tools libvulkan1 libvulkan1:i386 libxcb-keysyms1 libxcb-dri3-0 libxcb-present0 libxcb-sync1 libxcb-xfixes0 libxcb-randr0 libxshmfence1 libegl1 libgbm1 libgl1 libgl1-mesa-dri libasound2t64 libnss3 libpulse0 pulseaudio \
    libc6:i386 libgcc-s1:i386 libstdc++6:i386 libgl1:i386 libgl1-mesa-dri:i386 libegl1:i386 libgbm1:i386 libdrm2:i386 \
    libx11-6:i386 libxext6:i386 libxinerama1:i386 libxrandr2:i386 libxtst6:i386 libpulse0:i386 \
    gstreamer1.0-plugins-good gstreamer1.0-plugins-base python3-gi gir1.2-gst-plugins-base-1.0 \
    extremetuxracer \
    libgtk-3-0t64 libdbus-glib-1-2 libxt6t64 libcups2t64 libxslt1.1 libsm6 libxi6 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-render-util0 \
    git build-essential python3-venv python3-pip unzip tcpdump yara radare2 libglfw3 libmbedcrypto7t64 \
    libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libopengl0 libglu1-mesa libgomp1 libxss1 libnotify4 libsecret-1-0 libatspi2.0-0t64 adwaita-icon-theme \
 && dpkg --purge --force-depends libasound2-plugins libavcodec60 libx264-164 libx265-199 \
 && ! dpkg-query -W -f '${Package}\n' | grep -E '^(libx26[45]|libavcodec|libde265|libopenh264|libfdk-aac|libopencore-amr|libbcg729|steam)' \
 && ! dpkg-query -W -f '${Section}\n' | grep -E 'restricted|multiverse|non-free' \
 && rm -rf /var/lib/apt/lists/* \
 && locale-gen fr_FR.UTF-8 en_US.UTF-8 \
 && useradd --uid 1001 --create-home --shell /bin/bash player
# Many sound programs know only ALSA. These three files (LGPL) lead it to the sound of the space; the rest of
# their package, which asks for the codecs refused above, stays out.
RUN apt-get update -qq && cd /tmp && apt-get download -qq libasound2-plugins && dpkg-deb -x libasound2-plugins_*.deb plugins \
 && mkdir -p /usr/lib/x86_64-linux-gnu/alsa-lib /usr/share/doc/libasound2-plugins \
 && cp plugins/usr/lib/x86_64-linux-gnu/alsa-lib/libasound_module_*_pulse.so /usr/lib/x86_64-linux-gnu/alsa-lib/ \
 && cp plugins/usr/share/doc/libasound2-plugins/copyright /usr/share/doc/libasound2-plugins/ \
 && ! ldd /usr/lib/x86_64-linux-gnu/alsa-lib/*.so | grep -E 'not found|avcodec' \
 && rm -rf /tmp/* /var/lib/apt/lists/*
COPY --from=mesa /opt/mesa-vulkan /opt/mesa-vulkan
# 64-bit games find this OpenGL first; the 32-bit one stays the one of Ubuntu.
COPY --from=mesa /opt/mesa-gl/ /usr/lib/x86_64-linux-gnu/
RUN rm /usr/lib/x86_64-linux-gnu/libgallium-25.*.so && ldconfig
# One desktop: windows sent to another one looked lost.
RUN sed -i 's#<number>4</number>#<number>1</number>#' /etc/xdg/openbox/rc.xml && grep -q "<number>1</number>" /etc/xdg/openbox/rc.xml
# Steam's own window program is 32-bit, and the owner's Windows offers no 32-bit 3D library. The 32-bit
# Mesa therefore reads another setting and draws with the processor; 64-bit games use the leased card.
RUN sed -i 's/GALLIUM_DRIVER/GALLIUM_DRV_32/g' /usr/lib/i386-linux-gnu/libgallium-*.so \
 && grep -q GALLIUM_DRV_32 /usr/lib/i386-linux-gnu/libgallium-*.so
COPY --chmod=755 space.sh /usr/local/bin/gpubnb-gaming
COPY --chmod=755 network-guard.sh /usr/local/bin/gpubnb-network-guard
COPY --chmod=755 install-steam.sh /usr/local/bin/gpubnb-install-steam
COPY --chmod=755 gpubnb-game-box.py /usr/local/bin/gpubnb-game-box
COPY --chmod=755 gpubnb-proton.py /usr/local/bin/gpubnb-proton
COPY --chmod=755 launcher.py /usr/local/bin/gpubnb-launcher
COPY --chmod=755 sound-and-mouse.py /usr/local/bin/gpubnb-sound-and-mouse
COPY --chmod=755 picture.py /usr/local/bin/gpubnb-picture
COPY --chmod=755 quiet-steam.py /usr/local/bin/gpubnb-quiet-steam
COPY --chmod=644 gpubnb_flow.py gpubnb_store.py gpubnb_files.py /usr/local/bin/
COPY --chmod=755 gpubnb_files.py /usr/local/bin/gpubnb-files
COPY --chmod=755 gpubnb_phone.py /usr/local/bin/gpubnb-phone
COPY --chmod=755 terminal.sh /usr/local/bin/gpubnb-terminal
COPY --chmod=755 desk.py /usr/local/bin/gpubnb-desk
COPY --chmod=644 programs.json /usr/local/share/gpubnb-programs.json
COPY --chmod=644 taskbar.tint2 /usr/local/share/gpubnb-taskbar.tint2
COPY --chmod=644 index.html page.js files.js direct.js gamepad.js packets.js phone.js steady.js /usr/share/novnc/
USER player
ENV HOME=/home/player LANG=fr_FR.UTF-8 TZ=Europe/Paris GALLIUM_DRIVER=d3d12 MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA LD_LIBRARY_PATH=/usr/lib/wsl/lib VK_DRIVER_FILES=/opt/mesa-vulkan/share/vulkan/icd.d/dzn_icd.x86_64.json
# Steam: games see the driver of the card; Windows games use OpenGL, as DXVK asks for a newer Vulkan than the
# free driver has; its small setup windows are drawn without the card, where they sometimes froze for good.
ENV PRESSURE_VESSEL_BWRAP=/usr/local/bin/gpubnb-game-box PROTON_USE_WINED3D=1 GSK_RENDERER=cairo GTK_A11Y=none
ENTRYPOINT ["gpubnb-gaming"]
