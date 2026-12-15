"""Whole-GPU virtual machine rentals (Workspace ``vm-gpu``, profile kvm-vfio).

The rented card is never driven by the host: the GPUbnb VM host tool
(``gpubnb-os/vm-gpu/gpubnb_vmgpu.py``, installed as /opt/gpubnb/vmgpu on the VM
host image) binds every function of its slot to vfio-pci and gives it whole to one
QEMU/KVM virtual machine, in which the renter installs their own system, drivers
and firmware. This module drives that tool for the agent:

* ``prepare``: firmware audit (no GPU firmware or driver on the host), preflight of
  the configured card (IOMMU group, reset, interrupt remapping) and vfio-pci binding;
* ``VmGpuRuntimeManager.start``: one VM per session, with its own qcow2 disk and
  UEFI variables, adopted again after an agent restart instead of being recreated;
* ``ConsoleBridge``: the renter's screen in the browser. QEMU exposes the VM's
  console on a private VNC Unix socket; the bridge serves a noVNC page on a
  127.0.0.1 port and relays its WebSocket to that socket. The GPUbnb gateway is the
  only way in, as for every other Workspace;
* ``VmGpuRuntimeManager.stop``: the VM is stopped, its disk and UEFI variables are
  deleted and the card is reset (``wipe``), so nothing of one renter reaches the next.

Standard library only: the VM host image runs it without the agent's other
dependencies. Every refusal raises ``RuntimeError`` with a stable reason code.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import mimetypes
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

VM_GPU_SLUG = "vm-gpu"
DEFAULT_TOOL = "/opt/gpubnb/vmgpu/gpubnb_vmgpu.py"
DEFAULT_STATE_DIR = "/var/lib/gpubnb/vm"
DEFAULT_NOVNC_DIR = "/usr/share/novnc"
# tmpfs, emptied at every boot: holds the "card used since boot" mark (B-VM-2).
DEFAULT_RUN_DIR = "/run/gpubnb-vmgpu"
# The "image" the admission authority admits for a vm-gpu session is the exact VM
# host tool that creates, isolates and wipes the VM: its SHA-256 is the digest.
PROFILE_REFERENCE_PREFIX = "gpubnb.local/vm-gpu-profile@sha256:"
RUNTIME_PREFIX = "gpubnb-vm-"
CONSOLE_PREFIX = "gpubnb-vmconsole-"
RENTAL_MARK = "rental.active"
BDF_RE = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")
VM_NAME_RE = re.compile(r"^r[a-z0-9]{1,16}$")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_MAX_FRAME_BYTES = 4 * 1024 * 1024
TOOL_TIMEOUT_SECONDS = 180
START_TIMEOUT_SECONDS = 60
STOP_TIMEOUT_SECONDS = 150


def hardware_id_for(bdf: str) -> str:
    """Accelerator identifier of a card on a VM host (reported and leased as is)."""
    return f"pci-{bdf}"


def vm_name_for_session(session_id: str) -> str:
    suffix = re.sub(r"[^a-z0-9]", "", session_id.lower())[-16:]
    if not suffix:
        raise RuntimeError("vm_gpu_invalid_session_id")
    return f"r{suffix}"


@dataclass(frozen=True)
class VmGpuSettings:
    tool: str
    state_dir: str
    novnc_dir: str
    gpu: str
    memory_mib: int
    cpus: int
    disk_gib: int
    firmware: str
    installer_iso: str | None
    python: str
    run_dir: str = DEFAULT_RUN_DIR

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "VmGpuSettings":
        raw = config.get("vmGpu")
        if not isinstance(raw, dict) or raw.get("enabled") is not True:
            raise RuntimeError("vm_gpu_not_configured")
        gpu = str(raw.get("gpu") or "").lower()
        if not BDF_RE.fullmatch(gpu):
            raise RuntimeError("vm_gpu_invalid_pci_address")

        def bounded(name: str, default: int, low: int, high: int) -> int:
            try:
                value = int(raw.get(name, default))
            except (TypeError, ValueError):
                raise RuntimeError(f"vm_gpu_invalid_{name}") from None
            if not low <= value <= high:
                raise RuntimeError(f"vm_gpu_invalid_{name}")
            return value

        firmware = str(raw.get("firmware") or "uefi")
        if firmware not in {"uefi", "bios"}:
            raise RuntimeError("vm_gpu_invalid_firmware")
        iso = raw.get("installerIso")
        return cls(
            tool=str(raw.get("tool") or DEFAULT_TOOL),
            state_dir=str(raw.get("stateDir") or DEFAULT_STATE_DIR),
            novnc_dir=str(raw.get("novncDir") or DEFAULT_NOVNC_DIR),
            gpu=gpu,
            memory_mib=bounded("memoryMiB", 8192, 1024, 1_048_576),
            cpus=bounded("cpus", 4, 1, 256),
            disk_gib=bounded("diskGiB", 64, 8, 4096),
            firmware=firmware,
            installer_iso=str(iso) if isinstance(iso, str) and iso else None,
            python=str(raw.get("python") or sys.executable or "python3"),
            run_dir=str(raw.get("runDir") or DEFAULT_RUN_DIR),
        )


def used_mark(settings: VmGpuSettings) -> Path:
    return Path(settings.run_dir) / f"card-used-{settings.gpu.replace(':', '-')}"


def assert_card_fresh(settings: VmGpuSettings) -> None:
    """A card that already served a renter since this boot is not given to another
    one: a reset does not erase the VRAM (B-VM-2). The mark lives on a tmpfs, so only
    a restart of the host clears it; the documented rule stays a full power-off."""
    if used_mark(settings).exists():
        raise RuntimeError("vm_gpu_restart_required_between_renters")


def vm_gpu_enabled(config: dict[str, Any]) -> bool:
    raw = config.get("vmGpu")
    return isinstance(raw, dict) and raw.get("enabled") is True


def profile_reference(config: dict[str, Any]) -> str:
    """Pinned reference of the VM profile: the SHA-256 of the VM host tool."""
    settings = VmGpuSettings.from_config(config)
    try:
        digest = hashlib.sha256(Path(settings.tool).read_bytes()).hexdigest()
    except OSError:
        raise RuntimeError("vm_gpu_tool_missing") from None
    return PROFILE_REFERENCE_PREFIX + digest


# --------------------------------------------------------------------- the tool

ToolRunner = Callable[[list[str], int, dict[str, str]], "subprocess.CompletedProcess[str]"]


def _real_tool_runner(command: list[str], timeout: int, env: dict[str, str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False, shell=False, env=env)


class VmGpuTool:
    def __init__(self, settings: VmGpuSettings, runner: ToolRunner | None = None) -> None:
        self.settings = settings
        self._runner = runner or _real_tool_runner

    def call(self, *args: str, timeout: int = TOOL_TIMEOUT_SECONDS) -> tuple[int, Any, str]:
        command = [self.settings.python, "-I", self.settings.tool, *args]
        env = {**os.environ, "GPUBNB_VM_STATE": self.settings.state_dir}
        result = self._runner(command, timeout, env)
        payload: Any = None
        text = (result.stdout or "").strip()
        if text:
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                payload = None
        return result.returncode, payload, (result.stderr or "").strip()[:500]


def failed_checks(report: Any, prefix: str = "") -> str:
    """The FAIL checks of a tool report ({"status": "FAIL", "why": ...} anywhere in it),
    as "name: why; ...", so a refusal says which check refused."""
    found: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if node.get("status") == "FAIL" and isinstance(node.get("why"), str):
                found.append(f"{path or 'report'}: {node['why']}")
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else str(key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")

    walk(report, prefix)
    return "; ".join(found)


def prepare(config: dict[str, Any], runner: ToolRunner | None = None,
            progress: Callable[[str, int], None] | None = None) -> dict[str, Any]:
    """WORKSPACE_PREPARE for vm-gpu: prove the host is clean and give the card to vfio-pci."""
    settings = VmGpuSettings.from_config(config)
    tool = VmGpuTool(settings, runner)
    started = time.monotonic()

    def step(name: str) -> None:
        if progress is not None:
            progress(name, max(0, round(time.monotonic() - started)))

    assert_card_fresh(settings)
    step("VERIFYING_HOST_FIRMWARE")
    rc, audit, err = tool.call("firmware-audit")
    if rc != 0 or not isinstance(audit, dict) or audit.get("status") != "PASS":
        raise RuntimeError(f"vm_gpu_host_firmware_audit_failed:{err or (audit or {}).get('why', '')}"[:600])
    step("VERIFYING_IOMMU")
    rc, pre, err = tool.call("preflight", "--gpu", settings.gpu)
    eligible = pre.get("eligible") if isinstance(pre, dict) else None
    if rc != 0 or not isinstance(eligible, list) or settings.gpu not in eligible:
        raise RuntimeError(f"vm_gpu_preflight_failed:{err or failed_checks(pre) or 'carte non éligible'}"[:600])
    step("BINDING_VFIO")
    rc, bound, err = tool.call("bind", "--gpu", settings.gpu, "--yes")
    if rc != 0 or not isinstance(bound, dict) or bound.get("ok") is not True:
        raise RuntimeError(f"vm_gpu_vfio_binding_failed:{err}"[:600])
    step("WORKSPACE_VERIFIED")
    return {
        "gpuDetected": True,
        "summary": "Machine virtuelle GPU préparée : hôte sans firmware ni pilote GPU, carte attribuée à vfio-pci.",
        "metrics": {
            "workspaceSlug": VM_GPU_SLUG,
            "gpu": settings.gpu,
            # The API accepts scalar metrics only (server.ts /agent/jobs/:id/complete).
            "iommuGroup": str(bound.get("group") or ""),
            "functions": ",".join(sorted(bound.get("bound", {}))),
            "hostGpuFirmware": "none",
        },
    }


# ------------------------------------------------------------- browser console

CONSOLE_PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GPUbnb · machine virtuelle avec GPU dédié</title>
<link rel="stylesheet" href="gpubnb-console.css">
</head><body>
<header><strong>GPUbnb</strong> · machine virtuelle avec GPU dédié ·
<span id="status" role="status">connexion…</span>
<button id="cad" type="button" disabled>Ctrl+Alt+Suppr</button></header>
<main id="screen" aria-label="Écran de la machine virtuelle"></main>
<script type="module" src="gpubnb-console.js"></script>
</body></html>
"""
CONSOLE_CSS = """html,body{margin:0;height:100%;background:#0b0d12;color:#e8ebf2;font:14px system-ui,sans-serif}
header{height:34px;display:flex;align-items:center;gap:10px;padding:0 12px;border-bottom:1px solid #222a38}
button{font:inherit;padding:2px 10px}#screen{position:absolute;top:35px;bottom:0;left:0;right:0}
"""
CONSOLE_JS = """import RFB from './novnc/core/rfb.js';
const status = document.getElementById('status');
const cad = document.getElementById('cad');
const url = new URL('websockify', window.location.href);
url.protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
const rfb = new RFB(document.getElementById('screen'), url.href, { wsProtocols: ['binary'] });
rfb.scaleViewport = true;
rfb.addEventListener('connect', () => { status.textContent = 'connecté'; cad.disabled = false; document.body.dataset.state = 'connected'; });
rfb.addEventListener('disconnect', (event) => { status.textContent = event.detail.clean ? 'déconnecté' : 'connexion perdue'; cad.disabled = true; document.body.dataset.state = 'disconnected'; });
cad.addEventListener('click', () => rfb.sendCtrlAltDel());
"""
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
                ".ico": "image/x-icon", ".json": "application/json", ".woff2": "font/woff2"}


