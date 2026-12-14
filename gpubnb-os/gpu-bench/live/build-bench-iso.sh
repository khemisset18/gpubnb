#!/usr/bin/env bash
# Build the GPUbnb GPU bench ISO. Run as root inside a fresh Debian trixie builder
# (container or VM) with mount privileges; never on the test computer.
#
# Usage: bash build-bench-iso.sh EXISTING_OUTPUT_DIRECTORY CUBECL_PROBE_BINARY IREE_RUNTIME_WHEEL_DIRECTORY
# The IREE runtime wheel is the one built from source by the iree-runtime stage of
# workspaces/compute-open/Dockerfile (no CUDA, HIP or Tracy).
set -euo pipefail
if [[ $# != 3 || ! -d "$1" || ! -x "$2" || ! -d "$3" || $EUID != 0 ]]; then
  echo 'Usage (root in isolated Debian builder): bash build-bench-iso.sh EXISTING_OUTPUT_DIRECTORY CUBECL_PROBE_BINARY IREE_RUNTIME_WHEEL_DIRECTORY' >&2
  exit 2
fi
live=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
output=$(cd -- "$1" && pwd -P)
workspace=$(mktemp -d)
install -m 0755 -- "$2" "$workspace/gpubnb-cubecl-probe"
mkdir "$workspace/wheels"
cp -- "$3"/iree_base_runtime-*.whl "$workspace/wheels/"
chown -R nobody:nogroup "$workspace"
runuser -u nobody -- bash "$live/prepare-bench-live.sh" "$workspace/live" "$workspace/gpubnb-cubecl-probe" "$workspace/wheels"
cd -- "$workspace/live"
lb build 2>&1 | tee "$output/build.log"
shopt -s nullglob
images=( ./*.hybrid.iso )
manifests=( ./*.packages )
[[ ${#images[@]} == 1 && ${#manifests[@]} == 1 ]]
install -m 0644 -- "${images[0]}" "$output/gpubnb-gpu-bench.iso"
install -m 0644 -- "${manifests[0]}" "$output/packages.txt"
cd -- "$output"
sha256sum gpubnb-gpu-bench.iso packages.txt > SHA256SUMS
