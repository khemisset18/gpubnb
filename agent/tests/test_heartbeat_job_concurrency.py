import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from gpubnb_agent.cli import heartbeat_loop


class FastStopEvent:
    def __init__(self) -> None:
        self.stopped = False

    def is_set(self) -> bool:
        return self.stopped

    def wait(self, _seconds: float) -> bool:
        time.sleep(0.01)
        return self.stopped


class HeartbeatJobConcurrencyTests(unittest.TestCase):
    def test_long_job_worker_does_not_block_heartbeats(self):
        stop = FastStopEvent()
        job_started = threading.Event()
        release_job = threading.Event()
        release_gateway = threading.Event()
        heartbeat_count = 0
        active = 0
        most_active = 0
        lock = threading.Lock()

        def fake_heartbeat(*_args):
            nonlocal heartbeat_count
            heartbeat_count += 1
            # Several heartbeats pass while the first job is still held.
            if heartbeat_count >= 5:
                self.assertTrue(job_started.wait(1), "the job worker should start after the first heartbeat")
                stop.stopped = True
                release_job.set()
            return {"ok": True}

        def fake_run_next_job(*_args, **_kwargs):
            nonlocal active, most_active
            with lock:
                active += 1
                most_active = max(most_active, active)
            job_started.set()
            release_job.wait(1)
            with lock:
                active -= 1

        with tempfile.TemporaryDirectory() as directory, \
             patch("gpubnb_agent.cli.load_config", return_value={"machineId": "machine-1", "intervalSeconds": 5}), \
             patch("gpubnb_agent.cli.load_key", return_value=object()), \
             patch("gpubnb_agent.cli.workspace_image", return_value="image@sha256:" + "a" * 64), \
             patch("gpubnb_agent.cli.prewarm_workspace_image", return_value={"ready": True}), \
             patch("gpubnb_agent.cli.pid_path", return_value=Path(directory) / "agent.pid"), \
             patch("gpubnb_agent.cli.client", return_value=object()), \
             patch("gpubnb_agent.cli.heartbeat", side_effect=fake_heartbeat), \
             patch("gpubnb_agent.cli.run_next_job", side_effect=fake_run_next_job), \
             patch("gpubnb_agent.workspace_gateway.run_workspace_gateway_forever", side_effect=lambda **_kwargs: release_gateway.wait(1)), \
             patch("gpubnb_agent.cli.print_json"):
            heartbeat_loop(stop_event=stop)  # type: ignore[arg-type]
            release_gateway.set()

        self.assertGreaterEqual(heartbeat_count, 5, "heartbeats must continue while a job is still running")
        # A second job may follow the first one; it must never overlap it.
        self.assertEqual(most_active, 1, "only one job worker may run at a time")


if __name__ == "__main__":
    unittest.main()
