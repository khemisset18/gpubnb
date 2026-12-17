"""Whole-GPU VM rentals (Workspace vm-gpu): agent side, tested for real.

Three levels, all without a GPU:

* unit: settings, the admitted profile digest, lease check, PCI inventory,
  WebSocket framing, every refusal of ``prepare``;
* lifecycle: the agent drives the real VM host tool (gpubnb-os/vm-gpu) through a
  thin shim that only simulates what needs an IOMMU and a card (firmware audit,
  preflight, vfio-pci binding, card reset). VM creation, start as an unprivileged
  process, pid checks, stop and wipe are the tool's own code. The "VM" is either
  a small RFB server written in Python (always) or a real QEMU (when installed);
* gateway: the final GatewaySupervisor reconciles a vm-gpu session from a fake
  API, registers the console port, relays the renter's page and WebSocket, then
  stops the session and reports it cleaned only after the wipe.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import websocket

from gpubnb_agent import vm_gpu_runtime as vm
from gpubnb_agent.accelerators import VfioPassthroughProvider, accelerator_inventory
from gpubnb_agent.runtime_images import assert_admitted_image, image_digest, workspace_image

REPO = Path(__file__).resolve().parents[2]
REAL_TOOL = REPO / "gpubnb-os" / "vm-gpu" / "gpubnb_vmgpu.py"
BDF = "0000:01:00.0"
HAVE_QEMU = shutil.which("qemu-system-x86_64") is not None and shutil.which("qemu-img") is not None

# A VM that speaks just enough RFB 3.8 for noVNC and for the tests: banner,
# security type None, ServerInit named after the VM, raw framebuffer updates.
FAKE_VM = r"""
import os, socket, struct, sys, threading
d = sys.argv[1]
name = os.path.basename(d)

def exact(c, n):
    out = b""
    while len(out) < n:
        part = c.recv(n - len(out))
        if not part:
            raise EOFError
        out += part
    return out

