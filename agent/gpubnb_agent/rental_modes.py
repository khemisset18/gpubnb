"""Which rental modes a host can offer, for every machine and every graphics card.

Renting the whole card in a VM (``vm-gpu``: KVM + VFIO, see gpubnb-os/vm-gpu) needs an
IOMMU, an isolable PCI group and a card the host can give away. Many machines fail
one of those: laptops with hybrid graphics, older boards without VT-d/AMD-Vi, an
integrated GPU that drives the only screen. This module says, from read-only facts,
which of the following modes each machine and each card can still use:

``vm-gpu``
    Whole card in a KVM virtual machine through VFIO. The host loads no GPU driver
    nor firmware; the renter installs its own (business model 2, ``remote-machine``).
``vm-cpu``
    A KVM virtual machine without a GPU (same tool, ``gpubnb-vmgpu start --gpu none``).
    Needs only VT-x/AMD-V: no IOMMU, no isolable group. Strong isolation.
``container-gpu``
    One card's DRM render node (``/dev/dri/renderD*``, never the display node nor
    ``/dev/kfd``) in a hardened container, with the open Mesa stack (RADV, ANV, NVK,
    Rusticl, IREE/CubeCL over Vulkan). The host runs the open driver and its firmware:
    business model 3, ``compute-sale``. One renter per card at a time.
``container-cpu``
    A hardened container without any device (PoCL, IREE CPU). Any Linux host with a
    container engine, even without hardware virtualisation.
``vm-gpu-venus``
    Vulkan inside a VM through virtio-gpu Venus (QEMU >= 9.2 + virglrenderer, MIT).
    Recorded so the class is not forgotten; never offered until tested on hardware.

Licence status per vendor and generation is copied from
compliance/marketplace/admission-matrix.json (``LEGAL_MATRIX`` below; a test keeps
both equal). CANDIDATE is not a qualification: a paid booking still needs a
combination in the server admission registry, which stays empty while the global
decision is NO-GO (docs/compliance/FINAL_GO_NO_GO.md). This module never admits
anything; it tells the owner what their hardware can become.
"""
from __future__ import annotations

import os
import platform
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .nvidia_chips import CHIP_FAMILIES, DEVICE_CHIPS

SCHEMA_VERSION = 1

# Open kernel drivers with a Mesa userspace (Vulkan and/or OpenCL through Rusticl).
OPEN_GPU_DRIVERS = frozenset({"amdgpu", "radeon", "i915", "xe", "nouveau"})
# Drivers whose userspace or firmware licence forbids rental (FINAL_GO_NO_GO.md §5).
CLOSED_GPU_DRIVERS = frozenset({"nvidia", "nvidia_drm", "nvidia-drm", "fglrx"})
VENDORS = {"10de": "NVIDIA", "1002": "AMD", "8086": "Intel"}

# RAM kept for the host, and minimum share a renter gets (MiB). Same host reserve as
# `gpubnb-vmgpu preflight` (min_host_mib=2048).
HOST_RESERVE_MIB = 2048
MIN_RENTER_MIB = 2048

# Business model of each mode (MARKETPLACE_LEGAL_VIABILITY.md).
MODE_MODEL = {
    "vm-gpu": "remote-machine",
    "vm-cpu": "remote-machine",
    "container-gpu": "compute-sale",
    "container-cpu": "compute-sale",
    "vm-gpu-venus": "compute-sale",
}
ISOLATION = {
    "vm-gpu": "vm-iommu",
    "vm-cpu": "vm",
    "container-gpu": "container-shared-kernel-gpu-driver",
    "container-cpu": "container-shared-kernel",
    "vm-gpu-venus": "vm-shared-gpu-driver",
}

