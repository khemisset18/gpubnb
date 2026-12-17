"""Can this Windows PC rent its whole GPU as a virtual machine?

Whole-GPU rentals (Workspace ``vm-gpu``) run on GPUbnb OS: KVM/QEMU and VFIO,
with no GPU driver or firmware on the host (see ``vm_gpu_runtime.py`` and
``docs/HOST_WINDOWS.md``). They do not run inside Windows itself:

* the Windows 10/11 licence forbids using the system "for commercial hosting";
* Hyper-V Discrete Device Assignment is documented for Windows Server, whose
  rental to third parties needs a paid SPLA licence every month;
* WSL2 cannot pass a PCI device to Linux.

A Windows provider therefore rents the GPU by starting the same PC on GPUbnb OS
(USB key or second disk); Windows and its disks are left untouched. This module
answers, from Windows and read-only, the question the provider has before doing
that: does the machine have what GPUbnb OS will need?

``collect_windows_facts`` runs one PowerShell/CIM query. ``evaluate`` is a pure
function of those facts, so it is unit-tested on any platform. Nothing here
changes the machine, and no identifier (hostname, serial, user) is collected.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Any

PATH_GPUBNB_OS = "gpubnb-os-boot"
VENDORS = {"10DE": "NVIDIA", "1002": "AMD", "8086": "Intel"}
_PCI_ID = re.compile(r"^PCI\\VEN_([0-9A-F]{4})&DEV_([0-9A-F]{4})", re.IGNORECASE)
# Intel dedicated cards (Arc Alchemist/Battlemage) are named "Arc ... A/B###".
# Integrated Intel graphics are outside the vm-gpu profile.
_INTEL_DEDICATED = re.compile(r"\bArc\b.*\b[AB]\d{3}", re.IGNORECASE)

WINDOWS_FACTS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$r = [ordered]@{}
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$r.cpuName = $cpu.Name
$r.virtualizationFirmwareEnabled = $cpu.VirtualizationFirmwareEnabled
$r.slat = $cpu.SecondLevelAddressTranslationExtensions
$r.hypervisorPresent = (Get-CimInstance Win32_ComputerSystem).HypervisorPresent
$r.memoryBytes = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
$r.osCaption = (Get-CimInstance Win32_OperatingSystem).Caption
$r.firmwareType = $env:firmware_type
try { $r.secureBoot = [bool](Confirm-SecureBootUEFI) } catch { $r.secureBoot = $null }
try {
  $v = Get-CimInstance -Namespace 'root/cimv2/Security/MicrosoftVolumeEncryption' -ClassName Win32_EncryptableVolume -Filter "DriveLetter='$($env:SystemDrive)'"
  $r.systemDriveProtection = if ($v) { [int]$v.ProtectionStatus } else { $null }
} catch { $r.systemDriveProtection = $null }
$r.videoControllers = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{ name = $_.Name; pnpDeviceId = $_.PNPDeviceID } })
$r | ConvertTo-Json -Depth 4 -Compress
"""


def collect_windows_facts(timeout_seconds: float = 30.0) -> dict[str, Any]:
    """Read-only CIM query. Raises RuntimeError when it cannot answer."""
    if os.name != "nt":
        raise RuntimeError("windows_only")
    completed = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_FACTS_SCRIPT],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    )
    if completed.returncode != 0:
        raise RuntimeError(f"cim_query_failed: {completed.stderr.strip()[:300]}")
    try:
        facts = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("cim_query_unreadable") from error
    if not isinstance(facts, dict):
        raise RuntimeError("cim_query_unreadable")
    return facts


def _controllers(facts: dict[str, Any]) -> list[dict[str, str]]:
    raw = facts.get("videoControllers") or []
    if isinstance(raw, dict):  # ConvertTo-Json collapses one-element arrays on PowerShell 5.1
        raw = [raw]
    gpus = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        match = _PCI_ID.match(str(item.get("pnpDeviceId") or ""))
        if not match:
            continue  # Basic Display Adapter, remote/virtual displays
        vendor_id, device_id = match.group(1).upper(), match.group(2).upper()
        vendor = VENDORS.get(vendor_id)
        if vendor is None:
            continue
        name = str(item.get("name") or "")
        if vendor == "Intel":
            kind = "dedicated" if _INTEL_DEDICATED.search(name) else "integrated"
        else:
            # AMD APUs also show as 1002; their names carry "Radeon(TM) Graphics"
            # without a model number, unlike dedicated Radeon RX/Pro cards.
            kind = "integrated" if vendor == "AMD" and re.search(r"Radeon\(TM\)\s+Graphics|Vega \d+ Graphics", name) else "dedicated"
        gpus.append({"vendor": vendor, "pciId": f"{vendor_id}:{device_id}", "name": name, "kind": kind})
    return gpus


def _check(check_id: str, status: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"id": check_id, "status": status, "message": message, **extra}


