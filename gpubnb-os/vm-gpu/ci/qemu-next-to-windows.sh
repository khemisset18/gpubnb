#!/usr/bin/env bash
# GPUbnb OS installed next to Windows, booted from the internal disk (no ISO,
# no USB key) in QEMU with UEFI firmware (OVMF), as Install-GpubnbOs.ps1 lays
# it out on a real PC:
#
#   p1 EFI partition       \EFI\gpubnb\{shimx64,grubx64}.efi + grub.cfg
#   p2 "Windows"           64 MiB of random bytes: must come out unchanged
#   p3 GPUBNBOS (FAT32)    the ISO's files, install/grub.cfg, .disk/gpubnb-os,
#                          gpubnb/host.json
#   p4 data (Linux type)   raw: GPUbnb OS must format it ext4 on first boot
#
# The firmware starts \EFI\gpubnb\shimx64.efi (startup.nsh stands in for the
# "GPUbnb OS" NVRAM entry that bcdedit creates; the Windows side of that is
# tested on a real Windows by host-windows-preflight.yml). Checked on the
# serial port: the host service starts (gpubnb.host=1), formats only p4, finds
# the emulated card as eligible, and runs companion-setup (linking itself fails
# here: no network, by design).
#
# Usage: bash qemu-next-to-windows.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY
set -euo pipefail
if [[ $# != 2 || ! -r "$1" || -e "$2" ]]; then
  echo 'Usage: bash qemu-next-to-windows.sh READABLE_ISO NEW_EVIDENCE_DIRECTORY' >&2
  exit 2
fi
iso=$(realpath -- "$1")
mkdir -- "$2"
ev=$(realpath -- "$2")
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
grub_cfg="$here/../install/grub.cfg"
work=$(mktemp -d)
trap '[[ -n "${KEEP_WORK:-}" ]] || rm -rf -- "$work"' EXIT

xorriso -osirrox on -indev "$iso" -extract / "$work/tree" >/dev/null 2>&1
chmod -R u+w "$work/tree"
for f in live/vmlinuz live/initrd.img live/filesystem.squashfs EFI/boot/bootx64.efi EFI/boot/grubx64.efi .disk/info; do
  [[ -f "$work/tree/$f" ]] || { echo "ISO lacks $f" >&2; find "$work/tree" -maxdepth 3 | sort >&2; exit 1; }
done

# Partition table (MiB): sizes as the installer would use, scaled down.
tree_mib=$(( $(du -sm "$work/tree" | cut -f1) + 256 ))
data_guid=$(cat /proc/sys/kernel/random/uuid)
disk="$work/disk.img"
truncate -s "$(( 1 + 100 + 64 + tree_mib + 1024 + 1 ))M" "$disk"
sfdisk -q "$disk" <<EOF
label: gpt
start=2048, size=100MiB, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="EFI system partition"
size=64MiB, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="Basic data partition"
size=${tree_mib}MiB, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="Basic data partition"
size=1024MiB, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, uuid=${data_guid}
EOF
sfdisk -d "$disk" > "$ev/partitions.txt"
part() { sfdisk --json "$disk" | python3 -I -c 'import json,sys; p=json.load(sys.stdin)["partitiontable"]["partitions"][int(sys.argv[1])-1]; print(p[sys.argv[2]]*512)' "$1" "$2"; }
offset() { part "$1" start; }
size() { part "$1" size; }

# p1: EFI partition with the files the installer copies.
mkfs.vfat -F 32 -s 1 -n EFI --offset $(( $(offset 1) / 512 )) "$disk" $(( $(size 1) / 1024 )) >/dev/null
esp="$disk@@$(offset 1)"
mmd -i "$esp" ::EFI ::EFI/gpubnb
mcopy -i "$esp" "$work/tree/EFI/boot/bootx64.efi" ::EFI/gpubnb/shimx64.efi
mcopy -i "$esp" "$work/tree/EFI/boot/grubx64.efi" ::EFI/gpubnb/grubx64.efi
[[ -f "$work/tree/EFI/boot/mmx64.efi" ]] && mcopy -i "$esp" "$work/tree/EFI/boot/mmx64.efi" ::EFI/gpubnb/mmx64.efi
mcopy -i "$esp" "$grub_cfg" ::EFI/gpubnb/grub.cfg
printf '@echo -off\r\nfor %%i in 0 1 2 3 4\r\n  if exist FS%%i:\\EFI\\gpubnb\\shimx64.efi then\r\n    FS%%i:\\EFI\\gpubnb\\shimx64.efi\r\n  endif\r\nendfor\r\n' > "$work/startup.nsh"
mcopy -i "$esp" "$work/startup.nsh" ::startup.nsh

# p2: stands in for Windows.
dd if=/dev/urandom of="$disk" bs=1M seek=$(( $(offset 2) / 1048576 )) count=64 conv=notrunc status=none
dd if="$disk" bs=1M skip=$(( $(offset 2) / 1048576 )) count=64 status=none | sha256sum | cut -d' ' -f1 > "$ev/windows-before.sha256"

# p3: GPUBNBOS, as Install-GpubnbOs.ps1 writes it.
mkfs.vfat -F 32 -n GPUBNBOS --offset $(( $(offset 3) / 512 )) "$disk" $(( $(size 3) / 1024 )) >/dev/null
os="$disk@@$(offset 3)"
rm -f "$work/tree/boot/grub/x86_64-efi/grub.cfg"
mkdir -p "$work/tree/boot/grub" "$work/tree/gpubnb"
cp -- "$grub_cfg" "$work/tree/boot/grub/grub.cfg"
printf 'GPUbnb OS\n' > "$work/tree/.disk/gpubnb-os"
printf '{"windowsMachineId":"ckzzzzzzzzzzzzzzzzzzzzzz1","apiUrl":"https://api.gpubnb.test","dataPartitionGuid":"%s","linkCode":"ABCDEF0123"}' "$data_guid" > "$work/tree/gpubnb/host.json"
# FAT has no symlinks (the installer copies from a mounted ISO): dereference.
( cd "$work/tree" && find . -mindepth 1 -maxdepth 1 -print0 | xargs -0 -I{} mcopy -s -Q -i "$os" {} ::/ )

ovmf_code=; ovmf_vars=
for suffix in _4M ''; do
  if [[ -z "$ovmf_code" && -f /usr/share/OVMF/OVMF_CODE$suffix.fd && -f /usr/share/OVMF/OVMF_VARS$suffix.fd ]]; then
    ovmf_code=/usr/share/OVMF/OVMF_CODE$suffix.fd; ovmf_vars=/usr/share/OVMF/OVMF_VARS$suffix.fd
  fi
done
[[ -n "$ovmf_code" && -n "$ovmf_vars" ]] || { echo 'OVMF not found' >&2; exit 1; }
cp -- "$ovmf_vars" "$work/vars.fd"

accel=tcg; cpu=max
if [[ -w /dev/kvm ]]; then accel=kvm; cpu=host; fi
serial="$ev/serial.log"
: > "$serial"
qemu-system-x86_64 -machine "q35,accel=$accel,kernel-irqchip=split" -cpu "$cpu" -m 4096 -smp 4 \
  -device intel-iommu,intremap=on,caching-mode=on \
  -drive "if=pflash,format=raw,readonly=on,file=$ovmf_code" -drive "if=pflash,format=raw,file=$work/vars.fd" \
  -nodefaults -display none -nic none -no-reboot -serial "file:$serial" \
  -device pcie-root-port,id=gpu-rp,chassis=1,slot=1 -device bochs-display,bus=gpu-rp \
  -drive "file=$disk,format=raw,if=virtio" > "$ev/qemu.log" 2>&1 &
qemu=$!
deadline=$(( SECONDS + 1500 ))
while kill -0 "$qemu" 2>/dev/null && (( SECONDS < deadline )); do
  grep -aq 'GPUBNB_HOST_SETUP rc=\|GPUBNB_HOST_FAIL' "$serial" && { sleep 20; break; }
  sleep 5
done
kill "$qemu" 2>/dev/null || true
wait "$qemu" 2>/dev/null || true

grep -a 'GPUBNB_HOST' "$serial" || { tail -n 150 "$serial" >&2; echo 'GPUbnb OS host service did not run' >&2; exit 1; }
grep -aq 'GPUBNB_HOST formatting data partition' "$serial" || { echo 'data partition not formatted' >&2; exit 1; }
grep -aq 'GPUBNB_HOST gpu=0000:01:00.0' "$serial" || { echo 'emulated card not found eligible' >&2; exit 1; }
grep -aq 'GPUBNB_HOST_SETUP rc=' "$serial" || { tail -n 80 "$serial" >&2; echo 'companion-setup did not run' >&2; exit 1; }
! grep -aq 'GPUBNB_HOST_FAIL \(no_host_file\|medium_read_only\|host_file_invalid\|no_data_partition_guid\|data_partition\|mkfs\|mount_data\)' "$serial" \
  || { echo 'host service failed before companion-setup' >&2; exit 1; }

dd if="$disk" bs=1M skip=$(( $(offset 2) / 1048576 )) count=64 status=none | sha256sum | cut -d' ' -f1 > "$ev/windows-after.sha256"
cmp "$ev/windows-before.sha256" "$ev/windows-after.sha256" || { echo 'the Windows partition changed' >&2; exit 1; }
dd if="$disk" of="$work/data.img" bs=1M skip=$(( $(offset 4) / 1048576 )) count=1024 status=none
blkid -o export "$work/data.img" | tee "$ev/data-partition.txt"
grep -q '^TYPE=ext4$' "$ev/data-partition.txt" || { echo 'data partition is not ext4' >&2; exit 1; }
grep -q '^LABEL=GPUBNBDATA$' "$ev/data-partition.txt" || { echo 'data partition label' >&2; exit 1; }
# The agent saved its configuration on the data partition before trying to link.
debugfs -R 'ls -l /agent' "$work/data.img" 2>/dev/null | tee "$ev/agent-dir.txt"
debugfs -R 'cat /agent/config.json' "$work/data.img" 2>/dev/null | tee "$ev/agent-config.json"
python3 - "$ev/agent-config.json" <<'PY'
import json, sys
c = json.load(open(sys.argv[1]))
assert c["bootSwitch"]["companionMachineId"] == "ckzzzzzzzzzzzzzzzzzzzzzz1", c
assert c["vmGpu"] == {"enabled": True, "gpu": "0000:01:00.0"}, c
assert c["apiUrl"] == "https://api.gpubnb.test", c
PY
echo 'GPUbnb OS booted from the disk next to "Windows": host service ran, data partition formatted, card found, agent configured, Windows partition unchanged'