# compliance/marketplace/admission-matrix.json, status by (stack, model).
LEGAL_MATRIX: dict[str, dict[str, str]] = {
    "nvidia-kepler-gm107-gm108/nouveau-nvk-nofw": {
        "physical-hardware": "CANDIDATE", "remote-machine": "CANDIDATE",
        "compute-sale": "CANDIDATE", "task-execution": "CANDIDATE"},
    "nvidia-maxwell2-to-blackwell/nouveau-nvk-licence.nvidia": {
        "physical-hardware": "CANDIDATE", "remote-machine": "CANDIDATE",
        "compute-sale": "UNCERTAIN", "task-execution": "UNCERTAIN"},
    "nvidia-geforce-titan/proprietary-driver": {
        "physical-hardware": "DENIED", "remote-machine": "DENIED",
        "compute-sale": "DENIED", "task-execution": "DENIED"},
    "amd-gcn-to-rdna4-cdna/amdgpu-mesa": {
        "physical-hardware": "CANDIDATE", "remote-machine": "CANDIDATE",
        "compute-sale": "CANDIDATE", "task-execution": "CANDIDATE"},
    "intel-gen9-gen12-no-guc/i915-mesa": {
        "physical-hardware": "CANDIDATE", "remote-machine": "CANDIDATE",
        "compute-sale": "CANDIDATE", "task-execution": "CANDIDATE"},
    "intel-arc-adl-p-plus/i915-xe-mesa-guc": {
        "physical-hardware": "CANDIDATE", "remote-machine": "CANDIDATE",
        "compute-sale": "CANDIDATE", "task-execution": "CANDIDATE"},
    "cpu-x86-64-arm64/linux-kvm-qemu-pocl": {
        "physical-hardware": "CANDIDATE", "remote-machine": "CANDIDATE",
        "compute-sale": "CANDIDATE", "task-execution": "CANDIDATE"},
}
CPU_STACK = "cpu-x86-64-arm64/linux-kvm-qemu-pocl"

# Mode statuses.
READY = "READY"                   # every technical prerequisite is met on this host
NEEDS_ACTION = "NEEDS_ACTION"     # the owner can fix it (BIOS setting, package, driver)
UNAVAILABLE = "UNAVAILABLE"       # this hardware cannot do it
REFUSED = "REFUSED"               # the licences forbid it (matrix UNCERTAIN or DENIED)
EXPERIMENTAL = "EXPERIMENTAL"     # designed, never offered until tested on hardware


@dataclass(frozen=True)
class GpuFacts:
    bdf: str
    vendor_id: str
    device_id: str
    driver: str | None = None
    boot_vga: bool = False
    iommu_group: str | None = None
    # Other PCI functions of the IOMMU group: (bdf, class) pairs.
    group_peers: tuple[tuple[str, str], ...] = ()
    render_node: str | None = None


@dataclass(frozen=True)
class HostFacts:
    os: str                              # "linux", "windows", "darwin"
    arch: str                            # "x86_64", "aarch64", ...
    cpu_count: int
    memory_mib: int | None
    cpu_virtualisation: bool             # vmx/svm flag, or ARM virtualisation
    kvm_device: bool                     # /dev/kvm
    iommu_groups: int                    # entries of /sys/kernel/iommu_groups
    uefi: bool
    battery: bool
    container_engine: str | None         # "docker", "podman" or None
    gpus: tuple[GpuFacts, ...] = ()


@dataclass
class ModeVerdict:
    mode: str
    status: str
    model: str
    isolation: str
    legal: dict[str, Any]
    reasons: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- facts

def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def _hex(value: str | None) -> str:
    return (value or "").lower().removeprefix("0x")


def _gpu_facts(root: Path, bdf: str) -> GpuFacts:
    dev = root / "sys/bus/pci/devices" / bdf
    driver_link = dev / "driver"
    driver = os.path.basename(os.readlink(driver_link)) if driver_link.is_symlink() else None
    group_link = dev / "iommu_group"
    group = os.path.basename(os.readlink(group_link)) if group_link.is_symlink() else None
    peers: list[tuple[str, str]] = []
    if group is not None:
        members = root / "sys/kernel/iommu_groups" / group / "devices"
        try:
            names = sorted(p.name for p in members.iterdir())
        except OSError:
            names = []
        for name in names:
            if name != bdf:
                peers.append((name, _hex(_read(root / "sys/bus/pci/devices" / name / "class"))))
    render = None
    try:
        render = next((p.name for p in sorted((dev / "drm").iterdir()) if p.name.startswith("renderD")), None)
    except OSError:
        render = None
    return GpuFacts(
        bdf=bdf, vendor_id=_hex(_read(dev / "vendor")), device_id=_hex(_read(dev / "device")),
        driver=driver, boot_vga=_read(dev / "boot_vga") == "1", iommu_group=group,
        group_peers=tuple(peers), render_node=render,
    )


