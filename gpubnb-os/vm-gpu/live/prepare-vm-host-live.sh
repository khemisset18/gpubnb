#!/usr/bin/env bash
# Configure the GPUbnb VM GPU host live image (profile vm-gpu-vfio,
# hostGpuFirmware=none). Configuration only: no root, no image build, no disk or
# boot change. Run as an unprivileged user in a disposable builder.
#
# Debian main only: no non-free-firmware area at all, so no GPU firmware can enter
# the image; a build hook checks it again on the finished root filesystem.
#
# Usage: bash prepare-vm-host-live.sh NEW_OUTPUT_DIRECTORY
set -euo pipefail
if [[ $# != 1 ]]; then
  echo 'Usage: bash prepare-vm-host-live.sh NEW_OUTPUT_DIRECTORY' >&2
  exit 2
fi
[[ ${EUID} != 0 ]] || { echo 'Run configuration as a normal user.' >&2; exit 2; }
command -v lb >/dev/null || { echo 'Install Debian live-build first.' >&2; exit 2; }
live=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
vmgpu=$(cd -- "$live/.." && pwd -P)
repo=$(cd -- "$vmgpu/../.." && pwd -P)
out=$1
[[ ! -e "$out" && ! -L "$out" ]] || { echo 'Output directory must not already exist.' >&2; exit 2; }
mkdir -- "$out"
cd -- "$out"
lb config --ignore-system-defaults --mode debian --distribution trixie \
  --architectures amd64 --binary-image iso-hybrid \
  --archive-areas 'main' --parent-archive-areas 'main' \
  --debian-installer none --firmware-binary false --firmware-chroot false \
  --apt-secure true --apt-recommends false --uefi-secure-boot enable --checksums sha256 \
  --iso-volume GPUBNBVM --iso-application 'GPUbnb VM GPU host' --iso-publisher 'GPUbnb' \
  --bootappend-live 'boot=live components quiet intel_iommu=on iommu=pt modprobe.blacklist=nouveau,nvidia,nvidia_drm,nvidia_modeset,nvidiafb,rivafb,amdgpu,radeon console=ttyS0,115200n8 console=tty0 gpubnb.vmbench=1'
mkdir -p config/package-lists config/hooks/normal \
  config/includes.chroot/opt/gpubnb/vmgpu/data config/includes.chroot/opt/gpubnb/vmgpu/agent \
  config/includes.chroot/opt/gpubnb/vmgpu/ci config/includes.chroot/usr/local/sbin \
  config/includes.chroot/etc/modprobe.d config/includes.chroot/etc/nftables.d \
  config/includes.chroot/etc/systemd/system/multi-user.target.wants
cp -- "$live/vm-host.list.chroot" config/package-lists/gpubnb-vm-host.list.chroot
dest=config/includes.chroot/opt/gpubnb/vmgpu
install -m 0644 -- "$vmgpu/gpubnb_vmgpu.py" "$dest/"
install -m 0644 -- "$vmgpu/data/nvidia-chips.json" "$repo/gpubnb-os/gpu-bench/bench/nvidia-generations.json" "$dest/data/"
# The agent's VM rental runtime (standard library only) and the rental end-to-end
# test that drives it on this host; the browser console comes from Debian's novnc.
install -m 0644 -- "$repo/agent/gpubnb_agent/vm_gpu_runtime.py" "$dest/agent/"
install -m 0644 -- "$vmgpu/ci/rental_e2e.py" "$dest/ci/"
cat > "$dest/gpubnb-vmgpu" <<'SH'
#!/bin/sh
exec /usr/bin/python3 -I /opt/gpubnb/vmgpu/gpubnb_vmgpu.py "$@"
SH
chmod 0755 "$dest/gpubnb-vmgpu"
ln -s /opt/gpubnb/vmgpu/gpubnb-vmgpu config/includes.chroot/usr/local/sbin/gpubnb-vmgpu
install -m 0755 -- "$live/gpubnb-vmgpu-boot" config/includes.chroot/usr/local/sbin/gpubnb-vmgpu-boot
# Installed next to Windows (gpubnb.host=1, install/grub.cfg): the full agent
# (Debian's python3-nacl, -base58, -websocket, -aioquic) and its host service.
mkdir -p config/includes.chroot/opt/gpubnb/agent
cp -R -- "$repo/agent/gpubnb_agent" config/includes.chroot/opt/gpubnb/agent/
find config/includes.chroot/opt/gpubnb/agent -name '__pycache__' -prune -exec rm -rf {} +
cat > config/includes.chroot/usr/local/sbin/gpubnb-agent <<'SH'
#!/bin/sh
cd /opt/gpubnb/agent && exec env PYTHONPATH=/opt/gpubnb/agent PYTHONSAFEPATH=1 /usr/bin/python3 -m gpubnb_agent "$@"
SH
chmod 0755 config/includes.chroot/usr/local/sbin/gpubnb-agent
install -m 0755 -- "$vmgpu/host/gpubnb-host-start" config/includes.chroot/usr/local/sbin/gpubnb-host-start
install -m 0644 -- "$vmgpu/host/gpubnb-host.service" config/includes.chroot/etc/systemd/system/gpubnb-host.service
ln -s ../gpubnb-host.service config/includes.chroot/etc/systemd/system/multi-user.target.wants/gpubnb-host.service
install -m 0644 -- "$vmgpu/host/gpubnb-vm-host.modprobe.conf" config/includes.chroot/etc/modprobe.d/gpubnb-vm-host.conf
install -m 0644 -- "$vmgpu/host/gpubnb-vm-isolation.nft" config/includes.chroot/etc/nftables.d/gpubnb-vm-isolation.nft
install -m 0644 -- "$vmgpu/host/gpubnb-vmgpu-boot.service" config/includes.chroot/etc/systemd/system/gpubnb-vmgpu-boot.service
ln -s ../gpubnb-vmgpu-boot.service config/includes.chroot/etc/systemd/system/multi-user.target.wants/gpubnb-vmgpu-boot.service
cat > config/hooks/normal/9300-gpubnb-vm-host.hook.chroot <<'HOOK'
#!/bin/sh
set -eu
chown -R root:root /opt/gpubnb /usr/local/sbin/gpubnb-vmgpu-boot /etc/modprobe.d/gpubnb-vm-host.conf \
  /etc/nftables.d /etc/systemd/system/gpubnb-vmgpu-boot.service \
  /usr/local/sbin/gpubnb-agent /usr/local/sbin/gpubnb-host-start /etc/systemd/system/gpubnb-host.service
chmod -R go-w /opt/gpubnb
# Unprivileged user that runs QEMU (launch_vm starts it with this uid and the kvm group).
useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin gpubnb-vm
# VM isolation rules loaded with nftables.
printf 'include "/etc/nftables.d/*.nft"\n' >> /etc/nftables.conf
systemctl enable nftables.service
# hostGpuFirmware=none: no GPU firmware file, no NVIDIA kernel module, no package
# outside Debian main. The build fails otherwise.
for d in nvidia amdgpu radeon i915 xe; do
  for base in /lib/firmware /usr/lib/firmware; do
    if [ -d "$base/$d" ] && [ -n "$(find "$base/$d" -type f -o -type l | head -n 1)" ]; then
      echo "GPU firmware found in $base/$d" >&2; exit 1
    fi
  done
done
if find /lib/modules /usr/lib/modules -regextype posix-extended \
     -regex '.*/nvidia(-drm|-modeset|-uvm|-peermem|-vgpu-vfio)?\.ko(\.(xz|zst|gz))?' 2>/dev/null | grep .; then
  echo 'NVIDIA proprietary kernel module found' >&2; exit 1
fi
if dpkg-query -W -f '${Package} ${Section}\n' | grep -E ' (non-free|non-free-firmware|contrib)/'; then
  echo 'package outside Debian main' >&2; exit 1
fi
HOOK
chmod 0755 config/hooks/normal/9300-gpubnb-vm-host.hook.chroot
printf '%s\n' 'Configured only. Build in a disposable builder; never write to a physical disk from the builder.'