def rfb(c):
    try:
        c.sendall(b"RFB 003.008\n")
        if exact(c, 12) != b"RFB 003.008\n":
            return
        c.sendall(b"\x01\x01")
        if exact(c, 1) != b"\x01":
            return
        c.sendall(b"\x00\x00\x00\x00")
        exact(c, 1)
        pf = struct.pack("!BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
        label = ("gpubnb-" + name).encode()
        c.sendall(struct.pack("!HH", 64, 48) + pf + struct.pack("!I", len(label)) + label)
        while True:
            kind = exact(c, 1)[0]
            if kind == 0:
                exact(c, 19)
            elif kind == 2:
                count = struct.unpack("!xH", exact(c, 3))[0]
                exact(c, 4 * count)
            elif kind == 3:
                _, x, y, w, h = struct.unpack("!BHHHH", exact(c, 9))
                w, h = min(w, 64) or 1, min(h, 48) or 1
                c.sendall(struct.pack("!BxH", 0, 1) + struct.pack("!HHHHi", 0, 0, w, h, 0) + b"\x20\x40\x80\x00" * (w * h))
            elif kind == 4:
                exact(c, 7)
            elif kind == 5:
                exact(c, 5)
            else:
                return
    except (OSError, EOFError):
        pass
    finally:
        c.close()

def qmp(srv):
    while True:
        c, _ = srv.accept()
        c.close()

vnc = socket.socket(socket.AF_UNIX); vnc.bind(os.path.join(d, "vnc.sock")); vnc.listen(8)
q = socket.socket(socket.AF_UNIX); q.bind(os.path.join(d, "qmp.sock")); q.listen(8)
threading.Thread(target=qmp, args=(q,), daemon=True).start()
open(os.path.join(d, "qemu.pid"), "w").write(str(os.getpid()))
while True:
    conn, _ = vnc.accept()
    threading.Thread(target=rfb, args=(conn,), daemon=True).start()
"""

# Runs the real VM host tool; only what needs an IOMMU and a physical card is
# simulated. Every call is appended to tool-calls.log next to the state dir.
TOOL_SHIM = r"""
import importlib.util, json, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("gpubnb_vmgpu", os.environ["SHIM_REAL_TOOL"])
vm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vm)
state = Path(os.environ["GPUBNB_VM_STATE"])
with open(state.parent / "tool-calls.log", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\n")
mode = os.environ.get("SHIM_FAIL", "")
cmd = sys.argv[1]
arg = lambda name: sys.argv[sys.argv.index(name) + 1]
if cmd == "firmware-audit":
    bad = mode == "firmware"
    print(json.dumps({"status": "FAIL" if bad else "PASS", "why": "nouveau chargé" if bad else "aucun"}))
    sys.exit(1 if bad else 0)
if cmd == "preflight":
    eligible = [] if mode == "preflight" else [arg("--gpu")]
    print(json.dumps({"eligible": eligible, "gpus": [], "commercialQualification": "NON"}))
    sys.exit(0 if eligible else 1)
if cmd == "bind":
    ok = mode != "bind"
    print(json.dumps({"gpu": arg("--gpu"), "group": "5", "bound": {arg("--gpu"): "vfio-pci" if ok else "nouveau"}, "ok": ok}))
    sys.exit(0 if ok else 1)
# Real tool code from here on: no root checks in a test, no card functions.
vm.require_root = lambda yes: None if yes else (_ for _ in ()).throw(vm.Refused("--yes"))
vm.plan = lambda host, bdf: {"gpu": bdf, "group": "5", "functions": [], "devVfio": "/dev/vfio/5"}
vm.reset_device = lambda host, bdf: {"bdf": bdf, "ok": mode != "reset", "simulated": True}
real_stop = vm.stop_vm
vm.stop_vm = lambda d, grace=60: real_stop(d, grace=2)
if os.environ.get("SHIM_VM") == "python":
    # Runners without QEMU have no qemu-img either. The Python VM never reads
    # its disk, so an empty disk.qcow2 is enough for the rest of the real code
    # (ownership, wipe) to run unchanged.
    real_run = vm.run
    def run(cmd, timeout=60, **kw):
        if cmd[:2] == ["qemu-img", "create"]:
            Path(cmd[-2]).touch(mode=0o600, exist_ok=False)
            return {"cmd": cmd, "rc": 0, "stdout": "", "stderr": ""}
        return real_run(cmd, timeout, **kw)
    vm.run = run
    vm.build_argv = lambda cfg, functions, **kw: [sys.executable, "-c", os.environ["SHIM_FAKE_VM"], cfg["dir"],
                                                 "-name", "gpubnb-%s,process=gpubnb-%s" % (cfg["name"], cfg["name"])]
else:
    real_build = vm.build_argv
    vm.build_argv = lambda cfg, functions, **kw: real_build(cfg, functions, accel="tcg")
sys.exit(vm.main(sys.argv[1:]))
"""


class RfbOverWebSocket:
    """Minimal RFB 3.8 client over the console bridge's WebSocket."""

    def __init__(self, port: int) -> None:
        self.ws = websocket.create_connection(
            f"ws://127.0.0.1:{port}/websockify", subprotocols=["binary"], timeout=20
        )
        self.buffer = b""

    def read(self, size: int) -> bytes:
        while len(self.buffer) < size:
            opcode, data = self.ws.recv_data()
            if opcode == websocket.ABNF.OPCODE_CLOSE:
                raise EOFError("closed")
            self.buffer += data
        out, self.buffer = self.buffer[:size], self.buffer[size:]
        return out

    def handshake(self) -> dict[str, Any]:
        banner = self.read(12)
        self.ws.send_binary(b"RFB 003.008\n")
        count = self.read(1)[0]
        types = list(self.read(count))
        self.ws.send_binary(b"\x01")
        result = struct.unpack("!I", self.read(4))[0]
        self.ws.send_binary(b"\x01")
        width, height = struct.unpack("!HH", self.read(4))
        self.read(16)
        name = self.read(struct.unpack("!I", self.read(4))[0]).decode()
        self.ws.send_binary(struct.pack("!BBHHHH", 3, 0, 0, 0, width, height))
        kind = self.read(1)[0]
        self.read(1)
        rects = struct.unpack("!H", self.read(2))[0]
        _, _, rw, rh, encoding = struct.unpack("!HHHHi", self.read(12))
        return {"banner": banner, "types": types, "securityResult": result, "width": width,
                "height": height, "name": name, "firstMessage": kind, "rects": rects,
                "rect": (rw, rh), "encoding": encoding,
                "protocol": self.ws.getsubprotocol()}

    def close(self) -> None:
        self.ws.close()


def fake_runner(responses: dict[str, tuple[int, Any]], calls: list[list[str]]):
    def run(command: list[str], timeout: int, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        args = command[3:]
        calls.append(args)
        rc, payload = responses.get(args[0], (0, {}))
        return subprocess.CompletedProcess(command, rc, json.dumps(payload), "")
    return run


def config_for(tmp: Path, **extra: Any) -> dict[str, Any]:
    return {"vmGpu": {"enabled": True, "gpu": BDF, "tool": str(REAL_TOOL), "stateDir": str(tmp / "state"),
                      "runDir": str(tmp / "run"), "memoryMiB": 1024, "cpus": 1, "diskGiB": 8, "firmware": "bios",
                      "novncDir": str(tmp / "novnc"), **extra}}


class SettingsAndAdmission(unittest.TestCase):
    def test_not_configured_and_invalid_settings_are_refused(self) -> None:
        for config, code in (
            ({}, "vm_gpu_not_configured"),
            ({"vmGpu": {"enabled": False, "gpu": BDF}}, "vm_gpu_not_configured"),
            ({"vmGpu": {"enabled": True, "gpu": "01:00.0"}}, "vm_gpu_invalid_pci_address"),
            ({"vmGpu": {"enabled": True, "gpu": BDF, "memoryMiB": 64}}, "vm_gpu_invalid_memoryMiB"),
            ({"vmGpu": {"enabled": True, "gpu": BDF, "firmware": "coreboot"}}, "vm_gpu_invalid_firmware"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(RuntimeError, code):
                vm.VmGpuSettings.from_config(config)

    def test_admitted_digest_is_the_vm_host_tool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = config_for(Path(tmp))
            reference = workspace_image(config, "vm-gpu")
            digest = "sha256:" + hashlib.sha256(REAL_TOOL.read_bytes()).hexdigest()
            self.assertEqual(reference, vm.PROFILE_REFERENCE_PREFIX + digest[len("sha256:"):])
            self.assertEqual(image_digest(reference), digest)
            assert_admitted_image(reference, digest)
            with self.assertRaisesRegex(RuntimeError, "workspace_image_not_admitted"):
                assert_admitted_image(reference, "sha256:" + "0" * 64)
            with self.assertRaisesRegex(RuntimeError, "workspace_image_admission_missing"):
                assert_admitted_image(reference, None)
            config["vmGpu"]["tool"] = str(Path(tmp) / "missing.py")
            with self.assertRaisesRegex(RuntimeError, "vm_gpu_tool_missing"):
                workspace_image(config, "vm-gpu")

    def test_vm_names_and_lease(self) -> None:
        self.assertEqual(vm.vm_name_for_session("cm1234567890ABCDEFghij"), "r567890abcdefghij")
        self.assertTrue(vm.VM_NAME_RE.fullmatch(vm.vm_name_for_session("cm1234567890ABCDEFghij")))
        with self.assertRaises(RuntimeError):
            vm.vm_name_for_session("___")
        with tempfile.TemporaryDirectory() as tmp:
            manager = vm.VmGpuRuntimeManager(config_for(Path(tmp)))
            manager.check_lease(None)
            manager.check_lease([f"pci-{BDF}"])
            for wrong in ([], ["GPU-aaaaaaaa"], [f"pci-{BDF}", "pci-0000:02:00.0"]):
                with self.assertRaisesRegex(RuntimeError, "rental_vm_gpu_binding_mismatch"):
                    manager.check_lease(wrong)


class Prepare(unittest.TestCase):
    OK = {"firmware-audit": (0, {"status": "PASS", "why": "aucun"}),
          "preflight": (0, {"eligible": [BDF]}),
          "bind": (0, {"ok": True, "group": "5", "bound": {BDF: "vfio-pci", "0000:01:00.1": "vfio-pci"}})}

    def test_prepare_audits_checks_and_binds_in_order(self) -> None:
        calls: list[list[str]] = []
        steps: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            result = vm.prepare(config_for(Path(tmp)), fake_runner(self.OK, calls), lambda s, _: steps.append(s))
        self.assertEqual([c[0] for c in calls], ["firmware-audit", "preflight", "bind"])
        self.assertIn("--yes", calls[2])
        self.assertEqual(steps, ["VERIFYING_HOST_FIRMWARE", "VERIFYING_IOMMU", "BINDING_VFIO", "WORKSPACE_VERIFIED"])
        self.assertTrue(result["gpuDetected"])
        self.assertEqual(result["metrics"]["functions"], f"{BDF},0000:01:00.1")
        # Same contract as the API's /agent/jobs/:id/complete: scalar metrics only.
        self.assertEqual(set(result), {"gpuDetected", "summary", "metrics"})
        self.assertTrue(all(isinstance(v, (str, int, float, bool)) or v is None for v in result["metrics"].values()))
        self.assertLessEqual(len(result["summary"]), 1000)
        self.assertEqual(result["metrics"]["hostGpuFirmware"], "none")

    def test_each_failed_check_stops_the_preparation(self) -> None:
        cases = {
            "vm_gpu_host_firmware_audit_failed": {"firmware-audit": (1, {"status": "FAIL", "why": "nouveau"})},
            "vm_gpu_preflight_failed": {"preflight": (1, {"eligible": []})},
            "vm_gpu_vfio_binding_failed": {"bind": (1, {"ok": False})},
        }
        for code, override in cases.items():
            calls: list[list[str]] = []
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(RuntimeError, code):
                    vm.prepare(config_for(Path(tmp)), fake_runner({**self.OK, **override}, calls))
                self.assertNotIn("create", [c[0] for c in calls])
                self.assertNotIn("start", [c[0] for c in calls])

    def test_preflight_refusal_names_the_failing_checks(self) -> None:
        report = {"eligible": [], "host": {"kvm": {"status": "PASS", "why": "ok"},
                                           "iommu": {"status": "FAIL", "why": "IOMMU désactivé"}},
                  "gpus": [{"bdf": BDF, "checks": {"reset": {"status": "FAIL", "why": "aucune méthode de reset"}}}]}
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError) as caught:
            vm.prepare(config_for(Path(tmp)), fake_runner({**self.OK, "preflight": (1, report)}, []))
        message = str(caught.exception)
        self.assertIn("host.iommu: IOMMU désactivé", message)
        self.assertIn("gpus[0].checks.reset: aucune méthode de reset", message)
        self.assertNotIn("kvm", message)

    def test_preflight_eligible_for_another_card_is_not_enough(self) -> None:
        calls: list[list[str]] = []
        responses = {**self.OK, "preflight": (0, {"eligible": ["0000:02:00.0"]})}
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(RuntimeError, "vm_gpu_preflight_failed"):
            vm.prepare(config_for(Path(tmp)), fake_runner(responses, calls))


class Inventory(unittest.TestCase):
    def test_card_is_reported_from_sysfs_with_its_lease_identifier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dev = Path(tmp) / "devices" / BDF
            dev.mkdir(parents=True)
            (dev / "vendor").write_text("0x10de\n")
            (dev / "device").write_text("0x1f82\n")
            (dev / "class").write_text("0x030000\n")
            (Path(tmp) / "drivers" / "vfio-pci").mkdir(parents=True)
            (dev / "driver").symlink_to(Path(tmp) / "drivers" / "vfio-pci")
            config = config_for(Path(tmp), model="NVIDIA GeForce GTX 1650", vramMiB=4096)
            [card] = vm.pci_accelerators(config, str(Path(tmp) / "devices"))
            self.assertEqual(card["deviceId"], f"pci-{BDF}")
            self.assertEqual(card["vendor"], "NVIDIA")
            self.assertEqual(card["driverVersion"], "vfio-pci")
            self.assertTrue(card["available"])
            self.assertEqual(card["capabilities"]["virtualisation"], "kvm-vfio")
            provider = VfioPassthroughProvider(config)
            provider.inventory = lambda: vm.pci_accelerators(config, str(Path(tmp) / "devices"))  # type: ignore[method-assign]
            [payload] = accelerator_inventory([provider])
            self.assertEqual(payload["schemaVersion"], 1)
            self.assertEqual(payload["deviceId"], f"pci-{BDF}")
            self.assertEqual(payload["memoryTotalMiB"], 4096)
            (dev / "class").write_text("0x020000\n")
            self.assertEqual(vm.pci_accelerators(config, str(Path(tmp) / "devices")), [])

    def test_provider_is_silent_on_a_host_without_vm_gpu(self) -> None:
        self.assertFalse(VfioPassthroughProvider({}).probe())


class WebSocketFraming(unittest.TestCase):
    @staticmethod
    def masked(opcode: int, payload: bytes, mask: bytes = b"\x01\x02\x03\x04") -> bytes:
        size = len(payload)
        head = bytes([0x80 | opcode])
        if size < 126:
            head += bytes([0x80 | size])
        elif size < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", size)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", size)
        return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

    @staticmethod
    def reader(data: bytes):
        view = memoryview(data)
        pos = 0

        def read(n: int) -> bytes:
            nonlocal pos
            out = bytes(view[pos:pos + n])
            pos += n
            return out
        return read

    def test_masked_frames_of_every_length_round_trip(self) -> None:
        for size in (0, 5, 125, 126, 5000, 70000):
            payload = os.urandom(size)
            fin, opcode, out = vm.read_ws_frame(self.reader(self.masked(0x2, payload)))
            self.assertEqual((fin, opcode, out), (True, 0x2, payload))

    def test_unmasked_or_oversized_client_frames_are_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "not_masked"):
            vm.read_ws_frame(self.reader(vm.ws_frame(0x2, b"abc")))
        huge = bytes([0x82, 0x80 | 127]) + struct.pack("!Q", vm.WS_MAX_FRAME_BYTES + 1) + b"\0" * 4
        with self.assertRaisesRegex(ValueError, "too_large"):
            vm.read_ws_frame(self.reader(huge))


class _ShimEnvironment:
    """State dir, shim tool and settings for the lifecycle tests."""

    def __init__(self, vm_kind: str) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "state").mkdir()
        os.chmod(self.root, 0o755)
        novnc = self.root / "novnc" / "core"
        novnc.mkdir(parents=True)
        (novnc / "rfb.js").write_text("export default class RFB {}\n")
        self.shim = self.root / "tool-shim.py"
        self.shim.write_text(TOOL_SHIM)
        self.env_backup = {k: os.environ.get(k) for k in ("SHIM_REAL_TOOL", "SHIM_VM", "SHIM_FAKE_VM", "SHIM_FAIL", "GPUBNB_VM_USER")}
        os.environ.update({"SHIM_REAL_TOOL": str(REAL_TOOL), "SHIM_VM": vm_kind, "SHIM_FAKE_VM": FAKE_VM,
                           "SHIM_FAIL": "", "GPUBNB_VM_USER": "nobody"})
        self.config = config_for(self.root, tool=str(self.shim), python=sys.executable)

    def calls(self) -> list[str]:
        log = self.root / "tool-calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def close(self, manager: vm.VmGpuRuntimeManager | None) -> None:
        if manager is not None:
            for session_id in list(manager.runtimes):
                manager.stop(session_id)
            for name in manager.session_vms():
                pid = manager.vm_pid(name)
                if pid:
                    os.kill(pid, 9)
        for key, value in self.env_backup.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()