def collect_linux_facts(root: str | Path = "/", engine: str | None = None) -> HostFacts:
    """Read-only facts from procfs and sysfs. ``root`` lets tests use a fake tree."""
    root = Path(root)
    cpuinfo = _read(root / "proc/cpuinfo") or ""
    flags: set[str] = set()
    for line in cpuinfo.splitlines():
        if line.startswith(("flags", "Features")):
            flags.update(line.split(":", 1)[-1].split())
    meminfo = _read(root / "proc/meminfo") or ""
    memory = None
    for line in meminfo.splitlines():
        if line.startswith("MemTotal:"):
            try:
                memory = int(line.split()[1]) // 1024
            except (IndexError, ValueError):
                memory = None
    arch = platform.machine().lower() if str(root) == "/" else (_read(root / "gpubnb-test-arch") or "x86_64")
    try:
        iommu = sum(1 for _ in (root / "sys/kernel/iommu_groups").iterdir())
    except OSError:
        iommu = 0
    battery = False
    try:
        for supply in (root / "sys/class/power_supply").iterdir():
            if _read(supply / "type") == "Battery":
                battery = True
    except OSError:
        pass
    gpus: list[GpuFacts] = []
    try:
        devices = sorted((root / "sys/bus/pci/devices").iterdir())
    except OSError:
        devices = []
    for dev in devices:
        if _hex(_read(dev / "class")).startswith("03"):
            gpus.append(_gpu_facts(root, dev.name))
    if engine is None and str(root) == "/":
        engine = "docker" if shutil.which("docker") else ("podman" if shutil.which("podman") else None)
    return HostFacts(
        os="linux", arch=arch,
        cpu_count=(os.cpu_count() or 1) if str(root) == "/" else max(1, cpuinfo.count("processor\t:")),
        memory_mib=memory,
        # x86 vmx/svm; on arm64 KVM support shows only through /dev/kvm.
        cpu_virtualisation=bool(flags & {"vmx", "svm"}) or (arch in ("aarch64", "arm64") and (root / "dev/kvm").exists()),
        kvm_device=(root / "dev/kvm").exists(), iommu_groups=iommu,
        uefi=(root / "sys/firmware/efi").is_dir(), battery=battery,
        container_engine=engine, gpus=tuple(gpus),
    )


# --------------------------------------------------------------------- identification

def identify_gpu(gpu: GpuFacts) -> dict[str, Any]:
    """Vendor, NVIDIA chip and family, and the legal stack of admission-matrix.json."""
    vendor = VENDORS.get(gpu.vendor_id, gpu.vendor_id or "unknown")
    out: dict[str, Any] = {"vendor": vendor, "chip": None, "family": None, "stack": None, "stackCertain": False}
    driver = gpu.driver or ""
    if gpu.vendor_id == "10de":
        chip = DEVICE_CHIPS.get(gpu.device_id)
        family = CHIP_FAMILIES.get(chip or "")
        out.update(chip=chip, family=family)
        if driver in CLOSED_GPU_DRIVERS:
            out.update(stack="nvidia-geforce-titan/proprietary-driver", stackCertain=True)
        elif family in ("kepler", "maxwell1"):
            out.update(stack="nvidia-kepler-gm107-gm108/nouveau-nvk-nofw", stackCertain=True)
        elif family is not None:
            out.update(stack="nvidia-maxwell2-to-blackwell/nouveau-nvk-licence.nvidia", stackCertain=True)
        else:
            # Unknown chip: the most restrictive open stack, so nothing is over-offered.
            out["stack"] = "nvidia-maxwell2-to-blackwell/nouveau-nvk-licence.nvidia"
    elif gpu.vendor_id == "1002":
        if driver == "radeon":
            out["stack"] = None  # pre-GCN or SI/CIK on radeon: no matrix row yet
        else:
            out.update(stack="amd-gcn-to-rdna4-cdna/amdgpu-mesa", stackCertain=driver == "amdgpu")
    elif gpu.vendor_id == "8086":
        # Gen9-12 without GuC and Arc/ADL-P+ with GuC are both CANDIDATE today; the
        # generation is not read from the device ID, so the GuC row (FW_R1) is used.
        out.update(stack="intel-arc-adl-p-plus/i915-xe-mesa-guc", stackCertain=False)
    return out


