"""Outbound-only Developer Workspace gateway.

The host never listens on a public interface. The renter workspace stays on a
per-session Docker internal network with no Internet route. A separate hardened
TCP proxy, which has neither the GPU nor the workspace volume, is the only
container published on 127.0.0.1. All renter traffic is then relayed through
authenticated GPUbnb API requests. The API remains the only Internet-facing
endpoint.

Mining/rental exclusivity, and surviving a crash or agent restart without ever
running a miner and a renter's workspace at once, are both enforced here rather
than left to the Tauri GUI - see mining_guard.py and _adopt_or_start_runtime /
_sweep_orphaned_containers below for why.
"""
from __future__ import annotations

import base64
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

import websocket

from .client import ApiClient, agent_request
from .host_tunnel import HostTunnelSupervisor
from .mining_guard import ProcessInspector, WindowsProcessInspector, miner_install_root, stop_all_miners_and_verify
from .runner import DATA_HOME_TMPFS, DEVELOPER_HOME_TMPFS, MOBILE_HOME_TMPFS, gpu_passthrough_flags
from .storage import load_config, load_key
from . import direct_link, gaming_space, studio_space
from .site_signal import QUIET_SECONDS, SiteSignal
from .runtime_images import assert_admitted_image, workspace_image
from .workspace_disk_guard import WorkspaceDiskGuard, reusable_bytes, storage_limit

PINNED_DEVELOPER_IMAGE = re.compile(r"^ghcr\.io/(?:khemisset18|gpubnb)/gpubnb-developer@sha256:[a-f0-9]{64}$")
# Official upstream images, not GPUbnb-built ones - see runtime_images.DEFAULT_DATA_IMAGE / DEFAULT_AI_IMAGE / DEFAULT_VIDEO_IMAGE / DEFAULT_AUDIO_IMAGE.
PINNED_DATA_IMAGE = re.compile(r"^quay\.io/jupyter/datascience-notebook@sha256:[a-f0-9]{64}$")
PINNED_AI_IMAGE = re.compile(r"^quay\.io/jupyter/pytorch-notebook@sha256:[a-f0-9]{64}$")
# Same image family as Data (see runtime_images.DEFAULT_VIDEO_IMAGE) - its
# already-present ffmpeg build has real h264_nvenc/hevc_nvenc/av1_nvenc.
PINNED_VIDEO_IMAGE = re.compile(r"^quay\.io/jupyter/datascience-notebook@sha256:[a-f0-9]{64}$")
# Same image family again (see runtime_images.DEFAULT_AUDIO_IMAGE) - its
# ffmpeg build has real audio DSP filters (loudnorm, acompressor, equalizer).
PINNED_AUDIO_IMAGE = re.compile(r"^quay\.io/jupyter/datascience-notebook@sha256:[a-f0-9]{64}$")
# Same image family again (see runtime_images.DEFAULT_API_IMAGE) - launched
# headless (DOCKER_STACKS_JUPYTER_CMD=server, every UI extension disabled),
# exposing only jupyter_server's own REST + WebSocket kernel API.
PINNED_API_IMAGE = re.compile(r"^quay\.io/jupyter/datascience-notebook@sha256:[a-f0-9]{64}$")
# Not a registry image: this custom GPUbnb image (workspaces/mobile/Dockerfile)
# is built and tagged LOCALLY on this dev/test host only, never pushed
# anywhere - see runtime_images.DEFAULT_MOBILE_IMAGE. Still a genuine
# content-addressed digest reference though: Docker records a local
# `RepoDigests` entry for a locally-built, locally-tagged image too
# (confirmed live: `docker run gpubnb-mobile-workspace@sha256:<id>` resolves
# and runs with no push/pull ever having happened), so this is exactly as
# immutable as every other workspace's registry-pulled `repo@sha256:...` -
# just not fetchable from anywhere else.
PINNED_MOBILE_IMAGE = re.compile(r"^gpubnb-mobile-workspace@sha256:[a-f0-9]{64}$")
# Same "local-only, never pushed" status as PINNED_MOBILE_IMAGE - see its
# comment and runtime_images.DEFAULT_SECURITY_LAB_IMAGE.
PINNED_SECURITY_LAB_IMAGE = re.compile(r"^gpubnb-security-lab-workspace@sha256:[a-f0-9]{64}$")
# Same "local-only, never pushed" status again. NOT REAL_WORKING, NOT
# bookable - see runtime_images.DEFAULT_CLOUD_DESKTOP_IMAGE/
# DEFAULT_CREATOR_IMAGE and docs/SESSION_RESUME.md section 8/9.
PINNED_CLOUD_DESKTOP_IMAGE = re.compile(r"^gpubnb-cloud-desktop-workspace@sha256:[a-f0-9]{64}$")
PINNED_CREATOR_IMAGE = re.compile(r"^gpubnb-creator-workspace@sha256:[a-f0-9]{64}$")
PINNED_CAD_IMAGE = re.compile(r"^gpubnb-cad-workspace@sha256:[a-f0-9]{64}$")
# Every workspace surface this gateway runs listens on this port inside its
# container; the loopback proxy (workspaces/developer/loopback-proxy.js, reused
# unmodified for every slug) forwards to exactly this port, so a new workspace
# surface must be configured to bind here rather than its tool's own default.
WORKSPACE_ENTRY_PORT = 3000
GATEWAY_WORKSPACE_SLUGS = frozenset({"developer", "data", "ai", "video", "audio", "api", "mobile", "security-lab", "gaming"})
# Workspaces whose container genuinely needs the GPU attached (--gpus), scoped
# to the exact hardware UUID the rental resource authority leased for that
# session - never a fixed device index. Data, Audio, API, Mobile and
# Security Lab intentionally excluded: none of their containers ever touch
# the GPU (audio DSP has no hardware-codec equivalent to Video's NVENC; API
# Workspace is a CPU-only headless code-execution surface by design; Mobile
# is a real headless Android build/dev environment - compiling an APK/AAR
# needs no GPU, and no graphical emulator is offered since /dev/kvm is
# confirmed absent on this host; Security Lab's tshark/YARA/radare2 are all
# CPU-only analysis tools), even though their bookings still reserve the
# machine's GPU for exclusivity/billing purposes, same as every other
# workspace on this platform (see rental-resource-authority.ts) - the
# renter is still renting the whole machine.
#
# Creator/Cloud Desktop/CAD/Gaming ARE included here (real GPU-accelerated
# desktop rendering genuinely needs the device attached) even though none
# of the four is REAL_WORKING or in GATEWAY_WORKSPACE_SLUGS yet - this is
# prepared, unit-tested-with-mocks code, unreachable in production until a
# real Linux GPU host validates it and that slug is deliberately added to
# GATEWAY_WORKSPACE_SLUGS too. See docs/SESSION_RESUME.md section 8/9.
GPU_ATTACHED_WORKSPACE_SLUGS = frozenset({
    "developer", "ai", "video",
    "creator", "cloud-desktop", "cad", "gaming",
})
CONTAINER_PREFIX = "gpubnb-dev-"
PROXY_PREFIX = "gpubnb-dev-proxy-"
VOLUME_PREFIX = "gpubnb-workspace-"
INTERNAL_NETWORK_PREFIX = "gpubnb-workspace-internal-"
GATEWAY_NETWORK_NAME = "gpubnb-workspace-gateway"
HEALTH_TIMEOUT_SECONDS = 30.0
START_TIMEOUT_SECONDS = 120
PORT_DISCOVERY_TIMEOUT_SECONDS = 10.0
# Asked every second, day and night, the site sent about 7 GB a month to one idle computer: more than its
# free host gives. Only a rental that is not ready yet needs a quick eye.
RECONCILE_INTERVAL_SECONDS = 10.0
STARTING_INTERVAL_SECONDS = 1.0
USAGE_REPORT_INTERVAL_SECONDS = 10.0
WS_MAX_FRAME_BYTES = 4 * 1024 * 1024
HTTP_RELAY_MAX_CONCURRENCY = 12


