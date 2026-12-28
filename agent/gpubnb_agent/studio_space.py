"""Data, AI, Video, Audio and Security Lab spaces served by one free-software image.

The image (workspaces/studio) is the VS Code image plus free tools, so these spaces open
exactly like the Developer one. Only the AI space uses the graphics card.
"""
from __future__ import annotations

import re

STUDIO_IMAGE = re.compile(r"^ghcr\.io/(?:khemisset18|gpubnb)/gpubnb-studio@sha256:[a-f0-9]{64}$")
STUDIO_SLUGS = frozenset({"data", "ai", "video", "audio", "security-lab"})
STUDIO_GPU_SLUGS = frozenset({"ai"})
_HARDENING = [
    "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--cpus=2",
    "--tmpfs=/home/coder:rw,exec,nosuid,size=512m,uid=1000,gid=1000,mode=0700",
]


def is_studio(image: str, workspace_slug: str) -> bool:
    return workspace_slug in STUDIO_SLUGS and STUDIO_IMAGE.fullmatch(image) is not None


def uses_gpu(image: str, workspace_slug: str, legacy_slugs: frozenset[str]) -> bool:
    return workspace_slug in (STUDIO_GPU_SLUGS if is_studio(image, workspace_slug) else legacy_slugs)


def _gpu(workspace_slug: str, gpu_uuids: list[str] | None) -> list[str]:
    if workspace_slug not in STUDIO_GPU_SLUGS:
        return []
    if not gpu_uuids:
        # Never guess a card: the renter gets the one leased for the session, or none.
        raise RuntimeError("studio_space_exact_gpu_required")
    return ["--gpus", f"device={','.join(gpu_uuids)}", "--env=NVIDIA_DRIVER_CAPABILITIES=compute,utility"]


def run_args(container: str, volume: str, network: str, image: str, workspace_slug: str,
             gpu_uuids: list[str] | None) -> list[str]:
    return [
        "run", "-d", "--name", container, "--network", network, *_HARDENING,
        "--pids-limit=512", "--memory=4g", "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
        "--mount", f"type=volume,source={volume},target=/workspace",
        *_gpu(workspace_slug, gpu_uuids), "--entrypoint", "gpubnb-space", image, workspace_slug,
    ]


def health_command(image: str, workspace_slug: str, gpu_uuid: str | None) -> list[str]:
    return [
        "docker", "run", "--rm", "--network=none", *_HARDENING,
        "--pids-limit=256", "--memory=2g", "--tmpfs=/tmp:rw,noexec,nosuid,size=64m",
        "--tmpfs=/workspace:rw,exec,nosuid,size=512m,uid=1000,gid=1000,mode=0700",
        *_gpu(workspace_slug, [gpu_uuid] if gpu_uuid else None),
        "--entrypoint", "gpubnb-space", image, workspace_slug, "--check",
    ]
