from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gpubnb_agent.compute_assignment_poll import poll_compute_assignments
from gpubnb_agent.compute_release_journal import ComputeReleaseJournal, ComputeReleaseRecord
from gpubnb_agent.compute_rental_lifecycle import COMPUTE_RUNTIME_LOCK, ComputeCleanupEvidence

MACHINE = "machine_compute_fixture"
SESSION = "session_compute_fixture"
DIGEST = "sha256:" + "d" * 64
BASE = f"/agent/compute/{MACHINE}"
CLEANUP = f"{BASE}/sessions/{SESSION}/cleanup"
CONFIRM = f"{BASE}/sessions/{SESSION}/release-confirmed"
ACK = {"accepted": True, "sessionId": SESSION, "resourceReleased": False}
COMPLETE = ACK | {"resourceReleased": True}
RECEIPT = ComputeCleanupEvidence(
    SESSION, "resource_gpu_1", f"rental:{SESSION}", "lease_fixture_01", "9", True, True, True,
)


def assignment(phase, *, deadline=None):
    return {"sessionId": SESSION, "phase": phase, "admittedImageDigest": DIGEST,
            "deadlineMs": deadline if deadline is not None else int(time.time() * 1000) + 60_000}


class ComputeAssignmentPollTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "release-journal.json"
        self.journal = ComputeReleaseJournal(self.path)
        self.client = Mock(api_url="https://compute.example")
        self.lifecycle = Mock()
        self.lifecycle.prove_stopped.return_value = RECEIPT
        self.lifecycle.release_after_server_ack.side_effect = self.release_locally
        self.events = []
        self.records = []
        self.assignments = [assignment("STOPPING")]
        self.cleanup_response = ACK
        self.confirm_response = COMPLETE
        self.confirm_error = None

    def release_locally(self, *_):
        self.assertEqual(self.journal.get(SESSION), ComputeReleaseRecord(RECEIPT, False))
        return RECEIPT

    def request(self, api, key, machine, path, method="GET", body=None, timeout=None):
        self.assertEqual(machine, MACHINE)
        self.records.append((path, method, body))
        if path == BASE + "/assignments":
            return {"assignments": self.assignments}
        if path == f"/agent/mining/{MACHINE}/rental-authority":
            return {"mock": "authority"}
        if path == CLEANUP:
            self.assertEqual(body, RECEIPT.to_payload())
            return self.cleanup_response
        if path == CONFIRM:
            self.assertEqual(body, {**RECEIPT.to_payload(), "localClaimReleased": True})
            self.assertEqual(self.journal.get(SESSION), ComputeReleaseRecord(RECEIPT, True))
            if self.confirm_error:
                raise self.confirm_error
            return self.confirm_response
        raise AssertionError(path)

    def poll(self, *, config=None):
        with patch("gpubnb_agent.compute_assignment_poll.agent_request", side_effect=self.request):
            poll_compute_assignments(
                self.client, object(), MACHINE, config if config is not None else {"computeLifecycleEnabled": True},
                self.events.append, stopping=lambda: False,
                lifecycle=self.lifecycle, release_journal=ComputeReleaseJournal(self.path),
            )

    def test_feature_is_not_enabled_by_default_or_by_string_flag(self):
        for config in ({}, {"computeLifecycleEnabled": "true"}):
            self.poll(config=config)
        self.assertEqual(self.records, [])

    def test_preparing_only_dispatches_signed_readiness_with_exact_deadline(self):
        self.assignments = [assignment("PREPARING")]
        with patch("gpubnb_agent.compute_assignment_poll.attest_compute_readiness") as ready:
            self.poll()
        ready.assert_called_once()
        self.assertEqual(ready.call_args.args[3], SESSION)
        self.assertEqual(ready.call_args.kwargs["admitted_image_digest"], DIGEST)
        self.assertEqual(ready.call_args.kwargs["deadline_ms"], self.assignments[0]["deadlineMs"])

    def test_steady_state_refresh_never_preempts_or_runs_probe(self):
        for phase in ("READY", "RUNNING"):
            self.assignments = [assignment(phase)]
            self.poll()
            self.lifecycle.verify_active_claim.assert_called_with({"mock": "authority"}, SESSION, phase)
        self.lifecycle.hold_for_session.assert_not_called()
        self.lifecycle.prove_stopped.assert_not_called()

    def test_bad_assignments_or_expired_preparing_fail_closed(self):
        self.assignments = [assignment("PREPARING", deadline=1)]
        with patch("gpubnb_agent.compute_assignment_poll.attest_compute_readiness") as ready:
            self.poll()
            ready.assert_not_called()
            self.assignments = [assignment("PREPARING"), assignment("STOPPING")]
            with self.assertRaisesRegex(RuntimeError, "compute_assignment_invalid"):
                self.poll()
            ready.assert_not_called()
        self.lifecycle.prove_stopped.assert_not_called()

    def test_inflight_batch_blocks_cleanup_until_drain(self):
        with COMPUTE_RUNTIME_LOCK:
            self.poll()
        self.lifecycle.prove_stopped.assert_not_called()
        self.assertEqual([x[0] for x in self.records], [BASE + "/assignments"])

    def test_only_exact_https_cleanup_ack_can_trigger_phase_two(self):
        for ack in ({"accepted": 1, "sessionId": SESSION, "resourceReleased": False},
                    ACK | {"sessionId": "other"}, ACK | {"resourceReleased": True}):
            self.cleanup_response = ack
            self.poll()
        self.cleanup_response = ACK
        self.client.api_url = "http://localhost:3000"
        self.poll()
        self.lifecycle.release_after_server_ack.assert_not_called()
        self.assertIsNone(self.journal.get(SESSION))
        self.assertFalse(any(path == CONFIRM for path, *_ in self.records))

    def test_successful_handshake_rechecks_local_release_then_clears_durable_record(self):
        self.poll()
        self.lifecycle.prove_stopped.assert_called_once_with({"mock": "authority"}, SESSION)
        self.lifecycle.release_after_server_ack.assert_called_once_with({"mock": "authority"}, SESSION, RECEIPT)
        self.lifecycle.verify_local_release.assert_called_once_with({"mock": "authority"}, SESSION, RECEIPT)
        self.assertIsNone(self.journal.get(SESSION))

    def test_retries_confirm_after_restart_even_if_assignment_has_disappeared(self):
        self.confirm_error = RuntimeError("response_lost")
        self.poll()
        self.assertEqual(self.journal.get(SESSION), ComputeReleaseRecord(RECEIPT, True))
        self.confirm_error = None
        self.confirm_response = ACK
        self.assignments = []
        self.poll()
        self.assertEqual(self.journal.get(SESSION), ComputeReleaseRecord(RECEIPT, True))
        self.confirm_response = COMPLETE
        self.poll()
        self.lifecycle.release_after_server_ack.assert_called_once()
        self.assertEqual(sum(path == CONFIRM for path, *_ in self.records), 3)
        self.assertIsNone(self.journal.get(SESSION))

    def test_ambiguous_interruption_after_ack_before_recorded_release_does_not_confirm(self):
        self.journal.put(ComputeReleaseRecord(RECEIPT, False))
        self.lifecycle.release_after_server_ack.side_effect = RuntimeError("compute_rental_claim_missing_or_ambiguous")
        self.poll()
        self.assertFalse(any(path in (CONFIRM, CLEANUP) for path, *_ in self.records))
        self.assertEqual(self.journal.get(SESSION), ComputeReleaseRecord(RECEIPT, False))

    def test_evidence_of_an_expired_lease_is_replaced_before_release(self):
        old = ComputeCleanupEvidence(
            SESSION, "resource_gpu_1", f"rental:{SESSION}", "lease_fixture_00", "8", True, True, True)
        self.journal.put(ComputeReleaseRecord(old, False))
        self.lifecycle.refence.return_value = True
        self.poll()
        self.assertEqual(sum(path == CLEANUP for path, *_ in self.records), 1)
        self.assertIsNone(self.journal.get(SESSION))

    def test_released_claim_is_never_taken_again_for_a_journalled_session(self):
        self.lifecycle.preemption.claims_for_session.return_value = []
        self.journal.put(ComputeReleaseRecord(RECEIPT, False))
        self.poll()
        self.lifecycle.refence.assert_not_called()
