#!/bin/bash
# Qualifies the rental host layer on a real distribution kernel under QEMU:
#   bash test/vm.sh CACHE_DIR OUT_DIR
# CACHE_DIR holds an Ubuntu cloud image, its unpacked kernel and initrd (all
# checked against Ubuntu's SHA256SUMS by the caller) and debs/ with docker.io,
# containerd and runc. The layer is installed with install.sh, exactly as in the
# ISO. Scenarios: provisioning + self-test, reboot persistence, recovery with
# factory reset, return to service, refusal of a non-blank disk.
set -euo pipefail
[[ $# == 2 ]] || { echo 'usage: vm.sh CACHE_DIR OUT_DIR' >&2; exit 2; }
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cache=$(cd -- "$1" && pwd -P)
out=$2; mkdir -p -- "$out"; out=$(cd -- "$out" && pwd -P)
image=$cache/noble-server-cloudimg-amd64.img
kernel=$cache/noble-server-cloudimg-amd64-vmlinuz-generic
initrd=$cache/noble-server-cloudimg-amd64-initrd-generic
for f in "$image" "$kernel" "$initrd"; do [[ -f $f ]] || { echo "missing $f" >&2; exit 2; }; done
ls "$cache"/debs/*.deb >/dev/null
work=$(mktemp -d)
qemu_pid=''
trap '[[ -n $qemu_pid ]] && kill "$qemu_pid" 2>/dev/null; rm -rf "$work"' EXIT

qemu-img create -q -f qcow2 -b "$image" -F qcow2 "$work/root.qcow2" 12G
truncate -s 6G "$work/data.raw"
truncate -s 1G "$work/dirty.raw"
printf 'renter photos that must survive' | dd of="$work/dirty.raw" bs=1 seek=8192 conv=notrunc status=none
sha256sum "$work/dirty.raw" | cut -d' ' -f1 > "$work/dirty.sha256"

seed=$work/seed; mkdir -p "$seed/payload/debs"
cp "$cache"/debs/*.deb "$seed/payload/debs/"
cp -r "$here" "$seed/payload/rental"
printf 'instance-id: gpubnb-rental-vm\nlocal-hostname: gpubnb-rental-vm\n' > "$seed/meta-data"
cat > "$seed/user-data" <<'CLOUD'
#cloud-config
runcmd:
  - [sh, -c, 'mkdir -p /mnt/seed && mount -o ro /dev/disk/by-label/cidata /mnt/seed']
  - [sh, -c, 'printf "#!/bin/sh\nexit 101\n" > /usr/sbin/policy-rc.d && chmod +x /usr/sbin/policy-rc.d']
  - [sh, -c, 'dpkg -i /mnt/seed/payload/debs/*.deb > /dev/ttyS1 2>&1 && echo GPUBNB_VM_DOCKER_INSTALLED > /dev/ttyS0']
  - [sh, -c, '/mnt/seed/payload/rental/install.sh / && systemctl enable $(cat /usr/local/share/gpubnb/units.enabled) > /dev/ttyS1 2>&1']
  - [sh, -c, 'install -D -m 0755 /mnt/seed/payload/rental/test/vmcheck /usr/local/libexec/gpubnb-vmcheck && install -m 0644 /mnt/seed/payload/rental/test/gpubnb-vmcheck.service /etc/systemd/system/ && systemctl enable gpubnb-vmcheck.service']
  - [sh, -c, 'rm -f /usr/sbin/policy-rc.d && systemctl disable --now docker.service docker.socket containerd.service > /dev/ttyS1 2>&1; systemctl enable docker.service containerd.service']
  - [sh, -c, 'cloud-init status --format json > /dev/ttyS1 2>&1; echo GPUBNB_VM_SETUP_DONE > /dev/ttyS0; sync; systemctl poweroff']
CLOUD
xorriso -as mkisofs -quiet -V cidata -J -r -o "$work/seed.iso" "$seed" 2>/dev/null

pass=0
ok() { pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"; }
boot() { # NAME TIMEOUT_S CMDLINE_EXTRA DATA_IMAGE SERIAL
  local name=$1 limit=$2 extra=$3 disk=${4:-} serial=${5:-}
  local drives=(-drive "file=$work/root.qcow2,format=qcow2,if=virtio"
                -drive "file=$work/seed.iso,format=raw,if=none,id=seed,readonly=on" -device ide-cd,drive=seed)
  [[ -n $disk ]] && drives+=(-drive "file=$disk,format=raw,if=none,id=data" -device "virtio-blk-pci,drive=data,serial=$serial")
  : > "$out/$name.console.log"
  local started=$(date +%s)
  qemu-system-x86_64 -machine q35 -accel tcg,thread=multi -cpu max -smp 2 -m 4096 -display none -no-reboot \
    -kernel "$kernel" -initrd "$initrd" \
    -append "root=LABEL=cloudimg-rootfs ro console=tty0 console=ttyS0 panic=-1 $extra" \
    "${drives[@]}" -nic user,model=virtio-net-pci \
    -serial "file:$out/$name.console.log" -serial "file:$out/$name.journal.log" &
  qemu_pid=$!
  while kill -0 "$qemu_pid" 2>/dev/null; do
    if (( $(date +%s) - started > limit )); then kill "$qemu_pid"; wait "$qemu_pid" || true; qemu_pid=''; echo "TIMEOUT $name after ${limit}s" >&2; return 1; fi
    sleep 5
  done
  wait "$qemu_pid" || true; qemu_pid=''
  echo "# $name: $(( $(date +%s) - started ))s"
}
has() { grep -aqE "$2" "$out/$1.console.log" || { echo "FAILED $1: no line matching /$2/" >&2; grep -a GPUBNB_ "$out/$1.console.log" >&2; exit 1; }; }
hasnt() { ! grep -aqE "$2" "$out/$1.console.log" || { echo "FAILED $1: unexpected /$2/" >&2; grep -a GPUBNB_ "$out/$1.console.log" >&2; exit 1; }; }

boot 1-setup 2400 ''
has 1-setup 'GPUBNB_VM_DOCKER_INSTALLED'; has 1-setup 'GPUBNB_VM_SETUP_DONE'; ok 'Docker and the rental layer install into the image'

boot 2-provision 2400 'gpubnb.provision=gpubnb-vm-data gpubnb.selftest gpubnb.vmcheck=leave-renter-data' "$work/data.raw" gpubnb-vm-data
has 2-provision 'GPUBNB_STORAGE_PROVISIONED gpubnb-vm-data'; ok 'the blank disk named on the command line is provisioned'
has 2-provision 'GPUBNB_STORAGE_MOUNTED boots=1'; ok 'the data disk is mounted with project quotas'
has 2-provision 'GPUBNB_RESOURCES_APPLIED'; ok 'rental and host slices are sized from the hardware'
has 2-provision 'GPUBNB_SELFTEST_OK storage_quota memory_limit rental_slice seccomp apparmor network=checked'; ok 'self-test: quota, memory limit, rental slice, seccomp, AppArmor, network isolation'
has 2-provision 'GPUBNB_VMCHECK docker=active data_mounted=yes boots=1 rental_memory_max=[0-9]+ rental_cpu=1s host_memory_min=2147483648 parent_memory_min=2147483648 firewall=yes recovery=no'; ok 'Docker runs only on the mounted data disk, host reserve guaranteed, firewall loaded'
has 2-provision 'GPUBNB_VMCHECK renter_volume_created'

boot 3-reboot 2400 'gpubnb.provision=gpubnb-vm-data gpubnb.selftest gpubnb.vmcheck' "$work/data.raw" gpubnb-vm-data
hasnt 3-reboot 'GPUBNB_STORAGE_PROVISIONED'; has 3-reboot 'GPUBNB_STORAGE_MOUNTED boots=2'; ok 'reboot: the data disk is kept, never reformatted'
has 3-reboot 'GPUBNB_SELFTEST_OK'; has 3-reboot 'renter_volume=present'; ok 'reboot: rentals run again and renter data persisted'

boot 4-recovery 1800 'gpubnb.recovery gpubnb.factory-reset=gpubnb-vm-data gpubnb.selftest gpubnb.vmcheck' "$work/data.raw" gpubnb-vm-data
has 4-recovery 'GPUBNB_RECOVERY_MODE'; has 4-recovery 'GPUBNB_FACTORY_RESET_DONE gpubnb-vm-data'
has 4-recovery 'GPUBNB_VMCHECK docker=inactive data_mounted=yes boots=3 .* recovery=yes factory_reset=yes renter_volume=absent'
has 4-recovery 'GPUBNB_SELFTEST_RECOVERY_OK docker=inactive'
hasnt 4-recovery 'GPUBNB_SELFTEST_OK'; ok 'recovery: Docker stays off, renter data erased on the named disk'

boot 5-after-reset 2400 'gpubnb.selftest gpubnb.vmcheck' "$work/data.raw" gpubnb-vm-data
has 5-after-reset 'GPUBNB_STORAGE_MOUNTED boots=4'; has 5-after-reset 'GPUBNB_SELFTEST_OK'
has 5-after-reset 'GPUBNB_VMCHECK docker=active .* recovery=no factory_reset=yes renter_volume=absent'; ok 'after a factory reset the host returns to service'

boot 6-dirty 1800 'gpubnb.provision=gpubnb-vm-dirty gpubnb.selftest gpubnb.vmcheck' "$work/dirty.raw" gpubnb-vm-dirty
has 6-dirty 'GPUBNB_STORAGE_PROVISION_REFUSED not_blank'
has 6-dirty 'GPUBNB_SELFTEST_NO_STORAGE_OK docker=inactive'
has 6-dirty 'GPUBNB_VMCHECK docker=(inactive|failed) data_mounted=no'; hasnt 6-dirty 'GPUBNB_SELFTEST_OK'
[[ $(sha256sum "$work/dirty.raw" | cut -d' ' -f1) == "$(cat "$work/dirty.sha256")" ]]; ok 'a disk holding data is refused, left bit-for-bit intact, and no rental starts'

grep -ah 'GPUBNB_' "$out"/*.console.log | tr -d '\r' > "$out/markers.txt"
uname_line=$(grep -am1 'Linux version' "$out/2-provision.console.log" | tr -d '\r' || true)
echo "# kernel: ${uname_line#*] }"
echo "1..$pass"
