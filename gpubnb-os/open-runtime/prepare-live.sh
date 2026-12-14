#!/usr/bin/env bash
# Configure only; no root execution, image building, disk or boot changes.
set -euo pipefail
if [[ $# != 1 ]]; then
  printf '%s\n' 'Usage: bash prepare-live.sh NEW_OUTPUT_DIRECTORY' >&2
  exit 2
fi
if [[ ${EUID} == 0 ]]; then
  printf '%s\n' 'Run configuration as a normal user in a disposable Debian build VM.' >&2
  exit 2
fi
command -v lb >/dev/null || { echo 'Install Debian live-build in the disposable builder first.' >&2; exit 2; }
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
out=$1
[[ ! -e "$out" && ! -L "$out" ]] || { echo 'Output directory must not already exist.' >&2; exit 2; }
mkdir -- "$out"
cd -- "$out"
# Firmware profile (compliance/open-policy.json, firmwareProfiles). Default: strict, main
# only. OPEN_ZERO_ROYALTY_FW_R1 adds the non-free-firmware area for the two GPU firmware
# packages of firmware-fw-r1.list.chroot and nothing else (--firmware-chroot stays false).
profile=${GPUBNB_FIRMWARE_PROFILE:-OPEN_ZERO_ROYALTY}
case "$profile" in
  OPEN_ZERO_ROYALTY) areas=main ;;
  OPEN_ZERO_ROYALTY_FW_R1) areas='main non-free-firmware' ;;
  *) echo "Unknown firmware profile: $profile" >&2; exit 2 ;;
esac
lb config --ignore-system-defaults --mode debian --distribution trixie \
  --architectures amd64 --binary-image iso-hybrid --archive-areas "$areas" \
  --parent-archive-areas "$areas" --debian-installer none \
  --firmware-binary false --firmware-chroot false --apt-secure true \
  --apt-recommends false --uefi-secure-boot enable --checksums sha256 \
  --bootappend-live 'boot=live components console=tty0 console=ttyS0,115200n8'
mkdir -p config/package-lists
cp -- "$src/diagnostic.list.chroot" config/package-lists/gpubnb-diagnostic.list.chroot
if [[ $profile == OPEN_ZERO_ROYALTY_FW_R1 ]]; then
  cp -- "$src/firmware-fw-r1.list.chroot" config/package-lists/gpubnb-firmware-fw-r1.list.chroot
  # The two Debian packages also carry non-GPU blobs under other licences (AMD NPU,
  # Intel IPU camera, VPU...). Only the GPU directories covered by the profile ship;
  # the blobs themselves are never modified. No package from main installs firmware.
  mkdir -p config/hooks/normal
  cat > config/hooks/normal/9000-gpubnb-firmware-fw-r1.hook.chroot <<'HOOK'
#!/bin/sh
set -eu
fw=/usr/lib/firmware
[ -d "$fw" ] || exit 0
find "$fw" -mindepth 1 -maxdepth 1 ! -name amdgpu ! -name radeon ! -name i915 ! -name xe -exec rm -rf -- {} +
# The initramfs was built while every blob was present: rebuild it from what remains.
if command -v update-initramfs >/dev/null; then update-initramfs -u -k all; fi
HOOK
  chmod 0755 config/hooks/normal/9000-gpubnb-firmware-fw-r1.hook.chroot
fi
units=config/includes.chroot/etc/systemd/system
mkdir -p "$units/multi-user.target.wants"
cp -- "$src/gpubnb-diagnostic-ready.service" "$units"
install -D -m 0755 "$src/diagnostic-ready.sh" config/includes.chroot/usr/local/libexec/gpubnb-diagnostic-ready
ln -s ../gpubnb-diagnostic-ready.service "$units/multi-user.target.wants/gpubnb-diagnostic-ready.service"
# Rental host layer: dedicated storage, resource slices, isolation, signed
# updates and recovery. Units are enabled inside the chroot by the hook.
cp -- "$src/rental/packages.list.chroot" config/package-lists/gpubnb-rental.list.chroot
cp -- "$src/rental/packages-live.list.chroot_live" config/package-lists/gpubnb-rental-live.list.chroot_live
bash "$src/rental/install.sh" config/includes.chroot
mkdir -p config/hooks/normal
cat > config/hooks/normal/9100-gpubnb-rental.hook.chroot <<'HOOK'
#!/bin/sh
set -eu
# The configuration is prepared by an unprivileged user: whatever the copy kept,
# every file run or read by root belongs to root.
chown -R root:root /usr/local/sbin /usr/local/libexec /usr/local/share/gpubnb \
  /etc/docker/daemon.json /etc/nftables.conf /etc/sysctl.d/99-gpubnb.conf \
  /etc/systemd/network/80-gpubnb-wired.network /etc/tmpfiles.d/gpubnb-resolv.conf \
  /etc/systemd/system/gpubnb-* /etc/systemd/system/docker.service.d /etc/systemd/system/docker.socket.d \
  /etc/systemd/system/systemd-networkd-wait-online.service.d
chmod -R go-w /usr/local/sbin /usr/local/libexec /etc/systemd/system/docker.service.d /etc/systemd/system/docker.socket.d \
  /etc/systemd/system/systemd-networkd-wait-online.service.d
# systemd-networkd is the only network manager. live-boot writes DHCP stanzas
# for ifupdown at boot, which would start a second DHCP client on the same link.
# dpkg refuses the removal if another installed package still depends on it.
if dpkg-query -W -f '${Status}' ifupdown 2>/dev/null | grep -q 'ok installed'; then
  dpkg --purge ifupdown
fi
systemctl enable $(cat /usr/local/share/gpubnb/units.enabled)
HOOK
chmod 0755 config/hooks/normal/9100-gpubnb-rental.hook.chroot
printf '%s\n' 'Configured only. Build in a disposable VM; do not install or write to a physical disk.'
