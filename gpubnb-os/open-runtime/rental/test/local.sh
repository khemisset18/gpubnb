#!/bin/bash
# Exercises the rental host tools on this machine (root, loop devices, real
# mkfs.xfs, OpenSSL Ed25519, nft): bash test/local.sh
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'run as root (loop devices, mkfs, mount)' >&2; exit 2; }
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
bin=$here/bin
work=$(mktemp -d)
cleanup() {
  set +e
  for m in $(findmnt -nro TARGET | grep -F "$work" | sort -r); do umount -l "$m"; done
  for f in "$work"/gpubnb-*; do
    for l in $(losetup -nO NAME -j "$f" 2>/dev/null); do partx -d "$l" 2>/dev/null; losetup -d "$l"; done
  done
  rm -rf "$work"
}
trap cleanup EXIT
pass=0
ok() { pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"; }
expect_marker() { # MARKER COMMAND...
  local want=$1; shift
  local out; out=$("$@" 2>&1) && status=0 || status=$?
  grep -qF -- "$want" <<<"$out" || { printf 'FAILED: expected %q, got:\n%s\n' "$want" "$out" >&2; exit 1; }
  LAST_STATUS=$status
}
loopdev() { # NAME SIZE_MIB
  truncate -s "${2}M" "$work/$1"
  losetup -f --show "$work/$1"
}
export GPUBNB_ALLOW_LOOP=1 GPUBNB_ROOT=$work/root
mkdir -p "$GPUBNB_ROOT/etc/gpubnb"

# --- storage -----------------------------------------------------------------
blank=$(loopdev gpubnb-blank 512)
expect_marker 'STORAGE_PROVISION_REFUSED identity_mismatch' "$bin/gpubnb-storage" provision "$blank" other-disk
[[ $LAST_STATUS != 0 ]]; ok 'a disk is never formatted under another identity'
small=$(loopdev gpubnb-small 64)
expect_marker 'STORAGE_PROVISION_REFUSED too_small' "$bin/gpubnb-storage" provision "$small" gpubnb-small; ok 'a too small disk is refused'
used=$(loopdev gpubnb-used 512)
mkfs.ext4 -q -L personal "$used"
expect_marker 'STORAGE_PROVISION_REFUSED existing_signature' "$bin/gpubnb-storage" provision "$used" gpubnb-used; ok 'a disk with a filesystem is refused'
dirty=$(loopdev gpubnb-dirty 512)
printf 'precious renter data' | dd of="$dirty" bs=1 seek=4096 conv=notrunc status=none
expect_marker 'STORAGE_PROVISION_REFUSED not_blank' "$bin/gpubnb-storage" provision "$dirty" gpubnb-dirty; ok 'a disk with any data in its first MiB is refused'
tail_dirty=$(loopdev gpubnb-taildirty 512)
printf 'backup gpt' | dd of="$tail_dirty" bs=1M seek=511 conv=notrunc status=none
expect_marker 'STORAGE_PROVISION_REFUSED not_blank' "$bin/gpubnb-storage" provision "$tail_dirty" gpubnb-taildirty; ok 'a disk with data in its last MiB is refused'
cmp -s <(dd if="$dirty" bs=1 skip=4096 count=20 status=none) <(printf 'precious renter data') ; ok 'refused disks are left untouched'
expect_marker 'STORAGE_PROVISIONED gpubnb-blank' "$bin/gpubnb-storage" provision "$blank" gpubnb-blank; ok 'a confirmed blank disk is provisioned'
expect_marker 'STORAGE_PROVISION_REFUSED has_partitions' "$bin/gpubnb-storage" provision "$blank" gpubnb-blank; ok 'a provisioned disk is never formatted again'
part=$(lsblk -nrpo NAME,TYPE "$blank" | awk '$2=="part"{print $1}')
[[ $(blkid -o value -s LABEL "$part") == GPUBNB-DATA && $(blkid -o value -s TYPE "$part") == xfs ]]; ok 'the data partition is XFS labelled GPUBNB-DATA'
[[ $(blkid -o value -s PARTLABEL "$part") == GPUBNB-DATA ]]; ok 'the GPT partition is named GPUBNB-DATA'
# The kernel must support XFS project quotas for rentals to run at all.
probe=$(loopdev gpubnb-probe 300); mkfs.xfs -q -f "$probe"; mkdir -p "$work/probe"
if mount -t xfs -o prjquota "$probe" "$work/probe" 2>/dev/null; then quota=1; umount "$work/probe"; else quota=0; fi
if (( quota == 0 )); then
  expect_marker 'STORAGE_MOUNT_FAILED project_quota_unavailable' "$bin/gpubnb-storage" mount
  [[ $LAST_STATUS != 0 ]] && ! findmnt -n "$GPUBNB_ROOT/var/lib/gpubnb" >/dev/null
  ok 'without XFS project quotas in the kernel the data disk is not used for rentals'
  echo "# SKIP: this kernel ($(uname -r)) has no XFS quota support; quota, persistence and boot steps run in test/vm.sh"
  # Recovery still runs on the data disk, mounted here by the test itself.
  mkdir -p "$GPUBNB_ROOT/var/lib/gpubnb"; mount -t xfs -o noatime "$part" "$GPUBNB_ROOT/var/lib/gpubnb"
  install -d -m 0711 "$GPUBNB_ROOT"/var/lib/gpubnb/{docker,workspaces,os,state,recovery}
else
  expect_marker 'STORAGE_MOUNTED boots=1' "$bin/gpubnb-storage" mount; ok 'the data disk mounts'
  findmnt -nro OPTIONS "$GPUBNB_ROOT/var/lib/gpubnb" | grep -q prjquota; ok 'mounted with project quotas'
  for d in docker workspaces os state recovery; do [[ -d $GPUBNB_ROOT/var/lib/gpubnb/$d ]]; done; ok 'storage layout created'
  mkdir -p "$GPUBNB_ROOT/var/lib/gpubnb/workspaces/ws1"
  xfs_quota -x -c "project -s -p $GPUBNB_ROOT/var/lib/gpubnb/workspaces/ws1 42" -c 'limit -p bhard=8m 42' "$GPUBNB_ROOT/var/lib/gpubnb" >/dev/null
  if dd if=/dev/zero of="$GPUBNB_ROOT/var/lib/gpubnb/workspaces/ws1/fill" bs=1M count=16 status=none 2>/dev/null; then echo 'quota not enforced' >&2; exit 1; fi
  ok 'an XFS project quota caps a workspace directory'
  umount "$GPUBNB_ROOT/var/lib/gpubnb"
  expect_marker 'STORAGE_MOUNTED boots=2' "$bin/gpubnb-storage" mount; ok 'data and boot counter persist across mounts'
  umount "$GPUBNB_ROOT/var/lib/gpubnb"
  echo 'BOOT_IMAGE=/live/vmlinuz boot=live gpubnb.provision=gpubnb-blank' > "$work/cmdline"
  GPUBNB_CMDLINE=$work/cmdline expect_marker 'STORAGE_MOUNTED boots=3' "$bin/gpubnb-storage" boot; ok 'boot with the provisioning flag never reformats an existing data disk'
fi
echo 'boot=live gpubnb.provision=../../etc' > "$work/cmdline"
GPUBNB_CMDLINE=$work/cmdline expect_marker 'STORAGE_PROVISION_REFUSED invalid_argument' "$bin/gpubnb-storage" boot; ok 'a malformed provisioning argument is refused'

# --- recovery ----------------------------------------------------------------
findmnt -n "$GPUBNB_ROOT/var/lib/gpubnb" >/dev/null || "$bin/gpubnb-storage" mount >/dev/null
echo 'boot=live gpubnb.factory-reset=gpubnb-blank' > "$work/cmdline"
GPUBNB_CMDLINE=$work/cmdline expect_marker 'RECOVERY_REFUSED factory_reset_requires_recovery_mode' "$bin/gpubnb-recovery" boot; ok 'factory reset needs recovery mode'
echo 'boot=live gpubnb.recovery' > "$work/cmdline"
GPUBNB_CMDLINE=$work/cmdline expect_marker 'RECOVERY_MODE' "$bin/gpubnb-recovery" boot
[[ -e $GPUBNB_ROOT/run/gpubnb/recovery ]]; ok 'recovery mode disables rentals'
mkdir -p "$GPUBNB_ROOT/var/lib/gpubnb/docker/volumes/renter" && echo secret > "$GPUBNB_ROOT/var/lib/gpubnb/docker/volumes/renter/file"
echo keep > "$GPUBNB_ROOT/var/lib/gpubnb/os/keep"
expect_marker 'RECOVERY_REFUSED identity_mismatch' "$bin/gpubnb-recovery" factory-reset other-disk; ok 'factory reset checks the disk identity'
expect_marker 'FACTORY_RESET_DONE gpubnb-blank' "$bin/gpubnb-recovery" factory-reset gpubnb-blank
[[ ! -e $GPUBNB_ROOT/var/lib/gpubnb/docker/volumes && -e $GPUBNB_ROOT/var/lib/gpubnb/os/keep ]]; ok 'factory reset erases renter data and keeps OS slots'

# --- resources ---------------------------------------------------------------
printf 'MemTotal:       16384000 kB\n' > "$work/meminfo"
GPUBNB_MEMINFO=$work/meminfo GPUBNB_CPUS=8 expect_marker 'RESOURCES_APPLIED memory_total=16000M rental_max=13952M host_reserve=2048M rental_cpu=700%' "$bin/gpubnb-resources"
grep -qx 'MemoryMax=13952M' "$GPUBNB_ROOT/run/systemd/system/gpubnb-rental.slice.d/50-limits.conf"
grep -qx 'MemoryMin=2048M' "$GPUBNB_ROOT/run/systemd/system/gpubnb-host.slice.d/50-limits.conf"
grep -qx 'MemoryMin=2048M' "$GPUBNB_ROOT/run/systemd/system/gpubnb.slice.d/50-limits.conf"; ok 'rental slice capped, host reserve guaranteed up to the parent slice'
printf 'MemTotal:       2048000 kB\n' > "$work/meminfo"
GPUBNB_MEMINFO=$work/meminfo GPUBNB_CPUS=2 expect_marker 'RESOURCES_FAILED insufficient_memory' "$bin/gpubnb-resources"; ok 'a machine without room for rentals is refused'

# --- updates -----------------------------------------------------------------
openssl genpkey -algorithm ed25519 -out "$work/signing.key"
openssl pkey -in "$work/signing.key" -pubout -out "$work/signing.pub"
openssl genpkey -algorithm ed25519 -out "$work/other.key"
bundle() { # DIR VERSION [KEY]
  local d=$1 v=$2 k=${3:-$work/signing.key}
  mkdir -p "$d"
  for f in vmlinuz initrd.img filesystem.squashfs; do head -c 4096 /dev/urandom > "$d/$f"; done
  { echo format=gpubnb-os-update/1; echo "version=$v"; echo kernel=6.12.48+deb13-amd64
    for f in vmlinuz initrd.img filesystem.squashfs; do echo "file $(sha256sum "$d/$f" | cut -d' ' -f1) $(stat -c %s "$d/$f") $f"; done; } > "$d/manifest"
  openssl pkeyutl -sign -inkey "$k" -rawin -in "$d/manifest" -out "$d/manifest.sig"
}
bundle "$work/u2" 2
expect_marker 'UPDATE_REFUSED signing_key_not_provisioned' "$bin/gpubnb-update" stage "$work/u2"; ok 'no update without a provisioned signing key'
cp "$work/signing.pub" "$GPUBNB_ROOT/etc/gpubnb/update-signing.pub"
echo 1 > "$GPUBNB_ROOT/etc/gpubnb/os-version"
expect_marker 'UPDATE_STAGED slot=b version=2' "$bin/gpubnb-update" stage "$work/u2"; ok 'a signed newer bundle is staged into the inactive slot'
grep -qx 'slot=b version=2 tries=3' "$GPUBNB_ROOT/var/lib/gpubnb/os/pending"; ok 'pending activation recorded with boot tries'
bundle "$work/u2b" 2
expect_marker 'UPDATE_REFUSED not_newer:2' "$bin/gpubnb-update" stage "$work/u2b"; ok 'replaying the same version is refused'
bundle "$work/u1" 1
expect_marker 'UPDATE_REFUSED not_newer:1' "$bin/gpubnb-update" stage "$work/u1"; ok 'a downgrade is refused'
bundle "$work/u3" 3 "$work/other.key"
expect_marker 'UPDATE_REFUSED bad_signature' "$bin/gpubnb-update" stage "$work/u3"; ok 'a bundle signed by another key is refused'
bundle "$work/u4" 4; head -c 10 /dev/urandom >> "$work/u4/filesystem.squashfs"
expect_marker 'UPDATE_REFUSED size_mismatch:filesystem.squashfs' "$bin/gpubnb-update" stage "$work/u4"; ok 'a modified image is refused'
bundle "$work/u5" 5; sed -i 's/^version=5$/version=9/' "$work/u5/manifest"
expect_marker 'UPDATE_REFUSED bad_signature' "$bin/gpubnb-update" stage "$work/u5"; ok 'a modified manifest is refused'
bundle "$work/u6" 6; rm "$work/u6/manifest.sig"
expect_marker 'UPDATE_REFUSED manifest_or_signature_missing' "$bin/gpubnb-update" stage "$work/u6"; ok 'an unsigned bundle is refused'
mkdir -p "$work/u7"; echo payload > "$work/u7/x"
{ echo format=gpubnb-os-update/1; echo version=7; echo kernel=k; echo "file $(sha256sum "$work/u7/x" | cut -d' ' -f1) 8 ../x"; } > "$work/u7/manifest"
openssl pkeyutl -sign -inkey "$work/signing.key" -rawin -in "$work/u7/manifest" -out "$work/u7/manifest.sig"
expect_marker 'UPDATE_REFUSED bad_manifest_entry' "$bin/gpubnb-update" stage "$work/u7"; ok 'a path outside the bundle is refused even when signed'
bundle "$work/u8" 8; ln -sf /etc/hostname "$work/u8/link"
expect_marker 'UPDATE_STAGED slot=b version=8' "$bin/gpubnb-update" stage "$work/u8"; ok 'files not listed in the signed manifest are ignored'
[[ ! -e $GPUBNB_ROOT/var/lib/gpubnb/os/slot-b/link ]]; ok 'only manifest files reach the slot'

# --- static checks -----------------------------------------------------------
nft -c -f "$here/etc/nftables.conf"; ok 'the firewall ruleset is valid nftables'
python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$here/etc/daemon.json"; ok 'daemon.json is valid JSON'
echo "1..$pass"
