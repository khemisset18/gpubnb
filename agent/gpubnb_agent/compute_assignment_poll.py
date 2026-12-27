"""Opt-in polling of server-authorized lifecycle assignments for Compute."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

from .client import ApiClient, agent_request
from .compute_readiness import attest_compute_readiness
from .compute_release_journal import ComputeReleaseJournal, ComputeReleaseRecord
from .compute_rental_lifecycle import COMPUTE_RUNTIME_LOCK, ComputeRentalLifecycle, compute_session_label

_PHASES = {"PREPARING": 2, "READY": 1, "RUNNING": 1, "STOPPING": 0}
_DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
_MACHINE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_SAFE_CODE = re.compile(r"[a-z0-9_]{1,90}")
POLL_INTERVAL_SECONDS = 10
MAX_ASSIGNMENTS = 8


@dataclass(frozen=True)
class ComputeAssignment:
    session_id: str
    phase: str
    digest: str
    deadline_ms: int


def _assignments(response: dict[str, Any]) -> list[ComputeAssignment]:
    if not isinstance(response, dict) or not isinstance(response.get("assignments"), list):
        raise RuntimeError("compute_assignments_invalid")
    if len(response["assignments"]) > MAX_ASSIGNMENTS:
        raise RuntimeError("compute_assignments_too_many")
    assignments: list[ComputeAssignment] = []
    seen: set[str] = set()
    for item in response["assignments"]:
        if not isinstance(item, dict):
            raise RuntimeError("compute_assignment_invalid")
        sid, phase, digest, deadline = (
            item.get("sessionId"), item.get("phase"), item.get("admittedImageDigest"), item.get("deadlineMs")
        )
        compute_session_label(sid)
        if (sid in seen or not isinstance(phase, str) or phase not in _PHASES
                or not isinstance(digest, str) or not _DIGEST.fullmatch(digest)
                or type(deadline) is not int or not 1 <= deadline <= 2**53 - 1):
            raise RuntimeError("compute_assignment_invalid")
        seen.add(sid)
        assignments.append(ComputeAssignment(sid, phase, digest, deadline))
    return sorted(assignments, key=lambda a: _PHASES[a.phase])


def poll_compute_assignments(
    api: ApiClient,
    key: Any,
    machine_id: str,
    config: dict[str, Any],
    emit: Callable[[dict[str, Any]], None],
    *,
    stopping: Callable[[], bool],
    lifecycle: ComputeRentalLifecycle | None = None,
    release_journal: ComputeReleaseJournal | None = None,
) -> None:
    if config.get("computeLifecycleEnabled") is not True or stopping():
        return
    if not isinstance(machine_id, str) or not _MACHINE.fullmatch(machine_id):
        raise RuntimeError("compute_assignment_invalid_machine")
    base = f"/agent/compute/{machine_id}"
    assignments = _assignments(agent_request(api, key, machine_id, f"{base}/assignments", timeout=2))
    journal = release_journal or ComputeReleaseJournal()
    api_url = getattr(api, "api_url", None)
    secure_ack = isinstance(api_url, str) and urlsplit(api_url).scheme == "https"
    coordinator = lifecycle or ComputeRentalLifecycle()

    def confirm_release(record: ComputeReleaseRecord) -> None:
        if stopping() or not secure_ack or not record.local_claim_released:
            return
        sid = record.evidence.session_id
        response = agent_request(
            api, key, machine_id, f"{base}/sessions/{sid}/release-confirmed", "POST",
            {**record.evidence.to_payload(), "localClaimReleased": True}, timeout=2,
        )
        if response == {"accepted": True, "sessionId": sid, "resourceReleased": True} and all(
            response.get(key) is True for key in ("accepted", "resourceReleased")
        ):
            journal.remove(record)

    def advance_stop(sid: str) -> None:
        record = journal.get(sid) if secure_ack else None
        refenced = False
        if record is None or not record.local_claim_released:
            # With a journalled release and no claim left, refence() would take
            # the card again: only a claim that still exists may move forward.
            if record is None or coordinator.preemption.claims_for_session(sid):
                refenced = coordinator.refence(authority_snapshot(), sid, "STOPPING") is True
        if record is None or refenced:
            receipt = coordinator.prove_stopped(authority_snapshot(), sid)
            if stopping():
                return
            ack = agent_request(
                api, key, machine_id, f"{base}/sessions/{sid}/cleanup", "POST",
                receipt.to_payload(), timeout=2,
            )
            if (not secure_ack or stopping()
                    or ack != {"accepted": True, "sessionId": sid, "resourceReleased": False}
                    or ack.get("accepted") is not True or ack.get("resourceReleased") is not False):
                return
            previous, record = record, ComputeReleaseRecord(receipt, local_claim_released=False)
            if previous is None:
                journal.put(record)
            else:
                journal.supersede(record)
        if not record.local_claim_released:
            if stopping():
                return
            # Rechecks exact claim and an empty runtime before removing the
            # local fence. If this crashes before the next journal write, a
            # missing claim on retry is deliberately not treated as proof.
            receipt = coordinator.release_after_server_ack(authority_snapshot(), sid, record.evidence)
            record = ComputeReleaseRecord(receipt, local_claim_released=True)
            journal.put(record)
        coordinator.verify_local_release(authority_snapshot(), sid, record.evidence)
        confirm_release(record)

    def authority_snapshot() -> dict[str, Any]:
        return agent_request(api, key, machine_id, f"/agent/mining/{machine_id}/rental-authority", timeout=2)

    for assignment in assignments:
        if stopping():
            return
        phase, sid, deadline = assignment.phase, assignment.session_id, assignment.deadline_ms
        if phase != "STOPPING" and time.time() * 1000 >= deadline:
            continue
        try:
            if phase in {"READY", "RUNNING"}:
                # The server's existing rental authority extends only its exact
                # lease; do not preempt or sample a GPU running a renter job.
                snapshot = authority_snapshot()
                if COMPUTE_RUNTIME_LOCK.acquire(blocking=False):
                    try:
                        coordinator.refence(snapshot, sid, phase)
                    finally:
                        COMPUTE_RUNTIME_LOCK.release()
                coordinator.verify_active_claim(snapshot, sid, phase)
                continue
            if not COMPUTE_RUNTIME_LOCK.acquire(blocking=False):
                # Stop is persisted server-side, prevents new claims, and
                # cancels any current job via its existing leased control API.
                # Never attest an empty inventory over a launch in flight.
                continue
            try:
                if phase == "PREPARING":
                    coordinator.refence(authority_snapshot(), sid, phase)
                    attest_compute_readiness(
                        api, key, machine_id, sid, config, admitted_image_digest=assignment.digest,
                        deadline_ms=deadline, lifecycle=coordinator, stopping=stopping,
                    )
                else:
                    advance_stop(sid)
            finally:
                COMPUTE_RUNTIME_LOCK.release()
        except Exception as exc:
            code = str(exc)
            emit({"event": "compute_assignment_error", "phase": phase,
                  "errorCode": code if _SAFE_CODE.fullmatch(code) else type(exc).__name__})

    # Phase 2 might have committed while its response was lost. Retry only
    # already-journaled local releases if the assignment is no longer present.
    # This branch never touches local claims; the server must check the fence.
    if secure_ack and not stopping():
        active_ids = {assignment.session_id for assignment in assignments}
        for sid, record in journal.records().items():
            if stopping():
                return
            if sid not in active_ids and record.local_claim_released:
                try:
                    confirm_release(record)
                except Exception as exc:
                    emit({"event": "compute_release_confirm_error", "type": type(exc).__name__})
