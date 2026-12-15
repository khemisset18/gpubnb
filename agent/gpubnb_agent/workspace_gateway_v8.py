"""Whole-GPU virtual machine sessions (Workspace ``vm-gpu``) on the gateway.

v8 adds one runtime kind under the qualified v2-v7 transport: a QEMU/KVM virtual
machine that receives the rented card through VFIO (vm_gpu_runtime.py). Every other
Workspace keeps its exact container lifecycle. For a vm-gpu session:

* the admitted "image" is the VM host tool, pinned by its SHA-256
  (vm_gpu_runtime.profile_reference), so the agent runs only the profile the
  admission authority admitted;
* the leased accelerator must be this host's card (``pci-<address>``); the
  container GPU-UUID binding of v5 does not apply (no GPU driver on the host);
* the renter's screen is the VM console, served by a 127.0.0.1 noVNC bridge that
  the existing HTTP/WebSocket relay reaches like any other Workspace port;
* stopping wipes the VM disk and UEFI variables and resets the card;
* a VM host may have no Docker at all: the container sweep is then skipped.
"""
from __future__ import annotations

import os
import sys
from typing import Any

from . import workspace_gateway as legacy
from . import workspace_gateway_v7 as protocol_v7
from . import vm_gpu_runtime as vm


class GatewaySupervisor(protocol_v7.GatewaySupervisor):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._vm_manager: vm.VmGpuRuntimeManager | None = None

    # -- the VM runtime manager exists only on a host configured for vm-gpu
    def _vm(self) -> vm.VmGpuRuntimeManager:
        if self._vm_manager is None:
            self._vm_manager = vm.VmGpuRuntimeManager(self.config)
        return self._vm_manager

    def _vm_session(self, session_id: str) -> bool:
        # On a host without Docker every session can only be a VM session.
        return vm.vm_gpu_enabled(self.config) and (self._vm().owns(session_id) or not vm.docker_available())

    @staticmethod
    def _as_runtime(runtime: vm.VmGpuRuntime) -> legacy.Runtime:
        # The relay only needs the loopback port; the names identify the VM and its
        # console bridge in registration (runtimeId) and liveness checks.
        return legacy.Runtime(runtime.session_id, runtime.runtime_id, runtime.console_id, "", "", runtime.port)

    def _workspace_image(self, workspace_slug: str) -> str:
        if workspace_slug == vm.VM_GPU_SLUG:
            return vm.profile_reference(self.config)
        return super()._workspace_image(workspace_slug)

    def _start_vm(self, session_id: str) -> legacy.Runtime:
        if os.name != "posix" or not sys.platform.startswith("linux"):
            raise RuntimeError("vm_gpu_requires_linux_kvm_host")
        manager = self._vm()
        specs = self._session_specs(session_id)
        manager.check_lease(None if specs is None else sorted(spec.hardware_uuid for spec in specs))
        # No miner can hold the card here: a VM host loads no GPU driver and
        # manager.start() refuses to boot the VM unless every function of the slot
        # is bound to vfio-pci, the only exclusion proof that applies to a card
        # without a host driver (the Windows miner guard of v5 does not).
        runtime = self._as_runtime(manager.start(session_id))
        self.runtimes[session_id] = runtime
        return runtime

    def _start_runtime(self, session_id: str, workspace_slug: str = "developer") -> legacy.Runtime:
        if workspace_slug == vm.VM_GPU_SLUG:
            return self._start_vm(session_id)
        return super()._start_runtime(session_id, workspace_slug)

    def _adopt_or_start_runtime(self, session_id: str, workspace_slug: str = "developer") -> legacy.Runtime:
        if workspace_slug == vm.VM_GPU_SLUG:
            # start() adopts a VM that survived an agent restart (same disk, same
            # renter) instead of recreating it.
            return self._start_vm(session_id)
        return super()._adopt_or_start_runtime(session_id, workspace_slug)

    def _container_running(self, name: str) -> bool:
        if name.startswith((vm.RUNTIME_PREFIX, vm.CONSOLE_PREFIX)) and self._vm_manager is not None:
            return self._vm_manager.is_running(name)
        return super()._container_running(name)

    def _stop_runtime(self, session_id: str) -> bool:
        if not self._vm_session(session_id):
            return super()._stop_runtime(session_id)
        self.host_tunnels.stop(session_id)
        self._close_session_channels(session_id)
        self.usage_last_report.pop(session_id, None)
        self.start_failures.pop(session_id, None)
        self.start_retry_at.pop(session_id, None)
        self.runtimes.pop(session_id, None)
        return self._vm().stop(session_id)

    def _sweep_orphaned_containers(self, desired_session_ids: set[str]) -> None:
        if vm.vm_gpu_enabled(self.config):
            for name in self._vm().sweep(desired_session_ids):
                for session_id, runtime in list(self.runtimes.items()):
                    if runtime.container_name == vm.RUNTIME_PREFIX + name:
                        self.runtimes.pop(session_id, None)
            if not vm.docker_available():
                return
        super()._sweep_orphaned_containers(desired_session_ids)


def install() -> None:
    """Add the vm-gpu runtime after the qualified v7 protocol layer."""
    if vm.VM_GPU_SLUG not in legacy.GATEWAY_WORKSPACE_SLUGS:
        legacy.GATEWAY_WORKSPACE_SLUGS = frozenset({*legacy.GATEWAY_WORKSPACE_SLUGS, vm.VM_GPU_SLUG})
    legacy.GatewaySupervisor = GatewaySupervisor