def _ws_accept(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")


def ws_frame(opcode: int, payload: bytes) -> bytes:
    """Server-to-client frame (never masked)."""
    length = len(payload)
    if length < 126:
        header = struct.pack("!BB", 0x80 | opcode, length)
    elif length < 1 << 16:
        header = struct.pack("!BBH", 0x80 | opcode, 126, length)
    else:
        header = struct.pack("!BBQ", 0x80 | opcode, 127, length)
    return header + payload


def read_ws_frame(read: Callable[[int], bytes]) -> tuple[bool, int, bytes]:
    """One client frame: (fin, opcode, unmasked payload). Client frames must be masked."""
    head = read(2)
    if len(head) < 2:
        raise EOFError("websocket_closed")
    fin, opcode = bool(head[0] & 0x80), head[0] & 0x0F
    if head[0] & 0x70:
        raise ValueError("websocket_reserved_bits")
    masked, length = bool(head[1] & 0x80), head[1] & 0x7F
    if not masked:
        raise ValueError("websocket_client_frame_not_masked")
    if length == 126:
        length = struct.unpack("!H", read(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", read(8))[0]
    if length > WS_MAX_FRAME_BYTES:
        raise ValueError("websocket_frame_too_large")
    mask = read(4)
    data = read(length) if length else b""
    if len(mask) != 4 or len(data) != length:
        raise EOFError("websocket_truncated")
    payload = bytes(b ^ mask[i % 4] for i, b in enumerate(data)) if length < 4096 else _unmask(data, mask)
    return fin, opcode, payload


def _unmask(data: bytes, mask: bytes) -> bytes:
    size = len(data)
    key = int.from_bytes((mask * (size // 4 + 1))[:size], "big")
    return (int.from_bytes(data, "big") ^ key).to_bytes(size, "big")


def vnc_banner(path: str, timeout: float = 3.0) -> bytes | None:
    """The RFB version banner of the VM console, or None when it does not answer."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(path)
            banner = sock.recv(12)
            return banner if banner.startswith(b"RFB ") else None
    except OSError:
        return None


class _ConsoleHandler(http.server.BaseHTTPRequestHandler):
    server_version = "GPUbnbVmConsole/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        return

    @property
    def bridge(self) -> "ConsoleBridge":
        return self.server.bridge  # type: ignore[attr-defined]

    def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self) -> None:  # noqa: N802 - stdlib name
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802 - stdlib name
        path = self.path.split("?", 1)[0]
        if path == "/websockify":
            return self._websocket()
        if path == "/healthz":
            ok = vnc_banner(self.bridge.vnc_socket) is not None
            return self._send(200 if ok else 503, b'{"ok":true}' if ok else b'{"ok":false}', "application/json")
        if path in {"/", "/index.html"}:
            return self._send(200, CONSOLE_PAGE.encode(), STATIC_TYPES[".html"])
        if path == "/gpubnb-console.js":
            return self._send(200, CONSOLE_JS.encode(), STATIC_TYPES[".js"])
        if path == "/gpubnb-console.css":
            return self._send(200, CONSOLE_CSS.encode(), STATIC_TYPES[".css"])
        if path.startswith("/novnc/"):
            return self._static(path[len("/novnc/"):])
        return self._send(404, b"not found", "text/plain; charset=utf-8")

    def _static(self, relative: str) -> None:
        # Lexical containment: no "..", no absolute or backslash path, no NUL. The
        # noVNC directory belongs to a system package (Debian links some of its
        # vendored libraries to /usr/share/javascript), so its own links are followed.
        parts = relative.split("/")
        if not relative or relative.startswith("/") or "\\" in relative or "\0" in relative or any(p in {"", ".", ".."} for p in parts):
            return self._send(400, b"bad path", "text/plain; charset=utf-8")
        target = Path(self.bridge.novnc_dir).joinpath(*parts)
        if not target.is_file():
            return self._send(404, b"not found", "text/plain; charset=utf-8")
        content_type = STATIC_TYPES.get(target.suffix) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self._send(200, target.read_bytes(), content_type, cache="max-age=3600")

    def _websocket(self) -> None:
        key = self.headers.get("Sec-WebSocket-Key", "")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key or self.headers.get("Sec-WebSocket-Version") != "13":
            return self._send(400, b"websocket upgrade required", "text/plain; charset=utf-8")
        try:
            upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            upstream.connect(self.bridge.vnc_socket)
        except OSError:
            return self._send(503, b"console unavailable", "text/plain; charset=utf-8")
        protocols = [item.strip() for item in self.headers.get("Sec-WebSocket-Protocol", "").split(",") if item.strip()]
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", _ws_accept(key))
        if "binary" in protocols:
            self.send_header("Sec-WebSocket-Protocol", "binary")
        self.end_headers()
        self.close_connection = True
        self.bridge.channel_opened()
        write_lock = threading.Lock()
        client = self.connection

        def send(opcode: int, payload: bytes) -> None:
            with write_lock:
                client.sendall(ws_frame(opcode, payload))

        def pump_console() -> None:
            try:
                while True:
                    data = upstream.recv(65536)
                    if not data:
                        break
                    send(0x2, data)
            except OSError:
                pass
            finally:
                try:
                    send(0x8, struct.pack("!H", 1000))
                except OSError:
                    pass
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        reader = threading.Thread(target=pump_console, name="gpubnb-vmconsole-out", daemon=True)
        reader.start()
        message = bytearray()
        try:
            while True:
                fin, opcode, payload = read_ws_frame(self.rfile.read)
                if opcode == 0x8:
                    send(0x8, payload[:2] or struct.pack("!H", 1000))
                    break
                if opcode == 0x9:
                    send(0xA, payload)
                    continue
                if opcode == 0xA:
                    continue
                if opcode == 0x1:
                    send(0x8, struct.pack("!H", 1003))
                    break
                if opcode not in (0x0, 0x2):
                    send(0x8, struct.pack("!H", 1002))
                    break
                message += payload
                if len(message) > WS_MAX_FRAME_BYTES:
                    send(0x8, struct.pack("!H", 1009))
                    break
                if fin:
                    upstream.sendall(bytes(message))
                    message.clear()
        except (EOFError, ValueError, OSError):
            pass
        finally:
            try:
                upstream.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            upstream.close()
            reader.join(timeout=2)
            self.bridge.channel_closed()


class _ConsoleServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class ConsoleBridge:
    """noVNC page and WebSocket relay of one VM console, on 127.0.0.1 only."""

    def __init__(self, vnc_socket: str, novnc_dir: str = DEFAULT_NOVNC_DIR) -> None:
        self.vnc_socket = vnc_socket
        self.novnc_dir = novnc_dir
        self._server = _ConsoleServer(("127.0.0.1", 0), _ConsoleHandler)
        self._server.bridge = self  # type: ignore[attr-defined]
        self._thread = threading.Thread(target=self._server.serve_forever, name="gpubnb-vmconsole", daemon=True)
        self._channels = 0
        self._lock = threading.Lock()
        self.frames_seen = threading.Event()

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def start(self) -> "ConsoleBridge":
        self._thread.start()
        return self

    def alive(self) -> bool:
        return self._thread.is_alive()

    def channel_opened(self) -> None:
        with self._lock:
            self._channels += 1
        self.frames_seen.set()

    def channel_closed(self) -> None:
        with self._lock:
            self._channels -= 1

    @property
    def open_channels(self) -> int:
        with self._lock:
            return self._channels

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


# ------------------------------------------------------------------- lifecycle

@dataclass
class VmGpuRuntime:
    session_id: str
    vm_name: str
    port: int
    bridge: ConsoleBridge

    @property
    def runtime_id(self) -> str:
        return RUNTIME_PREFIX + self.vm_name

    @property
    def console_id(self) -> str:
        return CONSOLE_PREFIX + self.vm_name


class VmGpuRuntimeManager:
    def __init__(self, config: dict[str, Any], runner: ToolRunner | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.settings = VmGpuSettings.from_config(config)
        self.tool = VmGpuTool(self.settings, runner)
        self._sleep = sleep
        self.runtimes: dict[str, VmGpuRuntime] = {}
        self._lock = threading.RLock()

    # -- state on disk (written by the tool, read here)
    def vm_dir(self, vm_name: str) -> Path:
        if not VM_NAME_RE.fullmatch(vm_name):
            raise RuntimeError("vm_gpu_invalid_vm_name")
        return Path(self.settings.state_dir) / vm_name

    def vm_pid(self, vm_name: str) -> int | None:
        """Same rule as the tool: QEMU (unprivileged) writes its own pid file, so the
        pid counts only for a live process named after this VM and owned by the
        owner of the VM directory."""
        d = self.vm_dir(vm_name)
        try:
            pid = int((d / "qemu.pid").read_text().strip())
        except (OSError, ValueError):
            return None
        if pid <= 1:
            return None
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
            stat = Path(f"/proc/{pid}/stat").read_text(errors="replace")
            same_owner = os.stat(f"/proc/{pid}").st_uid == d.stat().st_uid
        except OSError:
            return None
        if stat.rpartition(")")[2].split()[:1] == ["Z"] or not same_owner:
            return None
        return pid if f"process=gpubnb-{vm_name}".encode() in cmdline else None

    def session_vms(self) -> list[str]:
        root = Path(self.settings.state_dir)
        if not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if VM_NAME_RE.fullmatch(p.name) and (p / "vm.json").exists())

    def owns(self, session_id: str) -> bool:
        if session_id in self.runtimes:
            return True
        try:
            return (self.vm_dir(vm_name_for_session(session_id)) / "vm.json").exists()
        except RuntimeError:
            return False

    def runtime_for_id(self, runtime_id: str) -> VmGpuRuntime | None:
        with self._lock:
            return next((r for r in self.runtimes.values() if runtime_id in {r.runtime_id, r.console_id}), None)

    def is_running(self, runtime_id: str) -> bool:
        runtime = self.runtime_for_id(runtime_id)
        if runtime is None:
            return False
        if runtime_id == runtime.console_id:
            return runtime.bridge.alive()
        return self.vm_pid(runtime.vm_name) is not None

    # -- lifecycle
    def check_lease(self, hardware_ids: list[str] | None) -> None:
        """The card the API leased for the session must be the card this host rents."""
        if hardware_ids is None:
            return
        if hardware_ids != [hardware_id_for(self.settings.gpu)]:
            raise RuntimeError("rental_vm_gpu_binding_mismatch")

    def start(self, session_id: str) -> VmGpuRuntime:
        with self._lock:
            existing = self.runtimes.get(session_id)
            if existing is not None and existing.bridge.alive() and self.vm_pid(existing.vm_name):
                return existing
            if existing is not None:
                existing.bridge.close()
                self.runtimes.pop(session_id, None)
            name = vm_name_for_session(session_id)
            d = self.vm_dir(name)
            # One card, one VM, one renter: never a second VM on the card.
            busy = [other for other in self.session_vms() if other != name and self.vm_pid(other)]
            if busy:
                raise RuntimeError("vm_gpu_card_busy")
            if not (d / "vm.json").exists():
                assert_card_fresh(self.settings)
            rc, bound, err = self.tool.call("bind", "--gpu", self.settings.gpu, "--yes")
            if rc != 0 or not isinstance(bound, dict) or bound.get("ok") is not True:
                raise RuntimeError(f"vm_gpu_vfio_binding_failed:{err}"[:600])
            if not (d / "vm.json").exists():
                args = ["create", "--name", name, "--disk-gib", str(self.settings.disk_gib),
                        "--memory-mib", str(self.settings.memory_mib), "--cpus", str(self.settings.cpus),
                        "--firmware", self.settings.firmware, "--yes"]
                if self.settings.installer_iso:
                    args += ["--iso", self.settings.installer_iso]
                rc, _, err = self.tool.call(*args)
                if rc != 0:
                    raise RuntimeError(f"vm_gpu_create_failed:{err}"[:600])
            # The tool's recovery never stops a VM marked as rented: an agent or
            # host-service restart keeps the renter's machine running.
            (d / RENTAL_MARK).write_text(session_id + "\n")
            if not self.vm_pid(name):
                rc, _, err = self.tool.call("start", "--name", name, "--gpu", self.settings.gpu, "--yes")
                if rc != 0:
                    raise RuntimeError(f"vm_gpu_start_failed:{err}"[:600])
            launched = time.monotonic()
            vnc = str(d / "vnc.sock")
            while vnc_banner(vnc, timeout=1.0) is None:
                elapsed = time.monotonic() - launched
                if elapsed >= START_TIMEOUT_SECONDS:
                    raise RuntimeError("vm_gpu_console_timeout")
                if elapsed >= 5 and not self.vm_pid(name):
                    raise RuntimeError("vm_gpu_qemu_exited")
                self._sleep(0.25)
            bridge = ConsoleBridge(vnc, self.settings.novnc_dir).start()
            runtime = VmGpuRuntime(session_id, name, bridge.port, bridge)
            self.runtimes[session_id] = runtime
            return runtime

    def stop(self, session_id: str) -> bool:
        with self._lock:
            runtime = self.runtimes.pop(session_id, None)
            if runtime is not None:
                runtime.bridge.close()
            try:
                name = vm_name_for_session(session_id)
                d = self.vm_dir(name)
            except RuntimeError:
                return True
            if not d.exists():
                return True
            try:
                (d / RENTAL_MARK).unlink()
            except OSError:
                pass
            rc, result, _ = self.tool.call("wipe", "--name", name, "--gpu", self.settings.gpu, "--yes",
                                           timeout=STOP_TIMEOUT_SECONDS)
            deleted = rc == 0 and isinstance(result, dict) and result.get("deleted") is True
            mark = used_mark(self.settings)
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.write_text(session_id + "\n")
            reset = result.get("reset") if isinstance(result, dict) else None
            # Cleaned means: VM stopped, its disk and UEFI variables gone, and the
            # card reset before the next renter gets it. Anything less is reported
            # as not cleaned, which keeps the machine out of the next rental.
            return deleted and not d.exists() and isinstance(reset, dict) and reset.get("ok") is True

    def sweep(self, keep_session_ids: set[str]) -> list[str]:
        """Wipe every rental VM whose session is no longer active (agent crash, missed stop)."""
        keep = {vm_name_for_session(s) for s in keep_session_ids if s}
        wiped = []
        for name in self.session_vms():
            if name in keep:
                continue
            session = next((sid for sid, r in self.runtimes.items() if r.vm_name == name), None)
            if session is not None:
                self.stop(session)
            else:
                self.tool.call("wipe", "--name", name, "--gpu", self.settings.gpu, "--yes", timeout=STOP_TIMEOUT_SECONDS)
            wiped.append(name)
        return wiped


def pci_accelerators(config: dict[str, Any], sysfs: str = "/sys/bus/pci/devices") -> list[dict[str, Any]]:
    """Accelerator inventory of a VM host: the configured card, read from sysfs only
    (no GPU driver runs on the host, so nvidia-smi and the like are absent)."""
    try:
        settings = VmGpuSettings.from_config(config)
    except RuntimeError:
        return []
    dev = Path(sysfs) / settings.gpu
    try:
        vendor = (dev / "vendor").read_text().strip().removeprefix("0x")
        device = (dev / "device").read_text().strip().removeprefix("0x")
        klass = (dev / "class").read_text().strip().removeprefix("0x")
    except OSError:
        return []
    if not klass.startswith("03"):
        return []
    driver = os.path.basename(os.readlink(dev / "driver")) if (dev / "driver").is_symlink() else None
    raw = config.get("vmGpu") or {}
    names = {"10de": "NVIDIA", "1002": "AMD", "8086": "Intel"}
    vram = raw.get("vramMiB")
    return [{
        "provider": "vm-gpu-vfio",
        "kind": "GPU",
        "vendor": names.get(vendor, vendor),
        "model": str(raw.get("model") or f"PCI {vendor}:{device}")[:120],
        "deviceId": hardware_id_for(settings.gpu),
        "busAddress": settings.gpu,
        "memoryTotalMiB": int(vram) if isinstance(vram, int) and vram > 0 else None,
        "driverVersion": "vfio-pci" if driver == "vfio-pci" else (driver or "none"),
        "available": driver in (None, "vfio-pci"),
        "capabilities": {"virtualisation": "kvm-vfio", "hostGpuFirmware": "none", "pciId": f"{vendor}:{device}"},
    }]


def docker_available() -> bool:
    return shutil.which("docker") is not None
