#!/usr/bin/env bash
# Boots the built GPUbnb OS ISO in QEMU as a rental host, with a blank virtual
# data disk, and checks: provisioning + on-device self-test, persistence across
# a reboot, recovery mode with factory reset, and refusal of a non-blank disk.
#   bash rental-probe.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY
set -euo pipefail
if [[ $# != 2 || ! -r "$1" || -e "$2" ]]; then
  echo 'Usage: bash rental-probe.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY' >&2
  exit 2
fi
iso=$(realpath -- "$1")
mkdir -- "$2"
ev=$(realpath -- "$2")
work=$(mktemp -d)
vm=''
trap '[[ -n $vm ]] && kill "$vm" 2>/dev/null; rm -rf "$work"' EXIT

listing=$(xorriso -indev "$iso" -find /live -type f 2>/dev/null | tr -d "'")
pick() { grep -xE "/live/$1" <<<"$listing" | head -n1 || true; }
kernel=$(pick vmlinuz); [[ -n $kernel ]] || kernel=$(pick 'vmlinuz-.*')
initrd=$(pick initrd.img); [[ -n $initrd ]] || initrd=$(pick 'initrd.img-.*')
[[ -n $kernel && -n $initrd ]] || { echo "kernel or initrd not found in /live: $listing" >&2; exit 1; }
xorriso -osirrox on -indev "$iso" -extract "$kernel" "$work/vmlinuz" -extract "$initrd" "$work/initrd.img" 2>/dev/null
truncate -s 6G "$work/data.raw"
truncate -s 1G "$work/dirty.raw"
printf 'renter photos that must survive' | dd of="$work/dirty.raw" bs=1 seek=8192 conv=notrunc status=none
dirty_sum=$(sha256sum "$work/dirty.raw" | cut -d' ' -f1)

monitor() { python3 - "$work/monitor.sock" "$1" <<'PY'
import socket, sys
with socket.socket(socket.AF_UNIX) as m:
    m.settimeout(3); m.connect(sys.argv[1]); m.sendall(sys.argv[2].encode() + b"\n")
PY
}
# boot NAME LIMIT_S DONE_REGEX CMDLINE_EXTRA DISK SERIAL
boot() {
  local name=$1 limit=$2 done=$3 extra=$4 disk=$5 serial=$6 log="$ev/$1.serial.log" started
  : > "$log"; rm -f "$work/monitor.sock"
  qemu-system-x86_64 -machine q35,accel=kvm:tcg -cpu max -m 4096 -smp 2 -display none -no-reboot \
    -kernel "$work/vmlinuz" -initrd "$work/initrd.img" \
    -append "boot=live components console=ttyS0,115200n8 panic=-1 gpubnb.selftest $extra" \
    -cdrom "$iso" -drive "file=$disk,format=raw,if=none,id=data" -device "virtio-blk-pci,drive=data,serial=$serial" \
    -nic user,model=virtio-net-pci -serial "file:$log" -monitor "unix:$work/monitor.sock,server=on,wait=off" \
    > "$ev/$name.qemu.log" 2>&1 &
  vm=$!; started=$(date +%s)
  while kill -0 "$vm" 2>/dev/null; do
    if grep -qaE "$done" "$log" || grep -qaE 'GPUBNB_SELFTEST_FAILED|Kernel panic' "$log"; then break; fi
    if (( $(date +%s) - started > limit )); then echo "TIMEOUT $name" >> "$log"; break; fi
    sleep 3
  done
  monitor system_powerdown 2>/dev/null || true
  for _ in $(seq 60); do kill -0 "$vm" 2>/dev/null || break; sleep 2; done
  monitor quit 2>/dev/null || true; wait "$vm" 2>/dev/null || true; vm=''
  # Console lines carry a kernel timestamp and unit prefix: keep the marker.
  tr -d '\r' < "$log" | grep -aoE 'GPUBNB_[A-Z_]+( .*)?$' | sort -u > "$ev/$name.markers.txt" || true
  echo "$name: $(( $(date +%s) - started ))s"
}
has() { grep -qE "$2" "$ev/$1.markers.txt" || { echo "FAILED $1: missing /$2/" >&2; cat "$ev/$1.markers.txt" >&2; tail -n 60 "$ev/$1.serial.log" >&2; exit 1; }; }
hasnt() { ! grep -qE "$2" "$ev/$1.markers.txt" || { echo "FAILED $1: unexpected /$2/" >&2; cat "$ev/$1.markers.txt" >&2; exit 1; }; }

boot 1-provision 1500 'GPUBNB_SELFTEST_OK' 'gpubnb.provision=gpubnb-probe-data' "$work/data.raw" gpubnb-probe-data
has 1-provision '^GPUBNB_STORAGE_PROVISIONED gpubnb-probe-data'
has 1-provision '^GPUBNB_STORAGE_MOUNTED boots=1$'
has 1-provision '^GPUBNB_RESOURCES_APPLIED '
has 1-provision '^GPUBNB_SELFTEST_OK storage_quota memory_limit rental_slice seccomp apparmor network=checked'

boot 2-reboot 1500 'GPUBNB_SELFTEST_OK' 'gpubnb.provision=gpubnb-probe-data' "$work/data.raw" gpubnb-probe-data
hasnt 2-reboot 'GPUBNB_STORAGE_PROVISIONED'
has 2-reboot '^GPUBNB_STORAGE_MOUNTED boots=2$'
has 2-reboot '^GPUBNB_SELFTEST_OK '

boot 3-recovery 1200 'GPUBNB_SELFTEST_RECOVERY_OK' 'gpubnb.recovery gpubnb.factory-reset=gpubnb-probe-data' "$work/data.raw" gpubnb-probe-data
has 3-recovery '^GPUBNB_RECOVERY_MODE'
has 3-recovery '^GPUBNB_FACTORY_RESET_DONE gpubnb-probe-data'
has 3-recovery '^GPUBNB_SELFTEST_RECOVERY_OK docker=inactive'

boot 4-dirty 1200 'GPUBNB_SELFTEST_NO_STORAGE_OK' 'gpubnb.provision=gpubnb-probe-dirty' "$work/dirty.raw" gpubnb-probe-dirty
has 4-dirty '^GPUBNB_STORAGE_PROVISION_REFUSED not_blank'
has 4-dirty '^GPUBNB_SELFTEST_NO_STORAGE_OK docker=inactive'
[[ $(sha256sum "$work/dirty.raw" | cut -d' ' -f1) == "$dirty_sum" ]] || { echo 'FAILED: the refused disk was modified' >&2; exit 1; }

# The markers are the evidence: keep them in the job log as well as the artifact.
for f in "$ev"/*.markers.txt; do echo "== $(basename -- "$f" .markers.txt)"; cat -- "$f"; done
echo 'GPUbnb OS rental host qualified in QEMU: provisioning, self-test, persistence, recovery, refusal.'