def legal_status(stack: str | None, model: str) -> str:
    if stack is None:
        return "NOT_COVERED"
    return LEGAL_MATRIX.get(stack, {}).get(model, "NOT_COVERED")


def _legal(stack: str | None, model: str) -> dict[str, Any]:
    return {"stack": stack, "model": model, "matrixStatus": legal_status(stack, model),
            "matrixRow": f"{model}/{stack}" if stack else None}


# ----------------------------------------------------------------------- decisions

def _renter_memory(facts: HostFacts) -> int | None:
    return None if facts.memory_mib is None else facts.memory_mib - HOST_RESERVE_MIB


def _linux_only(facts: HostFacts, verdict: ModeVerdict) -> bool:
    if facts.os == "linux":
        return True
    verdict.status = NEEDS_ACTION
    verdict.reasons.append(f"host_os_{facts.os}")
    if facts.os == "windows":
        verdict.actions.append(
            "Démarrer le PC sur GPUbnb OS pendant la location (bascule automatique Windows ↔ GPUbnb OS, "
            "`gpubnb-agent boot-switch`). La location ne tourne pas dans Windows : la licence Windows "
            "client n'autorise pas l'hébergement commercial (docs/HOST_WINDOWS.md).")
    else:
        verdict.actions.append("Démarrer la machine sur GPUbnb OS (Linux) pendant la location.")
    return False


def _memory_ok(facts: HostFacts, verdict: ModeVerdict) -> bool:
    renter = _renter_memory(facts)
    if renter is not None and renter < MIN_RENTER_MIB:
        verdict.status = UNAVAILABLE
        verdict.reasons.append(f"memory_too_small:{facts.memory_mib}MiB")
        return False
    return True


def decide_vm_cpu(facts: HostFacts) -> ModeVerdict:
    v = ModeVerdict("vm-cpu", READY, MODE_MODEL["vm-cpu"], ISOLATION["vm-cpu"], _legal(CPU_STACK, "remote-machine"))
    if not _linux_only(facts, v) or not _memory_ok(facts, v):
        return v
    if not facts.cpu_virtualisation:
        v.status = NEEDS_ACTION
        v.reasons.append("cpu_virtualisation_disabled_or_absent")
        v.actions.append("Activer Intel VT-x ou AMD SVM dans le BIOS/UEFI. Sans elle, utiliser `container-cpu`.")
    elif not facts.kvm_device:
        v.status = NEEDS_ACTION
        v.reasons.append("dev_kvm_missing")
        v.actions.append("Charger le module kvm_intel ou kvm_amd (GPUbnb OS le fait au démarrage).")
    v.caveats.append("Pas de GPU dans la VM : calcul CPU (PoCL, IREE CPU) ou rendu logiciel (llvmpipe).")
    return v


def decide_container_cpu(facts: HostFacts) -> ModeVerdict:
    v = ModeVerdict("container-cpu", READY, MODE_MODEL["container-cpu"], ISOLATION["container-cpu"], _legal(CPU_STACK, "compute-sale"))
    if not _linux_only(facts, v) or not _memory_ok(facts, v):
        return v
    if facts.container_engine is None:
        v.status = NEEDS_ACTION
        v.reasons.append("container_engine_missing")
        v.actions.append("Installer Docker Engine (moby, Apache-2.0) ou Podman (Apache-2.0) ; jamais Docker Desktop.")
    v.caveats.append("Noyau partagé avec l'hôte : isolation plus faible qu'une VM. "
                     "Préférer `vm-cpu` quand la virtualisation est disponible.")
    return v


