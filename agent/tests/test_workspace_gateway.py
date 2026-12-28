"""Integration tests for GatewaySupervisor: the real Developer Workspace runtime
lifecycle, driven entirely through a FakeDocker simulator and a scriptable fake API,
never a real container. See docs/WORKSPACE_RUNTIME_ARCHITECTURE.md and the ten
scenarios in the accompanying PR description for what each test below proves.
"""
from __future__ import annotations

import io
import subprocess
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

from gpubnb_agent.workspace_gateway import (
    CONTAINER_PREFIX,
    GATEWAY_NETWORK_NAME,
    GATEWAY_WORKSPACE_SLUGS,
    PROXY_PREFIX,
    VOLUME_PREFIX,
    GatewaySupervisor,
    _real_health_check,
    names_for_session,
    network_name_for_session,
    proxy_name_for_session,
)
from gpubnb_agent.runtime_images import image_digest, workspace_image

OFFICIAL_IMAGE = "ghcr.io/khemisset18/gpubnb-developer@sha256:" + ("d" * 64)


def _future(seconds: int = 3600) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _past(seconds: int = 60) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


class FakeDocker:
    """Enough of the real `docker` CLI surface for GatewaySupervisor to run its whole
    lifecycle against, entirely in memory. Container/volume identity, --name
    collisions, and `docker ps` filtering all behave the way the real CLI does."""

    def __init__(self) -> None:
        self.networks: set[str] = set()
        self.containers: dict[str, dict[str, Any]] = {}
        self.volumes: set[str] = set()
        self.calls: list[list[str]] = []
        self._next_port = 41000
        self.fail_next_run = False
        self.exit_next_run: tuple[int, str] | None = None
        self.volumes_that_wont_die: set[str] = set()

    def __call__(self, args: list[str], timeout: int = 30, check: bool = True) -> "subprocess.CompletedProcess[str]":
        self.calls.append(list(args))
        cmd = args[0]
        if cmd == "network":
            if args[1] == "inspect":
                return self._result(args, 0 if args[2] in self.networks else 1)
            if args[1] == "create":
                self.networks.add(args[-1])
                return self._result(args, 0)
            if args[1] == "connect":
                return self._result(args, 0)
            if args[1] == "rm":
                self.networks.discard(args[-1])
                return self._result(args, 0)
            if args[1] == "ls":
                prefix = next(a for a in args if a.startswith("name=")).split("name=", 1)[1].lstrip("^")
                names = [name for name in self.networks if name.startswith(prefix)]
                return self._result(args, 0, stdout=("\n".join(names) + "\n") if names else "")
        if cmd == "volume":
            if args[1] == "create":
                self.volumes.add(args[2])
                return self._result(args, 0)
            if args[1] == "rm":
                if args[-1] not in self.volumes_that_wont_die:
                    self.volumes.discard(args[-1])
                return self._result(args, 0)
            if args[1] == "inspect":
                return self._result(args, 0 if args[-1] in self.volumes else 1)
            if args[1] == "ls":
                prefix = next(a for a in args if a.startswith("name=")).split("name=", 1)[1].lstrip("^")
                names = [name for name in self.volumes if name.startswith(prefix)]
                return self._result(args, 0, stdout=("\n".join(names) + "\n") if names else "")
        if cmd == "run":
            name = args[args.index("--name") + 1]
            if self.fail_next_run:
                self.fail_next_run = False
                if check:
                    raise RuntimeError("workspace_docker_failed:run:1:simulated failure")
                return self._result(args, 1)
            publishes_port = "-p" in args or "--publish" in args
            port = self._next_port if publishes_port else None
            if publishes_port:
                self._next_port += 1
            exit_code, logs = self.exit_next_run or (0, "")
            self.exit_next_run = None
            self.containers[name] = {
                "running": exit_code == 0,
                "port": port,
                "healthy": exit_code == 0,
                "exit_code": exit_code,
                "logs": logs,
            }
            return self._result(args, 0)
        if cmd == "port":
            info = self.containers.get(args[1])
            if not info or not info["running"] or info["port"] is None:
                return self._result(args, 1, check=False)
            return self._result(args, 0, stdout=f"3000/tcp -> 127.0.0.1:{info['port']}\n")
        if cmd == "inspect":
            if "--format" in args:
                name = args[-1]
                info = self.containers.get(name)
                if info is None:
                    return self._result(args, 1)
                template = args[args.index("--format") + 1]
                if ".State.Running" in template:
                    return self._result(args, 0, stdout=("true" if info["running"] else "false") + "\n")
                if ".State.ExitCode" in template:
                    return self._result(args, 0, stdout=f"exit={info['exit_code']} oom=false error=\n")
                return self._result(args, 0)
            return self._result(args, 0 if args[-1] in self.containers else 1)
        if cmd == "logs":
            info = self.containers.get(args[-1])
            return self._result(args, 0 if info else 1, stdout=(info or {}).get("logs", ""))
        if cmd == "rm":
            name = args[-1]
            existed = name in self.containers
            self.containers.pop(name, None)
            return self._result(args, 0 if existed else 1)
        if cmd == "ps":
            prefix = next(a for a in args if a.startswith("name=")).split("name=", 1)[1].lstrip("^")
            names = [name for name in self.containers if name.startswith(prefix)]
            return self._result(args, 0, stdout=("\n".join(names) + "\n") if names else "")
        return self._result(args, 0)

    def crash(self, container_name: str) -> None:
        """Simulates a container dying without --rm having reclaimed it yet."""
        if container_name in self.containers:
            self.containers[container_name]["running"] = False

    def hard_remove(self, container_name: str) -> None:
        """Simulates --rm having already reclaimed a crashed container."""
        self.containers.pop(container_name, None)

    def _result(self, args: list[str], returncode: int, stdout: str = "", stderr: str = "", check: bool = True) -> "subprocess.CompletedProcess[str]":
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)