class LifecycleBase:
    VM_KIND = "python"
    SESSION = "cmsession0000000000vmgpu1"

    def setUp(self) -> None:  # noqa: D401 - unittest hook
        self.env = _ShimEnvironment(self.VM_KIND)
        self.manager: vm.VmGpuRuntimeManager | None = vm.VmGpuRuntimeManager(self.env.config)

    def tearDown(self) -> None:
        self.env.close(self.manager)

    def test_rental_start_console_adoption_stop_and_wipe(self) -> None:
        manager = self.manager
        assert manager is not None
        runtime = manager.start(self.SESSION)
        name = vm.vm_name_for_session(self.SESSION)
        vm_dir = manager.vm_dir(name)
        self.assertTrue((vm_dir / "vm.json").exists())
        self.assertTrue((vm_dir / vm.RENTAL_MARK).exists())
        pid = manager.vm_pid(name)
        self.assertIsNotNone(pid)
        if os.geteuid() == 0:
            # The tool started the VM as the unprivileged VM user, never as root.
            self.assertNotEqual(os.stat(f"/proc/{pid}").st_uid, 0)
        self.assertTrue(manager.is_running(runtime.runtime_id))
        self.assertTrue(manager.is_running(runtime.console_id))

        # The renter's page and the noVNC files, through the loopback bridge.
        base = f"http://127.0.0.1:{runtime.port}"
        page = urllib.request.urlopen(base + "/", timeout=10).read().decode()
        self.assertIn("gpubnb-console.js", page)
        script = urllib.request.urlopen(base + "/gpubnb-console.js", timeout=10).read().decode()
        self.assertIn("./novnc/core/rfb.js", script)
        self.assertIn("websockify", script)
        self.assertEqual(urllib.request.urlopen(base + "/healthz", timeout=10).status, 200)
        self.assertIn(b"RFB", urllib.request.urlopen(base + "/novnc/core/rfb.js", timeout=10).read())
        for bad in ("/novnc/../vm.json", "/novnc/core/../../state", "/novnc//etc/passwd"):
            with self.subTest(path=bad):
                try:
                    status = urllib.request.urlopen(base + bad, timeout=10).status
                except urllib.error.HTTPError as exc:
                    status = exc.code
                self.assertIn(status, {400, 404})

        # The VM's screen over the WebSocket, as noVNC sees it.
        client = RfbOverWebSocket(runtime.port)
        try:
            seen = client.handshake()
        finally:
            client.close()
        self.assertEqual(seen["banner"][:4], b"RFB ")
        self.assertIn(1, seen["types"])
        self.assertEqual(seen["securityResult"], 0)
        self.assertIn(f"gpubnb-{name}", seen["name"])
        self.assertGreater(seen["width"], 0)
        self.assertEqual(seen["firstMessage"], 0)
        self.assertGreaterEqual(seen["rects"], 1)
        self.assertEqual(seen["protocol"], "binary")

        # Agent restart: a new manager adopts the running VM instead of recreating it.
        starts_before = [c for c in self.env.calls() if c.startswith(("start", "create"))]
        restarted = vm.VmGpuRuntimeManager(self.env.config)
        self.manager = restarted
        runtime.bridge.close()
        adopted = restarted.start(self.SESSION)
        self.assertEqual(restarted.vm_pid(name), pid)
        self.assertEqual([c for c in self.env.calls() if c.startswith(("start", "create"))], starts_before)
        client = RfbOverWebSocket(adopted.port)
        try:
            self.assertIn(f"gpubnb-{name}", client.handshake()["name"])
        finally:
            client.close()

        # End of the rental: VM stopped, disk and UEFI variables deleted, card reset.
        self.assertTrue(restarted.stop(self.SESSION))
        self.assertFalse(vm_dir.exists())
        self.assertFalse(adopted.bridge.alive())
        self.assertIsNone(restarted.runtime_for_id(adopted.runtime_id))
        deadline = time.time() + 10
        while time.time() < deadline and Path(f"/proc/{pid}").exists() and "Z" not in Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2][:3]:
            time.sleep(0.1)
        self.assertTrue(not Path(f"/proc/{pid}").exists() or "Z" in Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2][:3])
        self.assertIn(f"wipe --name {name} --gpu {BDF} --yes", self.env.calls())

    def test_failed_card_reset_is_not_reported_clean(self) -> None:
        manager = self.manager
        assert manager is not None
        manager.start(self.SESSION)
        os.environ["SHIM_FAIL"] = "reset"
        self.assertFalse(manager.stop(self.SESSION))

    def test_sweep_wipes_vms_of_sessions_that_are_gone(self) -> None:
        manager = self.manager
        assert manager is not None
        manager.start(self.SESSION)
        self.assertEqual(manager.sweep({self.SESSION}), [])
        wiped = manager.sweep(set())
        self.assertEqual(wiped, [vm.vm_name_for_session(self.SESSION)])
        self.assertFalse(manager.owns(self.SESSION))

    def test_one_card_one_vm_and_a_restart_between_renters(self) -> None:
        manager = self.manager
        assert manager is not None
        manager.start(self.SESSION)
        other = "cmsession0000000000vmgpu2"
        with self.assertRaisesRegex(RuntimeError, "vm_gpu_card_busy"):
            manager.start(other)
        self.assertTrue(manager.stop(self.SESSION))
        # A reset does not erase the VRAM (B-VM-2): the next renter waits for a restart.
        with self.assertRaisesRegex(RuntimeError, "vm_gpu_restart_required_between_renters"):
            manager.start(other)
        calls: list[list[str]] = []
        with self.assertRaisesRegex(RuntimeError, "vm_gpu_restart_required_between_renters"):
            vm.prepare(self.env.config, fake_runner(Prepare.OK, calls))
        self.assertEqual(calls, [])
        # The mark lives on a tmpfs: a restart of the host empties it.
        vm.used_mark(manager.settings).unlink()
        manager.start(other)