def _group_isolable(gpu: GpuFacts) -> tuple[bool, list[str]]:
    slot = gpu.bdf.rsplit(".", 1)[0]
    blockers = []
    for bdf, klass in gpu.group_peers:
        if bdf.rsplit(".", 1)[0] == slot:
            continue            # another function of the card (HDMI audio, USB-C, ...)
        if klass.startswith("0604"):
            continue            # PCI bridge: stays with the host, harmless
        blockers.append(bdf)
    return (not blockers, blockers)


def decide_vm_gpu(facts: HostFacts, gpu: GpuFacts, ident: dict[str, Any]) -> ModeVerdict:
    v = ModeVerdict("vm-gpu", READY, MODE_MODEL["vm-gpu"], ISOLATION["vm-gpu"], _legal(ident["stack"], "remote-machine"))
    if gpu.vendor_id == "10de" and ident["stack"] == "nvidia-geforce-titan/proprietary-driver":
        # The host never runs a GPU driver in this mode: what matters is the open stack
        # the renter may install, so the NVIDIA rows of the open stacks apply.
        family = ident.get("family")
        stack = ("nvidia-kepler-gm107-gm108/nouveau-nvk-nofw" if family in ("kepler", "maxwell1")
                 else "nvidia-maxwell2-to-blackwell/nouveau-nvk-licence.nvidia")
        v.legal = _legal(stack, "remote-machine")
        v.caveats.append("Le pilote propriétaire NVIDIA doit être retiré de l'hôte ; il reste interdit au client sur une carte louée (2.8).")
    if v.legal["matrixStatus"] in ("DENIED", "UNCERTAIN"):
        v.status = REFUSED
        v.reasons.append(f"licence_{v.legal['matrixStatus'].lower()}")
        return v
    if v.legal["matrixStatus"] == "NOT_COVERED":
        v.status = REFUSED
        v.reasons.append("no_licence_row_for_this_hardware")
        return v
    if not _linux_only(facts, v) or not _memory_ok(facts, v):
        return v
    if not facts.cpu_virtualisation or not facts.kvm_device:
        v.status = NEEDS_ACTION
        v.reasons.append("kvm_unavailable")
        v.actions.append("Activer VT-x/AMD SVM dans le BIOS/UEFI.")
    if facts.iommu_groups == 0:
        v.status = NEEDS_ACTION if v.status == READY else v.status
        v.reasons.append("iommu_off")
        v.actions.append("Activer VT-d (Intel) ou AMD-Vi/IOMMU dans le BIOS/UEFI. "
                         "Si la carte mère ne l'a pas, la carte reste louable en `container-gpu`.")
    elif gpu.iommu_group is None:
        v.status = UNAVAILABLE
        v.reasons.append("gpu_without_iommu_group")
    else:
        ok, blockers = _group_isolable(gpu)
        if not ok:
            v.status = UNAVAILABLE
            v.reasons.append("iommu_group_shared:" + ",".join(blockers[:8]))
            v.caveats.append("Le groupe IOMMU contient d'autres périphériques de l'hôte : la carte ne peut pas être donnée seule. "
                             "Repli : `container-gpu`. (L'option noyau ACS override n'est pas utilisée : elle supprime l'isolation.)")
    if gpu.boot_vga:
        v.status = UNAVAILABLE if len(facts.gpus) == 1 and v.status == READY else v.status
        v.reasons.append("gpu_drives_host_display")
        v.caveats.append("Carte d'affichage de l'hôte : la donner à une VM laisse l'hôte sans écran. "
                         "Possible seulement sur un hôte sans écran ou avec une autre carte d'affichage.")
    if facts.battery:
        v.caveats.append("Portable à graphique hybride : la carte dédiée sans sortie vidéo (muxless) et le VBIOS "
                         "dans l'ACPI rendent le passage incertain ; `gpubnb-vmgpu bench` doit le prouver.")
    v.caveats.append("Contrôles qui font foi : `gpubnb-vmgpu preflight` (remapping des interruptions, reset, audit firmware).")
    return v


