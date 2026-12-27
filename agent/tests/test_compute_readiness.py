from __future__ import annotations

import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from nacl.signing import SigningKey

from gpubnb_agent.compute_readiness import attest_compute_readiness
from gpubnb_agent.compute_rental_lifecycle import ComputeRentalLifecycle
from gpubnb_agent.gpu_rental_preemption import RentalClaimStore, RentalPreemptionSupervisor
from gpubnb_agent.gpu_resource_supervisor import GpuBinding, GpuResourceSupervisor, RuntimeStore
from test_compute_rental_lifecycle import CARD_A, RESOURCE_A, SESSION, authority
from test_gpu_rental_preemption import FakeInspector, FakeProbe

MACHINE = "machine_compute_fixture"
DIGEST = "sha256:" + "d" * 64
IMAGE = "ghcr.io/khemisset18/compute-batch@" + DIGEST
RESULT = {"operation": "vector-add-i32", "values": [3], "gpuMemoryBytes": 12, "containerCleaned": True}
READY = f"/agent/compute/{MACHINE}/sessions/{SESSION}/ready"


class ComputeReadinessTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.claims = RentalClaimStore(base / "rental.json")
        self.probe = FakeProbe()
        mining = GpuResourceSupervisor(
            store=RuntimeStore(base / "runtime.json"), inspector=FakeInspector(),
            binding_resolver=lambda hardware: GpuBinding(hardware, "65:00", 300.0, 100.0),
        )
        self.inventory = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        self.lifecycle = ComputeRentalLifecycle(
            RentalPreemptionSupervisor(mining=mining, claims=self.claims, probe=self.probe), self.inventory,
        )
        self.api = Mock()
        self.api.request.side_effect = self.interact
        self.key = SigningKey.generate()
        self.requests = []
        self.authority = authority()

    def interact(self, path, method, body, headers, timeout):
        self.requests.append((path, method, body, headers, timeout))
        if path == f"/agent/mining/{MACHINE}/rental-authority":
            self.assertEqual(method, "GET")
            return self.authority
        self.assertEqual(path, READY)
        self.assertEqual(method, "POST")
        return {"ok": True}

    def run_ready(self, **overrides):
        args = {
            "admitted_image_digest": DIGEST,
            "deadline_ms": int(time.time() * 1000) + 60_000,
            "lifecycle": self.lifecycle,
            "config": {"computeBatchImage": IMAGE},
        } | overrides
        return attest_compute_readiness(self.api, self.key, MACHINE, SESSION, **args)

    def simulate_probe(self, payload, **kwargs):
        self.assertEqual(payload, {"operation": "vector-add-i32", "a": [1], "b": [2]})
        self.assertEqual(kwargs["image"], IMAGE)
        self.assertEqual(kwargs["admitted_image_digest"], DIGEST)
        self.assertEqual(kwargs["leased_gpu_uuid"], CARD_A)
        self.assertEqual(kwargs["session_id"], SESSION)
        self.assertEqual(self.claims.load()[RESOURCE_A].state, "RENTAL_ACTIVE")
        kwargs["before_run"]()
        kwargs["checkpoint"]()
        return RESULT.copy()

    def test_posts_signed_exact_proof_and_leaves_claim_active(self):
        with patch("gpubnb_agent.compute_readiness.run_compute_batch", side_effect=self.simulate_probe) as run:
            self.assertEqual(self.run_ready(), {"ok": True})
        run.assert_called_once()
        self.assertEqual([x[1] for x in self.requests], ["GET", "GET", "GET", "POST"])
        path, method, body, headers, timeout = self.requests[-1]
        self.assertEqual(path, READY)
        self.assertEqual(method, "POST")
        self.assertEqual(timeout, 2)
        self.assertEqual(body, {
            "resourceId": RESOURCE_A, "hardwareUuid": CARD_A, "holderId": f"rental:{SESSION}",
            "leaseId": "lease_compute_fixture", "fencingToken": "9", "imageDigest": DIGEST,
            "gpuQuiescent": True, "proofResult": RESULT,
        })
        self.assertIn("x-agent-signature", headers)
        self.assertIn("x-agent-signature-v2", headers)
        self.assertEqual(self.probe.calls, [CARD_A, CARD_A, CARD_A])
        self.assertEqual(self.claims.load()[RESOURCE_A].state, "RENTAL_ACTIVE")

    def test_invalid_pin_or_expiring_request_does_not_hold_or_contact_api(self):
        for overrides, code in (
            ({"config": {}}, "compute_readiness_image_not_configured"),
            ({"admitted_image_digest": "sha256:" + "e" * 64}, "compute_batch_image_not_admitted"),
            ({"deadline_ms": int(time.time() * 1000) + 10_000}, "compute_readiness_deadline_reached"),
        ):
            with self.subTest(overrides=overrides), self.assertRaisesRegex((RuntimeError, ValueError), code):
                self.run_ready(**overrides)
        self.api.request.assert_not_called()
        self.assertEqual(self.claims.load(), {})

    def test_stale_authority_after_cleanup_prevents_attestation_without_releasing(self):
        def probe(payload, **kwargs):
            result = self.simulate_probe(payload, **kwargs)
            self.authority = authority(generation=10)
            return result
        with patch("gpubnb_agent.compute_readiness.run_compute_batch", side_effect=probe):
            with self.assertRaisesRegex(RuntimeError, "compute_rental_claim_conflict"):
                self.run_ready()
        self.assertFalse(any(path == READY for path, *_ in self.requests))
        self.assertEqual(self.claims.load()[RESOURCE_A].fencing_token, "9")

    def test_invalid_result_or_unproven_session_cleanup_cannot_post(self):
        def probe(result_overrides, leftover):
            def run(payload, **kwargs):
                result = self.simulate_probe(payload, **kwargs)
                if leftover:
                    self.inventory.return_value = subprocess.CompletedProcess([], 0, "orphan\n", "")
                return result | result_overrides
            return run
        for overrides, leftover, code in (
            ({"values": [42]}, False, "compute_readiness_probe_unverified"),
            ({"containerCleaned": False}, False, "compute_readiness_probe_unverified"),
            ({}, True, "compute_rental_runtime_not_proven_absent"),
        ):
            with self.subTest(overrides=overrides, leftover=leftover), patch(
                "gpubnb_agent.compute_readiness.run_compute_batch", side_effect=probe(overrides, leftover),
            ), self.assertRaisesRegex(RuntimeError, code):
                self.run_ready()
        self.assertFalse(any(path == READY for path, *_ in self.requests))
        self.assertEqual(self.claims.load()[RESOURCE_A].state, "RENTAL_ACTIVE")

    def test_missing_claim_during_probe_is_not_recreated(self):
        def probe(payload, **kwargs):
            result = self.simulate_probe(payload, **kwargs)
            self.claims.save({})
            return result
        with patch("gpubnb_agent.compute_readiness.run_compute_batch", side_effect=probe):
            with self.assertRaisesRegex(RuntimeError, "compute_rental_claim_missing_or_ambiguous"):
                self.run_ready()
        self.assertFalse(any(path == READY for path, *_ in self.requests))
        self.assertEqual(self.claims.load(), {})
