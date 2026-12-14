#!/usr/bin/env bash
# Boot the bench ISO in QEMU without a GPU and check, from outside the VM, that:
#   - the bench runs to its end marker on the serial console;
#   - its report lands on the emulated USB key (FAT32, label GPUBNBBENCH);
#   - the emulated internal disk is byte-for-byte unchanged (no write, no format);
#   - the open compute chain (lavapipe Vulkan, CubeCL, IREE, Rusticl, PoCL) and the
#     isolation checks pass in the report.
#
# Usage: bash qemu-bench-probe.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY
set -euo pipefail
if [[ $# != 2 || ! -r "$1" || -e "$2" ]]; then
  echo 'Usage: bash qemu-bench-probe.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY' >&2
  exit 2
fi
iso=$(realpath -- "$1")
mkdir -- "$2"
ev=$(realpath -- "$2")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

# Kernel and initrd of the ISO, booted with the CI switches on the command line.
xorriso -osirrox on -indev "$iso" -extract /live/vmlinuz "$work/vmlinuz" -extract /live/initrd.img "$work/initrd.img" >/dev/null 2>&1

# Emulated USB key: FAT32 labelled like the key Rufus writes.
truncate -s 256M "$work/usb.img"
mkfs.vfat -F 32 -n GPUBNBBENCH "$work/usb.img" >/dev/null

# Emulated internal disk: an NTFS-like layout is not needed, only proof that no
# byte changes. 512 MiB of pseudo-random data with a partition table.
truncate -s 512M "$work/internal.img"
printf 'label: gpt\n,256M,EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n,,EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n' | sfdisk -q "$work/internal.img"
dd if=/dev/urandom of="$work/internal.img" bs=1M seek=2 count=64 conv=notrunc status=none
sha256sum "$work/internal.img" | cut -d' ' -f1 > "$ev/internal-before.sha256"

accel=tcg
[[ -w /dev/kvm ]] && accel=kvm
serial="$ev/serial.log"
timeout -k 10s 3000s qemu-system-x86_64 -machine "q35,accel=$accel" -cpu max -m 6144 -smp 4 \
  -display none -vga std -nic none -no-reboot -serial "file:$serial" \
  -kernel "$work/vmlinuz" -initrd "$work/initrd.img" \
  -append 'boot=live components modprobe.blacklist=nouveau console=ttyS0,115200n8 gpubnb.ci=1 gpubnb.duration=0' \
  -drive "file=$iso,media=cdrom,readonly=on,if=ide" \
  -drive "file=$work/internal.img,format=raw,if=virtio" \
  -device qemu-xhci -drive "file=$work/usb.img,format=raw,if=none,id=usbkey" -device usb-storage,drive=usbkey \
  > "$ev/qemu.log" 2>&1 || true

sha256sum "$work/internal.img" | cut -d' ' -f1 > "$ev/internal-after.sha256"
grep -a 'GPUBNB_BENCH_DONE' "$serial" || { tail -n 120 "$serial" >&2; echo 'bench end marker missing' >&2; exit 1; }
cmp "$ev/internal-before.sha256" "$ev/internal-after.sha256" || { echo 'internal disk changed' >&2; exit 1; }
echo "internal disk unchanged: $(cat "$ev/internal-after.sha256")"

mkdir "$ev/usb"
mcopy -s -i "$work/usb.img" ::GPUbnb-rapports "$ev/usb/" || { echo 'no report on the USB key' >&2; exit 1; }
report=$(find "$ev/usb" -name report.json | head -n 1)
[[ -n "$report" ]] || { echo 'report.json missing' >&2; exit 1; }
cat "$(dirname "$report")/RAPPORT.md"
python3 - "$report" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
g = r["modes"]["generic"]
print(json.dumps(g["technical"], indent=1))
print("errors:", r["errors"])
for key in ("cubecl", "iree"):
    print(key, g[key].get("ok"), g[key].get("values") or g[key].get("matmul"), g[key].get("stderrTail", "")[-800:])
for key, value in g["opencl"].items():
    print("opencl", key, value["ok"], value["platforms"], value["stderrTail"][-800:])
print("isolation", g["isolation"])
PY
for log in "$(dirname "$report")"/logs/*cgroup* "$(dirname "$report")"/logs/*cubecl*; do
  [[ -e "$log" ]] && { echo "== $log"; head -c 3000 "$log"; echo; }
done
( cd "$(dirname "$report")" && sha256sum -c --quiet SHA256SUMS ) || { echo 'report checksums do not match' >&2; exit 1; }
grep -q 'GPUBNB_BENCH_DONE rc=0' "$serial" || { echo 'bench exit status not 0' >&2; exit 1; }
python3 - "$report" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
g = r["modes"]["generic"]
print("decision:", r["decision"])
assert r["system"]["liveSystem"], "not detected as live"
assert r["decision"]["commercialQualification"] == "NON"
failed = [k for k, v in g["technical"]["checks"].items() if v != "PASS"]
assert not failed, f"checks not passing: {failed}"
PY
echo 'bench ISO: run, report on USB, internal disk untouched, open chain checks passed'
