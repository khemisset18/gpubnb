from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from gpubnb_agent.cli import run_next_job
from gpubnb_agent.compute_batch import _run_controlled
from gpubnb_agent.gpu_rental_preemption import parse_rental_authority_sessions, resolve_session_resources

IMAGE = "ghcr.io/khemisset18/compute-batch@sha256:" + "a" * 64
GPU = "GPU-12345678-2222-3333-4444-555555555555"
SESSION = "session_test"
PAYLOAD = {"operation": "vector-add-i32", "a": [1, -8], "b": [4, 2]}
RESULT = {"operation": "vector-add-i32", "elements": 2, "values": [5, -6], "gpuMemoryBytes": 24, "containerCleaned": True}


class BatchJobFlowTests(unittest.TestCase):
    def drive(self, *, session=None, config=None, cancelled=False, blocked=None, after_probe=None, deadline_seconds=90, missing_claim=False):
        job = {
            "id": "job_test", "type": "COMPUTE_BATCH", "attemptId": "attempt_test", "leaseToken": "a" * 43,
            "parameters": {
                "batch": PAYLOAD, "workspaceSlug": "compute",
                "deadlineAt": (datetime.now(timezone.utc) + timedelta(seconds=deadline_seconds)).isoformat(),
            },
            "workspaceSession": session if session is not None else {
                "id": SESSION, "admittedImageDigest": IMAGE.split("@")[1],
            },
        }
        authority = {
            "protocolVersion": 1,
            "sessions": [{
                "sessionId": SESSION, "status": "RUNNING", "blockedReason": blocked,
                "resources": [{
                    "resourceId": "resource_test01", "hardwareUuid": GPU, "vendor": "NVIDIA",
                    "lease": {
                        "resourceId": "resource_test01", "holderId": f"rental:{SESSION}",
                        "leaseId": "lease_test0000001", "fencingToken": "2",
                    },
                }],
            }],
        }
        reports = {}

        def request(_api, _key, _machine, path, method="GET", body=None, **_kwargs):
            reports.setdefault(path, []).append(body)
            if path == "/agent/jobs/next/machine_test":
                return job
            if path.endswith("/rental-authority"):
                return authority
            if path.endswith("/control"):
                self.assertEqual(body["attemptId"], job["attemptId"])
                self.assertEqual(body["leaseToken"], job["leaseToken"])
                return {"cancelRequested": cancelled}
            return {"ok": True}

        def runner(payload, *, image, admitted_image_digest, leased_gpu_uuid, before_run, checkpoint, session_id):
            self.assertEqual(session_id, SESSION)
            self.assertEqual(payload, PAYLOAD)
            self.assertEqual(image, IMAGE)
            self.assertEqual(admitted_image_digest, IMAGE.split("@")[1])
            self.assertEqual(leased_gpu_uuid, GPU)
            before_run()
            checkpoint()
            return RESULT

        def verify(raw, sid, phase):
            if missing_claim:
                raise RuntimeError("compute_rental_claim_missing_or_ambiguous")
            authority = parse_rental_authority_sessions(raw)
            self.assertEqual(authority[sid]["status"], phase)
            return resolve_session_resources(authority, sid)[0]

        with patch("gpubnb_agent.cli.agent_request", side_effect=request), patch(
            "gpubnb_agent.cli.NvidiaGpuQuiescenceProbe",
        ) as probe, patch("gpubnb_agent.cli.run_compute_batch", side_effect=runner) as run, patch(
            "gpubnb_agent.cli.ComputeRentalLifecycle",
        ) as lifecycle:
            lifecycle.return_value.verify_active_claim.side_effect = verify
            if after_probe:
                probe.return_value.prove.side_effect = after_probe
            run_next_job(Mock(), object(), "machine_test",
                         config if config is not None else {"computeBatchImage": IMAGE, "computeLifecycleEnabled": True},
                         event_sink=lambda _: None)
        return reports, run, probe.return_value.prove

    def test_batch_uses_separate_image_and_lease_and_reports_only_after_cleanup(self):
        requests, run, prove = self.drive()
        run.assert_called_once()
        self.assertEqual([call.args for call in prove.call_args_list], [(GPU,), (GPU,)])
        metrics = requests["/agent/jobs/job_test/complete"][-1]["result"]["metrics"]
        self.assertEqual(json.loads(metrics["valuesJson"]), [5, -6])
        self.assertTrue(metrics["containerCleaned"])
        self.assertTrue(metrics["gpuQuiescent"])
        self.assertNotIn("/agent/jobs/job_test/finalize-proof", requests)
        self.assertFalse(any(path.endswith("/release") for path in requests))

    def test_invalid_claim_expired_or_cancelled_job_never_calls_docker(self):
        for kwargs, status, code in (
            ({"session": {"id": SESSION}}, "FAILED", "workspace_image_admission_missing"),
            ({"config": {}}, "FAILED", "compute_batch_lifecycle_disabled"),
            ({"config": {"computeLifecycleEnabled": True}}, "FAILED", "workspace_image_not_admitted"),
            ({"missing_claim": True}, "FAILED", "compute_rental_claim_missing_or_ambiguous"),
            ({"blocked": "rental_gpu_resource_quarantined"}, "FAILED", "rental_gpu_resource_quarantined"),
            ({"cancelled": True}, "CANCELLED", "rental_cancel_requested"),
            ({"deadline_seconds": 10}, "FAILED", "compute_batch_deadline_too_close"),
        ):
            with self.subTest(kwargs=kwargs):
                requests, run, prove = self.drive(**kwargs)
                run.assert_not_called()
                prove.assert_not_called()
                reports = requests["/agent/jobs/job_test/state"]
                self.assertEqual(reports[-1]["status"], status)
                self.assertEqual(reports[-1]["errorCode"], code)
                self.assertNotIn("/agent/jobs/job_test/complete", requests)

    def test_gpu_cleanup_is_required_to_report_completion(self):
        requests, run, _ = self.drive(after_probe=[None, RuntimeError("gpu_busy")])
        run.assert_called_once()
        reports = requests["/agent/jobs/job_test/state"]
        self.assertEqual(reports[-1]["status"], "QUARANTINED")
        self.assertEqual(reports[-1]["errorCode"], "compute_batch_cleanup_unverified")
        self.assertNotIn("/agent/jobs/job_test/complete", requests)

    def test_local_poll_notices_cancellation_while_child_runs(self):
        def checkpoint():
            checkpoint.calls += 1
            if checkpoint.calls >= 2:
                raise RuntimeError("rental_cancel_requested")
        checkpoint.calls = 0
        with self.assertRaisesRegex(RuntimeError, "rental_cancel_requested"):
            _run_controlled([sys.executable, "-c", "import time; time.sleep(20)"], "1\n", checkpoint)

    def test_local_poll_never_duplicates_stdin(self):
        child = [sys.executable, "-c", "import sys,time; s=sys.stdin.read(); time.sleep(.65); print(s.strip())"]
        result = _run_controlled(child, "1 2 3\n", lambda: None)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "1 2 3")
