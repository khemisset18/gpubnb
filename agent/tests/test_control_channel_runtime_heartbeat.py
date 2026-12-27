from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from gpubnb_agent import control_channel_runtime


class ControlChannelRuntimeHeartbeatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.api = object()
        self.key = object()
        self.machine_id = "machine_test"
        self.result = {"ok": True, "publishable": False}
        self.calls = []
        def original_heartbeat(api, key, machine_id, boot_switch=None):
            self.calls.append((api, key, machine_id, boot_switch))
            return self.result
        self.original = Mock(side_effect=original_heartbeat)
        self.cli = SimpleNamespace(
            heartbeat=self.original,
            run_next_job=Mock(),
            heartbeat_loop=Mock(),
            print_json=Mock(),
        )
        self.runtime = Mock()
        self.enterContext(patch.object(control_channel_runtime, "_installed", False))
        self.enterContext(patch.object(control_channel_runtime, "_runtimes", {}))
        self.enterContext(patch.object(control_channel_runtime.atexit, "register"))
        self.enterContext(patch.object(control_channel_runtime, "_Runtime", return_value=self.runtime))
        control_channel_runtime.install(self.cli)

    def test_service_four_argument_heartbeat_forwards_the_boot_report(self) -> None:
        report = {"phase": "windows"}
        response = self.cli.heartbeat(self.api, self.key, self.machine_id, report)
        self.original.assert_called_once_with(self.api, self.key, self.machine_id, report)
        self.runtime.refresh_assignment_if_due.assert_called_once_with()
        self.assertIs(response, self.result)

    def test_service_four_argument_heartbeat_also_accepts_no_boot_report(self) -> None:
        self.cli.heartbeat(self.api, self.key, self.machine_id, None)
        self.original.assert_called_once_with(self.api, self.key, self.machine_id, None)
        self.runtime.refresh_assignment_if_due.assert_called_once_with()

    def test_three_argument_caller_still_works(self) -> None:
        self.cli.heartbeat(self.api, self.key, self.machine_id)
        self.assertEqual(self.calls, [(self.api, self.key, self.machine_id, None)])

    def test_heartbeat_error_is_not_concealed(self) -> None:
        self.original.side_effect = RuntimeError("heartbeat_failed")
        with self.assertRaisesRegex(RuntimeError, "^heartbeat_failed$"):
            self.cli.heartbeat(self.api, self.key, self.machine_id, None)
        self.runtime.refresh_assignment_if_due.assert_not_called()


if __name__ == "__main__":
    unittest.main()
