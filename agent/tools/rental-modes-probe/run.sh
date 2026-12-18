#!/usr/bin/env bash
# Runs an OpenCL computation in a container started with exactly the flags of the
# container-cpu rental mode (gpubnb_agent.rental_modes.hardened_container_flags),
# then checks the isolation those flags promise. No GPU needed.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
python="${PYTHON:-python3}"
docker build -q -t gpubnb-rental-modes-probe "$here" ${http_proxy:+--build-arg http_proxy="$http_proxy"} ${https_proxy:+--build-arg https_proxy="$https_proxy"} >/dev/null
mapfile -t flags < <("$python" -c 'from gpubnb_agent.rental_modes import hardened_container_flags as f; print("\n".join(f()))')
run() { docker run --rm --network=none "${flags[@]}" -e HOME=/tmp -e POCL_CACHE_DIR=/tmp/pocl \
  -v "$here/probe.py:/probe.py:ro" gpubnb-rental-modes-probe "$@"; }
out="$(run python3 /probe.py)"
echo "$out"
grep -q "ok 1048576 elements" <<<"$out"
grep -q "CapEff:	0000000000000000" <<<"$out"
grep -q "NoNewPrivs:	1" <<<"$out"
grep -q "^uid 1000 " <<<"$out"
if run sh -c 'touch /etc/gpubnb-probe' 2>/dev/null; then echo "FAIL: image writable"; exit 1; fi
if run sh -c 'ls /dev/dri /dev/kfd' >/dev/null 2>&1; then echo "FAIL: GPU device visible"; exit 1; fi
echo "container-cpu probe: OpenCL computed, no capability, no new privileges, read-only image, no GPU device"
