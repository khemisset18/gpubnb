"""GPUbnb OS installed next to Windows on the same PC (docs/HOST_WINDOWS.md §4 ter).

Windows side (``gpubnb-agent companion-code``): the linked Windows agent asks the
API for a 30-day link code and Install-GpubnbOs.ps1 writes it, with the Windows
machine id, to ``gpubnb/host.json`` on the GPUbnb OS partition.

GPUbnb OS side (``gpubnb-agent companion-setup``, first boot): links its own key
with that code, then records which Windows machine it belongs to and which card
it rents. The code is erased from host.json once used.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

CUID_RE = re.compile(r"^c[a-z0-9]{20,32}$")
CODE_RE = re.compile(r"^[A-F0-9]{10}$")
BDF_RE = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")
URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$")
MAX_HOST_FILE_BYTES = 4096


def read_host_file(path: Path) -> dict[str, Any]:
    """host.json written by the Windows installer. Strictly validated: it sits on
    a FAT partition any administrator of the PC can write to."""
    if path.stat().st_size > MAX_HOST_FILE_BYTES:
        raise RuntimeError("host_file_too_large")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeError("host_file_invalid")
    windows = raw.get("windowsMachineId")
    api_url = raw.get("apiUrl")
    code = raw.get("linkCode")
    if not isinstance(windows, str) or not CUID_RE.fullmatch(windows):
        raise RuntimeError("host_file_invalid_windows_machine")
    if not isinstance(api_url, str) or not URL_RE.fullmatch(api_url):
        raise RuntimeError("host_file_invalid_api_url")
    if code is not None and (not isinstance(code, str) or not CODE_RE.fullmatch(code)):
        raise RuntimeError("host_file_invalid_link_code")
    return {"windowsMachineId": windows, "apiUrl": api_url.rstrip("/"), "linkCode": code}


def companion_config(config: dict[str, Any], host: dict[str, Any], gpu: str | None) -> dict[str, Any]:
    """The GPUbnb OS agent configuration: rent the whole card through VFIO and
    hand the PC back to Windows (bootSwitch.companionMachineId)."""
    updated = dict(config)
    updated["apiUrl"] = host["apiUrl"]
    boot = dict(updated.get("bootSwitch") or {}) if isinstance(updated.get("bootSwitch"), dict) else {}
    boot["companionMachineId"] = host["windowsMachineId"]
    updated["bootSwitch"] = boot
    if gpu is not None:
        gpu = gpu.lower()
        if not BDF_RE.fullmatch(gpu):
            raise RuntimeError("vm_gpu_invalid_pci_address")
        vm = dict(updated.get("vmGpu") or {}) if isinstance(updated.get("vmGpu"), dict) else {}
        vm.update({"enabled": True, "gpu": gpu})
        updated["vmGpu"] = vm
    return updated


def needs_link(config: dict[str, Any], host: dict[str, Any]) -> bool:
    return not isinstance(config.get("machineId"), str) and host.get("linkCode") is not None


def forget_code(path: Path, host: dict[str, Any]) -> None:
    """A used code is single-use on the server; remove it from the partition too."""
    remaining = {"windowsMachineId": host["windowsMachineId"], "apiUrl": host["apiUrl"]}
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(remaining), encoding="utf-8")
    temporary.replace(path)
