#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 || ! -r "$1" || -e "$2" ]]; then
  echo 'Usage: bash boot-probe.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY' >&2
  exit 2
fi

iso=$(realpath -- "$1")
mkdir -- "$2"
serial="$2/serial.log"
monitor="$2/monitor.sock"
touch -- "$serial"
timeout -k 5s 240s qemu-system-x86_64 -machine q35,accel=tcg -m 2048 -smp 2 \
  -display none -nic none -serial "file:$serial" -monitor "unix:$monitor,server=on,wait=off" \
  -boot order=d -cdrom "$iso" -no-reboot > "$2/qemu.log" 2>&1 &
vm=$!
trap 'kill "$vm" 2>/dev/null || true; wait "$vm" 2>/dev/null || true' EXIT

# Select the default live entry if the ISO leaves the boot menu waiting.
sleep 7
python3 - "$monitor" <<'PY'
import socket
import sys

with socket.socket(socket.AF_UNIX) as monitor:
    monitor.settimeout(3)
    monitor.connect(sys.argv[1])
    monitor.sendall(b"sendkey ret\n")
PY
while kill -0 "$vm" 2>/dev/null; do
  if grep -qaE '^GPUBNB_DIAGNOSTIC_READY[[:space:]]*$' "$serial"; then
    printf '%s\n' 'Diagnostic ISO reached live userspace in an offline QEMU VM.'
    exit 0
  fi
  if grep -qa '^GPUBNB_DIAGNOSTIC_FAILED ' "$serial"; then
    break
  fi
  sleep 2
done
tail -n 75 "$serial" >&2
cat "$2/qemu.log" >&2
echo 'Diagnostic boot marker missing' >&2
exit 1