def evaluate(facts: dict[str, Any]) -> dict[str, Any]:
    """Turn the CIM facts into an ordered list of checks and a verdict.

    status: ``ok``, ``warn`` (does not block), ``fail`` (blocks), ``boot`` (only
    GPUbnb OS can tell, at its first start: IOMMU group, reset method).
    """
    checks: list[dict[str, Any]] = []

    firmware = str(facts.get("firmwareType") or "").upper()
    if firmware == "UEFI":
        checks.append(_check("uefi", "ok", "Démarrage UEFI : la clé GPUbnb OS peut démarrer."))
    elif firmware in {"LEGACY", "BIOS"}:
        checks.append(_check("uefi", "fail", "Windows démarre en mode BIOS ancien (Legacy). GPUbnb OS exige un démarrage UEFI."))
    else:
        checks.append(_check("uefi", "warn", "Mode de démarrage inconnu ; GPUbnb OS exige un démarrage UEFI."))

    hypervisor = facts.get("hypervisorPresent") is True
    virtualization = facts.get("virtualizationFirmwareEnabled")
    if hypervisor:
        # With Hyper-V/VBS running, Win32_Processor reports the VT-x/AMD-V fields
        # as False even though the firmware enabled them: the hypervisor took them.
        checks.append(_check("cpu_virtualization", "ok", "Virtualisation activée (Windows utilise déjà l'hyperviseur)."))
    elif virtualization is True:
        checks.append(_check("cpu_virtualization", "ok", "Virtualisation (VT-x ou AMD-V) activée dans le BIOS/UEFI."))
    elif virtualization is False:
        checks.append(_check(
            "cpu_virtualization", "fail",
            "Virtualisation désactivée dans le BIOS/UEFI : activer Intel VT-x et VT-d, ou AMD SVM et IOMMU.",
        ))
    else:
        checks.append(_check("cpu_virtualization", "warn", "Windows ne dit pas si la virtualisation est activée."))

    if not hypervisor and facts.get("slat") is False:
        checks.append(_check("slat", "fail", "Le processeur n'a pas de traduction d'adresses de second niveau (EPT/NPT)."))

    checks.append(_check(
        "iommu", "boot",
        "IOMMU (VT-d / AMD-Vi), groupe IOMMU et réinitialisation de la carte : vérifiés par GPUbnb OS au premier démarrage.",
    ))

    gpus = _controllers(facts)
    dedicated = [gpu for gpu in gpus if gpu["kind"] == "dedicated"]
    if dedicated:
        names = ", ".join(gpu["name"] for gpu in dedicated)
        checks.append(_check("discrete_gpu", "ok", f"Carte(s) louable(s) : {names}.", gpus=dedicated))
    else:
        checks.append(_check(
            "discrete_gpu", "fail",
            "Aucune carte graphique dédiée NVIDIA, AMD ou Intel Arc : la location de VM avec GPU dédié est impossible.",
            gpus=gpus,
        ))
    if len(dedicated) == 1 and not any(gpu["kind"] == "integrated" for gpu in gpus):
        checks.append(_check(
            "display_during_rental", "warn",
            "Une seule carte graphique : l'écran de ce PC restera éteint pendant une location (la carte est prêtée entière).",
        ))

    memory = facts.get("memoryBytes")
    if isinstance(memory, (int, float)) and memory > 0:
        gib = memory / 1024**3
        # Same thresholds as gpubnb_vmgpu.py preflight: 2 GiB kept for GPUbnb OS,
        # a default rented VM takes 8 GiB.
        if gib < 10:
            checks.append(_check(
                "memory", "warn",
                f"{gib:.0f} Go de mémoire : GPUbnb OS garde 2 Go, la VM louée aura moins que les 8 Go par défaut.",
            ))
        else:
            checks.append(_check("memory", "ok", f"{gib:.0f} Go de mémoire."))

    if facts.get("secureBoot") is True:
        checks.append(_check("secure_boot", "ok", "Secure Boot actif : GPUbnb OS démarre sans le désactiver."))

    protection = facts.get("systemDriveProtection")
    if protection == 1:
        checks.append(_check(
            "bitlocker", "warn",
            "BitLocker protège le disque système : notez la clé de récupération avant de démarrer GPUbnb OS (aka.ms/myrecoverykey).",
        ))

    blocking = [check["id"] for check in checks if check["status"] == "fail"]
    return {
        "path": PATH_GPUBNB_OS,
        "ready": not blocking,
        "blocking": blocking,
        "os": facts.get("osCaption"),
        "checks": checks,
        "whyNotInsideWindows": [
            "Licence Windows 10/11 : usage pour de l'hébergement commercial interdit.",
            "Hyper-V DDA : documenté pour Windows Server, dont la location à des tiers exige une licence SPLA payante chaque mois.",
            "WSL2 : ne peut pas donner une carte PCI à Linux.",
        ],
    }


def format_report(report: dict[str, Any]) -> str:
    marks = {"ok": "OK  ", "warn": "ATTN", "fail": "NON ", "boot": "BOOT"}
    lines = [f"Location de VM avec GPU dédié depuis ce PC ({report.get('os') or 'Windows'})", ""]
    for check in report["checks"]:
        lines.append(f"[{marks.get(check['status'], '?')}] {check['message']}")
    lines.append("")
    if report["ready"]:
        lines.append("Prêt : démarrez ce PC sur GPUbnb OS pour louer la carte. Windows et ses disques ne sont pas modifiés.")
    else:
        lines.append("Pas encore prêt : corrigez les points marqués NON.")
    lines.append("La location tourne sous GPUbnb OS, pas dans Windows :")
    lines.extend(f"  - {reason}" for reason in report["whyNotInsideWindows"])
    return "\n".join(lines)