class DockerRunner(Protocol):
    def __call__(self, args: list[str], timeout: int = 30, check: bool = True) -> "subprocess.CompletedProcess[str]": ...


def _real_docker(args: list[str], timeout: int = 30, check: bool = True) -> "subprocess.CompletedProcess[str]":
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False, shell=False)
    if check and result.returncode != 0:
        raise RuntimeError(f"workspace_docker_failed:{args[0]}:{result.returncode}:{result.stderr[:500].strip()}")
    return result


def _real_health_check(port: int) -> bool:
    # A 4xx here (e.g. code-server or Jupyter's Tornado router 404ing an
    # unknown /healthz path) means the app is genuinely up and answering HTTP
    # requests - urlopen() raises HTTPError for any non-2xx/3xx status instead
    # of returning it, so without this except branch the "200 <= status < 500
    # counts as healthy" contract below silently never fired for any real 4xx
    # response. Confirmed live: Jupyter's real 404 on /healthz was being
    # treated as connection failure and looped until developer_workspace_health_timeout.
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as response:
            return 200 <= response.status < 500
    except urllib.error.HTTPError as exc:
        return 200 <= exc.code < 500
    except Exception:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


_RELAY_OPENER = urllib.request.build_opener(_NoRedirect)


@dataclass
class Runtime:
    session_id: str
    container_name: str
    proxy_name: str
    volume_name: str
    network_name: str
    port: int
    workspace_slug: str = "developer"


def _session_suffix(session_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]", "", session_id)[-16:] or "session"


def names_for_session(session_id: str) -> tuple[str, str]:
    suffix = _session_suffix(session_id)
    return f"{CONTAINER_PREFIX}{suffix}", f"{VOLUME_PREFIX}{suffix}"


def proxy_name_for_session(session_id: str) -> str:
    return f"{PROXY_PREFIX}{_session_suffix(session_id)}"


def network_name_for_session(session_id: str) -> str:
    return f"{INTERNAL_NETWORK_PREFIX}{_session_suffix(session_id)}"


