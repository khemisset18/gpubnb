#!/usr/bin/env python3
"""End-to-end rental of a whole-GPU VM on the GPUbnb VM host, as the agent runs it.

Runs as root on the VM host live system (gpubnb.rentale2e=1 on the test key, or by
hand on an owner's machine). Standard library only. Uses the agent's own runtime
(agent/gpubnb_agent/vm_gpu_runtime.py, installed at /opt/gpubnb/vmgpu/agent) and the
VM host tool (/opt/gpubnb/vmgpu/gpubnb_vmgpu.py), nothing simulated:

1. preparation: firmware audit, IOMMU preflight, vfio-pci binding of the card;
2. start: one VM for the rental (qcow2 disk, UEFI variables), QEMU/KVM started as the
   unprivileged VM user with the card through VFIO, the card seen in the VM;
3. the renter's screen: the noVNC page and the VM's VNC console through the
   loopback bridge the Gateway relays, an RFB handshake and a first frame over the
   WebSocket;
4. agent restart: the running VM is adopted, not recreated;
5. end of rental: VM stopped, disk and UEFI variables deleted, card reset and still
   on vfio-pci, no GPU firmware loaded by the host.

The report (report.json, RAPPORT.md, SHA256SUMS) is written to --out and, unless
--no-usb, to the USB key. Technical result only: commercial qualification stays NO.

Every line is timestamped. If a step stalls, the stacks of all threads are printed
every --stack-every seconds, and after --deadline seconds the stacks are printed a
last time and the run stops with code 124: a hang always ends with a trace.

Usage: rental_e2e.py --gpu 0000:01:00.0 --out /run/gpubnb-rental [--no-usb]
"""
from __future__ import annotations

import argparse
import base64
import faulthandler
import hashlib
import importlib.util
import json
import os
import pwd
import socket
import struct
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path("/opt/gpubnb/vmgpu")
SESSION = "cme2erental0000000000001"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"module introuvable : {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class WebSocketClient:
    """RFC 6455 client, binary frames only, enough for an RFB handshake."""

    def __init__(self, port: int, path: str = "/websockify", timeout: float = 20.0) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                           "Sec-WebSocket-Protocol: binary\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise EOFError("upgrade refused")
            head += chunk
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0]:
            raise RuntimeError(f"upgrade refused: {lines[0]}")
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:] if line)}
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        if headers.get("sec-websocket-accept") != accept:
            raise RuntimeError("bad Sec-WebSocket-Accept")
        self.protocol = headers.get("sec-websocket-protocol")
        self.buffer = b""

    def _exact(self, size: int) -> bytes:
        out = b""
        while len(out) < size:
            chunk = self.sock.recv(size - len(out))
            if not chunk:
                raise EOFError("closed")
            out += chunk
        return out

    def send(self, data: bytes, opcode: int = 0x2) -> None:
        mask = os.urandom(4)
        size = len(data)
        head = bytes([0x80 | opcode])
        if size < 126:
            head += bytes([0x80 | size])
        elif size < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", size)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", size)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def read(self, size: int) -> bytes:
        while len(self.buffer) < size:
            b0, b1 = self._exact(2)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._exact(8))[0]
            payload = self._exact(length)
            opcode = b0 & 0x0F
            if opcode == 0x8:
                raise EOFError("closed by the console")
            if opcode in (0x0, 0x2):
                self.buffer += payload
        out, self.buffer = self.buffer[:size], self.buffer[size:]
        return out

    def close(self) -> None:
        try:
            self.send(struct.pack("!H", 1000), opcode=0x8)
        except OSError:
            pass
        self.sock.close()


def rfb_handshake(port: int) -> dict:
    ws = WebSocketClient(port)
    try:
        banner = ws.read(12)
        ws.send(b"RFB 003.008\n")
        types = list(ws.read(ws.read(1)[0]))
        ws.send(b"\x01")
        result = struct.unpack("!I", ws.read(4))[0]
        ws.send(b"\x01")
        width, height = struct.unpack("!HH", ws.read(4))
        ws.read(16)
        name = ws.read(struct.unpack("!I", ws.read(4))[0]).decode(errors="replace")
        ws.send(struct.pack("!BBHHHH", 3, 0, 0, 0, width, height))
        first = ws.read(1)[0]
        ws.read(1)
        rects = struct.unpack("!H", ws.read(2))[0]
        return {"banner": banner.decode(errors="replace").strip(), "securityTypes": types, "securityResult": result,
                "width": width, "height": height, "name": name, "firstServerMessage": first, "rects": rects,
                "subprotocol": ws.protocol}
    finally:
        ws.close()


