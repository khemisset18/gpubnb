#!/usr/bin/env bash
# Run inside a fresh Debian trixie builder with mount privileges.
set -euo pipefail
if [[ $# != 1 || ! -d "$1" || $EUID != 0 ]]; then
  echo 'Usage (root in isolated Debian builder): bash build-diagnostic.sh EXISTING_OUTPUT_DIRECTORY' >&2
  exit 2
fi

recipe=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
output=$(cd -- "$1" && pwd -P)
workspace=$(mktemp -d)
chown nobody:nogroup "$workspace"
runuser -u nobody -- env GPUBNB_FIRMWARE_PROFILE="${GPUBNB_FIRMWARE_PROFILE:-OPEN_ZERO_ROYALTY}" bash "$recipe/prepare-live.sh" "$workspace/live"
cd -- "$workspace/live"
lb build 2>&1 | tee "$output/build.log"

shopt -s nullglob
images=( ./*.hybrid.iso )
manifests=( ./*.packages )
[[ ${#images[@]} == 1 && ${#manifests[@]} == 1 ]]
install -m 0644 -- "${images[0]}" "$output/gpubnb-diagnostic.iso"
install -m 0644 -- "${manifests[0]}" "$output/packages.txt"
cd -- "$output"
sha256sum gpubnb-diagnostic.iso packages.txt > SHA256SUMS
