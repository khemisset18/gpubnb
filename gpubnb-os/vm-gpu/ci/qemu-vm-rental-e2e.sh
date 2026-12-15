#!/usr/bin/env bash
# Rental of a whole-GPU VM, end to end, on the VM host ISO without a real GPU.
#
# Level 1: the ISO boots in QEMU on the CI runner with an emulated IOMMU and an
# emulated display card (bochs-display, PCI 1234:1111) on its own PCIe root port,
# as in qemu-vm-host-probe.sh, but with gpubnb.rentale2e=1.
# Level 2: inside it, rental_e2e.py runs the agent's VM runtime and the VM host
# tool as a rental does: preparation (firmware audit, IOMMU preflight, vfio-pci
# binding), the rental VM started unprivileged under KVM with the card through VFIO,
# the renter's screen (noVNC page and VNC over WebSocket) through the console
# bridge, adoption after an agent restart, then stop, wipe and card reset.
#
# Checked from outside: the report lands on the emulated USB key with valid
# checksums, every check passed, and the emulated internal disk is unchanged.
#
# Usage: bash qemu-vm-rental-e2e.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY
set -euo pipefail
if [[ $# != 2 || ! -r "$1" || -e "$2" ]]; then
  echo 'Usage: bash qemu-vm-rental-e2e.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY' >&2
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
append+=' console=ttyS0,115200n8 gpubnb.rentale2e=1 gpubnb.ci=1 gpubnb.gpu=0000:01:00.0'
timeout -k 10s 1800s qemu-system-x86_64 -machine "q35,accel=$accel,kernel-irqchip=split" -cpu "$cpu" -m 6144 -smp 4 \
  -device intel-iommu,intremap=on,caching-mode=on \
  -nodefaults -display none -nic none -no-reboot -serial "file:$serial" \
  -kernel "$work/vmlinuz" -initrd "$work/initrd.img" -append "$append" \
  -device pcie-root-port,id=gpu-rp,chassis=1,slot=1 -device bochs-display,bus=gpu-rp \
  -drive "file=$iso,media=cdrom,readonly=on,if=ide" \
  -drive "file=$work/internal.img,format=raw,if=virtio" \
  -device qemu-xhci -drive "file=$work/usb.img,format=raw,if=none,id=usbkey" -device usb-storage,drive=usbkey \
  > "$ev/qemu.log" 2>&1 || true

sha256sum "$work/internal.img" | cut -d' ' -f1 > "$ev/internal-after.sha256"
# What the rental test printed (timestamped steps, thread stacks if a step stalls),
# or the end of the boot log when it never started.
rental_log() {
  if grep -aq 'location de VM GPU de bout en bout' "$serial"; then
    sed -n '/location de VM GPU de bout en bout/,$p' "$serial" | tail -n 400 >&2
  else
    tail -n 200 "$serial" >&2
  fi
}
grep -a 'GPUBNB_VMGPU_RENTAL_DONE' "$serial" || { rental_log; echo 'rental end marker missing' >&2; exit 1; }
grep -aq 'GPUBNB_VMGPU_RENTAL_DONE rc=0' "$serial" || rental_log
cmp "$ev/internal-before.sha256" "$ev/internal-after.sha256" || { echo 'internal disk changed' >&2; exit 1; }
echo "internal disk unchanged: $(cat "$ev/internal-after.sha256")"

mkdir "$ev/usb"
mcopy -s -i "$work/usb.img" ::GPUbnb-rapports "$ev/usb/" || { tail -n 120 "$serial" >&2; echo 'no report on the USB key' >&2; exit 1; }
report=$(find "$ev/usb" -name report.json | head -n 1)
[[ -n "$report" ]] || { echo 'report.json missing' >&2; exit 1; }
cat "$(dirname "$report")/RAPPORT.md"
( cd "$(dirname "$report")" && sha256sum -c --quiet SHA256SUMS ) || { echo 'report checksums do not match' >&2; exit 1; }
python3 - "$report" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
s = r["steps"]
print(json.dumps(r["checks"], indent=1))
print("errors", r["errors"])
print("qemu", json.dumps(s.get("qemu"), ensure_ascii=False)[:1500])
print("vm PCI tree", s.get("vmPciTree"))
print("rfb", s.get("rfb"))
print("start", s.get("startSeconds"), "s · stop", s.get("stopSeconds"), "s")
if s.get("qemuLog"):
    print("qemu log:", s["qemuLog"][-1500:])
assert r["decision"]["commercialQualification"] == "NON"
assert not r["errors"], r["errors"]
expected = ["prepare", "vmRunning", "qemuUnprivileged", "cardPassedThroughVfio", "seccompSandbox", "cardInVmPciTree",
            "consolePage", "noVncServed", "consoleHealth", "pathTraversalRefused", "vmScreenOverWebSocket",
            "adoptedAfterAgentRestart", "stoppedWipedAndReset", "qemuGone", "cardStillOnVfio", "hostGpuFirmwareNoneAfter"]
missing = [k for k in expected if r["checks"].get(k) != "PASS"]
assert not missing, missing
assert "1234:1111" in s["vmPciTree"], "card not in the rental VM"
assert s["qemu"]["user"] == "gpubnb-vm"
PY
grep -q 'GPUBNB_VMGPU_RENTAL_DONE rc=0' "$serial" || { echo 'rental exit status not 0' >&2; exit 1; }
echo 'VM rental end to end: prepared, VM started unprivileged with the card through VFIO, screen over WebSocket, adopted after agent restart, stopped, wiped, card reset'
