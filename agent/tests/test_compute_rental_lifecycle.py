from __future__ import annotations

import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from gpubnb_agent.compute_rental_lifecycle import ComputeRentalLifecycle, compute_session_label
from gpubnb_agent.execution_control import ExecutionControlError
from gpubnb_agent.gpu_rental_preemption import RentalClaimStore, RentalPreemptionSupervisor
from gpubnb_agent.gpu_resource_supervisor import GpuBinding, GpuResourceSupervisor, ProcessIdentity, RuntimeRecord, RuntimeStore
from test_gpu_rental_preemption import FakeInspector, FakeProbe

SESSION = "session_gpubnb_compute"
CARD_A = "GPU-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CARD_B = "GPU-bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
RESOURCE_A = "resource_00000001"
RESOURCE_B = "resource_00000002"


def authority(state="PREPARING", generation=9, hardware=CARD_A):
    return {"protocolVersion": 1, "sessions": [{
        "sessionId": SESSION, "status": state,
        "resources": [{
            "resourceId": RESOURCE_A, "hardwareUuid": hardware, "vendor": "NVIDIA",
            "lease": {
                "resourceId": RESOURCE_A, "holderId": f"rental:{SESSION}",
                "leaseId": "lease_compute_fixture", "fencingToken": str(generation),
            },
        }],
    }]}


class ComputeRentalLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.claim_path = base / "rental.json"
        self.runtime_path = base / "runtime.json"
        self.inspector = FakeInspector()
        self.probe = FakeProbe()
        self.out = {}
        self.commands = []
        self.one = ProcessIdentity(1101, "/approved/miner", "creation-a")
        self.two = ProcessIdentity(1102, "/approved/miner", "creation-b")
        self.inspector.identities = {self.one.pid: self.one, self.two.pid: self.two}
        self.runtime_store = RuntimeStore(self.runtime_path)
        self.runtime_store.save({
            resource: RuntimeRecord(
                resource_id=resource, hardware_uuid=card, runtime_generation=generation,
                state="MINING", pid=process.pid, executable_path=process.executable_path,
                process_creation_token=process.creation_token,
            ) for resource, card, generation, process in (
                (RESOURCE_A, CARD_A, 7, self.one), (RESOURCE_B, CARD_B, 8, self.two),
            )
        })
        self.lifecycle = self.restart()

    def restart(self):
        mining = GpuResourceSupervisor(
            store=RuntimeStore(self.runtime_path), inspector=self.inspector,
            binding_resolver=lambda hardware: GpuBinding(hardware, "65:00", 300.0, 100.0),
        )
        return ComputeRentalLifecycle(
            RentalPreemptionSupervisor(mining=mining, claims=RentalClaimStore(self.claim_path), probe=self.probe),
            docker_run=self.inventory,
        )

    def inventory(self, command):
        self.commands.append(command)
        self.assertIn("label=" + compute_session_label(SESSION), command)
        self.assertIn("--filter", command)
        code, stdout = self.out.get(command[0], (0, ""))
        return subprocess.CompletedProcess(command, code, stdout, "")

    def test_exact_card_only_and_retains_claim_across_restart(self):
        spec = self.lifecycle.hold_for_session(authority(), SESSION)
        self.assertEqual(spec.hardware_uuid, CARD_A)
        self.assertEqual(self.inspector.terminated, [self.one])
        self.assertEqual(self.inspector.identities[self.two.pid], self.two)
        self.lifecycle = self.restart()
        self.assertEqual(self.lifecycle.hold_for_session(authority(), SESSION), spec)
        self.assertEqual(self.inspector.terminated, [self.one])
        self.assertEqual(self.runtime_store.load()[RESOURCE_A].state, "STOPPED")
        self.assertEqual(self.runtime_store.load()[RESOURCE_B].state, "MINING")
        self.assertEqual(self.lifecycle.preemption.claims_for_session(SESSION)[0].state, "RENTAL_ACTIVE")

    def test_stop_attests_but_never_restarts_miner_and_only_server_ack_drops_claim(self):
        self.lifecycle.hold_for_session(authority(), SESSION)
        receipt = self.lifecycle.prove_stopped(authority("STOPPING"), SESSION)
        self.assertTrue(receipt.runtime_absent)
        self.assertTrue(receipt.session_storage_absent)
        self.assertTrue(receipt.gpu_quiescent)
        self.assertEqual(receipt.to_payload()["fencingToken"], "9")
        self.assertEqual(len(self.lifecycle.preemption.claims_for_session(SESSION)), 1)
        self.lifecycle = self.restart()
        self.assertEqual(self.lifecycle.release_after_server_ack(authority("STOPPING"), SESSION, receipt), receipt)
        self.assertEqual(self.lifecycle.preemption.claims_for_session(SESSION), [])
        self.assertEqual(self.runtime_store.load()[RESOURCE_A].state, "STOPPED")
        self.assertEqual(self.runtime_store.load()[RESOURCE_B].state, "MINING")

    def test_refuses_stale_phase_fence_resource_or_ack(self):
        self.lifecycle.hold_for_session(authority(), SESSION)
        with self.assertRaisesRegex(RuntimeError, "compute_rental_wrong_phase"):
            self.lifecycle.prove_stopped(authority("RUNNING"), SESSION)
        with self.assertRaisesRegex(RuntimeError, "compute_rental_claim_conflict"):
            self.lifecycle.prove_stopped(authority("STOPPING", 12), SESSION)
        with self.assertRaisesRegex(RuntimeError, "compute_rental_claim_conflict"):
            self.lifecycle.prove_stopped(authority("STOPPING", hardware=CARD_B), SESSION)
        receipt = self.lifecycle.prove_stopped(authority("STOPPING"), SESSION)
        with self.assertRaisesRegex(RuntimeError, "compute_rental_cleanup_receipt_mismatch"):
            self.lifecycle.release_after_server_ack(authority("STOPPING"), SESSION, replace(receipt, fencing_token="8"))
        self.assertEqual(len(self.lifecycle.preemption.claims_for_session(SESSION)), 1)

    def test_cleanup_rechecks_inventory_after_ack_and_fails_closed(self):
        self.lifecycle.hold_for_session(authority(), SESSION)
        receipt = self.lifecycle.prove_stopped(authority("STOPPING"), SESSION)
        for resource, response in (("ps", (0, "existing")), ("volume", (0, "existing")),
                                   ("network", (0, "existing")), ("ps", (1, ""))):
            with self.subTest(resource=resource, response=response):
                self.out = {resource: response}
                with self.assertRaisesRegex(RuntimeError, r"_not_proven_absent"):
                    self.lifecycle.release_after_server_ack(authority("STOPPING"), SESSION, receipt)
                self.assertEqual(len(self.lifecycle.preemption.claims_for_session(SESSION)), 1)

    def test_no_quiescence_no_release_and_no_probe_with_preexisting_container(self):
        self.out = {"ps": (0, "existing")}
        with self.assertRaisesRegex(RuntimeError, "compute_rental_runtime_not_proven_absent"):
            self.lifecycle.hold_for_session(authority(), SESSION)
        self.assertEqual(self.probe.calls, [])
        self.assertEqual(self.inspector.terminated, [])
        self.out = {}
        self.lifecycle.hold_for_session(authority(), SESSION)
        self.probe.fail_for.add(CARD_A)
        with self.assertRaisesRegex(ExecutionControlError, "rental_gpu_compute_processes_present"):
            self.lifecycle.prove_stopped(authority("STOPPING"), SESSION)
        self.assertEqual(len(self.lifecycle.preemption.claims_for_session(SESSION)), 1)

    def test_refence_follows_the_same_session_after_a_lost_lease(self):
        self.lifecycle.hold_for_session(authority(), SESSION)
        self.lifecycle = self.restart()
        # Unchanged lease: nothing to do, and no probe on a card in service.
        self.probe.calls.clear()
        self.assertFalse(self.lifecycle.refence(authority("RUNNING"), SESSION, "RUNNING"))
        self.assertEqual(self.probe.calls, [])
        self.assertTrue(self.lifecycle.refence(authority("RUNNING", 12), SESSION, "RUNNING"))
        self.assertEqual(self.probe.calls, [CARD_A])
        self.lifecycle.verify_active_claim(authority("RUNNING", 12), SESSION, "RUNNING")
        receipt = self.lifecycle.prove_stopped(authority("STOPPING", 12), SESSION)
        self.assertEqual(receipt.fencing_token, "12")
        # The other card keeps mining and the miner of this one is not restarted.
        self.assertEqual(self.runtime_store.load()[RESOURCE_B].state, "MINING")
        self.assertEqual(self.runtime_store.load()[RESOURCE_A].state, "STOPPED")

    def test_refence_never_goes_back_changes_card_or_ignores_a_live_runtime(self):
        self.lifecycle.hold_for_session(authority(), SESSION)
        self.assertFalse(self.lifecycle.refence(authority("RUNNING", 8), SESSION, "RUNNING"))
        self.assertFalse(self.lifecycle.refence(authority("RUNNING", 12, CARD_B), SESSION, "RUNNING"))
        self.out = {"ps": (0, "existing")}
        with self.assertRaisesRegex(RuntimeError, "compute_rental_runtime_not_proven_absent"):
            self.lifecycle.refence(authority("RUNNING", 12), SESSION, "RUNNING")
        self.assertEqual(self.lifecycle.preemption.claims_for_session(SESSION)[0].fencing_token, "9")

    def test_refence_resumes_after_a_busy_card(self):
        self.lifecycle.hold_for_session(authority(), SESSION)
        self.probe.fail_for.add(CARD_A)
        with self.assertRaises(ExecutionControlError):
            self.lifecycle.refence(authority("RUNNING", 12), SESSION, "RUNNING")
        with self.assertRaisesRegex(RuntimeError, "compute_rental_claim_not_active"):
            self.lifecycle.verify_active_claim(authority("RUNNING", 12), SESSION, "RUNNING")
        self.probe.fail_for.clear()
        self.assertTrue(self.lifecycle.refence(authority("RUNNING", 12), SESSION, "RUNNING"))
        self.lifecycle.verify_active_claim(authority("RUNNING", 12), SESSION, "RUNNING")

    def test_session_stopped_before_the_card_was_held_can_prove_its_cleanup(self):
        self.assertFalse(self.lifecycle.refence(authority("RUNNING"), SESSION, "RUNNING"))
        self.assertTrue(self.lifecycle.refence(authority("STOPPING"), SESSION, "STOPPING"))
        self.assertTrue(self.lifecycle.prove_stopped(authority("STOPPING"), SESSION).gpu_quiescent)

    def test_released_card_is_verified_under_a_renewed_but_never_an_older_lease(self):
        self.lifecycle.hold_for_session(authority(), SESSION)
        receipt = self.lifecycle.prove_stopped(authority("STOPPING"), SESSION)
        self.lifecycle.release_after_server_ack(authority("STOPPING"), SESSION, receipt)
        self.lifecycle.verify_local_release(authority("STOPPING", 12), SESSION, receipt)
        with self.assertRaisesRegex(RuntimeError, "compute_rental_cleanup_receipt_mismatch"):
            self.lifecycle.verify_local_release(authority("STOPPING", 8), SESSION, receipt)
