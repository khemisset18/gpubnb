import json
import subprocess
import unittest
from unittest.mock import patch

from gpubnb_agent.compute_batch import run_compute_batch, validate_vector_add

DIGEST = "sha256:" + "d" * 64
IMAGE = "ghcr.io/khemisset18/compute-batch@" + DIGEST
GPU = "GPU-12345678-1234-1234-1234-123456789abc"
PAYLOAD = {"operation": "vector-add-i32", "a": [1, -6, 1000000], "b": [2, 0, 1000000]}
RESULT = {"schemaVersion": 1, "operation": "vector-add-i32", "elements": 3,
          "gpuMemoryBytes": 36, "values": [3, -6, 2000000]}


class ComputeBatchTests(unittest.TestCase):
    def run_batch(self, **overrides):
        return run_compute_batch(PAYLOAD, **({"image": IMAGE, "admitted_image_digest": DIGEST,
                                             "leased_gpu_uuid": GPU} | overrides))

    def test_payload_rejects_unknown_operations_unequal_lengths_and_non_integers(self):
        for arg in ({"operation": "sh", "a": [1], "b": [1]},
                    PAYLOAD | {"a": [1]}, PAYLOAD | {"a": [1, True, 2]},
                    PAYLOAD | {"a": [1, 1000001, 2]}, PAYLOAD | {"image": "untrusted"},
                    {"operation": "vector-add-i32", "a": [], "b": []},
                    {"operation": "vector-add-i32", "a": [0] * 4097, "b": [0] * 4097}):
            with self.subTest(payload=str(arg)[:90]), self.assertRaises(ValueError):
                validate_vector_add(arg)
        self.assertEqual(validate_vector_add(PAYLOAD), ([1, -6, 1000000], [2, 0, 1000000]))

    @patch("gpubnb_agent.compute_batch._pull_image")
    def test_refuses_unadmitted_image_and_nonexact_gpu_before_docker(self, pull):
        for arg in ({"image": "other.invalid/compute-batch@" + DIGEST},
                    {"admitted_image_digest": "sha256:" + "e" * 64},
                    {"leased_gpu_uuid": "all"}, {"leased_gpu_uuid": "0"}):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                self.run_batch(**arg)
        pull.assert_not_called()

    @patch("gpubnb_agent.compute_batch._pull_image")
    @patch("gpubnb_agent.compute_batch.cleanup_workspace", return_value={"cleaned": True})
    @patch("gpubnb_agent.compute_batch.subprocess.run")
    def test_uses_fixed_isolation_exact_uuid_and_stdin_and_checks_result(self, docker, cleanup, _):
        docker.return_value = subprocess.CompletedProcess([], 0, json.dumps(RESULT), "")
        self.assertEqual(self.run_batch(), RESULT | {"containerCleaned": True})
        args, kwargs = docker.call_args
        cmd = args[0]
        self.assertEqual(cmd[-2:], [IMAGE, "vector-add-i32"])
        self.assertEqual(kwargs["input"], "3 1 -6 1000000 2 0 1000000\n")
        self.assertEqual(kwargs["timeout"], 30)
        self.assertFalse(kwargs["shell"])
        for flag in ("--network=none", "--read-only", "--cap-drop=ALL",
                     "--user=65532:65532", "--security-opt=no-new-privileges", f"--gpus=device={GPU}"):
            self.assertIn(flag, cmd)
        self.assertNotIn("--privileged", cmd)
        cleanup.assert_called_once_with(cmd[cmd.index("--name") + 1])
        docker.return_value = subprocess.CompletedProcess([], 0, json.dumps(RESULT | {"values": [3, 0, 2000000]}), "")
        with self.assertRaisesRegex(RuntimeError, "compute_batch_invalid_result"):
            self.run_batch()

    @patch("gpubnb_agent.compute_batch._pull_image")
    @patch("gpubnb_agent.compute_batch.cleanup_workspace", return_value={"cleaned": True})
    @patch("gpubnb_agent.compute_batch.subprocess.run")
    def test_batch_is_discoverable_by_private_session_label(self, docker, _cleanup, _pull):
        from gpubnb_agent.compute_rental_lifecycle import compute_session_label
        docker.return_value = subprocess.CompletedProcess([], 0, json.dumps(RESULT), "")
        session = "compute_session_a"
        self.run_batch(session_id=session)
        cmd = docker.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--label") + 1], compute_session_label(session))
        self.assertNotIn(session, cmd[cmd.index("--label") + 1])

    @patch("gpubnb_agent.compute_batch._pull_image")
    @patch("gpubnb_agent.compute_batch.cleanup_workspace", return_value={"cleaned": False})
    @patch("gpubnb_agent.compute_batch.subprocess.run")
    def test_does_not_confirm_result_or_cleanup_when_container_removal_is_uncertain(self, docker, cleanup, _):
        docker.side_effect = subprocess.TimeoutExpired(["docker"], 30)
        with self.assertRaisesRegex(RuntimeError, "compute_batch_cleanup_unverified"):
            self.run_batch()
        cleanup.assert_called_once()


if __name__ == "__main__":
    unittest.main()
