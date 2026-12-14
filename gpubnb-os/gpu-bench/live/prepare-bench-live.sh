#!/usr/bin/env bash
# Configure the GPUbnb GPU bench live image. Configuration only: no root, no image
# build, no disk or boot change. Run as an unprivileged user in a disposable builder.
#
# Usage: bash prepare-bench-live.sh NEW_OUTPUT_DIRECTORY CUBECL_PROBE_BINARY IREE_RUNTIME_WHEEL_DIRECTORY
set -euo pipefail
if [[ $# != 3 || ! -x "$2" || ! -d "$3" ]]; then
  echo 'Usage: bash prepare-bench-live.sh NEW_OUTPUT_DIRECTORY CUBECL_PROBE_BINARY IREE_RUNTIME_WHEEL_DIRECTORY' >&2
  exit 2
fi
[[ ${EUID} != 0 ]] || { echo 'Run configuration as a normal user.' >&2; exit 2; }
command -v lb >/dev/null || { echo 'Install Debian live-build first.' >&2; exit 2; }
live=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
bench=$(cd -- "$live/../bench" && pwd -P)
repo=$(cd -- "$live/../../.." && pwd -P)
out=$1
probe=$(realpath -- "$2")
wheels=$(realpath -- "$3")
[[ ! -e "$out" && ! -L "$out" ]] || { echo 'Output directory must not already exist.' >&2; exit 2; }
mkdir -- "$out"
cd -- "$out"
# non-free-firmware is enabled for one package only (bench-firmware.list.chroot):
# apt installs nothing else from it, and the bench report lists every package
# outside main. --firmware-chroot/--firmware-binary stay off.
lb config --ignore-system-defaults --mode debian --distribution trixie \
  --architectures amd64 --binary-image iso-hybrid \
  --archive-areas 'main non-free-firmware' --parent-archive-areas 'main non-free-firmware' \
  --debian-installer none --firmware-binary false --firmware-chroot false \
  --apt-secure true --apt-recommends false --uefi-secure-boot enable --checksums sha256 \
  --iso-volume GPUBNBBENCH --iso-application 'GPUbnb GPU bench' --iso-publisher 'GPUbnb' \
  --bootappend-live 'boot=live components quiet modprobe.blacklist=nouveau intel_iommu=on iommu=pt console=ttyS0,115200n8 console=tty0'
mkdir -p config/package-lists config/includes.chroot/opt/gpubnb/bench config/includes.chroot/usr/local/sbin \
  config/includes.chroot/etc/systemd/system/multi-user.target.wants config/hooks/normal
cp -- "$live/bench.list.chroot" config/package-lists/gpubnb-bench.list.chroot
cp -- "$live/bench-firmware.list.chroot" config/package-lists/gpubnb-bench-firmware.list.chroot
dest=config/includes.chroot/opt/gpubnb/bench
install -m 0644 -- "$bench/gpubnb_gpu_bench.py" "$bench/opencl_bench.py" "$bench/iree_bench.py" \
  "$bench/nvidia-generations.json" "$repo/workspaces/compute-open/iree_smoke.py" \
  "$repo/workspaces/compute-open/requirements-iree.txt" "$dest/"
install -m 0755 -- "$probe" "$dest/gpubnb-cubecl-probe"
# IREE runtime built from source (workspaces/compute-open/Dockerfile, stage iree-runtime).
install -d config/includes.chroot/opt/gpubnb/wheels
install -m 0644 -- "$wheels"/iree_base_runtime-*.whl config/includes.chroot/opt/gpubnb/wheels/
cat > "$dest/gpubnb-gpu-bench" <<'SH'
#!/bin/sh
exec /usr/bin/python3 /opt/gpubnb/bench/gpubnb_gpu_bench.py "$@"
SH
chmod 0755 "$dest/gpubnb-gpu-bench"
install -m 0755 -- "$live/gpubnb-gpu-bench-boot" config/includes.chroot/usr/local/sbin/gpubnb-gpu-bench-boot
install -m 0644 -- "$live/gpubnb-gpu-bench.service" config/includes.chroot/etc/systemd/system/gpubnb-gpu-bench.service
ln -s ../gpubnb-gpu-bench.service config/includes.chroot/etc/systemd/system/multi-user.target.wants/gpubnb-gpu-bench.service
cat > config/hooks/normal/9200-gpubnb-bench.hook.chroot <<'HOOK'
#!/bin/sh
set -eu
chown -R root:root /opt/gpubnb /usr/local/sbin/gpubnb-gpu-bench-boot /etc/systemd/system/gpubnb-gpu-bench.service
chmod -R go-w /opt/gpubnb
# IREE compiler and ml-dtypes from PyPI pinned by hash, IREE runtime from the source
# build (same recipe as workspaces/compute-open).
python3 -m venv --system-site-packages /opt/gpubnb/venv
/opt/gpubnb/venv/bin/pip install --no-cache-dir --require-hashes --no-deps -r /opt/gpubnb/bench/requirements-iree.txt
/opt/gpubnb/venv/bin/pip install --no-cache-dir --no-deps /opt/gpubnb/wheels/*.whl
rm -rf /opt/gpubnb/wheels
/opt/gpubnb/venv/bin/python3 -c 'import iree.runtime, iree.compiler'
/opt/gpubnb/venv/bin/pip uninstall -y pip
# No automatic mounting of any disk: the image ships no udisks2 or desktop.
if dpkg-query -W -f '${Status}' udisks2 2>/dev/null | grep -q 'ok installed'; then
  echo 'udisks2 must not be in the bench image' >&2
  exit 1
fi
HOOK
chmod 0755 config/hooks/normal/9200-gpubnb-bench.hook.chroot
printf '%s\n' 'Configured only. Build in a disposable builder; never write to a physical disk from the builder.'
