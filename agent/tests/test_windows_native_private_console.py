from __future__ import annotations

import unittest

from gpubnb_agent.windows_native_private_console import selected_capture_backend


COMMIT = "f664a07ec500c57bf9a508838f51b7c0305ba92d"


def desired(**overrides):
    value = {
        "runtimeBackend": "WINDOWS_NATIVE",
        "workspaceSlug": "cloud-desktop",
        "captureBackend": "console-dedicated",
        "consoleAgentCommit": COMMIT,
    }
    value.update(overrides)
    return value



_ARMED_PATCH = None


def setUpModule():
    # The Windows service arms the WTS fence in SvcDoRun. These tests model that
    # production precondition; the "not armed" refusal has its own test below.
    global _ARMED_PATCH
    from gpubnb_agent import windows_native_private_console as _policy
    import threading as _threading
    from unittest.mock import patch as _patch
    armed = _threading.Event()
    armed.set()
    _ARMED_PATCH = _patch.object(_policy, "_FENCE_ARMED", armed)
    _ARMED_PATCH.start()


def tearDownModule():
    if _ARMED_PATCH is not None:
        _ARMED_PATCH.stop()

class PrivateConsolePolicyTests(unittest.TestCase):
    def test_legacy_absent_marker_stays_iddcx(self):
        self.assertEqual(selected_capture_backend(
            {"runtimeBackend": "WINDOWS_NATIVE", "workspaceSlug": "cloud-desktop"},
            local_opt_in=True, build_commit=COMMIT,
        ), "iddcx")

    def test_console_requires_both_server_pin_and_local_opt_in(self):
        self.assertEqual(selected_capture_backend(
            desired(), local_opt_in=True, build_commit=COMMIT,
        ), "console-dedicated")
        self.assertEqual(selected_capture_backend(
            desired(workspaceSlug="gaming"), local_opt_in=True, build_commit=COMMIT,
        ), "console-dedicated")
        with self.assertRaisesRegex(RuntimeError, "native_console_local_opt_in_required"):
            selected_capture_backend(
                desired(workspaceSlug="gaming"), local_opt_in=False, build_commit=COMMIT,
            )

    def test_wrong_commit_or_malformed_pin_never_select_console(self):
        for pin in (None, "", COMMIT.upper(), "a" * 40, "f664a07", 123):
            with self.subTest(pin=pin), self.assertRaisesRegex(
                RuntimeError, "native_console_release_mismatch"
            ):
                selected_capture_backend(
                    desired(consoleAgentCommit=pin),
                    local_opt_in=True, build_commit=COMMIT,
                )

    def test_wrong_backend_workspace_or_runtime_fails_closed(self):
        scenarios = [
            ({"captureBackend": "console-authorization-invalid"}, "native_capture_backend_unsupported"),
            ({"captureBackend": "unknown"}, "native_capture_backend_unsupported"),
            ({"workspaceSlug": "creator"}, "native_console_workspace_invalid"),
            ({"workspaceSlug": "cad"}, "native_console_workspace_invalid"),
            ({"runtimeBackend": "CONTAINER"}, "native_console_runtime_backend_invalid"),
            ({"consoleAgentCommit": None}, "native_console_release_mismatch"),
        ]
        for overrides, failure in scenarios:
            with self.subTest(overrides=overrides), self.assertRaisesRegex(RuntimeError, failure):
                selected_capture_backend(
                    desired(**overrides), local_opt_in=True, build_commit=COMMIT,
                )

    def test_legacy_does_not_accept_stray_console_pin(self):
        for backend in (None, "iddcx"):
            with self.subTest(backend=backend), self.assertRaisesRegex(
                RuntimeError, "native_console_authority_malformed"
            ):
                selected_capture_backend(
                    {"captureBackend": backend, "consoleAgentCommit": COMMIT},
                    local_opt_in=True, build_commit=COMMIT,
                )


class ConsoleFenceArmingTests(unittest.TestCase):
    def test_console_is_refused_unless_the_service_armed_the_wts_fence(self):
        import threading
        from unittest.mock import patch
        from gpubnb_agent import windows_native_private_console as policy

        # Agent started from a console/script/scheduled task: no SCM notifications
        # can ever reach SvcOtherEx, so console capture must fail closed.
        with patch.object(policy, "_FENCE_ARMED", threading.Event()):
            self.assertFalse(policy.console_session_fence_armed())
            with self.assertRaisesRegex(RuntimeError, "native_console_wts_fence_not_armed"):
                selected_capture_backend(desired(), local_opt_in=True, build_commit=COMMIT)
            # The legacy IddCx path is unaffected by the console-only fence.
            self.assertEqual(selected_capture_backend(
                {"runtimeBackend": "WINDOWS_NATIVE", "workspaceSlug": "cloud-desktop"},
                local_opt_in=True, build_commit=COMMIT,
            ), "iddcx")
            policy.arm_console_session_fence()
            self.assertTrue(policy.console_session_fence_armed())
            self.assertEqual(selected_capture_backend(
                desired(), local_opt_in=True, build_commit=COMMIT,
            ), "console-dedicated")

    def test_explicit_unarmed_argument_wins_over_process_state(self):
        with self.assertRaisesRegex(RuntimeError, "native_console_wts_fence_not_armed"):
            selected_capture_backend(
                desired(), local_opt_in=True, build_commit=COMMIT, fence_armed=False,
            )

    def test_only_the_service_entry_point_arms_the_fence_before_anything_else(self):
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / "gpubnb_agent"
        service = (root / "windows_service.py").read_text(encoding="utf-8")
        run = service[service.index("def SvcDoRun"):]
        self.assertIn("arm_console_session_fence()", run)
        self.assertLess(run.index("arm_console_session_fence()"), run.index("install_runtime_layers()"))
        callers = [
            p.name for p in root.glob("*.py")
            if re.search(r"(?<!def )\barm_console_session_fence\(\)", p.read_text(encoding="utf-8"))
            and p.name != "windows_native_private_console.py"
        ]
        self.assertEqual(callers, ["windows_service.py"])
