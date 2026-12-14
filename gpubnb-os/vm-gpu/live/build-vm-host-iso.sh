#!/usr/bin/env bash
# Build the GPUbnb VM GPU host ISO. Run as root inside a fresh Debian trixie builder
# (container or VM) with mount privileges; never on the test computer.
#
# Usage: bash build-vm-host-iso.sh EXISTING_OUTPUT_DIRECTORY
set -euo pipefail
if [[ $# != 1 || ! -d "$1" || $EUID != 0 ]]; then
  echo 'Usage (root in isolated Debian builder): bash build-vm-host-iso.sh EXISTING_OUTPUT_DIRECTORY' >&2
  exit 2
fi
live=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
output=$(cd -- "$1" && pwd -P)
workspace=$(mktemp -d)
chown nobody:nogroup "$workspace"
runuser -u nobody -- bash "$live/prepare-vm-host-live.sh" "$workspace/live"
cd -- "$workspace/live"
lb build 2>&1 | tee "$output/build.log"
shopt -s nullglob
images=( ./*.hybrid.iso )
manifests=( ./*.packages )
[[ ${#images[@]} == 1 && ${#manifests[@]} == 1 ]]
install -m 0644 -- "${images[0]}" "$output/gpubnb-vm-host.iso"
install -m 0644 -- "${manifests[0]}" "$output/packages.txt"
cd -- "$output"
sha256sum gpubnb-vm-host.iso packages.txt > SHA256SUMS