class PythonVmLifecycle(LifecycleBase, unittest.TestCase):
    VM_KIND = "python"


@unittest.skipUnless(HAVE_QEMU, "qemu-system-x86_64 and qemu-img are not installed")
class QemuVmLifecycle(LifecycleBase, unittest.TestCase):
    """Same scenario with a real QEMU (TCG, no card): the tool's own command line,
    seccomp sandbox and unprivileged start, the real VNC server of QEMU."""

    VM_KIND = "qemu"

    def test_sweep_wipes_vms_of_sessions_that_are_gone(self) -> None:  # one QEMU is enough here
        self.skipTest("covered by the Python VM")

    def test_one_card_one_vm_and_a_restart_between_renters(self) -> None:
        self.skipTest("covered by the Python VM")


BROWSER_SCRIPT = REPO / "gpubnb-os" / "vm-gpu" / "ci" / "console-browser-check.mjs"
NOVNC_DIR = os.environ.get("GPUBNB_NOVNC_DIR", "/usr/share/novnc")


@unittest.skipUnless(os.environ.get("GPUBNB_VMGPU_BROWSER_CHECK") == "1",
                     "set GPUBNB_VMGPU_BROWSER_CHECK=1 (needs node, Playwright's Chromium and noVNC)")
class BrowserConsole(unittest.TestCase):
    """The renter's page in a real browser: noVNC (the system package) connects
    through the bridge to the VM's VNC socket and draws its screen."""

    SESSION = "cmsession0000000000vmweb1"

    def test_novnc_in_chromium_draws_the_vm_screen(self) -> None:
        self.assertTrue((Path(NOVNC_DIR) / "core" / "rfb.js").is_file(), f"noVNC missing in {NOVNC_DIR}")
        env = _ShimEnvironment("qemu" if HAVE_QEMU else "python")
        env.config["vmGpu"]["novncDir"] = NOVNC_DIR
        manager = vm.VmGpuRuntimeManager(env.config)
        try:
            runtime = manager.start(self.SESSION)
            evidence = Path(os.environ.get("GPUBNB_VMGPU_EVIDENCE") or env.root)
            evidence.mkdir(parents=True, exist_ok=True)
            shot = evidence / f"vm-console-{'qemu' if HAVE_QEMU else 'python'}.png"
            # Let the VM firmware draw something before the browser connects.
            time.sleep(3 if HAVE_QEMU else 0)
            run = subprocess.run(["node", str(BROWSER_SCRIPT), f"http://127.0.0.1:{runtime.port}/", str(shot)],
                                 capture_output=True, text=True, timeout=180, check=False)
            print(run.stdout, run.stderr[-2000:])
            result = json.loads(run.stdout.strip().splitlines()[-1])
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertTrue(result["ok"])
            self.assertEqual(result["status"], "connecté")
            self.assertTrue(result["ctrlAltDel"])
            self.assertGreater(result["canvas"]["drawn"], 0)
            self.assertTrue(shot.is_file())
            self.assertGreaterEqual(runtime.bridge.open_channels, 0)
            self.assertTrue(manager.stop(self.SESSION))
        finally:
            env.close(manager)


