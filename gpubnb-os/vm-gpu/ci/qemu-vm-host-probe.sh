#!/usr/bin/env bash
# End-to-end test of the VM GPU host ISO without a real GPU (nested virtualisation).
#
# Level 1: the ISO boots in QEMU on the CI runner with an emulated IOMMU
# (intel-iommu, interrupt remapping, caching mode) and an emulated display card
# (bochs-display, PCI 1234:1111, class 0x0300) on its own PCIe root port.
# Level 2: inside it, the bench runs as on a real machine: preflight, firmware
# audit, vfio-pci binding of the card, test VMs that receive the card through VFIO,
# a QEMU crash while the VM holds the card, recovery, and a new VM afterwards.
#
# Checked from outside: the report lands on the emulated USB key, the emulated
# internal disk is byte-for-byte unchanged, and the report's checks pass.
#
# Usage: bash qemu-vm-host-probe.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY
set -euo pipefail
if [[ $# != 2 || ! -r "$1" || -e "$2" ]]; then
  echo 'Usage: bash qemu-vm-host-probe.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY' >&2
  exit 2
fi
iso=$(realpath -- "$1")
mkdir -- "$2"
ev=$(realpath -- "$2")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

xorriso -osirrox on -indev "$iso" -extract /live/vmlinuz "$work/vmlinuz" -extract /live/initrd.img "$work/initrd.img" >/dev/null 2>&1

truncate -s 256M "$work/usb.img"
mkfs.vfat -F 32 -n GPUBNBVM "$work/usb.img" >/dev/null
truncate -s 512M "$work/internal.img"
printf 'label: gpt\n,256M,EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n,,EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n' | sfdisk -q "$work/internal.img"
dd if=/dev/urandom of="$work/internal.img" bs=1M seek=2 count=64 conv=notrunc status=none
sha256sum "$work/internal.img" | cut -d' ' -f1 > "$ev/internal-before.sha256"

accel=tcg; cpu=max
if [[ -w /dev/kvm ]]; then accel=kvm; cpu=host; fi
echo "level 1 accel=$accel"
serial="$ev/serial.log"
append='boot=live components intel_iommu=on iommu=pt modprobe.blacklist=nouveau,nvidia,nvidia_drm,nvidia_modeset,nvidiafb,rivafb,amdgpu,radeon'
append+=' console=ttyS0,115200n8 gpubnb.vmbench=1 gpubnb.ci=1 gpubnb.gpu=0000:01:00.0'
# intel-iommu must come before the devices it translates.
timeout -k 10s 4200s qemu-system-x86_64 -machine "q35,accel=$accel,kernel-irqchip=split" -cpu "$cpu" -m 6144 -smp 4 \
  -device intel-iommu,intremap=on,caching-mode=on \
  -nodefaults -display none -nic none -no-reboot -serial "file:$serial" \
  -kernel "$work/vmlinuz" -initrd "$work/initrd.img" -append "$append" \
  -device pcie-root-port,id=gpu-rp,chassis=1,slot=1 -device bochs-display,bus=gpu-rp \
  -drive "file=$iso,media=cdrom,readonly=on,if=ide" \
  -drive "file=$work/internal.img,format=raw,if=virtio" \
  -device qemu-xhci -drive "file=$work/usb.img,format=raw,if=none,id=usbkey" -device usb-storage,drive=usbkey \
  > "$ev/qemu.log" 2>&1 || true

sha256sum "$work/internal.img" | cut -d' ' -f1 > "$ev/internal-after.sha256"
grep -a 'GPUBNB_VMGPU_BOOT_DONE' "$serial" || { tail -n 200 "$serial" >&2; echo 'bench end marker missing' >&2; exit 1; }
cmp "$ev/internal-before.sha256" "$ev/internal-after.sha256" || { echo 'internal disk changed' >&2; exit 1; }
echo "internal disk unchanged: $(cat "$ev/internal-after.sha256")"

mkdir "$ev/usb"
mcopy -s -i "$work/usb.img" ::GPUbnb-rapports "$ev/usb/" || { echo 'no report on the USB key' >&2; exit 1; }
report=$(find "$ev/usb" -name report.json | head -n 1)
[[ -n "$report" ]] || { echo 'report.json missing' >&2; exit 1; }
cat "$(dirname "$report")/RAPPORT.md"
( cd "$(dirname "$report")" && sha256sum -c --quiet SHA256SUMS ) || { echo 'report checksums do not match' >&2; exit 1; }
python3 - "$report" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
s = r["steps"]
pf = s["preflight"]
print(json.dumps({k: v["status"] for k, v in pf["host"].items()}, indent=1))
gpu = next(g for g in pf["gpus"] if g["bdf"] == "0000:01:00.0")
print(json.dumps({k: (v["status"], v["why"]) for k, v in gpu["checks"].items()}, indent=1, ensure_ascii=False))
print("target", r.get("target"))
print("checks", r.get("checks"))
print("errors", r["errors"])
for c in s.get("kernelCycles", []) + [s.get("crash") or {}, s.get("afterCrash") or {}]:
    print(c.get("status"), c.get("accel"), c.get("guestSawGpuAfter"), c.get("guestPci"), c.get("qmpQueryPci"), c.get("qemuStderr", "")[-400:])
full = s.get("full") or {}
print("full guest (informative under TCG):", full.get("status"), full.get("seconds"), json.dumps(full.get("guest"))[:1500])
assert r["decision"]["commercialQualification"] == "NON"
assert pf["host"]["iommu"]["status"] == "PASS", "IOMMU"
assert pf["host"]["interruptRemapping"]["status"] == "PASS", "interrupt remapping"
assert pf["host"]["hostGpuFirmware"]["status"] == "PASS", "host GPU firmware"
assert gpu["checks"]["iommuGroup"]["status"] == "PASS", "IOMMU group of the card"
assert r["target"]["vendorId"] == "1234" and r["target"]["deviceId"] == "1111"
assert all(v == "vfio-pci" for v in s["bind"]["bound"].values()), "vfio-pci binding"
c = r["checks"]
for key in ("kernelCycles", "crashRecovery", "hostGpuFirmwareNone"):
    assert c[key] == "PASS", key
assert any("1234:1111" == x for x in s["kernelCycles"][0]["qmpQueryPci"]), "card not in the test VM's PCI tree"
PY
grep -q 'GPUBNB_VMGPU_BOOT_DONE rc=0' "$serial" || { echo 'bench exit status not 0' >&2; exit 1; }
echo 'VM host ISO: card bound to vfio-pci and passed to test VMs, crash recovered, report on USB, internal disk untouched'