def decide_container_gpu(facts: HostFacts, gpu: GpuFacts, ident: dict[str, Any]) -> ModeVerdict:
    v = ModeVerdict("container-gpu", READY, MODE_MODEL["container-gpu"], ISOLATION["container-gpu"], _legal(ident["stack"], "compute-sale"))
    status = v.legal["matrixStatus"]
    if status in ("DENIED", "UNCERTAIN"):
        v.status = REFUSED
        v.reasons.append(f"licence_{status.lower()}")
        if ident.get("stack") == "nvidia-maxwell2-to-blackwell/nouveau-nvk-licence.nvidia":
            v.caveats.append("Le calcul sur cette génération NVIDIA exige un firmware signé sous LICENCE.nvidia (« No Rental ») "
                             "chargé par l'hôte. Voie ouverte : `vm-gpu` (le client installe lui-même son firmware).")
        if ident.get("stack") == "nvidia-geforce-titan/proprietary-driver":
            v.actions.append("Remplacer le pilote propriétaire par nouveau ; la carte est alors jugée sur sa génération.")
        return v
    if status == "NOT_COVERED":
        v.status = REFUSED
        v.reasons.append("no_licence_row_for_this_hardware")
        v.caveats.append("Aucune ligne de la matrice juridique ne couvre ce matériel : à étudier avant toute offre.")
        return v
    if not _linux_only(facts, v):
        return v
    if gpu.driver not in OPEN_GPU_DRIVERS:
        v.status = NEEDS_ACTION
        v.reasons.append(f"driver_not_open:{gpu.driver or 'none'}")
        v.actions.append("Lier la carte à son pilote libre (amdgpu, i915/xe, nouveau) au lieu de vfio-pci ou d'un pilote propriétaire.")
    elif gpu.render_node is None:
        v.status = NEEDS_ACTION
        v.reasons.append("render_node_missing")
        v.actions.append("Le pilote ne crée pas de nœud /dev/dri/renderD* : vérifier le firmware admis (FW_R1) et le noyau.")
    if facts.container_engine is None:
        v.status = NEEDS_ACTION
        v.reasons.append("container_engine_missing")
        v.actions.append("Installer Docker Engine (moby) ou Podman.")
    if not ident.get("stackCertain"):
        v.caveats.append("Génération lue du pilote, pas de l'identifiant : à confirmer par le banc avant qualification.")
    v.caveats.extend([
        "Un seul locataire par carte à la fois ; aucun partage simultané entre clients.",
        "Effacement de la VRAM entre clients non prouvé : redémarrage de l'hôte avant un autre client (règle B-VM-2).",
        "Pilote GPU de l'hôte exposé au client : surface d'attaque plus large qu'en VM.",
        "Calcul par Vulkan/OpenCL libres (Mesa RADV/ANV/NVK, Rusticl, IREE, CubeCL) ; pas de CUDA.",
    ])
    if gpu.vendor_id == "10de":
        v.caveats.append("nouveau sans firmware signé : horloges de démarrage seulement, performances réduites.")
    return v


def decide_vm_gpu_venus(facts: HostFacts, gpu: GpuFacts, ident: dict[str, Any]) -> ModeVerdict:
    v = ModeVerdict("vm-gpu-venus", EXPERIMENTAL, MODE_MODEL["vm-gpu-venus"], ISOLATION["vm-gpu-venus"], _legal(ident["stack"], "compute-sale"))
    v.reasons.append("not_tested_on_hardware")
    v.caveats.append("Vulkan dans une VM par virtio-gpu Venus (QEMU >= 9.2, virglrenderer MIT) sur le pilote libre de l'hôte. "
                     "Mêmes règles de licence que `container-gpu`. Jamais proposé avant un essai matériel.")
    return v