def _future(seconds: int = 3600) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


class GatewayVmSession(unittest.TestCase):
    """The final, package-wired GatewaySupervisor drives a vm-gpu session."""

    SESSION = "cmsession0000000000vmgate"

    def setUp(self) -> None:
        import gpubnb_agent  # noqa: F401 - installs v2..v8
        from gpubnb_agent import workspace_gateway, workspace_gateway_v8

        self.env = _ShimEnvironment("python")
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []
        self.status = "READY"
        self.metadata: dict[str, Any] = {}
        self.authority: dict[str, Any] = {"protocolVersion": 1, "sessions": [{
            "sessionId": self.SESSION, "status": "ACTIVE", "blockedReason": None,
            "resources": [{"resourceId": "resource_vmgpu_0001", "hardwareUuid": f"pci-{BDF}",
                           "lease": {"resourceId": "resource_vmgpu_0001", "holderId": f"rental:{self.SESSION}",
                                     "leaseId": "lease_vmgpu_00000001", "fencingToken": "7"}}]}]}
        digest = image_digest(vm.profile_reference(self.env.config))
        self.digest = digest
        supervisor = workspace_gateway.GatewaySupervisor(
            api=None, key=None, machine_id="machine-vm-1", config=self.env.config,
            docker_runner=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Docker on a VM host")),
            health_check=lambda port: True, mining_guard=lambda: True,
        )
        self.assertIsInstance(supervisor, workspace_gateway_v8.GatewaySupervisor)

        def request(path: str, method: str = "GET", body: dict[str, Any] | None = None) -> dict[str, Any]:
            self.calls.append((path, method, body))
            if path.endswith("/desired"):
                return {"sessions": [{"id": self.SESSION, "status": self.status, "workspaceSlug": "vm-gpu",
                                      "expiresAt": _future(), "connectionMetadata": dict(self.metadata),
                                      "admittedImageDigest": self.digest}]}
            if path.endswith("/rental-authority"):
                return self.authority
            if path.endswith("/register") and body is not None:
                # Like the API: the next /desired carries what the agent registered.
                self.metadata = {"gatewayPath": f"/workspace-gateway/{self.SESSION}",
                                 "runtimeId": body["runtimeId"], "localPort": body["localPort"]}
            return {"ok": True}

        supervisor._request = request  # type: ignore[method-assign]
        self.supervisor = supervisor
        self._docker = vm.docker_available
        vm.docker_available = lambda: False  # type: ignore[assignment]

    def tearDown(self) -> None:
        vm.docker_available = self._docker  # type: ignore[assignment]
        self.env.close(self.supervisor._vm_manager)

    def test_reconcile_registers_console_relays_page_and_wipes_on_stop(self) -> None:
        self.supervisor._reconcile_sessions()
        registered = [c for c in self.calls if c[0].endswith(f"/{self.SESSION}/register")]
        self.assertEqual(len(registered), 1)
        body = registered[0][2] or {}
        name = vm.vm_name_for_session(self.SESSION)
        self.assertEqual(body["runtimeId"], vm.RUNTIME_PREFIX + name)
        runtime = self.supervisor.runtimes[self.SESSION]
        self.assertEqual(body["localPort"], runtime.port)

        # The renter's browser request, relayed like any Workspace request.
        responses: list[dict[str, Any]] = []
        original = self.supervisor._request

        def capture(path: str, method: str = "GET", payload: dict[str, Any] | None = None) -> dict[str, Any]:
            if path.endswith("/respond") and payload is not None:
                responses.append(payload)
            return original(path, method, payload)

        self.supervisor._request = capture  # type: ignore[method-assign]
        self.supervisor._http({"id": "req-1", "sessionId": self.SESSION, "method": "GET", "path": "/", "headers": {}})
        self.assertEqual(responses[-1]["status"], 200)
        import base64
        self.assertIn(b"gpubnb-console.js", base64.b64decode(responses[-1]["bodyBase64"]))

        # A second reconcile keeps the same VM (no new registration, no restart).
        self.supervisor._reconcile_sessions()
        self.assertEqual(len([c for c in self.calls if c[0].endswith("/register")]), 1)
        self.assertEqual(len([c for c in self.env.calls() if c.startswith("start ")]), 1)

        # End of rental: the API asks for the stop; cleaned only after the wipe.
        self.status = "STOP_REQUESTED"
        self.supervisor._reconcile_sessions()
        stopped = [c for c in self.calls if c[0].endswith(f"/{self.SESSION}/stopped")]
        self.assertEqual(stopped[-1][2], {"machineId": "machine-vm-1", "cleaned": True})
        self.assertFalse((Path(self.env.config["vmGpu"]["stateDir"]) / name).exists())
        self.assertNotIn(self.SESSION, self.supervisor.runtimes)

    def test_a_lease_for_another_card_never_starts_the_vm(self) -> None:
        self.authority["sessions"][0]["resources"][0]["hardwareUuid"] = "GPU-aaaaaaaa-bbbb"
        with self.assertRaisesRegex(RuntimeError, "rental_vm_gpu_binding_mismatch"):
            self.supervisor._reconcile_sessions()
        self.assertEqual(self.env.calls(), [])
        self.assertFalse([c for c in self.calls if c[0].endswith("/register")])

    def test_a_profile_that_was_not_admitted_never_starts_the_vm(self) -> None:
        self.digest = "sha256:" + "0" * 64
        with self.assertRaisesRegex(RuntimeError, "workspace_image_not_admitted"):
            self.supervisor._reconcile_sessions()
        self.assertEqual(self.env.calls(), [])


if __name__ == "__main__":
    unittest.main()
