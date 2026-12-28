#!/usr/bin/env bash
# gpubnb-space <space>          opens VS Code on /workspace with the examples of the space
# gpubnb-space <space> --check  runs the space's example once, as proof that its tools work
set -Eeuo pipefail
space="${1:?space}"
source="/opt/gpubnb/examples/$space"
[[ "$space" =~ ^[a-z-]+$ && -d "$source" ]] || { echo "unknown_space:$space" >&2; exit 2; }
if [[ "${2:-}" == "--check" ]]; then
  cp -r "$source/." /workspace/
  cd /workspace
  python3 essai.py
  echo "gpubnb_space_ok:$space"
  exit 0
fi
cp -rn "$source/." /workspace/
rm -f /workspace/WELCOME.md
exec code-server --bind-addr 0.0.0.0:3000 --auth none --disable-telemetry --disable-update-check /workspace