def evaluate(facts: HostFacts) -> dict[str, Any]:
    """Every mode for the machine and for each card, with the best one first."""
    machine = [decide_vm_cpu(facts), decide_container_cpu(facts)]
    cards = []
    for gpu in facts.gpus:
        ident = identify_gpu(gpu)
        verdicts = [decide_vm_gpu(facts, gpu, ident), decide_container_gpu(facts, gpu, ident),
                    decide_vm_gpu_venus(facts, gpu, ident)]
        ready = [x.mode for x in verdicts if x.status == READY]
        fixable = [x.mode for x in verdicts if x.status == NEEDS_ACTION]
        cards.append({
            "bdf": gpu.bdf, "pciId": f"{gpu.vendor_id}:{gpu.device_id}", "driver": gpu.driver,
            "renderNode": gpu.render_node, "bootVga": gpu.boot_vga, **ident,
            "rentableNow": bool(ready), "bestMode": (ready or fixable or [None])[0],
            "modes": [asdict(x) for x in verdicts],
        })
    machine_ready = [x.mode for x in machine if x.status == READY]
    machine_fixable = [x.mode for x in machine if x.status == NEEDS_ACTION]
    hybrid = facts.battery and len(facts.gpus) > 1
    return {
        "schemaVersion": SCHEMA_VERSION,
        "host": {"os": facts.os, "arch": facts.arch, "cpus": facts.cpu_count, "memoryMiB": facts.memory_mib,
                 "cpuVirtualisation": facts.cpu_virtualisation, "kvm": facts.kvm_device,
                 "iommuGroups": facts.iommu_groups, "uefi": facts.uefi, "laptop": facts.battery,
                 "hybridGraphics": hybrid, "containerEngine": facts.container_engine},
        "machine": {"rentableNow": bool(machine_ready), "bestMode": (machine_ready or machine_fixable or [None])[0],
                    "modes": [asdict(x) for x in machine]},
        "gpus": cards,
        "commercial": "NO-GO : le registre d'admission est vide (docs/compliance/FINAL_GO_NO_GO.md). "
                      "READY dit ce que le matériel peut faire, pas qu'une location payante est admise.",
        "notes": ([] if not facts.battery else [
            "Portable : location seulement sur secteur ; la charge et la température sont limitées par le superviseur."]),
    }


# --------------------------------------------------------------------- launch helpers

def container_gpu_flags(render_node: str, render_gid: int) -> list[str]:
    """Docker/Podman flags for ``container-gpu``: exactly one render node, nothing else
    from /dev/dri (no display node, so no modesetting), never /dev/kfd (ROCm, not used).
    ``render_gid`` is the host group owning the node (numeric: the image need not know it)."""
    if not render_node.startswith("renderD") or not render_node[7:].isdigit():
        raise ValueError("render node must be renderD<number>")
    if render_gid <= 0:
        raise ValueError("render gid must be a positive number")
    return [*hardened_container_flags(), f"--device=/dev/dri/{render_node}", f"--group-add={render_gid}"]


def hardened_container_flags() -> list[str]:
    """Common flags of ``container-cpu`` and ``container-gpu``.

    /tmp is executable on purpose: PoCL and Rusticl compile each OpenCL kernel to a
    shared object in their cache and dlopen it; with ``noexec`` the first kernel fails
    ("failed to map segment from shared object", seen in the container test of this
    module). The image itself stays read-only."""
    return [
        "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--pids-limit=1024", "--tmpfs=/tmp:rw,exec,nosuid,nodev,size=1024m",
        "--user=1000:1000", "--ipc=private",
    ]


def format_report(report: dict[str, Any]) -> str:
    label = {READY: "prêt", NEEDS_ACTION: "action requise", UNAVAILABLE: "impossible",
             REFUSED: "refusé (licence)", EXPERIMENTAL: "expérimental"}
    host = report["host"]
    extra = (", portable" if host["laptop"] else "") + (", graphique hybride" if host["hybridGraphics"] else "")
    lines = [f"Machine : {host['os']} {host['arch']}, {host['cpus']} CPU, {host['memoryMiB']} Mo{extra}"]
    for m in report["machine"]["modes"]:
        lines.append(f"  {m['mode']:<15} {label[m['status']]}")
        lines.extend(f"      → {a}" for a in m["actions"])
    for card in report["gpus"]:
        lines.append(f"Carte {card['bdf']} {card['vendor']} {card['chip'] or card['pciId']} (pilote {card['driver'] or 'aucun'})")
        for m in card["modes"]:
            legal = m["legal"]["matrixStatus"]
            lines.append(f"  {m['mode']:<15} {label[m['status']]}  [licence {m['model']} : {legal}]")
            lines.extend(f"      → {a}" for a in m["actions"])
            lines.extend(f"      · {r}" for r in m["reasons"])
    lines.append(report["commercial"])
    lines.extend(report["notes"])
    return "\n".join(lines)