def _admitted(session: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    if "admittedImageDigest" in session:
        return session
    slug = str(session.get("workspaceSlug") or "developer")
    if slug not in GATEWAY_WORKSPACE_SLUGS:
        slug = "developer"
    return {**session, "admittedImageDigest": image_digest(workspace_image(config, slug))}


class FakeApi:
    """Scriptable stand-in for the agent<->API traffic GatewaySupervisor drives
    through self._request. Tests set .sessions directly; every request/response is
    recorded in .calls for assertions."""

    def __init__(self) -> None:
        self.sessions: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []
        self.raise_on_desired: Exception | None = None
        # Like the API (workspace-gateway.ts), /desired carries the image digest the
        # admission authority admitted for each session; tests that exercise refusals
        # set admittedImageDigest on the session explicitly.
        self.config: dict[str, Any] = {"workspaceImages": {"developer": OFFICIAL_IMAGE}}

    def __call__(self, path: str, method: str = "GET", body: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((path, method, body))
        if path.endswith("/desired"):
            if self.raise_on_desired is not None:
                exc, self.raise_on_desired = self.raise_on_desired, None
                raise exc
            return {"sessions": [_admitted(session, self.config) for session in self.sessions]}
        return {"ok": True}


class NoMiners:
    def running_processes(self) -> list[tuple[int, str]]:
        return []

    def terminate(self, pid: int) -> None:
        raise AssertionError("no miner was running - terminate should never be called")

    def is_running(self, pid: int) -> bool:
        return False


def make_supervisor(docker: FakeDocker, api: FakeApi, config: dict[str, Any] | None = None) -> GatewaySupervisor:
    supervisor = GatewaySupervisor(
        api=None, key=None, machine_id="machine-1",
        config=config or {"workspaceImages": {"developer": OFFICIAL_IMAGE}},
        docker_runner=docker,
        process_inspector=NoMiners(),
        health_check=lambda port: True,
        # Bypasses real path resolution (%LOCALAPPDATA%, Windows-only) entirely, not
        # just the process backend - these tests aren't about mining, and this same
        # suite runs on Linux/macOS CI runners too. MiningExclusivityTests below
        # overrides this per-test to actually exercise the gate.
        mining_guard=lambda: True,
    )
    api.config = supervisor.config
    supervisor._request = api  # type: ignore[method-assign]
    return supervisor


class RealHealthCheckTests(unittest.TestCase):
    """Regression coverage for a real bug caught by live Docker testing (not by
    any prior unit test - every test above mocks health_check out entirely):
    urlopen() raises HTTPError for any non-2xx/3xx response instead of
    returning it, so a plain `response.status` check never actually saw a 4xx.
    This only surfaced against a real Data Workspace container because
    Jupyter's Tornado router genuinely 404s /healthz, unlike code-server."""

    def test_a_real_4xx_still_counts_as_healthy(self) -> None:
        error = urllib.error.HTTPError("http://127.0.0.1:1/healthz", 404, "Not Found", {}, io.BytesIO(b""))
        with patch("urllib.request.urlopen", side_effect=error):
            self.assertTrue(_real_health_check(1))

    def test_a_real_5xx_is_not_healthy(self) -> None:
        error = urllib.error.HTTPError("http://127.0.0.1:1/healthz", 500, "Internal Server Error", {}, io.BytesIO(b""))
        with patch("urllib.request.urlopen", side_effect=error):
            self.assertFalse(_real_health_check(1))

    def test_a_connection_failure_is_not_healthy(self) -> None:
        with patch("urllib.request.urlopen", side_effect=OSError("connection refused")):
            self.assertFalse(_real_health_check(1))

    def test_a_real_2xx_is_healthy(self) -> None:
        class FakeResponse:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args: object) -> bool:
                return False
        with patch("urllib.request.urlopen", return_value=FakeResponse()):
            self.assertTrue(_real_health_check(1))


class StartNormalTests(unittest.TestCase):
    def test_start_normal_creates_container_and_registers(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)

        supervisor._reconcile_sessions()

        container, volume = names_for_session("sess-1")
        proxy = proxy_name_for_session("sess-1")
        internal_network = network_name_for_session("sess-1")
        self.assertIn(container, docker.containers)
        self.assertIn(proxy, docker.containers)
        self.assertIn(volume, docker.volumes)
        self.assertIn(internal_network, docker.networks)
        self.assertIn(GATEWAY_NETWORK_NAME, docker.networks)
        self.assertIn("sess-1", supervisor.runtimes)
        register_calls = [c for c in api.calls if c[0].endswith("/register")]
        self.assertEqual(len(register_calls), 1)
        self.assertEqual(register_calls[0][2]["runtimeId"], container)  # type: ignore[index]

    def test_early_code_server_exit_preserves_diagnostics_then_cleans_up(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        docker.exit_next_run = (1, "EACCES: cannot create ~/.local/share/code-server")
        supervisor = make_supervisor(docker, api)

        with self.assertRaises(RuntimeError) as ctx:
            supervisor._start_runtime("sess-early-exit")

        self.assertIn("developer_workspace_container_exited", str(ctx.exception))
        self.assertIn("exit=1", str(ctx.exception))
        self.assertIn("EACCES", str(ctx.exception))
        container, volume = names_for_session("sess-early-exit")
        self.assertNotIn(container, docker.containers)
        self.assertNotIn(volume, docker.volumes)
        run_call = next(call for call in docker.calls if call[0] == "run")
        self.assertNotIn("--rm", run_call)

    def test_repeated_start_failure_is_backed_off_per_session(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        docker.exit_next_run = (1, "startup failed")
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)

        with self.assertRaises(RuntimeError):
            supervisor._reconcile_sessions()
        first_run_count = sum(1 for call in docker.calls if call[0] == "run")

        supervisor._reconcile_sessions()
        second_run_count = sum(1 for call in docker.calls if call[0] == "run")

        self.assertEqual(first_run_count, 1)
        self.assertEqual(second_run_count, 1, "backoff must prevent a Docker create/delete storm")


class SecurityTopologyTests(unittest.TestCase):
    def test_workspace_has_no_published_port_and_proxy_has_no_gpu_or_volume(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = make_supervisor(docker, api)

        supervisor._start_runtime("sess-1")

        workspace = names_for_session("sess-1")[0]
        proxy = proxy_name_for_session("sess-1")
        internal = network_name_for_session("sess-1")
        workspace_run = next(
            call for call in docker.calls
            if call[0] == "run" and call[call.index("--name") + 1] == workspace
        )
        proxy_run = next(
            call for call in docker.calls
            if call[0] == "run" and call[call.index("--name") + 1] == proxy
        )

        self.assertNotIn("-p", workspace_run)
        self.assertNotIn("--publish", workspace_run)
        self.assertEqual(workspace_run[workspace_run.index("--network") + 1], internal)
        self.assertTrue(any(arg.startswith("--gpus") for arg in workspace_run))
        self.assertIn("--mount", workspace_run)

        self.assertEqual(proxy_run[proxy_run.index("-p") + 1], "127.0.0.1::3000")
        self.assertEqual(proxy_run[proxy_run.index("--network") + 1], GATEWAY_NETWORK_NAME)
        self.assertFalse(any(arg.startswith("--gpus") for arg in proxy_run))
        self.assertNotIn("--mount", proxy_run)
        self.assertIn("--no-healthcheck", proxy_run)
        self.assertIn("--user=1000:1000", proxy_run)
        self.assertIn(
            ["network", "connect", internal, proxy],
            docker.calls,
        )


DATA_IMAGE = "quay.io/jupyter/datascience-notebook@sha256:" + ("e" * 64)


class DataWorkspaceLaunchTests(unittest.TestCase):
    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {"developer": OFFICIAL_IMAGE, "data": DATA_IMAGE},
        })

    def test_data_workspace_container_runs_the_official_image_with_no_gpu(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-data-1", "data")

        workspace = names_for_session("sess-data-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(DATA_IMAGE, run)
        self.assertFalse(any(arg.startswith("--gpus") for arg in run))
        self.assertIn("start-notebook.py", run)
        self.assertIn("--ServerApp.port=3000", run)
        self.assertIn("--mount", run)
        mount_arg = run[run.index("--mount") + 1]
        self.assertIn("target=/home/jovyan/work", mount_arg)

    def test_data_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        # loopback-proxy.js only ships in the Developer image - decoupling the
        # proxy from the workspace image is what lets Data use an official,
        # unmodified third-party image at all (see _launch_proxy_container).
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-data-1", "data")

        proxy = proxy_name_for_session("sess-data-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(DATA_IMAGE, run)

    def test_reconcile_reads_workspace_slug_and_launches_the_right_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-data-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "data"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-data-2")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(DATA_IMAGE, run)

    def test_missing_workspace_slug_still_defaults_to_developer(self) -> None:
        # Backward compatibility: sessions from before workspaceSlug existed (or
        # a server that hasn't rolled it out yet) must keep behaving exactly as
        # they did before this field was introduced.
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-legacy-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-legacy-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertIn("code-server", run)

    def test_unrecognized_workspace_slug_fails_closed_to_developer_rather_than_crash(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-weird-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "some-future-workspace-this-agent-does-not-know"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-weird-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(OFFICIAL_IMAGE, run)


AI_IMAGE = "quay.io/jupyter/pytorch-notebook@sha256:" + ("9" * 64)


class AiWorkspaceLaunchTests(unittest.TestCase):
    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {"developer": OFFICIAL_IMAGE, "ai": AI_IMAGE},
        })

    def test_ai_workspace_container_runs_the_official_image_with_gpu_passthrough(self) -> None:
        # No rental-resource-authority protocol in this plain FakeApi test -
        # legacy fallback path, same device=0 behavior Developer's own legacy
        # branch already uses (v5's real-hardware-UUID override is tested
        # separately in test_workspace_gateway_v5.py).
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-ai-1", "ai")

        workspace = names_for_session("sess-ai-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(AI_IMAGE, run)
        self.assertTrue(any(arg.startswith("--gpus") for arg in run))
        self.assertIn("start-notebook.py", run)
        self.assertIn("--ServerApp.port=3000", run)
        mount_arg = run[run.index("--mount") + 1]
        self.assertIn("target=/home/jovyan/work", mount_arg)

    def test_ai_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-ai-1", "ai")

        proxy = proxy_name_for_session("sess-ai-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(AI_IMAGE, run)

    def test_reconcile_reads_ai_workspace_slug_and_launches_the_right_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-ai-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "ai"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-ai-2")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(AI_IMAGE, run)


VIDEO_IMAGE = "quay.io/jupyter/datascience-notebook@sha256:" + ("8" * 64)


class VideoWorkspaceLaunchTests(unittest.TestCase):
    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {"developer": OFFICIAL_IMAGE, "video": VIDEO_IMAGE},
        })

    def test_video_workspace_container_runs_the_official_image_with_gpu_and_video_capability(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-video-1", "video")

        workspace = names_for_session("sess-video-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(VIDEO_IMAGE, run)
        self.assertTrue(any(arg.startswith("--gpus") for arg in run))
        self.assertIn("--env=NVIDIA_DRIVER_CAPABILITIES=compute,utility,video", run)
        self.assertIn("start-notebook.py", run)
        self.assertIn("--ServerApp.port=3000", run)
        mount_arg = run[run.index("--mount") + 1]
        self.assertIn("target=/home/jovyan/work", mount_arg)

    def test_video_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-video-1", "video")

        proxy = proxy_name_for_session("sess-video-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(VIDEO_IMAGE, run)

    def test_reconcile_reads_video_workspace_slug_and_launches_the_right_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-video-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "video"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-video-2")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(VIDEO_IMAGE, run)


AUDIO_IMAGE = "quay.io/jupyter/datascience-notebook@sha256:" + ("5" * 64)


class AudioWorkspaceLaunchTests(unittest.TestCase):
    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {"developer": OFFICIAL_IMAGE, "audio": AUDIO_IMAGE},
        })

    def test_audio_workspace_container_runs_the_official_image_with_no_gpu(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-audio-1", "audio")

        workspace = names_for_session("sess-audio-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(AUDIO_IMAGE, run)
        self.assertFalse(any(arg.startswith("--gpus") for arg in run))
        self.assertIn("start-notebook.py", run)
        self.assertIn("--ServerApp.port=3000", run)
        mount_arg = run[run.index("--mount") + 1]
        self.assertIn("target=/home/jovyan/work", mount_arg)

    def test_audio_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-audio-1", "audio")

        proxy = proxy_name_for_session("sess-audio-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(AUDIO_IMAGE, run)

    def test_reconcile_reads_audio_workspace_slug_and_launches_the_right_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-audio-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "audio"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-audio-2")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(AUDIO_IMAGE, run)


API_IMAGE = "quay.io/jupyter/datascience-notebook@sha256:" + ("6" * 64)


class ApiWorkspaceLaunchTests(unittest.TestCase):
    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {"developer": OFFICIAL_IMAGE, "api": API_IMAGE},
        })

    def test_api_workspace_container_runs_headless_with_no_gpu(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-api-1", "api")

        workspace = names_for_session("sess-api-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(API_IMAGE, run)
        self.assertFalse(any(arg.startswith("--gpus") for arg in run))
        self.assertIn("start-notebook.py", run)
        self.assertIn("--ServerApp.port=3000", run)
        # The whole point of this workspace: no notebook/lab GUI, only the
        # jupyter_server REST/WS kernel API, and callable without a
        # browser-cookie/XSRF handshake first.
        self.assertIn("--env", run)
        self.assertIn("DOCKER_STACKS_JUPYTER_CMD=server", run)
        self.assertIn("--ServerApp.disable_check_xsrf=True", run)
        jpserver_extensions_arg = next(arg for arg in run if arg.startswith("--ServerApp.jpserver_extensions="))
        self.assertIn('"jupyterlab": False', jpserver_extensions_arg)
        self.assertIn('"notebook": False', jpserver_extensions_arg)
        self.assertIn('"nbclassic": False', jpserver_extensions_arg)
        mount_arg = run[run.index("--mount") + 1]
        self.assertIn("target=/home/jovyan/work", mount_arg)

    def test_api_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-api-1", "api")

        proxy = proxy_name_for_session("sess-api-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(API_IMAGE, run)

    def test_reconcile_reads_api_workspace_slug_and_launches_the_right_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-api-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "api"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-api-2")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(API_IMAGE, run)


MOBILE_IMAGE = "gpubnb-mobile-workspace@sha256:" + ("8" * 64)


class MobileWorkspaceLaunchTests(unittest.TestCase):
    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {"developer": OFFICIAL_IMAGE, "mobile": MOBILE_IMAGE},
        })

    def test_mobile_workspace_container_runs_code_server_with_no_gpu_and_its_own_entrypoint(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-mobile-1", "mobile")

        workspace = names_for_session("sess-mobile-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(MOBILE_IMAGE, run)
        self.assertFalse(any(arg.startswith("--gpus") for arg in run))
        # Unlike Developer's generic branch, this must NOT override
        # --entrypoint: the image's own baked-in entrypoint seeds the offline
        # Gradle cache and sample project before exec'ing code-server.
        self.assertNotIn("--entrypoint", run)
        self.assertIn("--bind-addr", run)
        self.assertIn(f"0.0.0.0:3000", run)
        mount_arg = run[run.index("--mount") + 1]
        self.assertIn("target=/workspace", mount_arg)
        # Regression guard: the seeded Gradle cache is ~700MB - confirmed live
        # that the smaller, shared DEVELOPER_HOME_TMPFS (512m) overflows
        # mid-seed ("No space left on device").
        home_tmpfs = next(arg for arg in run if arg.startswith("--tmpfs=/home/coder:"))
        size = int(home_tmpfs.split("size=")[1].split("m,")[0])
        self.assertGreaterEqual(size, 2048)
        self.assertIn(",exec,", home_tmpfs)

    def test_mobile_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-mobile-1", "mobile")

        proxy = proxy_name_for_session("sess-mobile-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(MOBILE_IMAGE, run)

    def test_reconcile_reads_mobile_workspace_slug_and_launches_the_right_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-mobile-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "mobile"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-mobile-2")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(MOBILE_IMAGE, run)


SECURITY_LAB_IMAGE = "gpubnb-security-lab-workspace@sha256:" + ("4" * 64)


class SecurityLabWorkspaceLaunchTests(unittest.TestCase):
    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {"developer": OFFICIAL_IMAGE, "security-lab": SECURITY_LAB_IMAGE},
        })

    def test_security_lab_workspace_container_runs_code_server_with_no_gpu(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-seclab-1", "security-lab")

        workspace = names_for_session("sess-seclab-1")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(SECURITY_LAB_IMAGE, run)
        self.assertFalse(any(arg.startswith("--gpus") for arg in run))
        self.assertIn("--entrypoint", run)
        self.assertEqual(run[run.index("--entrypoint") + 1], "code-server")
        self.assertIn("--bind-addr", run)
        mount_arg = run[run.index("--mount") + 1]
        self.assertIn("target=/workspace", mount_arg)

    def test_security_lab_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-seclab-1", "security-lab")

        proxy = proxy_name_for_session("sess-seclab-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(SECURITY_LAB_IMAGE, run)

    def test_reconcile_reads_security_lab_workspace_slug_and_launches_the_right_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-seclab-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, "workspaceSlug": "security-lab"}]
        supervisor = self._supervisor(docker, api)

        supervisor._reconcile_sessions()

        workspace = names_for_session("sess-seclab-2")[0]
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
        self.assertIn(SECURITY_LAB_IMAGE, run)


CLOUD_DESKTOP_IMAGE = "gpubnb-cloud-desktop-workspace@sha256:" + ("c" * 64)
CREATOR_IMAGE = "gpubnb-creator-workspace@sha256:" + ("e" * 64)
CAD_IMAGE = "gpubnb-cad-workspace@sha256:" + ("a" * 64)
GAMING_IMAGE = "gpubnb-gaming-workspace@sha256:" + ("b" * 64)


class DesktopWorkspaceFamilyLaunchTests(unittest.TestCase):
    """Creator / Cloud Desktop / CAD / Gaming - NOT REAL_WORKING, NOT
    bookable (not in GATEWAY_WORKSPACE_SLUGS/executableWorkspaceSlugs).
    These tests prove the shared launch code this session prepared ahead
    of a future Linux GPU host is real and correct in isolation - they do
    NOT, and cannot, prove GPU desktop rendering works. See
    docs/SESSION_RESUME.md section 8/9."""

    def _supervisor(self, docker: FakeDocker, api: FakeApi) -> GatewaySupervisor:
        return make_supervisor(docker, api, {
            "workspaceImages": {
                "developer": OFFICIAL_IMAGE,
                "cloud-desktop": CLOUD_DESKTOP_IMAGE,
                "creator": CREATOR_IMAGE,
                "cad": CAD_IMAGE,
                "gaming": GAMING_IMAGE,
            },
        })

    def test_each_desktop_slug_launches_its_own_image_with_the_shared_reduced_hardening_profile(self) -> None:
        for slug, image in (
            ("cloud-desktop", CLOUD_DESKTOP_IMAGE),
            ("creator", CREATOR_IMAGE),
            ("cad", CAD_IMAGE),
        ):
            with self.subTest(slug=slug):
                docker, api = FakeDocker(), FakeApi()
                supervisor = self._supervisor(docker, api)

                supervisor._start_runtime(f"sess-{slug}-1", slug)

                workspace = names_for_session(f"sess-{slug}-1")[0]
                run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
                self.assertIn(image, run)
                # Confirmed live this exact base image tolerates neither flag
                # (self-configures nginx/SSL/web assets at startup; s6-overlay
                # needs real capabilities to remap PUID/PGID) - see
                # workspaces/cloud-desktop/NOT_YET_WORKING.md.
                self.assertNotIn("--read-only", run)
                self.assertNotIn("--cap-drop=ALL", run)
                self.assertIn("--security-opt=no-new-privileges", run)
                mount_arg = run[run.index("--mount") + 1]
                self.assertIn("target=/config", mount_arg)
                self.assertIn("PUID=1000", run)
                self.assertIn("PGID=1000", run)
                self.assertIn("--gpus=device=0", run)
                self.assertIn(
                    "--env=NVIDIA_DRIVER_CAPABILITIES=graphics,display,utility,compute", run,
                )

    def test_the_older_gaming_image_is_never_started(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        with self.assertRaisesRegex(RuntimeError, "gaming_workspace_image_must_be_official"):
            self._supervisor(docker, api)._start_runtime("sess-gaming-1", "gaming")
        self.assertFalse([call for call in docker.calls if call[0] == "run"])

    def test_desktop_workspace_proxy_still_uses_the_trusted_developer_image(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = self._supervisor(docker, api)

        supervisor._start_runtime("sess-creator-1", "creator")

        proxy = proxy_name_for_session("sess-creator-1")
        run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == proxy)
        self.assertIn(OFFICIAL_IMAGE, run)
        self.assertNotIn(CREATOR_IMAGE, run)

    def test_reconcile_does_not_yet_launch_any_desktop_workspace_slug(self) -> None:
        # The deliberate, current-session "prepare but don't enable" gate:
        # none of these four slugs is in GATEWAY_WORKSPACE_SLUGS yet, so a
        # session claiming one must silently fall back to "developer" via
        # the exact same unrecognized-slug path every other unknown slug
        # takes - not be launched with its own image. This is what actually
        # keeps these four workspaces non-bookable in production right now.
        for slug, image in (
            ("cloud-desktop", CLOUD_DESKTOP_IMAGE),
            ("creator", CREATOR_IMAGE),
            ("cad", CAD_IMAGE),
        ):
            with self.subTest(slug=slug):
                docker, api = FakeDocker(), FakeApi()
                api.sessions = [{
                    "id": f"sess-{slug}-2", "status": "READY", "expiresAt": _future(),
                    "connectionMetadata": {}, "workspaceSlug": slug,
                }]
                supervisor = self._supervisor(docker, api)

                supervisor._reconcile_sessions()

                workspace = names_for_session(f"sess-{slug}-2")[0]
                run = next(call for call in docker.calls if call[0] == "run" and call[call.index("--name") + 1] == workspace)
                self.assertIn(OFFICIAL_IMAGE, run)
                self.assertNotIn(image, run)


class ProxyCrashTests(unittest.TestCase):
    def test_proxy_crash_replaces_the_complete_runtime_pair(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()
        workspace = names_for_session("sess-1")[0]
        proxy = proxy_name_for_session("sess-1")
        initial_runs = sum(1 for call in docker.calls if call[0] == "run")

        docker.crash(proxy)
        supervisor._reconcile_sessions()

        self.assertTrue(docker.containers[workspace]["running"])
        self.assertTrue(docker.containers[proxy]["running"])
        self.assertEqual(
            sum(1 for call in docker.calls if call[0] == "run"),
            initial_runs + 2,
        )


class DoubleStartTests(unittest.TestCase):
    def test_double_start_never_creates_a_second_container(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)

        supervisor._reconcile_sessions()
        run_calls_after_first = sum(1 for call in docker.calls if call[0] == "run")
        # Second reconcile pass sees the same READY session, already tracked.
        supervisor._reconcile_sessions()
        run_calls_after_second = sum(1 for call in docker.calls if call[0] == "run")

        self.assertEqual(run_calls_after_first, 2)
        self.assertEqual(run_calls_after_second, 2, "a second reconcile pass must not start another workspace/proxy pair")
        self.assertEqual(len(supervisor.runtimes), 1)


class StopNormalTests(unittest.TestCase):
    def test_stop_requested_stops_and_cleans_the_runtime(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()
        container, volume = names_for_session("sess-1")
        proxy = proxy_name_for_session("sess-1")
        internal = network_name_for_session("sess-1")
        self.assertIn(container, docker.containers)
        self.assertIn(proxy, docker.containers)

        api.sessions = [{"id": "sess-1", "status": "STOP_REQUESTED", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor._reconcile_sessions()

        self.assertNotIn(container, docker.containers)
        self.assertNotIn(proxy, docker.containers)
        self.assertNotIn(volume, docker.volumes)
        self.assertNotIn(internal, docker.networks)
        self.assertIn(GATEWAY_NETWORK_NAME, docker.networks)
        self.assertNotIn("sess-1", supervisor.runtimes)
        stopped_calls = [c for c in api.calls if c[0].endswith("/stopped")]
        self.assertEqual(len(stopped_calls), 1)
        self.assertTrue(stopped_calls[0][2]["cleaned"])  # type: ignore[index]


class DiskGuardStopTests(unittest.TestCase):
    def test_a_space_stopped_by_the_disk_guard_is_erased_and_never_restarted(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "RUNNING", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()
        container, volume = names_for_session("sess-1")
        self.assertIn(container, docker.containers)

        supervisor.disk_guard.blocked.add("sess-1")
        supervisor._reconcile_sessions()
        supervisor._reconcile_sessions()

        self.assertNotIn(container, docker.containers)
        self.assertNotIn(volume, docker.volumes)
        stopped = [c for c in api.calls if c[0].endswith("/stopped")]
        self.assertTrue(stopped and all(c[2]["cleaned"] for c in stopped))  # type: ignore[index]


class ExpirationTests(unittest.TestCase):
    def test_expired_session_is_stopped_without_a_stop_request(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()
        container, _ = names_for_session("sess-1")
        self.assertIn(container, docker.containers)

        # Status is still READY (the API never got a chance to flip it), but the
        # deadline has passed - the agent must catch this locally.
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _past(), "connectionMetadata": {}}]
        supervisor._reconcile_sessions()

        self.assertNotIn(container, docker.containers)
        self.assertNotIn("sess-1", supervisor.runtimes)
        stopped_calls = [c for c in api.calls if c[0].endswith("/stopped")]
        self.assertEqual(len(stopped_calls), 1)


class AgentRestartTests(unittest.TestCase):
    def test_fresh_supervisor_adopts_the_still_running_container(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        first = make_supervisor(docker, api)
        first._reconcile_sessions()
        container, _ = names_for_session("sess-1")
        original_run_count = sum(1 for call in docker.calls if call[0] == "run")

        # Simulate an agent restart: a brand new supervisor, empty self.runtimes,
        # against the SAME docker daemon where the container is still alive.
        second_api = FakeApi()
        proxy = proxy_name_for_session("sess-1")
        second_api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {"runtimeId": container, "localPort": docker.containers[proxy]["port"]}}]
        second = make_supervisor(docker, second_api)
        self.assertEqual(second.runtimes, {})

        second._reconcile_sessions()

        run_count_after_restart = sum(1 for call in docker.calls if call[0] == "run")
        self.assertEqual(run_count_after_restart, original_run_count, "adoption must not start a duplicate container")
        self.assertIn("sess-1", second.runtimes)
        self.assertEqual(second.runtimes["sess-1"].container_name, container)


class ContainerCrashTests(unittest.TestCase):
    def test_crashed_but_not_yet_reclaimed_container_is_replaced(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()
        container, _ = names_for_session("sess-1")

        docker.crash(container)
        supervisor._reconcile_sessions()

        # A fresh container must exist and be running again under the same name.
        self.assertIn(container, docker.containers)
        self.assertTrue(docker.containers[container]["running"])
        self.assertIn("sess-1", supervisor.runtimes)

    def test_crashed_and_already_reclaimed_container_is_restarted(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()
        container, _ = names_for_session("sess-1")

        docker.hard_remove(container)  # --rm already cleaned it up
        supervisor._reconcile_sessions()

        self.assertIn(container, docker.containers)
        self.assertTrue(docker.containers[container]["running"])


class NetworkInterruptionTests(unittest.TestCase):
    def test_a_failed_desired_request_does_not_corrupt_state_and_recovers(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        api.raise_on_desired = ConnectionError("simulated network interruption")
        supervisor = make_supervisor(docker, api)

        with self.assertRaises(ConnectionError):
            supervisor._reconcile_sessions()
        self.assertEqual(supervisor.runtimes, {})

        # Network recovers; the very next reconcile pass must proceed normally.
        supervisor._reconcile_sessions()
        self.assertIn("sess-1", supervisor.runtimes)


class GatewayReconnectTests(unittest.TestCase):
    def test_reconnect_opens_a_new_channel_without_disturbing_the_old_one(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()

        with patch("gpubnb_agent.workspace_gateway.websocket.create_connection") as create_connection, \
             patch.object(supervisor, "_ws_reader"):  # the reader loop itself isn't under test here
            create_connection.side_effect = [object(), object()]
            supervisor._ws_open({"sessionId": "sess-1", "channelId": "chan-1", "path": "/", "headers": {}})
            supervisor._ws_open({"sessionId": "sess-1", "channelId": "chan-2", "path": "/", "headers": {}})

        self.assertEqual(supervisor.session_channels["sess-1"], {"chan-1", "chan-2"})
        self.assertEqual(set(supervisor.channels.keys()), {"chan-1", "chan-2"})

    def test_stopping_a_session_closes_only_its_own_channels(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [
            {"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}},
            {"id": "sess-2", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}},
        ]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()

        ws1, ws2 = unittest.mock.MagicMock(), unittest.mock.MagicMock()
        with patch("gpubnb_agent.workspace_gateway.websocket.create_connection", side_effect=[ws1, ws2]), \
             patch.object(supervisor, "_ws_reader"):
            supervisor._ws_open({"sessionId": "sess-1", "channelId": "chan-1", "path": "/", "headers": {}})
            supervisor._ws_open({"sessionId": "sess-2", "channelId": "chan-2", "path": "/", "headers": {}})

        supervisor._stop_runtime("sess-1")

        ws1.close.assert_called_once()
        ws2.close.assert_not_called()
        self.assertNotIn("chan-1", supervisor.channels)
        self.assertIn("chan-2", supervisor.channels)
        self.assertNotIn("sess-1", supervisor.session_channels)


class CleanupFailureTests(unittest.TestCase):
    def test_unverified_cleanup_is_reported_as_not_cleaned(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._reconcile_sessions()
        _, volume = names_for_session("sess-1")

        # Simulate a volume that refuses to actually go away (e.g. still mounted
        # elsewhere) even though `volume rm -f` reports success.
        docker.volumes_that_wont_die.add(volume)
        api.sessions = [{"id": "sess-1", "status": "STOP_REQUESTED", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor._reconcile_sessions()

        stopped_calls = [c for c in api.calls if c[0].endswith("/stopped")]
        self.assertEqual(len(stopped_calls), 1)
        self.assertFalse(stopped_calls[0][2]["cleaned"])  # type: ignore[index]


class UsageBillingTests(unittest.TestCase):
    def test_first_ready_tick_establishes_baseline_without_billing_preparation(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)

        supervisor._reconcile_sessions()

        self.assertFalse(any(call[0].endswith("/usage") for call in api.calls))

    def test_running_healthy_workspace_reports_billable_intervals(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = make_supervisor(docker, api)
        runtime = supervisor._start_runtime("sess-1")
        supervisor.usage_last_report["sess-1"] = 0.0

        with patch("gpubnb_agent.workspace_gateway.time.monotonic", return_value=11.0), patch(
            "gpubnb_agent.workspace_gateway.time.time", return_value=1_800_000_000.0
        ):
            supervisor._report_running_usage(runtime)

        usage = [call for call in api.calls if call[0].endswith("/usage")]
        self.assertEqual(len(usage), 1)
        self.assertEqual(usage[0][2]["intervalSeconds"], 11)  # type: ignore[index]
        self.assertTrue(usage[0][2]["available"])  # type: ignore[index]


class MiningExclusivityTests(unittest.TestCase):
    def test_workspace_refuses_to_start_while_a_miner_cannot_be_verified_stopped(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        supervisor._mining_guard = lambda: False  # type: ignore[method-assign]

        with self.assertRaises(RuntimeError) as ctx:
            supervisor._start_runtime("sess-1")
        self.assertIn("workspace_start_blocked_mining_stop_unverified", str(ctx.exception))
        self.assertEqual(docker.calls, [], "no docker command may run before mining stop is verified")

    def test_workspace_starts_once_mining_stop_is_verified(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = make_supervisor(docker, api)
        stop_calls = []
        supervisor._mining_guard = lambda: (stop_calls.append(1), True)[1]  # type: ignore[method-assign]

        runtime = supervisor._start_runtime("sess-1")

        self.assertEqual(stop_calls, [1])
        self.assertIn(runtime.container_name, docker.containers)


class ImagePinningTests(unittest.TestCase):
    def test_unpinned_or_unofficial_image_is_rejected_before_any_docker_call(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        supervisor = make_supervisor(docker, api, config={"workspaceImages": {"developer": "ghcr.io/someone-else/gpubnb-developer:latest"}})

        with self.assertRaises(RuntimeError):
            supervisor._start_runtime("sess-1")
        self.assertEqual(docker.calls, [])


class OrphanSweepTests(unittest.TestCase):
    def test_a_container_with_no_matching_session_at_all_is_removed(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        orphan_container = f"{CONTAINER_PREFIX}orphaned0000000"
        orphan_volume = f"{VOLUME_PREFIX}orphaned0000000"
        docker.containers[orphan_container] = {"running": True, "port": 5000, "healthy": True}
        docker.volumes.add(orphan_volume)
        api.sessions = []
        supervisor = make_supervisor(docker, api)

        supervisor._reconcile_sessions()

        self.assertNotIn(orphan_container, docker.containers)
        self.assertNotIn(orphan_volume, docker.volumes)

    def test_a_container_matching_a_desired_session_is_left_for_adoption(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [{"id": "sess-1", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}}]
        supervisor = make_supervisor(docker, api)
        container, _ = names_for_session("sess-1")

        supervisor._reconcile_sessions()

        self.assertIn(container, docker.containers)
        self.assertIn("sess-1", supervisor.runtimes)


class GatewayErrorVisibilityTests(unittest.TestCase):
    def test_repeated_gateway_failure_is_reported_without_log_flooding(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        reported: list[str] = []
        supervisor = GatewaySupervisor(
            api=None,
            key=None,
            machine_id="machine-1",
            config={"workspaceImages": {"developer": OFFICIAL_IMAGE}},
            docker_runner=docker,
            process_inspector=NoMiners(),
            health_check=lambda _port: True,
            mining_guard=lambda: True,
            error_callback=lambda exc: reported.append(str(exc)),
        )

        supervisor._report_error(RuntimeError("api unavailable"))
        supervisor._report_error(RuntimeError("api unavailable"))
        supervisor._report_error(RuntimeError("docker unavailable"))

        self.assertEqual(reported, ["api unavailable", "docker unavailable"])


if __name__ == "__main__":
    unittest.main()


class AdmittedImageTests(unittest.TestCase):
    """The gateway runs a session only with the image digest the API's admission
    authority admitted for it (apps/api/src/admission-authority.ts)."""

    def _session(self, **extra: Any) -> dict[str, Any]:
        return {"id": "sess-adm", "status": "READY", "expiresAt": _future(), "connectionMetadata": {}, **extra}

    def _assert_refused(self, session: dict[str, Any], reason: str) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [session]
        supervisor = make_supervisor(docker, api)
        with self.assertRaises(RuntimeError) as ctx:
            supervisor._reconcile_sessions()
        self.assertEqual(str(ctx.exception), reason)
        self.assertFalse(any(call[0] == "run" for call in docker.calls))
        self.assertNotIn("sess-adm", supervisor.runtimes)
        self.assertFalse(any(call[0].endswith("/register") for call in api.calls))

    def test_a_session_without_admission_is_never_started(self) -> None:
        self._assert_refused(self._session(admittedImageDigest=None), "workspace_image_admission_missing")

    def test_a_malformed_admission_is_never_started(self) -> None:
        self._assert_refused(self._session(admittedImageDigest="latest"), "workspace_image_admission_missing")

    def test_an_image_other_than_the_admitted_one_is_never_started(self) -> None:
        self._assert_refused(self._session(admittedImageDigest="sha256:" + "e" * 64), "workspace_image_not_admitted")

    def test_a_running_container_is_not_adopted_for_a_session_that_lost_its_admission(self) -> None:
        docker, api = FakeDocker(), FakeApi()
        api.sessions = [self._session()]
        make_supervisor(docker, api)._reconcile_sessions()
        container, _ = names_for_session("sess-adm")
        self.assertIn(container, docker.containers)
        # A new agent process (restart) finds the container but the admission is gone.
        restarted_api = FakeApi()
        restarted_api.sessions = [self._session(admittedImageDigest=None)]
        restarted = make_supervisor(docker, restarted_api)
        with self.assertRaises(RuntimeError):
            restarted._reconcile_sessions()
        self.assertNotIn("sess-adm", restarted.runtimes)
