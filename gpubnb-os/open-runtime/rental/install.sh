#!/bin/bash
# Installs the GPUbnb rental host layer into a root filesystem (the live-build
# chroot includes, or / of a test VM). It copies files only: enabling the units
# is done inside the target with `systemctl enable $(cat units.enabled)`.
set -euo pipefail
[[ $# == 1 && -d $1 ]] || { echo 'usage: install.sh TARGET_ROOT' >&2; exit 2; }
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
dst=$(cd -- "$1" && pwd -P)
for f in "$src"/bin/*; do install -D -m 0755 -- "$f" "$dst/usr/local/sbin/$(basename -- "$f")"; done
install -D -m 0644 -- "$src/etc/daemon.json" "$dst/etc/docker/daemon.json"
install -D -m 0644 -- "$src/etc/nftables.conf" "$dst/etc/nftables.conf"
install -D -m 0644 -- "$src/etc/99-gpubnb.conf" "$dst/etc/sysctl.d/99-gpubnb.conf"
for f in "$src"/systemd/*.service "$src"/systemd/*.slice; do install -D -m 0644 -- "$f" "$dst/etc/systemd/system/$(basename -- "$f")"; done
for d in docker.service.d docker.socket.d; do install -D -m 0644 -- "$src/systemd/$d/gpubnb.conf" "$dst/etc/systemd/system/$d/gpubnb.conf"; done
install -D -m 0644 -- "$src/units.enabled" "$dst/usr/local/share/gpubnb/units.enabled"
