#!/bin/sh
set -eu

fail() {
  printf 'GPUBNB_DIAGNOSTIC_FAILED %s\n' "$1"
  exit 1
}

[ "$(findmnt -n -o FSTYPE /)" = overlay ] || fail 'root is not a live overlay'
test -r /run/live/medium/live/filesystem.squashfs || fail 'cannot read the ISO squashfs'
for tool in lspci vulkaninfo docker qemu-system-x86_64; do
  command -v "$tool" || fail "missing executable: $tool"
done
echo GPUBNB_DIAGNOSTIC_READY
