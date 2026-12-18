#!/usr/bin/env python3
"""GPUbnb VM GPU host: whole-GPU rental through KVM/QEMU and VFIO.

The host never drives the rented card: no nouveau, nvidia, amdgpu, radeon, i915 or
xe for it, and no GPU firmware file on the host at all. The card (every function of
its slot) is bound to vfio-pci and handed whole to one virtual machine, in which the
client installs their own system, drivers and firmware.

Standard library only. Every command that changes the machine needs root and --yes,
refuses block devices as VM disks and refuses to touch storage, network or USB
controllers that are not functions of the GPU itself.

Commands
  preflight       hardware, IOMMU groups, reset, host drivers and firmware checks
  firmware-audit  proof that the host holds and loaded no GPU firmware
  plan            what `bind` would do for one GPU
  bind / release  give the GPU group to vfio-pci / give it back (recovery)
  create          create a VM (qcow2 disk and UEFI variables under the state dir)
  argv            print the QEMU command line of a VM
  start / stop    run / stop a VM
  wipe            stop a VM, delete its disk and variables, reset the GPU
  recover         kill stale VMs, check bindings, reset the GPUs
  bench           automated physical test bench (live key), report on USB
  guest-probe     run inside the test VM: what the guest sees of the GPU

Not legal advice. A PASS here is a technical result, never a commercial
qualification: the decision stays in docs/compliance/FINAL_GO_NO_GO.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import mmap
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

VERSION = "0.1.0"
HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("GPUBNB_VMGPU_DATA", HERE / "data"))

VENDORS = {"10de": "NVIDIA", "1002": "AMD", "8086": "Intel", "1234": "QEMU (émulé)", "1af4": "virtio (émulé)", "1b36": "QEMU (émulé)"}
# Host drivers that would mean the host is using the card (and possibly loading
# its firmware). The rented card must be on vfio-pci or on no driver at all.
GPU_HOST_DRIVERS = {"nouveau", "nvidia", "nvidia_drm", "nvidia-gpu", "amdgpu", "radeon", "i915", "xe",
                    "snd_hda_intel", "xhci_hcd", "nvidia-i2c", "i2c-nvidia-gpu", "ucsi_ccg"}
# Modules of NVIDIA's proprietary driver (out of tree). In-tree GPL modules whose
# name starts with nvidia (nvidiafb, nvidia-wmi-ec-backlight) are not concerned.
PROPRIETARY_KO = re.compile(r"^nvidia(-drm|-modeset|-uvm|-peermem|-vgpu-vfio)?\.ko(\.(xz|zst|gz))?$")
GPU_KERNEL_MODULES = ("nouveau", "nvidia", "nvidia_drm", "nvidia_modeset", "nvidia_uvm", "amdgpu", "radeon", "xe")
# Firmware directories of GPU vendors in linux-firmware. The VM host profile
# (hostGpuFirmware=none) ships none of them.
GPU_FIRMWARE_DIRS = ("nvidia", "amdgpu", "radeon", "i915", "xe", "amdtee")
ALLOWED_IN_GROUP_CLASSES = ("0604",)  # PCI bridges / root ports may share the group
# Classes a GPU slot may carry besides the GPU: HD audio, USB-C (Turing) and UCSI.
GPU_COMPANION_CLASSES = ("0403", "0c03", "0c80", "0c05")
NEVER_BIND_CLASSES = ("01", "02", "0c0330")  # storage, network; xHCI outside the GPU slot
STATE = Path(os.environ.get("GPUBNB_VM_STATE", "/var/lib/gpubnb/vm"))
VM_USER = os.environ.get("GPUBNB_VM_USER", "gpubnb-vm")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
BDF_RE = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")
OVMF_CODE = ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/ovmf/OVMF.fd")
OVMF_VARS = ("/usr/share/OVMF/OVMF_VARS_4M.fd", "/usr/share/OVMF/OVMF_VARS.fd")
USB_LABELS = ("GPUBNBVM", "GPUBNBBENCH", "GPUBNB", "VENTOY")
GUEST_MARK = "GPUBNB_GUEST "


def probe_log(serial: Path) -> Path:
    """The test VM's second serial port (ttyS1): only the probe result is written
    there. ttyS0 is the kernel console, with a login that hangs the line up, so a
    long JSON line on it can be spliced or cut."""
    return serial.with_name(serial.name.replace(".serial.log", "") + ".probe.log")
PCI_ENUM_RE = re.compile(r"pci ([0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]): \[([0-9a-f]{4}):([0-9a-f]{4})\] type 0[01] class 0x([0-9a-f]{6})")


class Refused(Exception):
    """A safety rule refused the action. The message says why, in French."""


# ----------------------------------------------------------------------- helpers

def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def read(path: Path | str, default: str = "") -> str:
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return default


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(name: str) -> dict:
    # data/ next to the tool (installed), then the bench's copy in the repository.
    for base in (DATA, HERE.parent / "gpu-bench" / "bench"):
        try:
            return json.loads((base / name).read_text())
        except (OSError, json.JSONDecodeError):
            continue
    return {}


def run(cmd: list[str], timeout: int = 60, **kw) -> dict:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
        return {"cmd": cmd, "rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
    except FileNotFoundError:
        return {"cmd": cmd, "rc": 127, "stdout": "", "stderr": "introuvable"}
    except subprocess.TimeoutExpired as e:
        return {"cmd": cmd, "rc": 124, "stdout": e.stdout or "", "stderr": "délai dépassé"}


class Host:
    """Read-only view of the machine. Roots are injectable for the tests."""

    def __init__(self, root: Path | str = "/"):
        self.root = Path(root)

    def p(self, rel: str) -> Path:
        return self.root / rel.lstrip("/")

    # -- PCI
    def pci(self) -> list[dict]:
        base = self.p("sys/bus/pci/devices")
        out = []
        for dev in sorted(base.iterdir()) if base.is_dir() else []:
            def link(name):
                target = dev / name
                return os.path.basename(os.readlink(target)) if target.is_symlink() else None
            out.append({
                "bdf": dev.name,
                "vendor": read(dev / "vendor").lower().removeprefix("0x"),
                "device": read(dev / "device").lower().removeprefix("0x"),
                "class": read(dev / "class").lower().removeprefix("0x"),
                "driver": link("driver"),
                "iommuGroup": link("iommu_group"),
                "resetMethod": read(dev / "reset_method") or None,
                "bootVga": read(dev / "boot_vga") or None,
                "driverOverride": (read(dev / "driver_override") or None) if read(dev / "driver_override") != "(null)" else None,
            })
        return out

    def cmdline(self) -> list[str]:
        return read(self.p("proc/cmdline")).split()

    def cpu_flags(self) -> set[str]:
        flags: set[str] = set()
        for line in read(self.p("proc/cpuinfo")).splitlines():
            if line.startswith("flags"):
                flags.update(line.split(":", 1)[1].split())
        return flags

    def mem_total_mib(self) -> int:
        m = re.search(r"MemTotal:\s+(\d+) kB", read(self.p("proc/meminfo")))
        return int(m.group(1)) // 1024 if m else 0

    def modules(self) -> set[str]:
        return {line.split()[0] for line in read(self.p("proc/modules")).splitlines() if line.strip()}

    def dmesg(self) -> str:
        fake = self.p("gpubnb-test/dmesg.txt")
        if self.root != Path("/"):
            return read(fake)
        r = run(["dmesg", "--notime"], 30)
        return r["stdout"] if r["rc"] == 0 else ""

    def kernel_release(self) -> str:
        return read(self.p("proc/sys/kernel/osrelease"))


# --------------------------------------------------------------- identification

def pci_ids_names(path: Path) -> dict[str, dict[str, str]]:
    """vendor -> {device: name} from a pci.ids file (pciutils, in Debian main)."""
    names: dict[str, dict[str, str]] = {}
    vendor = None
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return names
    for line in lines:
        if not line or line.startswith("#"):
            continue
        if re.match(r"^[0-9a-f]{4}  ", line):
            vendor = line[:4]
            names.setdefault(vendor, {})["_"] = line[6:]
        elif vendor and re.match(r"^\t[0-9a-f]{4}  ", line):
            names[vendor][line[1:5]] = line[7:]
        elif line.startswith("C "):
            vendor = None
    return names


def identify(dev: dict, host: Host | None = None) -> dict:
    """Vendor, model and, for NVIDIA, chip and family. pci.ids of the host first,
    then the table shipped with the tool (data/nvidia-chips.json)."""
    out = {"vendor": VENDORS.get(dev["vendor"], dev["vendor"]), "model": None, "chip": None, "family": None}
    if host is not None:
        ids = pci_ids_names(host.p("usr/share/misc/pci.ids"))
        name = ids.get(dev["vendor"], {}).get(dev["device"])
        if name:
            out["model"] = name
    if dev["vendor"] == "10de":
        table = load_json("nvidia-chips.json").get("deviceIds", {})
        entry = table.get(dev["device"])
        if entry:
            out["chip"] = entry["chip"]
            out["model"] = out["model"] or entry["name"]
        out["family"] = nvidia_family(out["chip"])
    return out


def nvidia_family(chip: str | None) -> dict | None:
    if not chip:
        return None
    gens = load_json("nvidia-generations.json")
    for fam in gens.get("families", []):
        if chip in fam.get("chips", []):
            return {"id": fam["id"], "grFirmware": fam.get("grFirmware"), "nvk": fam.get("nvk")}
    return {"id": "inconnue", "grFirmware": None, "nvk": None}


def chip_from_boot0(boot0: int) -> str | None:
    chipsets = load_json("nvidia-chips.json").get("chipsets", {})
    return chipsets.get(hex((boot0 >> 20) & 0x1FF))


# -------------------------------------------------------------------- preflight

def check(status: str, why: str, **extra) -> dict:
    return {"status": status, "why": why, **extra}


def slot_of(bdf: str) -> str:
    return bdf.rsplit(".", 1)[0]


def gpu_group(devs: list[dict], gpu: dict) -> dict:
    """Members of the GPU's IOMMU group, split into what vfio-pci will take (the
    functions of the GPU slot), what may stay (bridges) and what blocks."""
    if not gpu["iommuGroup"]:
        return {"group": None, "functions": [], "bridges": [], "foreign": [], "slotOutsideGroup": []}
    members = [d for d in devs if d["iommuGroup"] == gpu["iommuGroup"]]
    functions = [d for d in members if slot_of(d["bdf"]) == slot_of(gpu["bdf"])]
    bridges = [d for d in members if d not in functions and d["class"].startswith(ALLOWED_IN_GROUP_CLASSES)]
    foreign = [d for d in members if d not in functions and d not in bridges]
    outside = [d for d in devs if slot_of(d["bdf"]) == slot_of(gpu["bdf"]) and d not in members]
    return {"group": gpu["iommuGroup"], "functions": functions, "bridges": bridges, "foreign": foreign,
            "slotOutsideGroup": outside}


def brief(d: dict) -> dict:
    return {k: d[k] for k in ("bdf", "vendor", "device", "class", "driver")}


def gpu_firmware_files(host: Host) -> dict[str, int]:
    found = {}
    for base in ("lib/firmware", "usr/lib/firmware"):
        for sub in GPU_FIRMWARE_DIRS:
            d = host.p(f"{base}/{sub}")
            if d.is_dir():
                n = sum(len(files) for _, _, files in os.walk(d))
                if n:
                    found[f"/{base}/{sub}"] = n
    return found


def proprietary_modules(host: Host) -> list[str]:
    rel = host.kernel_release()
    base = host.p(f"lib/modules/{rel}") if rel else None
    hits = []
    if base and base.is_dir():
        for dirpath, _, files in os.walk(base):
            for f in files:
                if PROPRIETARY_KO.match(f):
                    hits.append(os.path.join(dirpath, f).removeprefix(str(host.root)))
    return sorted(hits)


FW_EVENT_RES = (
    re.compile(r"Loading firmware from (\S+)"),
    re.compile(r"direct-loading (\S+)"),
    re.compile(r"(?:nouveau|amdgpu|radeon|i915|xe) \S+: .*firmware[: ]+(\S+/\S+)", re.I),
)


def firmware_audit(host: Host) -> dict:
    """The host holds and loaded no GPU firmware, and runs no GPU driver."""
    files = gpu_firmware_files(host)
    mods = sorted(host.modules() & set(GPU_KERNEL_MODULES))
    prop = proprietary_modules(host)
    log = host.dmesg()
    events = sorted({m.group(1) for line in log.splitlines() for r in FW_EVENT_RES for m in [r.search(line)] if m})
    gpu_events = [e for e in events if e.split("/")[0] in GPU_FIRMWARE_DIRS or "nvidia" in e]
    ok = not files and not mods and not prop and not gpu_events
    return {
        "status": "PASS" if ok else "FAIL",
        "why": "aucun firmware GPU présent ni chargé, aucun pilote GPU actif sur l'hôte" if ok else
               "l'hôte contient ou a chargé un firmware ou un pilote GPU : profil hostGpuFirmware=none non respecté",
        "gpuFirmwareFiles": files,
        "gpuDriverModulesLoaded": mods,
        "proprietaryModules": prop,
        "firmwareLoadEvents": gpu_events,
        "kernel": host.kernel_release(),
    }


def preflight(host: Host, want: str | None = None, min_host_mib: int = 2048) -> dict:
    devs = host.pci()
    flags = host.cpu_flags()
    cmd = host.cmdline()
    checks: dict[str, dict] = {}
    virt = "vmx" if "vmx" in flags else "svm" if "svm" in flags else None
    checks["cpuVirtualisation"] = check("PASS" if virt else "FAIL",
        f"extension {virt.upper()} présente" if virt else "ni VT-x (vmx) ni AMD-V (svm) : activer la virtualisation dans le BIOS/UEFI")
    kvm = host.p("dev/kvm").exists()
    checks["kvm"] = check("PASS" if kvm else "FAIL", "/dev/kvm présent" if kvm else "/dev/kvm absent : module kvm_intel/kvm_amd non chargé ou virtualisation désactivée")
    groups = host.p("sys/kernel/iommu_groups")
    ngroups = len(list(groups.iterdir())) if groups.is_dir() else 0
    checks["iommu"] = check("PASS" if ngroups else "FAIL",
        f"{ngroups} groupes IOMMU" if ngroups else "IOMMU inactif : activer VT-d (Intel) ou AMD-Vi/IOMMU (AMD) dans le BIOS/UEFI, et intel_iommu=on sur Intel",
        cmdline=[w for w in cmd if "iommu" in w])
    log = host.dmesg()
    ir = bool(re.search(r"(DMAR-IR: Enabled IRQ remapping|AMD-Vi: Interrupt remapping enabled|IRQ remapping was enabled)", log))
    unsafe = read(host.p("sys/module/vfio_iommu_type1/parameters/allow_unsafe_interrupts")) == "Y"
    checks["interruptRemapping"] = check(
        "PASS" if ir and not unsafe else "FAIL" if unsafe else "WARN",
        "remapping des interruptions actif" if ir and not unsafe else
        "allow_unsafe_interrupts=Y : une VM pourrait injecter des interruptions sur l'hôte, refusé" if unsafe else
        "remapping des interruptions non confirmé dans le journal noyau : vfio refusera la VM s'il manque")
    vfio = any(host.p(f"lib/modules/{host.kernel_release()}/{rel}").exists() for rel in
               ("kernel/drivers/vfio/pci/vfio-pci.ko", "kernel/drivers/vfio/pci/vfio-pci.ko.xz", "kernel/drivers/vfio/pci/vfio-pci.ko.zst")) \
        or host.p("sys/bus/pci/drivers/vfio-pci").is_dir() or "vfio-pci.ko" in read(host.p(f"lib/modules/{host.kernel_release()}/modules.builtin"))
    checks["vfioModule"] = check("PASS" if vfio else "FAIL", "vfio-pci disponible" if vfio else "module vfio-pci introuvable")
    mem = host.mem_total_mib()
    checks["memory"] = check("PASS" if mem >= min_host_mib + 2048 else "WARN",
        f"{mem} Mio de RAM ; {min_host_mib} Mio réservés à l'hôte", totalMiB=mem)
    audit = firmware_audit(host)
    checks["hostGpuFirmware"] = {k: audit[k] for k in ("status", "why")} | {"detail": {k: v for k, v in audit.items() if k not in ("status", "why")}}

    gpus = []
    for g in [d for d in devs if d["class"].startswith("03")]:
        if want and g["bdf"] != want:
            continue
        ident = identify(g, host)
        grp = gpu_group(devs, g)
        gc: dict[str, dict] = {}
        if not grp["group"]:
            gc["iommuGroup"] = check("FAIL", "aucun groupe IOMMU pour la carte")
        elif grp["foreign"]:
            gc["iommuGroup"] = check("FAIL", "le groupe IOMMU contient d'autres périphériques que la carte : "
                                     "attribution isolée impossible (changer d'emplacement PCIe ; ne jamais utiliser le patch ACS override)",
                                     foreign=[brief(d) for d in grp["foreign"]])
        else:
            gc["iommuGroup"] = check("PASS", f"groupe {grp['group']} : uniquement les fonctions de la carte"
                                     + (f" et {len(grp['bridges'])} pont(s) PCIe" if grp["bridges"] else ""))
        if grp["slotOutsideGroup"]:
            gc["slotFunctions"] = check("FAIL", "des fonctions de la carte sont dans un autre groupe IOMMU",
                                        outside=[brief(d) for d in grp["slotOutsideGroup"]])
        odd = [d for d in grp["functions"] if d is not g and not d["class"].startswith(("03",) + GPU_COMPANION_CLASSES)]
        if odd:
            gc["slotFunctions"] = check("FAIL", "fonction inattendue sur l'emplacement de la carte", odd=[brief(d) for d in odd])
        gc.setdefault("slotFunctions", check("PASS", f"{len(grp['functions'])} fonction(s) passées ensemble : "
                                             + ", ".join(d["bdf"] for d in grp["functions"])))
        reset = (g["resetMethod"] or "").split()
        if not reset:
            gc["reset"] = check("WARN", "aucune méthode de réinitialisation exposée : un redémarrage de l'hôte sera nécessaire entre deux locations")
        elif g["vendor"] == "1002" and reset == ["bus"]:
            gc["reset"] = check("WARN", "AMD avec réinitialisation par bus seulement : certaines générations (Polaris, Vega, Navi 1x) gardent un état après reset ; "
                                "essai de cycles obligatoire", methods=reset)
        else:
            gc["reset"] = check("PASS", "réinitialisation : " + ", ".join(reset), methods=reset)
        drv = g["driver"]
        foreign_drivers = sorted({d["driver"] for d in grp["functions"] if d["driver"] and d["driver"] != "vfio-pci"})
        if drv in ("nouveau", "nvidia", "amdgpu", "radeon", "i915", "xe"):
            gc["hostDriver"] = check("FAIL", f"la carte est pilotée par l'hôte ({drv}) : l'hôte peut avoir chargé son firmware ; redémarrer sur le profil VM")
        elif foreign_drivers:
            gc["hostDriver"] = check("WARN", "fonctions encore liées à un pilote de l'hôte, `bind` les reprendra", drivers=foreign_drivers)
        else:
            gc["hostDriver"] = check("PASS", "carte sur vfio-pci ou sans pilote" if drv else "carte sans pilote hôte")
        if g["bootVga"] == "1":
            others = [d for d in devs if d["class"].startswith("03") and d is not g]
            gc["bootVga"] = check("WARN", "carte d'affichage de démarrage : l'hôte n'aura plus d'écran local"
                                  + ("" if others else " (aucun autre GPU : hôte sans écran, accès par le réseau ou la console série)"))
        else:
            gc["bootVga"] = check("PASS", "carte secondaire : l'hôte garde son affichage")
        host_ok = all(checks[k]["status"] != "FAIL" for k in ("cpuVirtualisation", "kvm", "iommu", "interruptRemapping", "vfioModule", "hostGpuFirmware"))
        gpu_ok = all(v["status"] != "FAIL" for v in gc.values())
        gpus.append({
            "bdf": g["bdf"], "vendorId": g["vendor"], "deviceId": g["device"], **ident,
            "iommuGroup": grp["group"], "functions": [brief(d) for d in grp["functions"]],
            "bridges": [brief(d) for d in grp["bridges"]],
            "checks": gc,
            "eligible": host_ok and gpu_ok,
        })
    return {
        "tool": f"gpubnb-vmgpu {VERSION}", "at": now(), "profile": "vm-gpu-vfio", "hostGpuFirmware": "none",
        "host": {k: v for k, v in checks.items()},
        "gpus": gpus,
        "eligible": [g["bdf"] for g in gpus if g["eligible"]],
        "commercialQualification": "NON",
    }


# ------------------------------------------------------------------ bind/release

def require_root(yes: bool) -> None:
    if not yes:
        raise Refused("action qui modifie la machine : relancer avec --yes")
    if os.geteuid() != 0:
        raise Refused("droits root nécessaires")


def plan(host: Host, bdf: str) -> dict:
    if not BDF_RE.match(bdf):
        raise Refused(f"adresse PCI invalide : {bdf}")
    devs = host.pci()
    gpu = next((d for d in devs if d["bdf"] == bdf), None)
    if gpu is None or not gpu["class"].startswith("03"):
        raise Refused(f"{bdf} n'est pas une carte graphique")
    grp = gpu_group(devs, gpu)
    if not grp["group"]:
        raise Refused("IOMMU inactif : aucune attribution possible")
    if grp["foreign"]:
        raise Refused("groupe IOMMU partagé avec d'autres périphériques : " + ", ".join(d["bdf"] for d in grp["foreign"]))
    if grp["slotOutsideGroup"]:
        raise Refused("fonctions de la carte réparties sur plusieurs groupes IOMMU")
    for d in grp["functions"]:
        if d is not gpu and not d["class"].startswith(("03",) + GPU_COMPANION_CLASSES):
            raise Refused(f"fonction {d['bdf']} (classe {d['class']}) refusée : seules les fonctions graphiques, audio et USB-C de la carte sont attribuées")
        if d["class"].startswith(NEVER_BIND_CLASSES[:2]):
            raise Refused(f"{d['bdf']} est un contrôleur de stockage ou réseau : jamais attribué")
    return {"gpu": bdf, "group": grp["group"], "functions": [brief(d) for d in grp["functions"]],
            "devVfio": f"/dev/vfio/{grp['group']}"}


def bind(host: Host, bdf: str, owner: str | None) -> dict:
    pl = plan(host, bdf)
    run(["modprobe", "vfio-pci"], 30)
    sysfs = host.p("sys/bus/pci")
    for f in pl["functions"]:
        dev = sysfs / "devices" / f["bdf"]
        (dev / "driver_override").write_text("vfio-pci")
        if (dev / "driver").is_symlink() and os.path.basename(os.readlink(dev / "driver")) != "vfio-pci":
            (dev / "driver/unbind").write_text(f["bdf"])
        if not (dev / "driver").is_symlink():
            (sysfs / "drivers_probe").write_text(f["bdf"])
    bound = {f["bdf"]: (os.path.basename(os.readlink(sysfs / "devices" / f["bdf"] / "driver"))
                        if (sysfs / "devices" / f["bdf"] / "driver").is_symlink() else None) for f in pl["functions"]}
    pl["bound"] = bound
    pl["ok"] = all(v == "vfio-pci" for v in bound.values())
    node = host.p(pl["devVfio"])
    if pl["ok"] and owner and node.exists():
        try:
            import pwd
            uid = pwd.getpwnam(owner).pw_uid
            os.chown(node, uid, -1)
            os.chmod(node, 0o600)
            pl["owner"] = owner
        except (KeyError, OSError) as e:
            pl["ownerError"] = str(e)
    return pl


def release(host: Host, bdf: str) -> dict:
    """Give the functions back to the kernel's default drivers (maintenance only:
    on a VM host profile the GPU drivers are blacklisted, so they stay unbound)."""
    pl = plan(host, bdf)
    sysfs = host.p("sys/bus/pci")
    for f in pl["functions"]:
        dev = sysfs / "devices" / f["bdf"]
        if (dev / "driver").is_symlink():
            (dev / "driver/unbind").write_text(f["bdf"])
        (dev / "driver_override").write_text("\n")
        (sysfs / "drivers_probe").write_text(f["bdf"])
    pl["released"] = True
    return pl


def reset_device(host: Host, bdf: str) -> dict:
    dev = host.p(f"sys/bus/pci/devices/{bdf}")
    if not (dev / "reset").exists():
        return {"bdf": bdf, "ok": False, "why": "aucun fichier reset : pas de méthode de réinitialisation"}
    try:
        (dev / "reset").write_text("1")
        return {"bdf": bdf, "ok": True}
    except OSError as e:
        return {"bdf": bdf, "ok": False, "why": str(e)}


# ------------------------------------------------------------------------ VMs

def vm_dir(name: str, state: Path = STATE) -> Path:
    if not NAME_RE.match(name):
        raise Refused("nom de VM invalide (a-z, 0-9, tiret, 32 caractères au plus)")
    return state / name


def safe_file(path: str, under: Path | None, what: str, must_exist: bool = True) -> Path:
    """Refuse any block or character device (internal disks, USB disks) and, when
    `under` is given, any path outside it. VM disks are plain files, never disks."""
    p = Path(path)
    if str(p).startswith("/dev/"):
        raise Refused(f"{what} : les périphériques /dev ne sont jamais attribués à une VM (disques de l'hôte protégés)")
    if p.exists():
        st = p.stat()
        import stat as st_mod
        if not st_mod.S_ISREG(st.st_mode):
            raise Refused(f"{what} : {p} n'est pas un fichier ordinaire")
    elif must_exist:
        raise Refused(f"{what} : {p} introuvable")
    if under is not None:
        real = p.resolve()
        if not str(real).startswith(str(under.resolve()) + os.sep):
            raise Refused(f"{what} : {real} hors de {under}")
    return p


def first(paths) -> str | None:
    return next((p for p in paths if os.path.exists(p)), None)


NO_GPU = "none"  # `start --gpu none` : VM sans carte (mode vm-cpu)


def build_argv(cfg: dict, functions: list[str], *, accel: str = "kvm") -> list[str]:
    """QEMU command line of a rental VM. `cfg` comes from vm.json; `functions` are
    the PCI functions of the GPU slot, function 0 first.

    No -runas/-run-with and no -daemonize: under `-sandbox elevateprivileges=deny,
    spawn=deny` QEMU is killed by its own seccomp filter (SIGSYS on setgid, syscall
    106, and on clone, syscall 56) as soon as it tries either. `launch_vm` starts it
    already unprivileged, in its own session, as libvirt does."""
    d = Path(cfg["dir"])
    argv = [cfg.get("qemu", "qemu-system-x86_64"),
            "-name", f"gpubnb-{cfg['name']},process=gpubnb-{cfg['name']}",
            "-machine", f"q35,accel={accel}", "-cpu", "host" if accel == "kvm" else "max",
            "-smp", str(cfg["cpus"]), "-m", str(cfg["memoryMiB"]),
            "-nodefaults", "-no-user-config",
            "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
            "-pidfile", str(d / "qemu.pid"),
            "-qmp", f"unix:{d / 'qmp.sock'},server=on,wait=off",
            "-vnc", f"unix:{d / 'vnc.sock'}",
            "-device", "VGA",
            "-device", "virtio-rng-pci"]
    if cfg.get("firmware") == "uefi":
        argv += ["-drive", f"if=pflash,format=raw,readonly=on,file={cfg['ovmfCode']}",
                 "-drive", f"if=pflash,format=raw,file={d / 'OVMF_VARS.fd'}"]
    if functions:
        argv += ["-device", "pcie-root-port,id=gpubnb-rp0,chassis=1,slot=1"]
    for i, f in enumerate(functions):
        fn = f.rsplit(".", 1)[1]
        opts = f"vfio-pci,host={f},bus=gpubnb-rp0,addr=0.{fn}"
        if i == 0 and len(functions) > 1:
            opts += ",multifunction=on"
        argv += ["-device", opts]  # never romfile=: the VBIOS stays on the card
    argv += ["-drive", f"file={d / 'disk.qcow2'},if=none,id=gpubnb-disk,format=qcow2,discard=unmap",
             "-device", "virtio-blk-pci,drive=gpubnb-disk,bootindex=1"]
    if cfg.get("iso"):
        argv += ["-drive", f"file={cfg['iso']},if=none,id=gpubnb-cd,media=cdrom,readonly=on",
                 "-device", "ide-cd,drive=gpubnb-cd,bus=ide.0,bootindex=0"]
    nic = "user,model=virtio-net-pci"
    if cfg.get("sshPort"):
        nic += f",hostfwd=tcp:127.0.0.1:{int(cfg['sshPort'])}-:22"
    argv += ["-nic", nic, "-serial", f"file:{d / 'serial.log'}", "-display", "none"]
    return argv


MEMLOCK_MARGIN_MIB = 1024


def launch_vm(cfg: dict, argv: list[str], user: str | None, wait: float = 30.0) -> dict:
    """Start QEMU as the unprivileged VM user, detached in its own session.

    As root, the VM directory, disk and UEFI variables are given to `user`, the
    locked-memory limit is raised to the guest RAM plus a margin (VFIO pins every
    guest page for DMA), and QEMU is executed with that user's uid/gid and the kvm
    group only. Returns once QEMU wrote its pid file and opened its QMP socket."""
    import resource

    d = Path(cfg["dir"])
    for stale in ("qemu.pid", "qmp.sock", "vnc.sock"):
        try:
            (d / stale).unlink()
        except FileNotFoundError:
            pass
    kw: dict = {}
    if os.geteuid() == 0:
        if not user:
            raise Refused("utilisateur de VM manquant : QEMU ne tourne jamais en root")
        import grp
        import pwd
        try:
            pw = pwd.getpwnam(user)
        except KeyError:
            raise Refused(f"utilisateur {user} introuvable") from None
        for path in [d] + [d / n for n in ("disk.qcow2", "OVMF_VARS.fd") if (d / n).exists()]:
            if path.is_symlink():
                raise Refused(f"lien symbolique refusé : {path}")
            os.chown(path, pw.pw_uid, pw.pw_gid)
        os.chmod(d, 0o700)
        try:
            groups = [grp.getgrnam("kvm").gr_gid]
        except KeyError:
            groups = []
        memlock = (int(cfg["memoryMiB"]) + MEMLOCK_MARGIN_MIB) * 1024 * 1024
        soft, hard = resource.getrlimit(resource.RLIMIT_MEMLOCK)
        try:
            if hard != resource.RLIM_INFINITY and hard < memlock:
                hard = memlock
            if soft != resource.RLIM_INFINITY and soft < memlock:
                soft = memlock
            resource.setrlimit(resource.RLIMIT_MEMLOCK, (soft, hard))
        except (ValueError, OSError) as e:
            # Without CAP_SYS_RESOURCE the limit stays; with a card attached QEMU
            # then stops on its first DMA mapping and its log says so below.
            memlock_error = str(e)
        else:
            memlock_error = None
        kw = {"user": pw.pw_uid, "group": pw.pw_gid, "extra_groups": groups}
    log = open(d / "qemu.log", "ab")
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True,
                                start_new_session=True, umask=0o077, **kw)
    finally:
        log.close()
    deadline = time.time() + wait
    while time.time() < deadline:
        if proc.poll() is not None:
            tail = read(d / "qemu.log")[-600:]
            raise Refused(f"QEMU s'est arrêté au démarrage (code {proc.returncode}) : {tail.strip()}")
        if vm_pid(d) == proc.pid and (d / "qmp.sock").exists():
            res = {"pid": proc.pid, "user": user if kw else None}
            if kw and memlock_error:
                res["memlockError"] = memlock_error
            return res
        time.sleep(0.2)
    raise Refused("QEMU n'a pas écrit son fichier pid à temps")


def create_vm(name: str, *, disk_gib: int, memory_mib: int, cpus: int, iso: str | None, ssh_port: int | None,
              firmware: str, state: Path = STATE) -> dict:
    d = vm_dir(name, state)
    if d.exists():
        raise Refused(f"la VM {name} existe déjà")
    if iso:
        safe_file(iso, None, "image d'installation")
    if not 8 <= disk_gib <= 4096:
        raise Refused("taille de disque entre 8 et 4096 Gio")
    d.mkdir(parents=True, mode=0o700)
    cfg = {"name": name, "dir": str(d), "diskGiB": disk_gib, "memoryMiB": memory_mib, "cpus": cpus,
           "iso": iso, "sshPort": ssh_port, "firmware": firmware, "created": now()}
    if firmware == "uefi":
        code, vars_ = first(OVMF_CODE), first(OVMF_VARS)
        if not code or not vars_:
            raise Refused("OVMF introuvable : installer le paquet ovmf (Debian main, BSD-2-Clause-Patent)")
        shutil.copyfile(vars_, d / "OVMF_VARS.fd")
        cfg["ovmfCode"] = code
    r = run(["qemu-img", "create", "-q", "-f", "qcow2", str(d / "disk.qcow2"), f"{disk_gib}G"], 60)
    if r["rc"] != 0:
        raise Refused("qemu-img : " + r["stderr"].strip())
    (d / "vm.json").write_text(json.dumps(cfg, indent=1))
    return cfg


def load_vm(name: str, state: Path = STATE) -> dict:
    d = vm_dir(name, state)
    try:
        cfg = json.loads((d / "vm.json").read_text())
    except (OSError, json.JSONDecodeError):
        raise Refused(f"VM {name} introuvable")
    safe_file(str(d / "disk.qcow2"), state, "disque de VM")
    return cfg


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    # A killed QEMU whose parent has not reaped it yet is a zombie: it holds no
    # device and no memory any more, so it counts as stopped.
    stat = read(f"/proc/{pid}/stat")
    return not (stat and stat.rpartition(")")[2].split()[:1] == ["Z"])


def vm_pid(d: Path) -> int | None:
    """Pid of the VM's QEMU. The pid file is written by QEMU itself (unprivileged), so
    it is believed only for a live process named after this VM and owned by the
    owner of the VM directory: never a way to make root signal another process."""
    try:
        pid = int(read(d / "qemu.pid"))
    except ValueError:
        return None
    if pid <= 1:
        return None
    cmd = read(f"/proc/{pid}/cmdline").replace("\0", " ")
    try:
        same_owner = os.stat(f"/proc/{pid}").st_uid == d.stat().st_uid
    except OSError:
        return None
    return pid if pid_alive(pid) and f"process=gpubnb-{d.name}" in cmd and same_owner else None


def qmp(sock: Path, command: str, timeout: float = 5.0) -> dict | None:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(sock))
            f = s.makefile("rw")
            json.loads(f.readline())
            f.write(json.dumps({"execute": "qmp_capabilities"}) + "\n"); f.flush()
            json.loads(f.readline())
            f.write(json.dumps({"execute": command}) + "\n"); f.flush()
            while True:
                msg = json.loads(f.readline())
                if "return" in msg or "error" in msg:
                    return msg
    except (OSError, ValueError):
        return None


def stop_vm(d: Path, grace: int = 60) -> dict:
    pid = vm_pid(d)
    if not pid:
        return {"stopped": True, "wasRunning": False}
    qmp(d / "qmp.sock", "system_powerdown")
    for _ in range(grace):
        if not pid_alive(pid):
            return {"stopped": True, "wasRunning": True, "how": "arrêt ACPI"}
        time.sleep(1)
    os.kill(pid, signal.SIGKILL)
    time.sleep(1)
    return {"stopped": not pid_alive(pid), "wasRunning": True, "how": "SIGKILL après délai"}


def recover(host: Host, state: Path = STATE) -> dict:
    """After a crash or a power cut: stop every stale VM, check that each eligible
    GPU is still on vfio-pci (never on a host driver), reset it."""
    out = {"at": now(), "vms": [], "gpus": []}
    if state.is_dir():
        for d in sorted(state.iterdir()):
            if (d / "vm.json").exists():
                pid = vm_pid(d)
                entry = {"name": d.name, "running": bool(pid)}
                if pid and not (d / "rental.active").exists():
                    entry["stop"] = stop_vm(d, grace=30)
                for stale in ("qmp.sock", "vnc.sock"):
                    if not vm_pid(d):
                        try:
                            (d / stale).unlink()
                        except OSError:
                            pass
                out["vms"].append(entry)
    for g in [d for d in host.pci() if d["class"].startswith("03")]:
        grp = gpu_group(host.pci(), g)
        drivers = {f["bdf"]: f["driver"] for f in grp["functions"]}
        info = {"bdf": g["bdf"], "drivers": drivers}
        if any(v in ("nouveau", "nvidia", "amdgpu", "radeon") for v in drivers.values()):
            info["status"] = "FAIL"
            info["why"] = "carte reprise par un pilote de l'hôte : redémarrer sur le profil VM"
        elif all(v == "vfio-pci" for v in drivers.values()) and drivers:
            busy = any(vm_pid(d) for d in state.iterdir()) if state.is_dir() else False
            info["reset"] = None if busy else reset_device(host, g["bdf"])
            info["status"] = "PASS"
        else:
            info["status"] = "INFO"
        out["gpus"].append(info)
    return out


# ------------------------------------------------------------------- guest side

def guest_probe(host: Host | None = None) -> dict:
    """Inside the test VM. Lists the display devices the guest sees and, for an
    NVIDIA card, reads PMC_BOOT_0 (BAR0 offset 0) through sysfs: the chip itself
    says what it is, with no driver and no firmware."""
    host = host or Host()
    out = {"at": now(), "kernel": host.kernel_release(), "gpus": []}
    for d in [x for x in host.pci() if x["class"].startswith("03")]:
        g = {"bdf": d["bdf"], "vendorId": d["vendor"], "deviceId": d["device"], "class": d["class"],
             "driver": d["driver"], **identify(d, host)}
        if d["vendor"] == "10de":
            res0 = host.p(f"sys/bus/pci/devices/{d['bdf']}/resource0")
            try:
                enable = host.p(f"sys/bus/pci/devices/{d['bdf']}/enable")
                if read(enable) == "0":
                    enable.write_text("1")
                with open(res0, "rb") as f:
                    mm = mmap.mmap(f.fileno(), 4096, mmap.MAP_SHARED, mmap.PROT_READ)
                    boot0 = struct.unpack_from("<I", mm, 0)[0]
                    mm.close()
                g["boot0"] = f"{boot0:08x}"
                g["chipFromBoot0"] = chip_from_boot0(boot0)
            except (OSError, ValueError) as e:
                g["boot0Error"] = str(e)
        rom = host.p(f"sys/bus/pci/devices/{d['bdf']}/rom")
        g["romExposed"] = rom.exists()
        out["gpus"].append(g)
    out["gpuFirmwareFiles"] = gpu_firmware_files(host)
    return out


# ---------------------------------------------------------------------- bench

def qmp_pci_ids(reply: dict | None) -> list[str]:
    """vendor:device of every device QEMU emulates or passes, bridges included."""
    out: list[str] = []

    def walk(devices):
        for d in devices:
            i = d.get("id", {})
            out.append(f"{i.get('vendor', 0):04x}:{i.get('device', 0):04x}")
            walk((d.get("pci_bridge") or {}).get("devices", []))

    for bus in (reply or {}).get("return", []):
        walk(bus.get("devices", []))
    return out


def kernel_pci_lines(serial: str) -> list[dict]:
    return [{"bdf": m.group(1), "vendorId": m.group(2), "deviceId": m.group(3), "class": m.group(4)}
            for m in PCI_ENUM_RE.finditer(serial)]


def guest_result(serial: str) -> dict | None:
    for line in serial.splitlines()[::-1]:
        i = line.find(GUEST_MARK)
        if i >= 0:
            try:
                return json.loads(line[i + len(GUEST_MARK):])
            except json.JSONDecodeError:
                return None
    return None


def live_medium() -> str | None:
    """Block device holding the live system (the USB key or CD), read-only. It is
    the only block device ever given to a test VM, and only read-only."""
    for line in read("/proc/mounts").splitlines():
        parts = line.split()
        if len(parts) > 2 and parts[1] == "/run/live/medium" and parts[0].startswith("/dev/"):
            return parts[0]
    return None


class Bench:
    """Automated physical bench, run from the live key: preflight, firmware audit,
    bind, guest boot cycles (kernel then full), crash recovery, report on USB."""

    def __init__(self, args):
        self.args = args
        self.host = Host()
        self.dir = Path(args.out or f"/run/gpubnb-vmgpu/report-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.report: dict = {"tool": f"gpubnb-vmgpu {VERSION}", "started": now(), "steps": {}, "errors": []}

    def say(self, msg: str) -> None:
        print(msg, flush=True)

    def guest_argv(self, functions: list[str], level: str, accel: str, serial: Path, qmp_sock: Path) -> list[str]:
        medium = live_medium()
        kernel = first(["/run/live/medium/live/vmlinuz", "/boot/vmlinuz"])
        initrd = first(["/run/live/medium/live/initrd.img", "/boot/initrd.img"])
        if not kernel or not initrd:
            raise Refused("noyau du système live introuvable")
        append = "console=ttyS0,115200n8 loglevel=7 panic=-1 modprobe.blacklist=nouveau"
        if level == "kernel":
            append += " rdinit=/gpubnb-no-init"
        else:
            append += " boot=live components gpubnb.vmguest=1"
        argv = ["qemu-system-x86_64", "-machine", f"q35,accel={accel}", "-cpu", "host" if accel == "kvm" else "max",
                "-m", "2048" if level == "full" else "512", "-smp", "2", "-nodefaults", "-no-user-config", "-no-reboot",
                "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
                "-display", "none", "-vga", "none", "-serial", f"file:{serial}",
                "-serial", f"file:{probe_log(serial)}",
                "-qmp", f"unix:{qmp_sock},server=on,wait=off",
                "-kernel", kernel, "-initrd", initrd, "-append", append,
                "-device", "pcie-root-port,id=gpubnb-rp0,chassis=1,slot=1"]
        for i, f in enumerate(functions):
            opts = f"vfio-pci,host={f},bus=gpubnb-rp0,addr=0.{f.rsplit('.', 1)[1]}"
            if i == 0 and len(functions) > 1:
                opts += ",multifunction=on"
            argv += ["-device", opts]
        if level == "full":
            if not medium:
                raise Refused("support live introuvable")
            argv += ["-drive", f"file={medium},if=none,id=live,media=cdrom,readonly=on,format=raw",
                     "-device", "ide-cd,drive=live,bus=ide.0"]
        return argv

    def guest_cycle(self, functions: list[str], expect: dict, level: str, accel: str, tag: str,
                    timeout: int, crash: bool = False) -> dict:
        serial = self.dir / f"guest-{tag}.serial.log"
        qmp_sock = Path(f"/run/gpubnb-vmgpu/{tag}.qmp")
        qmp_sock.parent.mkdir(parents=True, exist_ok=True)
        argv = self.guest_argv(functions, level, accel, serial, qmp_sock)
        res: dict = {"level": level, "accel": accel, "argv": argv}
        start = time.time()
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        seen_pci = None
        try:
            while time.time() - start < timeout and proc.poll() is None:
                text = read(serial)
                lines = kernel_pci_lines(text)
                match = [l for l in lines if l["vendorId"] == expect["vendorId"] and l["deviceId"] == expect["deviceId"]]
                if match and not seen_pci:
                    seen_pci = round(time.time() - start, 1)
                    res["qmpQueryPci"] = qmp_pci_ids(qmp(qmp_sock, "query-pci"))
                    if crash:
                        proc.kill()
                        res["crashInjected"] = "SIGKILL de QEMU pendant que la VM tient la carte"
                        break
                if level == "full" and (guest_result(read(probe_log(serial))) or guest_result(text)):
                    break
                time.sleep(1)
        finally:
            if proc.poll() is None:
                if level == "full" and not crash:
                    qmp(qmp_sock, "system_powerdown")
                    try:
                        proc.wait(30)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                else:
                    proc.kill()
            _, err = proc.communicate(timeout=30)
        text = read(serial)
        res["seconds"] = round(time.time() - start, 1)
        res["qemuRc"] = proc.returncode
        res["qemuStderr"] = err[-2000:]
        res["guestSawGpuAfter"] = seen_pci
        res["guestPci"] = [l for l in kernel_pci_lines(text) if l["class"].startswith("03") or l["vendorId"] == expect["vendorId"]]
        if level == "full":
            res["guest"] = guest_result(read(probe_log(serial))) or guest_result(text)
        ok = bool(seen_pci) and "vfio" not in err.lower().replace("vfio-pci,host", "")
        if level == "full" and not crash:
            g = res.get("guest") or {}
            seen = [x for x in g.get("gpus", []) if x["vendorId"] == expect["vendorId"] and x["deviceId"] == expect["deviceId"]]
            ok = ok and bool(seen)
            if seen and expect["vendorId"] == "10de":
                res["chipFromBoot0"] = seen[0].get("chipFromBoot0")
        res["status"] = "PASS" if ok else "FAIL"
        return res

    def run(self) -> int:
        a = self.args
        rep = self.report
        self.say("== GPUbnb · banc VM GPU (KVM/QEMU + VFIO), hôte sans firmware GPU ==")
        pf = preflight(self.host, a.gpu)
        rep["steps"]["preflight"] = pf
        (self.dir / "preflight.json").write_text(json.dumps(pf, indent=1, ensure_ascii=False))
        for g in pf["gpus"]:
            self.say(f"GPU {g['bdf']} {g['vendor']} {g.get('model') or g['deviceId']} chip={g.get('chip')} éligible={g['eligible']}")
            for k, v in g["checks"].items():
                self.say(f"  {k}: {v['status']} · {v['why']}")
        for k, v in pf["host"].items():
            self.say(f"hôte {k}: {v['status']} · {v['why']}")
        accel = "kvm" if os.access("/dev/kvm", os.W_OK) else "tcg"
        if accel == "tcg" and not a.allow_tcg:
            rep["errors"].append("KVM indisponible")
        target = next((g for g in pf["gpus"] if g["eligible"] and (not a.gpu or g["bdf"] == a.gpu)), None)
        if target is None and a.ci:
            target = next((g for g in pf["gpus"] if all(v["status"] != "FAIL" for v in g["checks"].values())), None)
        if target is None:
            rep["errors"].append("aucune carte éligible : voir preflight")
            return self.finish(2)
        rep["target"] = {k: target[k] for k in ("bdf", "vendor", "vendorId", "deviceId", "model", "chip", "family")}
        try:
            b = bind(self.host, target["bdf"], None)
        except (Refused, OSError) as e:
            rep["errors"].append(f"liaison vfio-pci : {e}")
            return self.finish(3)
        rep["steps"]["bind"] = b
        self.say(f"liaison vfio-pci : {b['bound']}")
        if not b["ok"]:
            rep["errors"].append("vfio-pci n'a pas pris toutes les fonctions")
            return self.finish(3)
        functions = [f["bdf"] for f in b["functions"]]
        expect = {"vendorId": target["vendorId"], "deviceId": target["deviceId"]}
        cycles = []
        for i in range(a.cycles):
            r = self.guest_cycle(functions, expect, "kernel", accel, f"k{i + 1}", a.kernel_timeout)
            cycles.append(r)
            self.say(f"cycle noyau {i + 1}: {r['status']} (carte vue par la VM après {r['guestSawGpuAfter']} s)")
            rep["steps"].setdefault("resets", []).append(reset_device(self.host, target["bdf"]))
        crash = self.guest_cycle(functions, expect, "kernel", accel, "crash", a.kernel_timeout, crash=True)
        self.say(f"panne simulée : {crash['status']} ({crash.get('crashInjected')})")
        rec = recover(self.host, Path("/run/gpubnb-vmgpu/state"))
        self.say(f"récupération : {[(g['bdf'], g['status']) for g in rec['gpus']]}")
        after = self.guest_cycle(functions, expect, "kernel", accel, "after-crash", a.kernel_timeout)
        self.say(f"VM après panne : {after['status']}")
        full = None
        if a.full:
            full = self.guest_cycle(functions, expect, "full", accel, "full", a.full_timeout)
            g = full.get("guest") or {}
            self.say(f"système complet dans la VM : {full['status']} puce lue sur la carte : {full.get('chipFromBoot0')}")
            if g:
                self.say(f"  firmware GPU dans la VM de test : {g.get('gpuFirmwareFiles') or 'aucun'}")
        rep["steps"].update({"kernelCycles": cycles, "crash": crash, "recover": rec, "afterCrash": after, "full": full})
        rep["steps"]["firmwareAuditAfter"] = firmware_audit(self.host)
        checks = {
            "preflight": "PASS" if target["eligible"] else "FAIL",
            "hostGpuFirmwareNone": rep["steps"]["firmwareAuditAfter"]["status"],
            "kernelCycles": "PASS" if cycles and all(c["status"] == "PASS" for c in cycles) else "FAIL",
            "crashRecovery": "PASS" if crash["guestSawGpuAfter"] and after["status"] == "PASS"
                             and all(g["status"] != "FAIL" for g in rec["gpus"]) else "FAIL",
        }
        if full is not None:
            checks["fullGuest"] = full["status"]
        rep["checks"] = checks
        return self.finish(0 if all(v == "PASS" for v in checks.values()) or (a.ci and checks["kernelCycles"] == "PASS"
                                                                             and checks["crashRecovery"] == "PASS"
                                                                             and checks["hostGpuFirmwareNone"] == "PASS") else 1)

    def finish(self, code: int) -> int:
        rep = self.report
        rep["finished"] = now()
        rep["exitCode"] = code
        rep["decision"] = {"technical": "PASS" if code == 0 else "ÉCHEC", "commercialQualification": "NON",
                           "note": "Résultat technique seulement. La décision commerciale reste NO-GO (docs/compliance/FINAL_GO_NO_GO.md)."}
        (self.dir / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
        (self.dir / "RAPPORT.md").write_text(render_markdown(rep))
        sums = [f"{sha256_file(p)}  {p.name}" for p in sorted(self.dir.iterdir()) if p.is_file() and p.name != "SHA256SUMS"]
        (self.dir / "SHA256SUMS").write_text("\n".join(sums) + "\n")
        if not self.args.no_usb:
            rep_usb = save_to_usb(self.dir)
            self.say(f"rapport sur clé USB : {rep_usb}")
        self.say(f"GPUBNB_VMGPU_DONE rc={code}")
        return code


def render_markdown(rep: dict) -> str:
    t = rep.get("target") or {}
    lines = ["# Rapport du banc VM GPU GPUbnb", "",
             f"- Outil : {rep['tool']}", f"- Début : {rep['started']} · fin : {rep.get('finished')}",
             f"- Carte : {t.get('vendor')} {t.get('model')} ({t.get('vendorId')}:{t.get('deviceId')}, puce {t.get('chip')}) à {t.get('bdf')}",
             f"- Résultat technique : **{rep['decision']['technical']}** · qualification commerciale : **NON**", ""]
    for k, v in (rep.get("checks") or {}).items():
        lines.append(f"- {k} : {v}")
    full = (rep.get("steps") or {}).get("full") or {}
    if full.get("chipFromBoot0"):
        lines.append(f"- Puce lue sur la carte par la VM (PMC_BOOT_0) : {full['chipFromBoot0']}")
    if rep["errors"]:
        lines += ["", "## Erreurs", ""] + [f"- {e}" for e in rep["errors"]]
    lines += ["", rep["decision"]["note"], ""]
    return "\n".join(lines)


def usb_targets(lsblk: dict) -> list[dict]:
    """vfat/exFAT partitions on a USB disk only. Internal disks are never candidates."""
    nodes: list[tuple[dict, dict | None]] = []

    def walk(items, disk):
        for n in items:
            d = n if n.get("type") == "disk" else disk
            nodes.append((n, d))
            walk(n.get("children") or [], d)

    walk(lsblk.get("blockdevices", []), None)
    out = []
    for n, disk in nodes:
        if disk is None or (disk.get("tran") or "").lower() != "usb":
            continue
        if (n.get("fstype") or "").lower() not in ("vfat", "exfat"):
            continue
        label = (n.get("label") or "").upper()
        out.append({"path": n.get("path"), "label": label, "mountpoints": [m for m in (n.get("mountpoints") or []) if m],
                    "preferred": label in USB_LABELS})
    out.sort(key=lambda t: (not t["preferred"], t["path"] or ""))
    return out


def save_to_usb(report_dir: Path) -> dict:
    r = run(["lsblk", "-J", "-o", "NAME,PATH,TYPE,TRAN,FSTYPE,LABEL,MOUNTPOINTS"], 30)
    try:
        targets = usb_targets(json.loads(r["stdout"] or "{}"))
    except json.JSONDecodeError:
        targets = []
    if not targets:
        return {"saved": False, "reason": "aucune partition vfat/exFAT sur un disque USB"}
    t = targets[0]
    mnt = Path(t["mountpoints"][0]) if t["mountpoints"] else Path("/run/gpubnb-usb")
    mounted = False
    if not t["mountpoints"]:
        mnt.mkdir(parents=True, exist_ok=True)
        if run(["mount", "-o", "rw,noatime", t["path"], str(mnt)], 30)["rc"] != 0:
            return {"saved": False, "reason": "montage refusé", "target": t}
        mounted = True
    else:
        run(["mount", "-o", "remount,rw", str(mnt)], 30)
    dest = mnt / "GPUbnb-rapports" / ("vm-" + report_dir.name)
    try:
        shutil.copytree(report_dir, dest, dirs_exist_ok=True)
        os.sync()
        return {"saved": (dest / "SHA256SUMS").exists(), "target": t["path"], "directory": str(dest.relative_to(mnt))}
    except OSError as e:
        return {"saved": False, "reason": str(e)}
    finally:
        if mounted:
            run(["umount", str(mnt)], 60)


# ------------------------------------------------------------------------ CLI

def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="gpubnb-vmgpu", description="GPUbnb : location de VM avec GPU dédié (KVM/QEMU + VFIO)")
    ap.add_argument("--root", default="/", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preflight"); p.add_argument("--gpu"); p.add_argument("--json")
    sub.add_parser("firmware-audit")
    p = sub.add_parser("plan"); p.add_argument("--gpu", required=True)
    p = sub.add_parser("bind"); p.add_argument("--gpu", required=True); p.add_argument("--owner", default=VM_USER); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("release"); p.add_argument("--gpu", required=True); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("create"); p.add_argument("--name", required=True); p.add_argument("--disk-gib", type=int, default=64)
    p.add_argument("--memory-mib", type=int, default=8192); p.add_argument("--cpus", type=int, default=4)
    p.add_argument("--iso"); p.add_argument("--ssh-port", type=int); p.add_argument("--firmware", choices=("uefi", "bios"), default="uefi")
    p.add_argument("--yes", action="store_true")
    for name in ("argv", "start"):
        p = sub.add_parser(name); p.add_argument("--name", required=True)
        p.add_argument("--gpu", required=True, help="adresse PCI de la carte, ou « none » pour une VM sans carte (vm-cpu)")
        p.add_argument("--yes", action="store_true"); p.add_argument("--foreground", action="store_true")
    p = sub.add_parser("stop"); p.add_argument("--name", required=True); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("wipe"); p.add_argument("--name", required=True); p.add_argument("--gpu"); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("recover"); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("guest-probe")
    p = sub.add_parser("bench"); p.add_argument("--gpu"); p.add_argument("--yes", action="store_true")
    p.add_argument("--cycles", type=int, default=3); p.add_argument("--full", action="store_true")
    p.add_argument("--kernel-timeout", type=int, default=180); p.add_argument("--full-timeout", type=int, default=600)
    p.add_argument("--allow-tcg", action="store_true"); p.add_argument("--ci", action="store_true")
    p.add_argument("--no-usb", action="store_true"); p.add_argument("--out"); p.add_argument("--quiet", action="store_true")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = parse_args(argv)
    host = Host(a.root)
    try:
        if a.cmd == "preflight":
            r = preflight(host, a.gpu)
            text = json.dumps(r, indent=1, ensure_ascii=False)
            if a.json:
                Path(a.json).write_text(text)
            print(text)
            return 0 if r["eligible"] else 1
        if a.cmd == "firmware-audit":
            r = firmware_audit(host)
            print(json.dumps(r, indent=1, ensure_ascii=False))
            return 0 if r["status"] == "PASS" else 1
        if a.cmd == "plan":
            print(json.dumps(plan(host, a.gpu), indent=1)); return 0
        if a.cmd == "bind":
            require_root(a.yes); r = bind(host, a.gpu, a.owner); print(json.dumps(r, indent=1)); return 0 if r["ok"] else 1
        if a.cmd == "release":
            require_root(a.yes); print(json.dumps(release(host, a.gpu), indent=1)); return 0
        if a.cmd == "create":
            require_root(a.yes)
            r = create_vm(a.name, disk_gib=a.disk_gib, memory_mib=a.memory_mib, cpus=a.cpus, iso=a.iso,
                          ssh_port=a.ssh_port, firmware=a.firmware)
            print(json.dumps(r, indent=1)); return 0
        if a.cmd in ("argv", "start"):
            cfg = load_vm(a.name)
            if a.gpu == NO_GPU:
                # Mode vm-cpu : VM sans carte, pour les machines sans IOMMU ou dont la
                # carte n'est pas isolable. Seule la virtualisation CPU est exigée.
                if not host.p("dev/kvm").exists():
                    raise Refused("/dev/kvm absent : activer VT-x ou AMD SVM dans le BIOS/UEFI")
                argv = build_argv(cfg, [])
            else:
                pl = plan(host, a.gpu)
                if any(f["driver"] != "vfio-pci" for f in pl["functions"]):
                    raise Refused("la carte n'est pas liée à vfio-pci : lancer `bind` d'abord")
                argv = build_argv(cfg, [f["bdf"] for f in pl["functions"]])
            if a.cmd == "argv":
                print(json.dumps(argv, indent=1)); return 0
            require_root(a.yes)
            d = Path(cfg["dir"])
            if vm_pid(d):
                raise Refused("VM déjà démarrée")
            started = launch_vm(cfg, argv, VM_USER)
            print(json.dumps({"name": a.name, "started": True, **started}, indent=1))
            if a.foreground:
                while vm_pid(d):
                    time.sleep(1)
            return 0
        if a.cmd == "stop":
            require_root(a.yes); print(json.dumps(stop_vm(vm_dir(a.name)), indent=1)); return 0
        if a.cmd == "wipe":
            require_root(a.yes)
            d = vm_dir(a.name)
            res = {"stop": stop_vm(d)}
            if d.is_dir():
                # The directory belongs to the unprivileged QEMU user, who may have
                # left links in it: rmtree removes links without following them
                # (fd-based on Linux); a link in place of the directory is refused.
                if d.is_symlink() or not shutil.rmtree.avoids_symlink_attacks:
                    raise Refused("lien symbolique à la place du dossier de la VM : effacement refusé")
                shutil.rmtree(d)
            res["deleted"] = not d.exists()
            if a.gpu:
                res["reset"] = reset_device(host, a.gpu)
            print(json.dumps(res, indent=1)); return 0 if res["deleted"] else 1
        if a.cmd == "recover":
            require_root(a.yes); r = recover(host); print(json.dumps(r, indent=1, ensure_ascii=False))
            return 0 if all(g["status"] != "FAIL" for g in r["gpus"]) else 1
        if a.cmd == "guest-probe":
            r = guest_probe(host)
            print(GUEST_MARK + json.dumps(r, ensure_ascii=False), flush=True)
            return 0
        if a.cmd == "bench":
            require_root(a.yes)
            return Bench(a).run()
    except Refused as e:
        print(f"refusé : {e}", file=sys.stderr)
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())