def upload_timeout(body: dict[str, Any] | None) -> int:
    """12 s, plus the time a large body needs on a 1 Mbit/s upload link, within the server's wait."""
    parts = [body or {}, *((body or {}).get("frames") or [])]
    size = sum(len(str(part.get(key) or "")) for part in parts for key in ("bodyBase64", "dataBase64"))
    return min(80, 12 + size // 125_000)


class GatewaySupervisor:
    def __init__(
        self,
        api: ApiClient,
        key: Any,
        machine_id: str,
        config: dict[str, Any],
        docker_runner: DockerRunner | None = None,
        process_inspector: ProcessInspector | None = None,
        health_check: Callable[[int], bool] | None = None,
        mining_guard: Callable[[], bool] | None = None,
        error_callback: Callable[[Exception], None] | None = None,
    ) -> None:
        self.api = api
        self.key = key
        self.machine_id = machine_id
        self.config = config
        self.runtimes: dict[str, Runtime] = {}
        self.channels: dict[str, websocket.WebSocket] = {}
        self.session_channels: dict[str, set[str]] = {}
        self.usage_last_report: dict[str, float] = {}
        self.start_failures: dict[str, int] = {}
        self.start_retry_at: dict[str, float] = {}
        self.stop_event = threading.Event()
        self._error_callback = error_callback
        self._last_error_signature: str | None = None
        self._last_error_reported_at = 0.0
        self._http_slots = threading.BoundedSemaphore(HTTP_RELAY_MAX_CONCURRENCY)
        self.host_tunnels = HostTunnelSupervisor(api, key, machine_id, config)
        self.ends_at: dict[str, object] = {}
        self.site = SiteSignal()  # nobody calls until the permanent connection says so
        self.direct_links = direct_link.DirectLinks(lambda text: self._report_error(RuntimeError(text)))
        self._docker_runner: DockerRunner = docker_runner or _real_docker
        self.disk_guard = WorkspaceDiskGuard(self._docker, on_error=self._report_error)
        self._process_inspector: ProcessInspector = process_inspector or WindowsProcessInspector()
        self._health_check: Callable[[int], bool] = health_check or _real_health_check
        self._mining_guard: Callable[[], bool] = mining_guard or (
            lambda: stop_all_miners_and_verify(miner_install_root(), self._process_inspector)
        )

    def _request(self, path: str, method: str = "GET", body: dict[str, Any] | None = None) -> dict[str, Any]:
        return agent_request(self.api, self.key, self.machine_id, path, method, body, upload_timeout(body))

    def _docker(self, args: list[str], timeout: int = 30, check: bool = True) -> "subprocess.CompletedProcess[str]":
        return self._docker_runner(args, timeout=timeout, check=check)

    def _stop_mining_and_verify(self) -> bool:
        return self._mining_guard()

    def _ensure_networks(self, internal_network: str) -> None:
        internal = self._docker(["network", "inspect", internal_network], check=False)
        if internal.returncode != 0:
            self._docker(["network", "create", "--internal", internal_network])
        gateway = self._docker(["network", "inspect", GATEWAY_NETWORK_NAME], check=False)
        if gateway.returncode != 0:
            self._docker(["network", "create", GATEWAY_NETWORK_NAME])

    def _leased_gpu_uuids(self) -> list[str] | None:
        return None

    def _attaches_gpu(self, workspace_slug: str) -> bool:
        return studio_space.uses_gpu(
            workspace_image(self.config, workspace_slug), workspace_slug, GPU_ATTACHED_WORKSPACE_SLUGS)

    def _developer_image(self) -> str:
        return self._workspace_image("developer")

    def _workspace_image(self, workspace_slug: str) -> str:
        image = workspace_image(self.config, workspace_slug)
        if studio_space.is_studio(image, workspace_slug) or gaming_space.is_gaming(image, workspace_slug):
            return image
        if workspace_slug == "developer":
            if not PINNED_DEVELOPER_IMAGE.fullmatch(image):
                raise RuntimeError("developer_workspace_image_must_be_official_and_digest_pinned")
            return image
        if workspace_slug == "data":
            if not PINNED_DATA_IMAGE.fullmatch(image):
                raise RuntimeError("data_workspace_image_must_be_official_and_digest_pinned")
            return image
        if workspace_slug == "ai":
            if not PINNED_AI_IMAGE.fullmatch(image):
                raise RuntimeError("ai_workspace_image_must_be_official_and_digest_pinned")
            return image
        if workspace_slug == "video":
            if not PINNED_VIDEO_IMAGE.fullmatch(image):
                raise RuntimeError("video_workspace_image_must_be_official_and_digest_pinned")
            return image
        if workspace_slug == "audio":
            if not PINNED_AUDIO_IMAGE.fullmatch(image):
                raise RuntimeError("audio_workspace_image_must_be_official_and_digest_pinned")
            return image
        if workspace_slug == "api":
            if not PINNED_API_IMAGE.fullmatch(image):
                raise RuntimeError("api_workspace_image_must_be_official_and_digest_pinned")
            return image
        if workspace_slug == "mobile":
            if not PINNED_MOBILE_IMAGE.fullmatch(image):
                raise RuntimeError("mobile_workspace_image_must_be_locally_built_and_digest_pinned")
            return image
        if workspace_slug == "security-lab":
            if not PINNED_SECURITY_LAB_IMAGE.fullmatch(image):
                raise RuntimeError("security_lab_workspace_image_must_be_locally_built_and_digest_pinned")
            return image
        # Creator / Cloud Desktop / CAD - NOT REAL_WORKING, NOT
        # bookable (not in GATEWAY_WORKSPACE_SLUGS - see that constant's
        # comment). This branch exists only so the launch logic below is
        # real and unit-testable with mocks ahead of a future Linux GPU
        # host validating it - see docs/SESSION_RESUME.md section 8/9.
        if workspace_slug == "cloud-desktop":
            if not PINNED_CLOUD_DESKTOP_IMAGE.fullmatch(image):
                raise RuntimeError("cloud_desktop_workspace_image_must_be_locally_built_and_digest_pinned")
            return image
        if workspace_slug == "creator":
            if not PINNED_CREATOR_IMAGE.fullmatch(image):
                raise RuntimeError("creator_workspace_image_must_be_locally_built_and_digest_pinned")
            return image
        if workspace_slug == "cad":
            if not PINNED_CAD_IMAGE.fullmatch(image):
                raise RuntimeError("cad_workspace_image_must_be_locally_built_and_digest_pinned")
            return image
        if workspace_slug == "gaming":
            # The earlier local image had fewer protections and is never started.
            raise RuntimeError("gaming_workspace_image_must_be_official_and_digest_pinned")
        raise RuntimeError(f"unsupported_gateway_workspace_slug:{workspace_slug}")

    def _container_running(self, container: str) -> bool:
        inspect = self._docker(["inspect", "--format", "{{.State.Running}}", container], check=False)
        return inspect.returncode == 0 and inspect.stdout.strip() == "true"

    def _discover_port(self, container: str) -> int | None:
        port_result = self._docker(["port", container, f"{WORKSPACE_ENTRY_PORT}/tcp"], check=False)
        if port_result.returncode != 0:
            return None
        match = re.search(r"(?:127\.0\.0\.1|\[::1\]|::1):(\d+)", port_result.stdout)
        return int(match.group(1)) if match else None

    @staticmethod
    def _single_line(value: str, limit: int = 500) -> str:
        return re.sub(r"[\x00-\x20\x7f]+", " ", value).strip()[:limit]

    def _container_exit_error(self, container: str) -> RuntimeError:
        state = self._docker([
            "inspect", "--format",
            "exit={{.State.ExitCode}} oom={{.State.OOMKilled}} error={{.State.Error}}",
            container,
        ], check=False)
        logs = self._docker(["logs", "--tail", "100", container], check=False)
        state_text = self._single_line(state.stdout or state.stderr) or "state_unavailable"
        log_text = self._single_line(f"{logs.stdout}\n{logs.stderr}") or "no_container_logs"
        return RuntimeError(f"developer_workspace_container_exited:{state_text}:logs={log_text}")

    def _launch_workspace_container(
        self, container: str, volume: str, internal_network: str, image: str,
        workspace_slug: str = "developer",
    ) -> None:
        if gaming_space.is_gaming(image, workspace_slug):
            limit = self.disk_guard.limits[container] = storage_limit(
                self.config, workspace_slug, reusable=lambda: reusable_bytes(self._docker, self._developer_image()))
            gaming_space.launch(self._docker, container, volume, internal_network, image, self._leased_gpu_uuids(),
                                storage_bytes=limit)
            return
        if studio_space.is_studio(image, workspace_slug):
            self._docker(studio_space.run_args(
                container, volume, internal_network, image, workspace_slug, self._leased_gpu_uuids(),
            ), timeout=START_TIMEOUT_SECONDS)
            return
        if workspace_slug == "api":
            # Same official image as Data/Video/Audio, but launched headless:
            # DOCKER_STACKS_JUPYTER_CMD=server (not the default "lab") plus
            # every UI extension explicitly disabled via
            # --ServerApp.jpserver_extensions, leaving only jupyter_server's
            # own REST + WebSocket kernel API (confirmed live: /lab and /tree
            # both 404; /api/kernels plus a real kernel execute round-trip
            # both work). disable_check_xsrf matches the trust model every
            # other workspace already uses here - jupyter's own token/password
            # auth is off too, because the real security boundary is the
            # GPUbnb-authenticated relay in front of this container, not
            # anything jupyter itself enforces - so a renter's own script can
            # call the REST API directly without first performing a
            # browser-only cookie/XSRF handshake. No GPU: CPU-only by design,
            # so this workspace stays usable on machines without one.
            self._docker([
                "run", "-d", "--name", container,
                "--network", internal_network,
                "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--pids-limit=512", "--memory=4g", "--cpus=2",
                "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
                DATA_HOME_TMPFS,
                "--mount", f"type=volume,source={volume},target=/home/jovyan/work",
                "--env", "DOCKER_STACKS_JUPYTER_CMD=server",
                image,
                "start-notebook.py",
                "--ServerApp.ip=0.0.0.0", f"--ServerApp.port={WORKSPACE_ENTRY_PORT}",
                "--ServerApp.token=", "--ServerApp.password=",
                "--ServerApp.disable_check_xsrf=True",
                "--ServerApp.root_dir=/home/jovyan/work",
                "--ServerApp.allow_remote_access=True",
                "--ServerApp.jpserver_extensions="
                '{"jupyterlab": False, "notebook": False, "nbclassic": False, '
                '"jupyterlab_git": False, "nbdime": False}',
            ], timeout=START_TIMEOUT_SECONDS)
            return
        if workspace_slug in ("data", "ai", "video", "audio"):
            # All four are jupyter/docker-stacks images (same jovyan/uid-1000/
            # gid-100/tini+start-notebook.py conventions) - only GPU
            # passthrough and the memory budget differ. This is the legacy
            # (no rental-resource-authority) path: falls back to
            # gpu_passthrough_flags()'s device=0, exactly like Developer's
            # own legacy branch below - v5's override replaces this with the
            # exact leased GPU UUID whenever the protocol is available.
            args = [
                "run", "-d", "--name", container,
                "--network", internal_network,
                "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--pids-limit=512", "--memory=8g" if workspace_slug in ("ai", "video") else "--memory=4g", "--cpus=2",
                "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
                DATA_HOME_TMPFS,
                # The official image bakes /home/jovyan/work in as jovyan:users
                # already, so a fresh volume mounted here inherits that
                # ownership on first use - confirmed live (no separate chown
                # step needed, unlike a path Docker has to create from scratch).
                "--mount", f"type=volume,source={volume},target=/home/jovyan/work",
            ]
            if workspace_slug == "ai":
                args += gpu_passthrough_flags("compute,utility")
            elif workspace_slug == "video":
                # NVENC needs the "video" driver capability too - confirmed
                # live it fails closed without it, not a silent fallback.
                args += gpu_passthrough_flags("compute,utility,video")
            args += [
                image,
                "start-notebook.py",
                "--ServerApp.ip=0.0.0.0", f"--ServerApp.port={WORKSPACE_ENTRY_PORT}",
                "--ServerApp.token=", "--ServerApp.password=",
                "--ServerApp.root_dir=/home/jovyan/work",
                "--ServerApp.allow_remote_access=True",
            ]
            self._docker(args, timeout=START_TIMEOUT_SECONDS)
            return
        if workspace_slug == "mobile":
            # Custom local image (workspaces/mobile/Dockerfile) - real code-server
            # terminal/editor, real Android SDK/Gradle, no GPU (a headless
            # Android build needs none). Do NOT override --entrypoint here like
            # the generic Developer branch below does: the image's own baked-in
            # ENTRYPOINT (gpubnb-mobile-entrypoint) seeds a pre-warmed offline
            # Gradle cache into $HOME/.gradle and the sample project into
            # /workspace on first run, before exec'ing code-server - skipping it
            # would silently lose that. MOBILE_HOME_TMPFS (2048m), not the
            # smaller DEVELOPER_HOME_TMPFS: the seeded Gradle cache alone is
            # ~700MB - confirmed live that 512m overflows mid-seed ("No space
            # left on device", the container then exits and the session never
            # comes up).
            self._docker([
                "run", "-d", "--name", container,
                "--network", internal_network,
                "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--pids-limit=512", "--memory=6g", "--cpus=2",
                "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
                MOBILE_HOME_TMPFS,
                "--mount", f"type=volume,source={volume},target=/workspace",
                image,
                "--bind-addr", f"0.0.0.0:{WORKSPACE_ENTRY_PORT}", "--auth", "none", "/workspace",
            ], timeout=START_TIMEOUT_SECONDS)
            return
        if workspace_slug == "security-lab":
            # Custom local image (workspaces/security-lab/Dockerfile) - real
            # code-server terminal/editor, real tshark/YARA/radare2, no GPU
            # (none of the three tools use one). Standard --entrypoint
            # code-server override, same as Developer's own branch below -
            # no custom entrypoint wrapper needed here, unlike Mobile: there
            # is no pre-warmed cache to seed. DEVELOPER_HOME_TMPFS (512m) is
            # plenty - nothing here approaches Mobile's ~700MB Gradle cache.
            self._docker([
                "run", "-d", "--name", container,
                "--network", internal_network,
                "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--pids-limit=512", "--memory=4g", "--cpus=2",
                "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
                DEVELOPER_HOME_TMPFS,
                "--mount", f"type=volume,source={volume},target=/workspace",
                "--entrypoint", "code-server", image,
                "--bind-addr", f"0.0.0.0:{WORKSPACE_ENTRY_PORT}", "--auth", "none", "/workspace",
            ], timeout=START_TIMEOUT_SECONDS)
            return
        if workspace_slug in ("cloud-desktop", "creator", "cad", "gaming"):
            # NOT REAL_WORKING, NOT bookable - unreachable in production
            # because none of these four slugs is in
            # GATEWAY_WORKSPACE_SLUGS. Prepared ahead of a future Linux GPU
            # host per docs/SESSION_RESUME.md section 8/9. All four share
            # one real, live-confirmed launch profile (linuxserver/webtop,
            # ubuntu-xfce base): deliberately NO --read-only and NO
            # --cap-drop=ALL - both confirmed live to break this image (it
            # self-configures nginx/SSL/web assets into several paths at
            # container startup, and its s6-overlay init needs real Linux
            # capabilities to remap PUID/PGID) - see
            # workspaces/cloud-desktop/NOT_YET_WORKING.md for the exact
            # errors. --security-opt=no-new-privileges plus a real /config
            # volume (this image's own persistent-data convention, not
            # /workspace) is the confirmed-working reduced hardening
            # profile instead. GPU passthrough uses "graphics,display,
            # utility,compute" (not the compute-only capability set every
            # other GPU workspace here uses) because Selkies needs the
            # "graphics"/"display" driver capabilities for
            # OpenGL/EGL/DRI, not just CUDA compute - untested end-to-end
            # without a real /dev/dri host (see the preflight script).
            self._docker([
                "run", "-d", "--name", container,
                "--network", internal_network,
                "--security-opt=no-new-privileges",
                "--pids-limit=1024",
                "--memory=8g" if workspace_slug in ("creator", "cad", "gaming") else "--memory=4g",
                "--cpus=4" if workspace_slug in ("creator", "cad", "gaming") else "--cpus=2",
                "--tmpfs=/tmp:rw,exec,nosuid,size=1024m",
                "--mount", f"type=volume,source={volume},target=/config",
                "--env", "PUID=1000", "--env", "PGID=1000",
                *gpu_passthrough_flags("graphics,display,utility,compute"),
                image,
            ], timeout=START_TIMEOUT_SECONDS)
            return
        self._docker([
            "run", "-d", "--name", container,
            "--network", internal_network,
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--pids-limit=512", "--memory=4g", "--cpus=2",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
            DEVELOPER_HOME_TMPFS,
            "--mount", f"type=volume,source={volume},target=/workspace",
            *gpu_passthrough_flags("compute,utility"),
            "--entrypoint", "code-server", image,
            "--bind-addr", f"0.0.0.0:{WORKSPACE_ENTRY_PORT}", "--auth", "none", "/workspace",
        ], timeout=START_TIMEOUT_SECONDS)

    def _launch_proxy_container(
        self, proxy: str, workspace: str, internal_network: str, image: str
    ) -> None:
        # Always the Developer image, regardless of which workspace_slug is being
        # served: loopback-proxy.js is a dumb TCP relay to WORKSPACE_ENTRY_PORT,
        # not specific to code-server, and only the Developer image is a
        # GPUbnb-built artifact known to carry it. Reusing it here means adding a
        # new workspace surface never requires building/publishing a new image
        # just to get this relay - see _start_runtime.
        self._docker([
            "run", "-d", "--name", proxy,
            "--network", GATEWAY_NETWORK_NAME,
            "-p", "127.0.0.1::3000",
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--pids-limit=64", "--memory=128m", "--cpus=0.25",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=16m,mode=1777",
            "--user=1000:1000", "--no-healthcheck",
            "--env", f"GPUBNB_TARGET={workspace}",
            "--entrypoint", "node", image,
            "/usr/local/lib/gpubnb/loopback-proxy.js",
        ], timeout=START_TIMEOUT_SECONDS)
        self._docker(["network", "connect", internal_network, proxy])

    def _wait_healthy(self, port: int, deadline: float | None = None) -> bool:
        deadline = deadline if deadline is not None else time.time() + HEALTH_TIMEOUT_SECONDS
        while time.time() < deadline:
            if self._health_check(port):
                return True
            time.sleep(0.5)
        return False

    def _start_runtime(self, session_id: str, workspace_slug: str = "developer") -> Runtime:
        image = self._workspace_image(workspace_slug)
        if not self._stop_mining_and_verify():
            raise RuntimeError("workspace_start_blocked_mining_stop_unverified")
        container, volume = names_for_session(session_id)
        proxy = proxy_name_for_session(session_id)
        internal_network = network_name_for_session(session_id)
        self._ensure_networks(internal_network)
        self._docker(["volume", "create", volume])
        self._launch_workspace_container(container, volume, internal_network, image, workspace_slug)
        if not self._container_running(container):
            error = self._container_exit_error(container)
            self._cleanup_names(container, volume)
            raise error
        try:
            # Always the Developer image for the proxy - see _launch_proxy_container.
            self._launch_proxy_container(proxy, container, internal_network, self._developer_image())
        except Exception:
            self._cleanup_names(container, volume)
            raise

        port = None
        port_deadline = time.time() + PORT_DISCOVERY_TIMEOUT_SECONDS
        while time.time() < port_deadline:
            if not self._container_running(container):
                error = self._container_exit_error(container)
                self._cleanup_names(container, volume)
                raise error
            if not self._container_running(proxy):
                error = self._container_exit_error(proxy)
                self._cleanup_names(container, volume)
                raise error
            port = self._discover_port(proxy)
            if port is not None:
                break
            time.sleep(0.2)
        if port is None:
            self._cleanup_names(container, volume)
            raise RuntimeError("developer_workspace_loopback_proxy_port_missing")
        if not self._wait_healthy(port):
            failed = next(
                (name for name in (container, proxy) if not self._container_running(name)),
                None,
            )
            if failed is not None:
                error = self._container_exit_error(failed)
                self._cleanup_names(container, volume)
                raise error
            self._cleanup_names(container, volume)
            raise RuntimeError("developer_workspace_health_timeout")
        runtime = Runtime(session_id, container, proxy, volume, internal_network, port, workspace_slug)
        self.runtimes[session_id] = runtime
        return runtime

    def _adopt_or_start_runtime(self, session_id: str, workspace_slug: str = "developer") -> Runtime:
        container, volume = names_for_session(session_id)
        proxy = proxy_name_for_session(session_id)
        internal_network = network_name_for_session(session_id)
        if self._container_running(container) and self._container_running(proxy):
            port = self._discover_port(proxy)
            if port is not None and self._health_check(port):
                self.disk_guard.limits.setdefault(container, storage_limit(self.config, workspace_slug))
                runtime = Runtime(
                    session_id, container, proxy, volume, internal_network, port, workspace_slug
                )
                self.runtimes[session_id] = runtime
                return runtime
        self._cleanup_names(container, volume)
        return self._start_runtime(session_id, workspace_slug)

    def _cleanup_names(self, container: str, volume: str) -> bool:
        suffix = container[len(CONTAINER_PREFIX):]
        proxy = f"{PROXY_PREFIX}{suffix}"
        internal_network = f"{INTERNAL_NETWORK_PREFIX}{suffix}"
        self._docker(["rm", "-f", proxy], check=False)
        self._docker(["rm", "-f", container], check=False)
        gaming_cleaned = gaming_space.cleanup(self._docker, container)
        proxy_inspect = self._docker(["inspect", proxy], check=False)
        workspace_inspect = self._docker(["inspect", container], check=False)
        self._docker(["volume", "rm", "-f", volume], check=False)
        volume_inspect = self._docker(["volume", "inspect", volume], check=False)
        self._docker(["network", "rm", internal_network], check=False)
        network_inspect = self._docker(
            ["network", "inspect", internal_network], check=False
        )
        return gaming_cleaned and all(
            item.returncode != 0
            for item in (
                proxy_inspect,
                workspace_inspect,
                volume_inspect,
                network_inspect,
            )
        )

    def _close_session_channels(self, session_id: str) -> None:
        for channel_id in self.session_channels.pop(session_id, set()):
            ws = self.channels.pop(channel_id, None)
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass

    def _direct_link(self, runtime: Runtime, method: str, body: bytes) -> tuple[int, dict[str, str], bytes] | None:
        """Answers the page of a Gaming space that asks for a link without the relay; None: not offered here."""
        if runtime.workspace_slug != gaming_space.GAMING_SLUG or not direct_link.available(self.config):
            return None
        reply = b'{"offered":true}'
        if method == "POST":
            reply = self.direct_links.answer(runtime.session_id, runtime.port, body)
        return 200, {"Content-Type": "application/json", "Cache-Control": "no-store"}, reply

    def _stop_runtime(self, session_id: str) -> bool:
        self.host_tunnels.stop(session_id)
        self.direct_links.stop(session_id)
        self._close_session_channels(session_id)
        self.usage_last_report.pop(session_id, None)
        self.start_failures.pop(session_id, None)
        self.start_retry_at.pop(session_id, None)
        runtime = self.runtimes.pop(session_id, None)
        if runtime is None:
            container, volume = names_for_session(session_id)
            return self._cleanup_names(container, volume)
        return self._cleanup_names(runtime.container_name, runtime.volume_name)

    def _report_running_usage(self, runtime: Runtime) -> None:
        now = time.monotonic()
        previous = self.usage_last_report.setdefault(runtime.session_id, now)
        elapsed = int(now - previous)
        if elapsed < USAGE_REPORT_INTERVAL_SECONDS:
            return
        if (
            not self._container_running(runtime.container_name)
            or not self._container_running(runtime.proxy_name)
            or not self._health_check(runtime.port)
        ):
            self.usage_last_report[runtime.session_id] = now
            return
        interval = max(1, min(30, elapsed))
        self._request(
            f"/agent/workspace-gateway/{runtime.session_id}/usage",
            "POST",
            {
                "machineId": self.machine_id,
                "counter": str(int(time.time() * 1000)),
                "intervalSeconds": interval,
                "available": True,
            },
        )
        self.usage_last_report[runtime.session_id] = now

    def _sweep_orphaned_containers(self, desired_session_ids: set[str]) -> None:
        desired_workspaces = {
            names_for_session(session_id)[0] for session_id in desired_session_ids
        }
        desired_proxies = {
            proxy_name_for_session(session_id) for session_id in desired_session_ids
        }
        desired_volumes = {
            names_for_session(session_id)[1] for session_id in desired_session_ids
        }
        desired_networks = {
            network_name_for_session(session_id) for session_id in desired_session_ids
        }
        adopted_workspaces = {
            runtime.container_name for runtime in self.runtimes.values()
        }
        adopted_proxies = {runtime.proxy_name for runtime in self.runtimes.values()}
        adopted_volumes = {runtime.volume_name for runtime in self.runtimes.values()}
        adopted_networks = {runtime.network_name for runtime in self.runtimes.values()}

        listing = self._docker(
            [
                "ps", "-a", "--filter", f"name=^{CONTAINER_PREFIX}",
                "--format", "{{.Names}}",
            ],
            check=False,
        )
        if listing.returncode == 0:
            for name in listing.stdout.splitlines():
                name = name.strip()
                if not name or name.startswith(PROXY_PREFIX):
                    continue
                if name in desired_workspaces or name in adopted_workspaces:
                    continue
                volume = VOLUME_PREFIX + name[len(CONTAINER_PREFIX):]
                self._cleanup_names(name, volume)

        proxy_listing = self._docker(
            [
                "ps", "-a", "--filter", f"name=^{PROXY_PREFIX}",
                "--format", "{{.Names}}",
            ],
            check=False,
        )
        if proxy_listing.returncode == 0:
            for proxy in proxy_listing.stdout.splitlines():
                proxy = proxy.strip()
                if not proxy or proxy in desired_proxies or proxy in adopted_proxies:
                    continue
                suffix = proxy[len(PROXY_PREFIX):]
                self._cleanup_names(
                    f"{CONTAINER_PREFIX}{suffix}", f"{VOLUME_PREFIX}{suffix}"
                )

        volume_listing = self._docker(
            [
                "volume", "ls", "--filter", f"name=^{VOLUME_PREFIX}",
                "--format", "{{.Name}}",
            ],
            check=False,
        )
        if volume_listing.returncode == 0:
            for volume in volume_listing.stdout.splitlines():
                volume = volume.strip()
                if not volume or volume in desired_volumes or volume in adopted_volumes:
                    continue
                suffix = volume[len(VOLUME_PREFIX):]
                self._cleanup_names(
                    f"{CONTAINER_PREFIX}{suffix}", volume
                )

        network_listing = self._docker(
            [
                "network", "ls", "--filter", f"name=^{INTERNAL_NETWORK_PREFIX}",
                "--format", "{{.Name}}",
            ],
            check=False,
        )
        if network_listing.returncode == 0:
            for network in network_listing.stdout.splitlines():
                network = network.strip()
                if (
                    not network
                    or network in desired_networks
                    or network in adopted_networks
                ):
                    continue
                self._docker(["network", "rm", network], check=False)

    @staticmethod
    def _expired(value: object) -> bool:
        if not isinstance(value, str):
            return True
        try:
            expires = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return True
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return expires <= datetime.now(timezone.utc)

    def _reconcile_sessions(self) -> None:
        desired = self._request(f"/agent/workspace-gateway/{self.machine_id}/desired")
        sessions = desired.get("sessions") or []
        data_plane = desired.get("dataPlane") if isinstance(desired.get("dataPlane"), dict) else {}
        host_tunnel_enabled = data_plane.get("hostTunnelEnabled") is True
        keep_alive_ids = {
            str(session.get("id") or "")
            for session in sessions
            if str(session.get("status") or "") in {"READY", "RUNNING"}
        }
        self._sweep_orphaned_containers(keep_alive_ids)
        self.host_tunnels.stop_except(keep_alive_ids)
        self.ends_at = {str(session.get("id") or ""): session.get("expiresAt") for session in sessions}
        for session in sessions:
            session_id = str(session.get("id") or "")
            status = str(session.get("status") or "")
            # Missing/unrecognized workspaceSlug defaults to "developer": every
            # session this endpoint returned before workspaceSlug existed was a
            # Developer one, and the API's /desired filter (workspace-gateway.ts)
            # only ever returns slugs this gateway actually knows how to run.
            workspace_slug = str(session.get("workspaceSlug") or "developer")
            if workspace_slug not in GATEWAY_WORKSPACE_SLUGS:
                workspace_slug = "developer"
            metadata = session.get("connectionMetadata") if isinstance(session.get("connectionMetadata"), dict) else {}
            if (
                status in {"STOP_REQUESTED", "STOPPING"}
                or session_id in self.disk_guard.blocked
                or self._expired(session.get("expiresAt"))
            ):
                cleaned = self._stop_runtime(session_id)
                self._request(f"/agent/workspace-gateway/{session_id}/stopped", "POST", {"machineId": self.machine_id, "cleaned": cleaned})
                continue
            if status not in {"READY", "RUNNING"}:
                continue
            existing = self.runtimes.get(session_id)
            if existing is not None and (
                not self._container_running(existing.container_name)
                or not self._container_running(existing.proxy_name)
            ):
                self.runtimes.pop(session_id, None)
                existing = None
            if existing is None:
                if time.monotonic() < self.start_retry_at.get(session_id, 0.0):
                    continue
                try:
                    # Only the image the API's admission authority admitted for this
                    # session may run, whether a container is started or adopted.
                    assert_admitted_image(self._workspace_image(workspace_slug), session.get("admittedImageDigest"))
                    existing = self._adopt_or_start_runtime(session_id, workspace_slug)
                except Exception:
                    failures = self.start_failures.get(session_id, 0) + 1
                    self.start_failures[session_id] = failures
                    self.start_retry_at[session_id] = time.monotonic() + min(
                        60.0, 5.0 * (2 ** min(failures - 1, 4))
                    )
                    raise
                else:
                    self.start_failures.pop(session_id, None)
                    self.start_retry_at.pop(session_id, None)
            try:
                self.host_tunnels.reconcile(session_id, existing.port, host_tunnel_enabled)
            except Exception as exc:
                # Data Plane is an additive path until canary qualification completes.
                # Keep the proven legacy gateway alive while surfacing tunnel failures.
                self._report_error(exc)
            if metadata.get("runtimeId") != existing.container_name or metadata.get("localPort") != existing.port:
                self._request(f"/agent/workspace-gateway/{session_id}/register", "POST", {"machineId": self.machine_id, "runtimeId": existing.container_name, "localPort": existing.port})
            if status in {"READY", "RUNNING"}:
                self._report_running_usage(existing)

    def _reconcile_interval(self) -> float:
        if any(one not in self.runtimes for one in self.ends_at):
            return STARTING_INTERVAL_SECONDS
        return QUIET_SECONDS if self.site.linked and not self.runtimes else RECONCILE_INTERVAL_SECONDS

    def _end_expired_without_site(self) -> None:
        """The site is away: a rental still ends at its own time. The site learns it when it is back."""
        for session_id, expires_at in list(self.ends_at.items()):
            if session_id in self.runtimes and self._expired(expires_at):
                self._stop_runtime(session_id)

    def _runtime_for(self, session_id: str) -> Runtime:
        runtime = self.runtimes.get(session_id)
        if runtime is None:
            raise RuntimeError("workspace_runtime_not_running")
        return runtime

    def _http(self, item: dict[str, Any]) -> None:
        request_id = str(item.get("id") or "")
        try:
            runtime = self._runtime_for(str(item.get("sessionId") or ""))
            path = str(item.get("path") or "/")
            if not path.startswith("/") or ".." in path:
                raise RuntimeError("invalid_relay_path")
            body = base64.b64decode(str(item.get("bodyBase64") or ""), validate=False)
            headers = {str(k): str(v) for k, v in (item.get("headers") or {}).items() if str(k).lower() not in {"host", "cookie", "authorization"}}
            req = urllib.request.Request(f"http://127.0.0.1:{runtime.port}{path}", data=body if body else None, method=str(item.get("method") or "GET"), headers=headers)
            try:
                response = _RELAY_OPENER.open(req, timeout=25)
                status, response_headers, data = response.status, dict(response.headers.items()), response.read(10 * 1024 * 1024)
            except urllib.error.HTTPError as exc:
                status, response_headers, data = exc.code, dict(exc.headers.items()), exc.read(10 * 1024 * 1024)
            payload = {"machineId": self.machine_id, "id": request_id, "status": status, "headers": response_headers, "bodyBase64": base64.b64encode(data).decode()}
        except Exception as exc:
            payload = {"machineId": self.machine_id, "id": request_id, "status": 502, "error": str(exc)[:200]}
        self._request("/agent/workspace-gateway/respond", "POST", payload)

    def _dispatch_http(self, item: dict[str, Any]) -> None:
        """Relay browser HTTP without blocking WebSocket control traffic.

        VS Code loads many assets in parallel and opens its Management and
        ExtensionHost sockets during the same startup burst. Running _http inline
        here serializes every asset ahead of ws_open and can make the API's 15s
        upstream-open deadline expire even though code-server itself is healthy.
        Keep the HTTP fan-out bounded while leaving the supervisor loop available
        to process WebSocket open/send/close items immediately.
        """
        if not self._http_slots.acquire(blocking=False):
            request_id = str(item.get("id") or "")
            try:
                self._request(
                    "/agent/workspace-gateway/respond",
                    "POST",
                    {
                        "machineId": self.machine_id,
                        "id": request_id,
                        "status": 503,
                        "error": "workspace_http_relay_overloaded",
                    },
                )
            except Exception as exc:
                self._report_error(exc)
            return

        def worker() -> None:
            try:
                self._http(item)
            except Exception as exc:
                self._report_error(exc)
            finally:
                self._http_slots.release()

        threading.Thread(
            target=worker,
            daemon=True,
            name=f"gpubnb-http-{str(item.get('id') or '')[:8]}",
        ).start()

    def _ws_reader(self, session_id: str, channel_id: str, ws: websocket.WebSocket) -> None:
        frame_count = 0
        try:
            while not self.stop_event.is_set():
                opcode, data = ws.recv_data()
                if opcode == websocket.ABNF.OPCODE_CLOSE:
                    break
                raw = data.encode() if isinstance(data, str) else bytes(data)
                if len(raw) > WS_MAX_FRAME_BYTES:
                    raise RuntimeError(
                        f"ws_frame_too_large:channel={channel_id[:8]}:len={len(raw)}:max={WS_MAX_FRAME_BYTES}"
                    )
                frame_count += 1
                if frame_count == 1:
                    self._report_error(RuntimeError(f"ws_channel_first_frame:channel={channel_id[:8]}:opcode={opcode}:len={len(raw)}"))
                self._request("/agent/workspace-gateway/ws-frame", "POST", {"machineId": self.machine_id, "channelId": channel_id, "dataBase64": base64.b64encode(raw).decode(), "binary": opcode == websocket.ABNF.OPCODE_BINARY})
        except Exception as exc:
            self._report_error(exc)
        finally:
            self._report_error(RuntimeError(f"ws_channel_closed:channel={channel_id[:8]}:frames={frame_count}"))
            self.channels.pop(channel_id, None)
            self.session_channels.get(session_id, set()).discard(channel_id)
            try:
                self._request("/agent/workspace-gateway/ws-frame", "POST", {"machineId": self.machine_id, "channelId": channel_id, "close": True})
            except Exception:
                pass

    def _ws_open(self, item: dict[str, Any]) -> None:
        request_id = str(item.get("id") or "")
        session_id = str(item.get("sessionId") or "")
        channel_id = str(item.get("channelId") or "")
        path = str(item.get("path") or "/")
        ws: websocket.WebSocket | None = None

        def report_failure(error: Exception) -> None:
            self._report_error(error)
            if not request_id:
                return
            try:
                self._request(
                    "/agent/workspace-gateway/respond",
                    "POST",
                    {
                        "machineId": self.machine_id,
                        "id": request_id,
                        "status": 502,
                        "error": str(error)[:200],
                    },
                )
            except Exception as report_exc:
                self._report_error(report_exc)

        try:
            if not channel_id or not path.startswith("/") or ".." in path:
                raise RuntimeError(
                    f"ws_channel_open_rejected:path={path[:80]!r}:channel_present={bool(channel_id)}"
                )
            runtime = self._runtime_for(session_id)
            headers = [f"{k}: {v}" for k, v in (item.get("headers") or {}).items() if str(k).lower() not in {"host", "origin", "cookie", "authorization", "connection", "upgrade", "sec-websocket-key", "sec-websocket-version", "sec-websocket-extensions"}]
            ws = websocket.create_connection(f"ws://127.0.0.1:{runtime.port}{path}", header=headers, origin=f"http://127.0.0.1:{runtime.port}", timeout=10, enable_multithread=True)
            self.channels[channel_id] = ws
            self.session_channels.setdefault(session_id, set()).add(channel_id)
            reader = threading.Thread(target=self._ws_reader, args=(session_id, channel_id, ws), daemon=True, name=f"gpubnb-ws-{channel_id[:8]}")
            reader.start()
        except Exception as exc:
            self.channels.pop(channel_id, None)
            self.session_channels.get(session_id, set()).discard(channel_id)
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass
            report_failure(exc)
            return

        self._report_error(RuntimeError(f"ws_channel_opened:channel={channel_id[:8]}:path={path[:60]!r}"))
        if request_id:
            def report_open_ack() -> None:
                try:
                    self._request(
                        "/agent/workspace-gateway/respond",
                        "POST",
                        {"machineId": self.machine_id, "id": request_id, "status": 101},
                    )
                except Exception as exc:
                    self._report_error(
                        RuntimeError(
                            f"ws_open_ack_report_failed:channel={channel_id[:8]}:{str(exc)[:180]}"
                        )
                    )

            threading.Thread(
                target=report_open_ack,
                daemon=True,
                name=f"gpubnb-ws-ack-{channel_id[:8]}",
            ).start()

    def _handle(self, item: dict[str, Any]) -> None:
        kind = item.get("kind")
        if kind == "http":
            self._dispatch_http(item)
        elif kind == "ws_open":
            self._ws_open(item)
        elif kind == "ws_send":
            channel_id = str(item.get("channelId") or "")
            ws = self.channels.get(channel_id)
            if ws:
                try:
                    data = base64.b64decode(str(item.get("dataBase64") or ""))
                    if item.get("binary"):
                        ws.send_binary(data)
                    else:
                        ws.send(data.decode("utf-8"))
                except Exception as exc:
                    self._report_error(exc)
                    self.channels.pop(channel_id, None)
                    self.session_channels.get(str(item.get("sessionId") or ""), set()).discard(channel_id)
                    try:
                        ws.close()
                    except Exception:
                        pass
        elif kind == "ws_close":
            ws = self.channels.pop(str(item.get("channelId") or ""), None)
            if ws:
                ws.close()

    def _report_error(self, error: Exception) -> None:
        if self._error_callback is None:
            return
        now = time.monotonic()
        signature = f"{type(error).__name__}:{str(error)[:300]}"
        if (
            signature != self._last_error_signature
            or now - self._last_error_reported_at >= 30
        ):
            self._error_callback(error)
            self._last_error_signature = signature
            self._last_error_reported_at = now

    def run(self) -> None:
        # Its own thread: a slow request to the API must not delay the disk check.
        threading.Thread(
            target=self.disk_guard.run,
            args=(self.stop_event, lambda: list(self.runtimes.values())),
            daemon=True,
            name="gpubnb-disk-guard",
        ).start()
        last_reconcile = 0.0
        while not self.stop_event.is_set():
            try:
                if time.monotonic() - last_reconcile >= self._reconcile_interval():
                    self._reconcile_sessions()
                    last_reconcile = time.monotonic()
                item = self._request(f"/agent/workspace-gateway/{self.machine_id}/next")
                if item:
                    self._handle(item)
            except Exception as exc:
                self._report_error(exc)
                time.sleep(1)
            else:
                self._last_error_signature = None
                time.sleep(0.05)
        self.host_tunnels.stop_all()
        self.direct_links.stop_all()


def run_workspace_gateway_forever(
    stop_event: threading.Event | None = None,
    error_callback: Callable[[Exception], None] | None = None,
) -> None:
    config = load_config()
    machine_id = config.get("machineId")
    if not isinstance(machine_id, str) or not machine_id:
        raise RuntimeError("workspace_gateway_machine_not_linked")
    api = ApiClient(str(config.get("apiUrl") or "https://gpubnb.netlify.app/api"), config.get("caFile"))
    supervisor = GatewaySupervisor(
        api,
        load_key(),
        machine_id,
        config,
        error_callback=error_callback,
    )
    if stop_event is not None:
        supervisor.stop_event = stop_event
    supervisor.run()