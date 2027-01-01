"""Stops a rented space that fills the owner's disk.

Docker's local volumes have no size limit here, so a renter could write until the
owner's Windows drive is full. The guard measures the Docker disk through the
trusted proxy container (the renter has no access to it, and cannot starve it of
processes) and reads the owner's free space directly, never from the rented space.
"""
from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .gaming_space import SCREENS

GIB = 1024 ** 3
MAX_GROWTH_BYTES = 10 * GIB
MIN_HOST_FREE_BYTES = 5 * GIB
# Games and the programs of the spaces with a screen are large: the owner may give them more, never the last part of the disk, which Windows needs.
GAMING_SETTING, GAMING_MAX_GIB = "gamingStorageGiB", 2000
GAMING_RESERVE_BYTES = 30 * GIB
CHECK_INTERVAL_SECONDS = 2.0
# Beyond this, a disk that cannot be measured is treated as unsafe.
MAX_UNMEASURED_SECONDS = 60.0


def host_free_bytes() -> int:
    root = os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/"
    return shutil.disk_usage(root).free


def docker_disk_bytes(users: Path = Path("C:/Users")) -> int:
    """The file that holds Docker's disk on Windows; 0 unless there is exactly one."""
    try:
        files = list(users.glob("*/AppData/Local/Docker/wsl/disk/docker_data.vhdx"))
        return files[0].stat().st_size if len(files) == 1 else 0
    except OSError:
        return 0


def reusable_bytes(docker: Callable[..., Any], image: str, disk_bytes: Callable[[], int] = docker_disk_bytes) -> int:
    """Room left by erased games inside Docker's disk: Windows still counts it as used, the next game can take it."""
    size = disk_bytes()
    if size <= 0:
        return 0
    try:
        result = docker(["run", "--rm", "--network=none", "--read-only", "--cap-drop=ALL",
                         "--security-opt=no-new-privileges", "--entrypoint", "df", image, "-Pk", "/"], timeout=30)
        return max(0, size - parse_df_used_bytes(result.stdout))
    except Exception:
        return 0


def storage_limit(config: dict[str, Any], workspace_slug: str, host_free: Callable[[], int] = host_free_bytes,
                  reusable: Callable[[], int] = lambda: 0) -> int:
    """How much a space may write: 10 GiB, or for games what the owner chose and the disk really has."""
    chosen = config.get(GAMING_SETTING)
    if workspace_slug not in SCREENS or type(chosen) is not int or not 10 < chosen <= GAMING_MAX_GIB:
        return MAX_GROWTH_BYTES
    return max(MAX_GROWTH_BYTES, min(chosen * GIB, host_free() + reusable() - GAMING_RESERVE_BYTES))


def parse_df_used_bytes(output: str) -> int:
    # POSIX format: header, then "filesystem 1024-blocks used available capacity mount".
    fields = output.strip().splitlines()[-1].split()
    if len(fields) < 6 or not fields[2].isdigit():
        raise ValueError("workspace_disk_measure_invalid")
    return int(fields[2]) * 1024


class WorkspaceDiskGuard:
    def __init__(
        self,
        docker: Callable[..., Any],
        host_free: Callable[[], int] = host_free_bytes,
        clock: Callable[[], float] = time.monotonic,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self._docker = docker
        self._host_free = host_free
        self._clock = clock
        self._on_error = on_error or (lambda _error: None)
        self._baseline: dict[str, int] = {}
        # By container name; a space without its own limit keeps the common one.
        self.limits: dict[str, int] = {}
        self._last_measure: dict[str, float] = {}
        # Sessions stopped by the guard; they are never started again.
        self.blocked: set[str] = set()

    def _reason_to_stop(self, session_id: str, proxy_name: str, limit: int = MAX_GROWTH_BYTES) -> str | None:
        if self._host_free() < MIN_HOST_FREE_BYTES:
            return "host_disk_almost_full"
        now = self._clock()
        self._last_measure.setdefault(session_id, now)
        try:
            result = self._docker(["exec", proxy_name, "df", "-Pk", "/"], timeout=10)
            used = parse_df_used_bytes(result.stdout)
        except Exception:
            if now - self._last_measure[session_id] >= MAX_UNMEASURED_SECONDS:
                return "disk_unmeasurable"
            return None
        self._last_measure[session_id] = now
        if used - self._baseline.setdefault(session_id, used) > limit:
            return "disk_limit_exceeded"
        return None

    def check(self, runtimes: list[Any]) -> None:
        active = {runtime.session_id for runtime in runtimes}
        for known in set(self._last_measure) - active:
            self._last_measure.pop(known, None)
            self._baseline.pop(known, None)
        for runtime in runtimes:
            if runtime.session_id not in self.blocked:
                reason = self._reason_to_stop(runtime.session_id, runtime.proxy_name,
                                              self.limits.get(runtime.container_name, MAX_GROWTH_BYTES))
                if reason is None:
                    continue
                self.blocked.add(runtime.session_id)
                self._on_error(RuntimeError(f"workspace_stopped_by_disk_guard:{reason}"))
            # Stop the writes at once; the supervisor then erases the volume and
            # reports the end of the session. Repeated until it has done so.
            self._docker(["rm", "-f", runtime.container_name], check=False)

    def run(self, stop_event: threading.Event, runtimes: Callable[[], list[Any]]) -> None:
        while not stop_event.wait(CHECK_INTERVAL_SECONDS):
            try:
                self.check(runtimes())
            except Exception as exc:
                self._on_error(exc)