def http(port: int, path: str) -> tuple[int, bytes]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}{path}", timeout=20) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gpu", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-usb", action="store_true")
    ap.add_argument("--tool", default=str(ROOT / "gpubnb_vmgpu.py"))
    ap.add_argument("--runtime", default=str(ROOT / "agent" / "vm_gpu_runtime.py"))
    ap.add_argument("--novnc", default="/usr/share/novnc")
    ap.add_argument("--deadline", type=float, default=1500.0)
    ap.add_argument("--stack-every", type=float, default=240.0)
    a = ap.parse_args()
    t_start = time.monotonic()
    faulthandler.dump_traceback_later(a.stack_every, repeat=True, file=sys.stderr)

    def hard_stop() -> None:
        print(f"[{time.monotonic() - t_start:7.1f}s] délai global de {a.deadline:.0f} s dépassé : piles de tous les fils",
              file=sys.stderr, flush=True)
        faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
        sys.stderr.flush()
        os._exit(124)

    watchdog = threading.Timer(a.deadline, hard_stop)
    watchdog.daemon = True
    watchdog.start()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tool = load("gpubnb_vmgpu", Path(a.tool))
    rt = load("gpubnb_vm_gpu_runtime", Path(a.runtime))
    config = {"vmGpu": {"enabled": True, "gpu": a.gpu, "tool": a.tool, "stateDir": str(tool.STATE),
                        "memoryMiB": 1024, "cpus": 1, "diskGiB": 8, "firmware": "uefi",
                        "novncDir": a.novnc, "python": sys.executable}}
    report: dict = {"tool": f"gpubnb-vmgpu {tool.VERSION}", "started": tool.now(), "gpu": a.gpu, "steps": {},
                    "checks": {}, "errors": []}
    steps, checks = report["steps"], report["checks"]

    def say(msg: str) -> None:
        print(f"[{time.monotonic() - t_start:7.1f}s] {msg}", flush=True)

    def check(name: str, ok: bool, detail=None) -> bool:
        checks[name] = "PASS" if ok else "FAIL"
        say(f"{name}: {checks[name]}" + (f" · {json.dumps(detail, ensure_ascii=False)[:400]}" if detail is not None else ""))
        return ok

    manager = None
    name = rt.vm_name_for_session(SESSION)
    vm_dir = Path(tool.STATE) / name
    try:
        # 1. Preparation, exactly as the WORKSPACE_PREPARE job runs it.
        steps["profileReference"] = rt.profile_reference(config)
        progress: list[str] = []
        say("1. préparation : audit firmware, IOMMU, liaison vfio-pci")
        steps["prepare"] = rt.prepare(config, progress=lambda step, _s: (progress.append(step), say(f"   étape {step}")))
        check("prepare", progress[-1] == "WORKSPACE_VERIFIED", {"steps": progress, "metrics": steps["prepare"]["metrics"]})
        manager = rt.VmGpuRuntimeManager(config)
        manager.check_lease([rt.hardware_id_for(a.gpu)])

        # 2. Start the rental VM.
        say("2. démarrage de la VM de location")
        t0 = time.monotonic()
        runtime = manager.start(SESSION)
        steps["startSeconds"] = round(time.monotonic() - t0, 1)
        pid = manager.vm_pid(name)
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if pid else []
        owner = pwd.getpwuid(os.stat(f"/proc/{pid}").st_uid).pw_name if pid else None
        steps["qemu"] = {"pid": pid, "user": owner, "argv": [x.decode() for x in cmdline if x]}
        check("vmRunning", pid is not None, {"seconds": steps["startSeconds"]})
        check("qemuUnprivileged", owner == tool.VM_USER, {"user": owner})
        check("cardPassedThroughVfio", any(f"vfio-pci,host={a.gpu}".encode() in x for x in cmdline))
        check("seccompSandbox", any(b"spawn=deny" in x for x in cmdline) and b"-daemonize" not in cmdline)
        pci = None
        say("   arbre PCI de la VM (QMP query-pci)")
        for _ in range(30):
            reply = tool.qmp(vm_dir / "qmp.sock", "query-pci")
            if reply and "return" in reply:
                pci = tool.qmp_pci_ids(reply)
                break
            time.sleep(1)
        expect = f"{tool.read(f'/sys/bus/pci/devices/{a.gpu}/vendor')[2:]}:{tool.read(f'/sys/bus/pci/devices/{a.gpu}/device')[2:]}"
        steps["vmPciTree"] = pci
        check("cardInVmPciTree", bool(pci) and expect in pci, {"expect": expect, "pci": pci})

        # 3. The renter's screen through the bridge the Gateway relays.
        say(f"3. écran du client par le pont console (port {runtime.port})")
        status, page = http(runtime.port, "/")
        check("consolePage", status == 200 and b"gpubnb-console.js" in page)
        status, rfb_js = http(runtime.port, "/novnc/core/rfb.js")
        check("noVncServed", status == 200 and b"RFB" in rfb_js, {"bytes": len(rfb_js)})
        check("consoleHealth", http(runtime.port, "/healthz")[0] == 200)
        check("pathTraversalRefused", http(runtime.port, "/novnc/../../etc/shadow")[0] in (400, 404))
        seen = rfb_handshake(runtime.port)
        steps["rfb"] = seen
        check("vmScreenOverWebSocket", seen["securityResult"] == 0 and f"gpubnb-{name}" in seen["name"]
              and seen["width"] > 0 and seen["firstServerMessage"] == 0 and seen["subprotocol"] == "binary", seen)

        # 4. Agent restart: the VM is adopted, not recreated.
        say("4. redémarrage de l'agent : reprise de la VM")
        runtime.bridge.close()
        restarted = rt.VmGpuRuntimeManager(config)
        manager = restarted
        adopted = restarted.start(SESSION)
        check("adoptedAfterAgentRestart", restarted.vm_pid(name) == pid and rfb_handshake(adopted.port)["width"] > 0)

        # 5. End of rental.
        say("5. fin de location : arrêt, effacement, reset")
        t0 = time.monotonic()
        cleaned = restarted.stop(SESSION)
        steps["stopSeconds"] = round(time.monotonic() - t0, 1)
        check("stoppedWipedAndReset", cleaned and not vm_dir.exists(), {"seconds": steps["stopSeconds"]})
        check("qemuGone", pid is None or not tool.pid_alive(pid))
        driver = os.path.basename(os.readlink(f"/sys/bus/pci/devices/{a.gpu}/driver")) if os.path.islink(f"/sys/bus/pci/devices/{a.gpu}/driver") else None
        check("cardStillOnVfio", driver == "vfio-pci", {"driver": driver})
        manager = None
        audit = tool.firmware_audit(tool.Host("/"))
        steps["firmwareAuditAfter"] = audit
        check("hostGpuFirmwareNoneAfter", audit["status"] == "PASS")
    except Exception as exc:  # the report must say what failed
        report["errors"].append(f"{type(exc).__name__}: {exc}"[:1500])
        say(f"erreur : {exc}")
    finally:
        # Keep what QEMU said before the wipe deletes the VM directory.
        for log in ("qemu.log", "serial.log"):
            text = tool.read(vm_dir / log)
            if text:
                steps[log.replace(".log", "Log")] = text[-3000:]
        if manager is not None:
            say("nettoyage après erreur")
            try:
                manager.stop(SESSION)
            except Exception as exc:
                report["errors"].append(f"nettoyage : {exc}"[:500])

    faulthandler.cancel_dump_traceback_later()
    say("rapport")
    ok = bool(checks) and all(v == "PASS" for v in checks.values()) and not report["errors"]
    report["seconds"] = round(time.monotonic() - t_start, 1)
    report["finished"] = tool.now()
    report["decision"] = {"technical": "PASS" if ok else "ÉCHEC", "commercialQualification": "NON",
                          "note": "Résultat technique seulement. La décision commerciale reste NO-GO (docs/compliance/FINAL_GO_NO_GO.md)."}
    (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    lines = ["# Location de VM GPU de bout en bout (GPUbnb)", "", f"- Carte : {a.gpu}",
             f"- Résultat technique : **{report['decision']['technical']}** · qualification commerciale : **NON**", ""]
    lines += [f"- {k} : {v}" for k, v in checks.items()]
    if report["errors"]:
        lines += ["", "## Erreurs", ""] + [f"- {e}" for e in report["errors"]]
    lines += ["", report["decision"]["note"], ""]
    (out / "RAPPORT.md").write_text("\n".join(lines))
    sums = [f"{tool.sha256_file(p)}  {p.name}" for p in sorted(out.iterdir()) if p.is_file() and p.name != "SHA256SUMS"]
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    if not a.no_usb:
        say(f"rapport sur clé USB : {tool.save_to_usb(out)}")
    watchdog.cancel()
    say("GPUBNB_VMGPU_RENTAL_RESULT " + json.dumps({"ok": ok, "checks": checks, "errors": report["errors"]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
