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
lb config --ignore-system-defaults --mode debian --distribution trixie \
  --architectures amd64 --binary-image iso-hybrid --archive-areas main \
  --parent-archive-areas main --debian-installer none \
  --firmware-binary false --firmware-chroot false --apt-secure true \
  --apt-recommends false --uefi-secure-boot enable --checksums sha256 \
  --bootappend-live 'boot=live components console=tty0 console=ttyS0,115200n8'
mkdir -p config/package-lists
cp -- "$src/diagnostic.list.chroot" config/package-lists/gpubnb-diagnostic.list.chroot
units=config/includes.chroot/etc/systemd/system
mkdir -p "$units/multi-user.target.wants"
cp -- "$src/gpubnb-diagnostic-ready.service" "$units"
install -D -m 0755 "$src/diagnostic-ready.sh" config/includes.chroot/usr/local/libexec/gpubnb-diagnostic-ready
ln -s ../gpubnb-diagnostic-ready.service "$units/multi-user.target.wants/gpubnb-diagnostic-ready.service"
printf '%s\n' 'Configured only. Build in a disposable VM; do not install or write to a physical disk.'
