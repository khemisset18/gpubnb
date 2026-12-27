"""Opt-in prototype for session-wide Compute GPU ownership.

Nothing registers or calls this coordinator by default. A future host
reconciler must pass fresh authenticated rental authority, close batch
dispatch and drain in-flight launches before requesting a STOPPING receipt.
This module never renews/release server leases or starts any miner.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import threading
from dataclasses import dataclass
from typing import Any, Callable

from .gpu_rental_preemption import (
    RentalClaimRecord,
    RentalPreemptionSupervisor,
    RentalResourceSpec,
    _resource_transition_lock,
    parse_rental_authority_sessions,
    resolve_session_resources,
)
from .platform_info import run_command

_LABEL = "io.gpubnb.compute.session"
_UUID = re.compile(r"GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_SESSION = re.compile(r"[A-Za-z0-9_-]{1,128}")
DockerRun = Callable[[list[str]], subprocess.CompletedProcess[str]]
# The existing Host dispatches one Docker job at a time. Share a local
# barrier between COMPUTE_BATCH and Compute preparation/cleanup, including
# between the HTTP fallback and QUIC wake path through run_next_job.
COMPUTE_RUNTIME_LOCK = threading.Lock()


def compute_session_label(session_id: str) -> str:
    if not isinstance(session_id, str) or not _SESSION.fullmatch(session_id):
        raise RuntimeError("compute_rental_invalid_session")
    return f"{_LABEL}={hashlib.sha256(session_id.encode('ascii')).hexdigest()}"


def _docker_inventory(args: list[str]) -> subprocess.CompletedProcess[str]:
    return run_command(["docker", *args], timeout=15)


def _require_exact_claim(claim: RentalClaimRecord, spec: RentalResourceSpec) -> None:
    if ((claim.session_id, claim.resource_id, claim.hardware_uuid.casefold(), claim.runtime_generation,
         claim.holder_id, claim.lease_id, claim.fencing_token)
            != (spec.session_id, spec.resource_id, spec.hardware_uuid.casefold(), spec.runtime_generation,
                spec.holder_id, spec.lease_id, spec.fencing_token)):
        raise RuntimeError("compute_rental_claim_conflict")


def _exact_resource(authority_payload: dict[str, Any], session_id: str,
                    phase: str) -> RentalResourceSpec:
    compute_session_label(session_id)
    authority = parse_rental_authority_sessions(authority_payload)
    specs = resolve_session_resources(authority, session_id)
    if authority[session_id]["status"] != phase:
        raise RuntimeError("compute_rental_wrong_phase")
    if len(specs) != 1 or not _UUID.fullmatch(specs[0].hardware_uuid):
        raise RuntimeError("compute_rental_requires_exact_gpu")
    return specs[0]


@dataclass(frozen=True)
class ComputeCleanupEvidence:
    session_id: str
    resource_id: str
    holder_id: str
    lease_id: str
    fencing_token: str
    runtime_absent: bool
    session_storage_absent: bool
    gpu_quiescent: bool

    def to_payload(self) -> dict[str, str | bool]:
        return {
            "sessionId": self.session_id, "resourceId": self.resource_id,
            "holderId": self.holder_id, "leaseId": self.lease_id, "fencingToken": self.fencing_token,
            "runtimeAbsent": self.runtime_absent, "sessionStorageAbsent": self.session_storage_absent,
            "gpuQuiescent": self.gpu_quiescent,
        }


class ComputeRentalLifecycle:
    def __init__(self, preemption: RentalPreemptionSupervisor | None = None,
                 docker_run: DockerRun | None = None) -> None:
        self.preemption = preemption or RentalPreemptionSupervisor()
        self.docker_run = docker_run or _docker_inventory

    def _none_found(self, query: list[str]) -> bool:
        try:
            inventory = self.docker_run(query)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return False
        return inventory.returncode == 0 and not inventory.stdout.strip()

    def _require_runtime_absent(self, session_id: str) -> None:
        label = "label=" + compute_session_label(session_id)
        # Read-only: never recreate, kill or remove unattributed resources.
        if not self._none_found(["ps", "-a", "--filter", label, "--format", "{{.ID}}"]):
            raise RuntimeError("compute_rental_runtime_not_proven_absent")
        if not self._none_found(["volume", "ls", "--filter", label, "--format", "{{.Name}}"]):
            raise RuntimeError("compute_rental_storage_not_proven_absent")
        if not self._none_found(["network", "ls", "--filter", label, "--format", "{{.ID}}"]):
            raise RuntimeError("compute_rental_runtime_not_proven_absent")

    def hold_for_session(self, authority_payload: dict[str, Any], session_id: str) -> RentalResourceSpec:
        """Reserve the local card from PREPARING until the entire session stops."""
        spec = _exact_resource(authority_payload, session_id, "PREPARING")
        with _resource_transition_lock(spec.resource_id):
            owned = self.preemption.claims_for_session(session_id)
            if len(owned) > 1:
                raise RuntimeError("compute_rental_claim_conflict")
            if owned:
                _require_exact_claim(owned[0], spec)
                if owned[0].state == "RENTAL_ACTIVE":
                    self._require_runtime_absent(session_id)
                    self.preemption.probe.prove(spec.hardware_uuid)
                    return spec
            self._require_runtime_absent(session_id)
            self.preemption.preempt_for_rental(spec)
            self.preemption.mark_rental_active(spec)
        return spec

    def refence(self, authority_payload: dict[str, Any], session_id: str, phase: str) -> bool:
        """Carry the local claim over to the lease the server holds now.

        The server lease lasts 30 seconds. After a longer outage (agent restart,
        sleep, network), the same session gets a new lease with a higher fence,
        and the persisted claim no longer matches. The card stayed reserved for
        this session in PostgreSQL the whole time, so the claim may follow, but
        only for the same session, card and holder, only forward, and only after
        proving again that nothing of this session runs and the card is idle.

        A session stopped before the agent ever held the card has no claim; it is
        held now, through the normal preemption, so its cleanup can be proven.
        The caller must not ask for this while a release is journalled.
        Returns True when the claim changed.
        """
        spec = _exact_resource(authority_payload, session_id, phase)
        with _resource_transition_lock(spec.resource_id):
            claims = self.preemption.claims_for_session(session_id)
            if len(claims) > 1:
                raise RuntimeError("compute_rental_claim_missing_or_ambiguous")
            if not claims:
                if phase != "STOPPING" or spec.resource_id in self.preemption.claims.load():
                    return False
                self._require_runtime_absent(session_id)
            else:
                claim = claims[0]
                if ((claim.resource_id, claim.hardware_uuid.casefold(), claim.holder_id)
                        != (spec.resource_id, spec.hardware_uuid.casefold(), spec.holder_id)
                        or claim.state == "QUARANTINED"
                        or claim.runtime_generation > spec.runtime_generation):
                    return False
                if claim.runtime_generation == spec.runtime_generation:
                    if claim.lease_id != spec.lease_id or claim.state == "RENTAL_ACTIVE":
                        return False
                self._require_runtime_absent(session_id)
                # Crash marker: a retry resumes this exact fenced transition.
                self.preemption._write_claim(spec, "PREEMPTING")
            self.preemption.preempt_for_rental(spec)
            self.preemption.mark_rental_active(spec)
        return True

    def verify_preparation_claim(self, authority_payload: dict[str, Any], session_id: str) -> RentalResourceSpec:
        """Re-prove readiness conditions without replacing or releasing a claim."""
        spec = _exact_resource(authority_payload, session_id, "PREPARING")
        with _resource_transition_lock(spec.resource_id):
            claims = self.preemption.claims_for_session(session_id)
            if len(claims) != 1:
                raise RuntimeError("compute_rental_claim_missing_or_ambiguous")
            _require_exact_claim(claims[0], spec)
            if claims[0].state != "RENTAL_ACTIVE":
                raise RuntimeError("compute_rental_claim_not_active")
            self._require_runtime_absent(session_id)
            self.preemption.probe.prove(spec.hardware_uuid)
        return spec

    def verify_active_claim(self, authority_payload: dict[str, Any], session_id: str,
                            phase: str) -> RentalResourceSpec:
        """Check steady-state authority without disturbing an active GPU job."""
        if phase not in {"READY", "RUNNING"}:
            raise RuntimeError("compute_rental_wrong_phase")
        spec = _exact_resource(authority_payload, session_id, phase)
        with _resource_transition_lock(spec.resource_id):
            claims = self.preemption.claims_for_session(session_id)
            if len(claims) != 1:
                raise RuntimeError("compute_rental_claim_missing_or_ambiguous")
            _require_exact_claim(claims[0], spec)
            if claims[0].state != "RENTAL_ACTIVE":
                raise RuntimeError("compute_rental_claim_not_active")
        return spec

    def prove_stopped(self, authority_payload: dict[str, Any], session_id: str) -> ComputeCleanupEvidence:
        """Prove cleanup with the persisted claim still holding the GPU."""
        spec = _exact_resource(authority_payload, session_id, "STOPPING")
        with _resource_transition_lock(spec.resource_id):
            claims = self.preemption.claims_for_session(session_id)
            if len(claims) != 1:
                raise RuntimeError("compute_rental_claim_missing_or_ambiguous")
            _require_exact_claim(claims[0], spec)
            if claims[0].state not in {"QUIESCENT", "RENTAL_ACTIVE"}:
                raise RuntimeError("compute_rental_claim_not_releasable")
            self._require_runtime_absent(session_id)
            self.preemption.probe.prove(spec.hardware_uuid)
            return ComputeCleanupEvidence(
                session_id=session_id, resource_id=spec.resource_id,
                holder_id=spec.holder_id, lease_id=spec.lease_id, fencing_token=spec.fencing_token,
                runtime_absent=True, session_storage_absent=True, gpu_quiescent=True,
            )

    def verify_local_release(self, authority_payload: dict[str, Any], session_id: str,
                             evidence: ComputeCleanupEvidence) -> None:
        """Check a previously persisted release, never infer it from absence."""
        spec = _exact_resource(authority_payload, session_id, "STOPPING")
        # The lease may have been renewed under a higher fence for this same
        # session while the confirmation was in flight; it can never go back.
        same_fence = (evidence.lease_id, evidence.fencing_token) == (spec.lease_id, spec.fencing_token)
        if ((evidence.session_id, evidence.resource_id, evidence.holder_id)
                != (session_id, spec.resource_id, spec.holder_id)
                or not (same_fence or int(evidence.fencing_token) < spec.runtime_generation)):
            raise RuntimeError("compute_rental_cleanup_receipt_mismatch")
        with _resource_transition_lock(spec.resource_id):
            if (self.preemption.claims_for_session(session_id)
                    or spec.resource_id in self.preemption.claims.load()):
                raise RuntimeError("compute_rental_local_release_not_proven")
            self._require_runtime_absent(session_id)
            self.preemption.probe.prove(spec.hardware_uuid)

    def release_after_server_ack(self, authority_payload: dict[str, Any], session_id: str,
                                 accepted_evidence: ComputeCleanupEvidence) -> ComputeCleanupEvidence:
        """Drop only the local claim after the server has accepted that evidence.

        Caller must obtain an authenticated acknowledgement for this exact
        receipt *while dispatch stays closed*. The server must retain its
        allocation/fence until it receives confirmation of local release.
        A lost acknowledgement/crash requires reconciliation, never resumption.
        """
        spec = _exact_resource(authority_payload, session_id, "STOPPING")
        # release_after_cleanup also acquires these RLocks in this order.
        with self.preemption._lock, _resource_transition_lock(spec.resource_id):
            if self.prove_stopped(authority_payload, session_id) != accepted_evidence:
                raise RuntimeError("compute_rental_cleanup_receipt_mismatch")
            released = self.preemption.release_after_cleanup(session_id, expected_spec=spec)
            if len(released) != 1:
                raise RuntimeError("compute_rental_local_release_not_proven")
            _require_exact_claim(released[0], spec)
        return accepted_evidence
