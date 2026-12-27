"""Opt-in client for the exact Compute candidate readiness check.

No startup or command registration calls this module. The caller must take
configuration and the admitted digest/deadline from trusted local settings
and an authenticated server assignment. Only the server can set READY.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from .client import ApiClient, agent_request
from .compute_batch import MAX_JOB_SECONDS, run_compute_batch, validate_compute_image_binding
from .compute_rental_lifecycle import ComputeRentalLifecycle, compute_session_label
from .gpu_rental_preemption import RentalResourceSpec

_MACHINE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def attest_compute_readiness(
    api: ApiClient,
    key: Any,
    machine_id: str,
    session_id: str,
    config: dict[str, Any],
    *,
    admitted_image_digest: str,
    deadline_ms: int,
    lifecycle: ComputeRentalLifecycle | None = None,
    stopping: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Hold the exact card, test 1+2 on CUDA, attest after verified cleanup."""
    if not isinstance(machine_id, str) or not _MACHINE_ID.fullmatch(machine_id):
        raise RuntimeError("compute_readiness_invalid_machine")
    compute_session_label(session_id)
    image = config.get("computeBatchImage")
    if not isinstance(image, str) or not isinstance(admitted_image_digest, str):
        raise RuntimeError("compute_readiness_image_not_configured")
    validate_compute_image_binding(image, admitted_image_digest)

    # A clock rollback cannot turn a time-limited assignment into a longer one.
    if type(deadline_ms) is not int or not 0 <= deadline_ms <= 2**53 - 1:
        raise RuntimeError("compute_readiness_invalid_deadline")
    deadline = deadline_ms / 1000
    monotonic_deadline = time.monotonic() + (deadline - time.time())

    def checkpoint(reserve_seconds: float = 0) -> None:
        if stopping is not None and stopping():
            raise RuntimeError("compute_readiness_agent_stopping")
        if min(deadline - time.time(), monotonic_deadline - time.monotonic()) <= reserve_seconds:
            raise RuntimeError("compute_readiness_deadline_reached")

    def get_authority() -> dict[str, Any]:
        checkpoint()
        authority = agent_request(api, key, machine_id, f"/agent/mining/{machine_id}/rental-authority", timeout=2)
        checkpoint()
        return authority

    coordinator = lifecycle or ComputeRentalLifecycle()
    checkpoint(MAX_JOB_SECONDS)
    resource: RentalResourceSpec = coordinator.hold_for_session(get_authority(), session_id)

    def verify_claim() -> None:
        if coordinator.verify_preparation_claim(get_authority(), session_id) != resource:
            raise RuntimeError("compute_readiness_authority_changed")

    def before_run() -> None:
        verify_claim()
        checkpoint(MAX_JOB_SECONDS)

    # This probationary probe never evaluates tenant-supplied code or data.
    outcome = run_compute_batch(
        {"operation": "vector-add-i32", "a": [1], "b": [2]},
        image=image,
        admitted_image_digest=admitted_image_digest,
        leased_gpu_uuid=resource.hardware_uuid,
        before_run=before_run,
        checkpoint=checkpoint,
        session_id=session_id,
    )
    values = outcome.get("values")
    if (outcome.get("operation") != "vector-add-i32"
        or not isinstance(values, list) or len(values) != 1 or type(values[0]) is not int or values[0] != 3
        or type(outcome.get("gpuMemoryBytes")) is not int or outcome["gpuMemoryBytes"] != 12
        or outcome.get("containerCleaned") is not True):
        raise RuntimeError("compute_readiness_probe_unverified")

    # Re-check all session Docker resources, physical quiescence and the exact
    # persisted claim after the isolated container has returned a valid result.
    # No release or restart happens here, including when a request fails.
    verify_claim()
    checkpoint()
    return agent_request(
        api, key, machine_id, f"/agent/compute/{machine_id}/sessions/{session_id}/ready", "POST",
        {
            "resourceId": resource.resource_id,
            "hardwareUuid": resource.hardware_uuid,
            "holderId": resource.holder_id,
            "leaseId": resource.lease_id,
            "fencingToken": resource.fencing_token,
            "imageDigest": admitted_image_digest,
            "gpuQuiescent": True,
            "proofResult": {
                "operation": "vector-add-i32", "values": [3], "gpuMemoryBytes": 12,
                "containerCleaned": True,
            },
        },
        timeout=2,
    )
