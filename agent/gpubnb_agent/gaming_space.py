"""Spaces with a screen: a desktop with the leased card, where the renter installs their own games or programs.

They share one image, and are the only spaces with Internet. A small guard container owns its network and refuses every
private address (the owner's box, computers, Docker). The space has no privilege and cannot
change those rules.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from typing import Any, Callable

from .gaming_seccomp import PROFILE
from .platform_info import gpu_inventory

# What the renter rented, and the window the shared image then opens.
SCREENS = {"gaming": "gaming", "cloud-desktop": "bureau", "creator": "creation", "video": "video", "audio": "audio",
           "developer": "code", "data": "donnees", "ai": "ia", "security-lab": "securite", "mobile": "mobile", "cad": "plans"}
GAMING_IMAGE = re.compile(r"^ghcr\.io/(?:khemisset18|gpubnb)/gpubnb-gaming@sha256:[a-f0-9]{64}$")
GUARD_PREFIX = "gpubnb-guard-"
EGRESS_PREFIX = "gpubnb-workspace-egress-"
GUARD_TIMEOUT_SECONDS = 15.0
CARD_LABEL = "gpubnb.leased-card"
_HARDENING = ["--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--init",
              "--tmpfs=/tmp:rw,exec,nosuid,size=1024m,mode=1777"]
# Windows gives its card to containers through this device; the driver stays the owner's own.
_CARD = ["--device=/dev/dxg", "--volume=/usr/lib/wsl:/usr/lib/wsl:ro"]


def is_gaming(image: str, workspace_slug: str) -> bool:
    return workspace_slug in SCREENS and GAMING_IMAGE.fullmatch(image) is not None


def _card(gpu_uuids: list[str] | None, installed: list[dict[str, Any]] | None = None) -> list[str]:
    """The Windows device shows every card, so it is given only when the leased one is alone."""
    cards = [gpu for gpu in (gpu_inventory() if installed is None else installed) if gpu.get("gpuVendor") == "NVIDIA"]
    if not gpu_uuids or [str(gpu.get("gpuUuid")) for gpu in cards] != list(gpu_uuids):
        raise RuntimeError("gaming_space_exact_single_gpu_required")
    return _CARD


def health_command(image: str, gpu_uuid: str | None, installed: list[dict[str, Any]] | None = None) -> list[str]:
    return ["docker", "run", "--rm", "--network=none", *_HARDENING, "--pids-limit=256", "--memory=2g", "--cpus=2",
            "--tmpfs=/home/player:rw,exec,nosuid,size=256m,uid=1001,gid=1001,mode=0700",
            *_card([gpu_uuid] if gpu_uuid else None, installed), image, "--check"]


def names(container: str) -> tuple[str, str]:
    suffix = container.rsplit("-", 1)[-1]
    return f"{GUARD_PREFIX}{suffix}", f"{EGRESS_PREFIX}{suffix}"


# Cloudflare, then Quad9. The one of Docker Desktop lost every second first question: a site took 4 to 8 seconds to be
# found, and programs gave up. It also keeps the names of the owner's own network out of the space.
NAME_SERVERS = ("1.1.1.1", "9.9.9.9")


def launch(docker: Callable[..., Any], container: str, volume: str, internal_network: str, image: str,
           gpu_uuids: list[str] | None, installed: list[dict[str, Any]] | None = None, storage_bytes: int = 10 * 2**30,
           workspace_slug: str = "gaming") -> None:
    card = _card(gpu_uuids, installed)
    guard, egress = names(container)
    docker(["network", "create", egress])
    docker(["run", "-d", "--name", guard, "--network", egress, "--read-only", "--cap-drop=ALL", "--cap-add=NET_ADMIN",
            "--security-opt=no-new-privileges", "--user=0:0", "--init", "--pids-limit=32", "--memory=64m", "--cpus=0.25",
            "--sysctl=net.ipv6.conf.all.disable_ipv6=1", "--tmpfs=/tmp:rw,noexec,nosuid,size=1m",
            *(f"--dns={server}" for server in NAME_SERVERS),
            "--entrypoint", "gpubnb-network-guard", image], timeout=60)
    # The relay reaches the space by its usual name, through the guard's network.
    docker(["network", "connect", "--alias", container, internal_network, guard])
    deadline = time.monotonic() + GUARD_TIMEOUT_SECONDS
    while docker(["exec", guard, "test", "-f", "/tmp/guard-ready"], check=False).returncode != 0:
        if time.monotonic() > deadline:
            raise RuntimeError("gaming_space_network_guard_missing")
        time.sleep(0.3)
    descriptor, profile = tempfile.mkstemp(prefix="gpubnb-gaming-", suffix=".json")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            json.dump(PROFILE, target)
        docker(["run", "-d", "--name", container, "--network", f"container:{guard}", *_HARDENING,
                f"--security-opt=seccomp={profile}", "--pids-limit=2048", "--memory=4500m", "--cpus=6", "--shm-size=1g",
                "--mount", f"type=volume,source={volume},target=/home/player",
                f"--label={CARD_LABEL}={gpu_uuids[0]}", f"--env=GPUBNB_SPACE_MB={storage_bytes // 2**20}",
                f"--env=GPUBNB_SPACE={SCREENS[workspace_slug]}", *card, image], timeout=120)
    finally:
        os.unlink(profile)


def attached_card(docker: Callable[..., Any], container: str) -> set[str] | None:
    """The leased card of a running Gaming space: Docker lists no NVIDIA request for the Windows device."""
    result = docker(["inspect", "--format", "{{json .Config.Labels}}|{{json .HostConfig.Devices}}", container], check=False)
    labels, _, devices = result.stdout.partition("|")
    try:
        card = (json.loads(labels) or {}).get(CARD_LABEL)
        paths = {device.get("PathOnHost") for device in json.loads(devices) or []}
    except (json.JSONDecodeError, AttributeError):
        return None
    return {card} if result.returncode == 0 and card and paths == {"/dev/dxg"} else None


def cleanup(docker: Callable[..., Any], container: str) -> bool:
    guard, egress = names(container)
    docker(["rm", "-f", guard], check=False)
    docker(["network", "rm", egress], check=False)
    return all(docker(command, check=False).returncode != 0
               for command in (["inspect", guard], ["network", "inspect", egress]))
