"""End-to-end runtime qualification of a rental Workspace on a real Docker host.

Runs the agent's own launch path (GatewaySupervisor._start_runtime: pinned
image, hardened container on a per-session internal network, loopback proxy,
health wait) and its own stop path (_stop_runtime), with a real workload
executed inside the workspace through the proxy, then proves the cleanup.

    python agent/qualification/workspace_runtime_e2e.py SLUG EVIDENCE.json

Only the CPU workspaces with a published, digest-pinned image are covered
(api, data, audio). The mining guard is replaced by a check that no miner
process exists, since the real guard inspects Windows processes. No GPU,
API server or payment is involved: admission is proven by the API tests and
the agent's admitted-image gate, which is exercised here as on a real host.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from http.cookiejar import CookieJar
from pathlib import Path

import websocket

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gpubnb_agent.runtime_images import assert_admitted_image, image_digest, workspace_image  # noqa: E402
from gpubnb_agent.workspace_gateway import (  # noqa: E402
    CONTAINER_PREFIX,
    INTERNAL_NETWORK_PREFIX,
    PROXY_PREFIX,
    VOLUME_PREFIX,
    GatewaySupervisor,
)

# Each probe prints one line the harness checks: a computation only the real
# runtime of that workspace can produce.
PROBES = {
    "api": ("print(sum(i * i for i in range(1000)))", "332833500"),
    "data": (
        "import pandas as pd\nprint(int(pd.Series(range(1000)).pow(2).sum()))",
        "332833500",
    ),
    "audio": (
        "import json, subprocess\n"
        "r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-f', 'lavfi', '-i',"
        " 'sine=frequency=440:duration=3', '-af', 'loudnorm=I=-16:print_format=json',"
        " '-f', 'null', '-'], capture_output=True, text=True, timeout=120)\n"
        "stats = json.loads(r.stderr[r.stderr.rindex('{'):])\n"
        "print('loudnorm_ok' if r.returncode == 0 and 'input_i' in stats else 'loudnorm_failed')",
        "loudnorm_ok",
    ),
}


KERNEL_EXECUTE_TIMEOUT_SECONDS = 240


def docker(*args: str, check: bool = True, timeout: int = 900) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(f"docker {args[0]} failed: {result.stderr.strip()[:500]}")
    return result


def no_miner() -> bool:
    names = subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True, check=True).stdout.split()
    return not any(name in {"xmrig", "t-rex", "lolminer", "nbminer", "gminer", "trex"} for name in names)


def _send(ws: websocket.WebSocket, session: str, msg_type: str, content: dict) -> str:
    msg_id = uuid.uuid4().hex
    ws.send(json.dumps({
        "header": {"msg_id": msg_id, "username": "gpubnb-e2e", "session": session,
                   "msg_type": msg_type, "version": "5.3",
                   "date": datetime.now(timezone.utc).isoformat()},
        "parent_header": {}, "metadata": {}, "channel": "shell", "buffers": [], "content": content,
    }))
    return msg_id


def _next_message(ws: websocket.WebSocket, until: float, trace: list[str]) -> dict | None:
    """Next kernel message, or None once `until` has passed.

    ws.recv() answers the server's pings itself and would wait forever on a
    silent kernel, so frames are read one by one with the deadline as timeout.
    """
    while True:
        remaining = until - time.time()
        if remaining <= 0:
            return None
        ws.settimeout(remaining)
        try:
            opcode, frame = ws.recv_data_frame(True)
        except websocket.WebSocketTimeoutException:
            return None
        if opcode == websocket.ABNF.OPCODE_CLOSE:
            raise RuntimeError(f"kernel_channel_closed:trace={trace[-20:]}")
        if opcode != websocket.ABNF.OPCODE_TEXT:
            continue
        message = json.loads(frame.data)
        kind = message.get("msg_type")
        parent = message.get("parent_header", {}).get("msg_type", "-")
        state = message.get("content", {}).get("execution_state") if kind == "status" else None
        trace.append(f"{parent}>{kind}" + (f":{state}" if state else ""))
        if state in {"dead", "restarting"}:
            raise RuntimeError(f"kernel_{state}:trace={trace[-20:]}")
        return message


KERNEL_HANDSHAKE_SECONDS = 25
KERNEL_HANDSHAKE_ATTEMPTS = 4


def _connect_ready_kernel(base: str, port: int, opener, headers: dict, jar: CookieJar,
                          deadline: float, attempts: list[dict]):
    """A fresh kernel and a channel connection that has answered kernel_info.

    On a GitHub runner the first connection to a kernel opened right after
    JupyterLab came up sometimes never received a shell reply (the server's
    own nudge went through, our kernel_info_request did not), while the same
    image and code passed on other runners. Each attempt therefore uses its
    own kernel and connection, as a browser reload would, and every failed
    attempt is kept in the evidence instead of hidden.
    """
    for number in range(1, KERNEL_HANDSHAKE_ATTEMPTS + 1):
        if time.time() >= deadline:
            break
        request = urllib.request.Request(f"{base}/api/kernels", data=b"{}", headers=headers, method="POST")
        kernel = json.loads(opener.open(request, timeout=60).read())
        record: dict = {"attempt": number, "kernel": kernel["id"]}
        attempts.append(record)
        # Recorded only: Jupyter Server keeps a new kernel "starting" until a
        # client connects, so waiting on this state would only add delay.
        state = kernel.get("execution_state")
        record["stateBeforeConnect"] = state
        session, trace = uuid.uuid4().hex, []
        cookie = "; ".join(f"{c.name}={c.value}" for c in jar)
        ws = websocket.create_connection(
            f"ws://127.0.0.1:{port}/api/kernels/{kernel['id']}/channels?session_id={session}",
            timeout=180, header=[f"Cookie: {cookie}"] if cookie else None,
        )
        handshake_deadline = min(deadline, time.time() + KERNEL_HANDSHAKE_SECONDS)
        ready = False
        try:
            # As JupyterLab does, use the connection only once the kernel has
            # answered a kernel_info_request sent on it (asked again every 5 s).
            while not ready and time.time() < handshake_deadline:
                info_id = _send(ws, session, "kernel_info_request", {})
                retry = min(handshake_deadline, time.time() + 5)
                while (message := _next_message(ws, retry, trace)) is not None:
                    if (message.get("msg_type") == "kernel_info_reply"
                            and message.get("parent_header", {}).get("msg_id") == info_id):
                        ready = True
                        break
        except Exception:
            ws.close()
            _delete_kernel(base, opener, headers, kernel["id"])
            raise
        record["trace"] = trace[-20:]
        record["ready"] = ready
        if ready:
            return kernel, ws, session, trace
        ws.close()
        _delete_kernel(base, opener, headers, kernel["id"])
    raise RuntimeError(f"kernel_info_timeout:attempts={attempts}")


def _delete_kernel(base: str, opener, headers: dict, kernel_id: str) -> None:
    delete = urllib.request.Request(f"{base}/api/kernels/{kernel_id}", headers=headers, method="DELETE")
    try:
        opener.open(delete, timeout=30).read()
    except Exception:  # the container is removed at stop anyway; the failure is reported elsewhere
        pass


def execute(port: int, code: str, slug: str, attempts: list[dict] | None = None) -> str:
    base = f"http://127.0.0.1:{port}"
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    headers = {"Content-Type": "application/json"}
    if slug != "api":
        # Jupyter Lab enforces XSRF on POST: take the cookie from a page load.
        opener.open(f"{base}/lab", timeout=30).read()
        token = next((c.value for c in jar if c.name == "_xsrf"), None)
        if not token:
            raise RuntimeError("jupyter_xsrf_cookie_missing")
        headers["X-XSRFToken"] = token
    attempts = attempts if attempts is not None else []
    deadline = time.time() + KERNEL_EXECUTE_TIMEOUT_SECONDS
    kernel, ws, session, trace = _connect_ready_kernel(base, port, opener, headers, jar, deadline, attempts)
    try:
        msg_id = _send(ws, session, "execute_request", {
            "code": code, "silent": False, "store_history": False,
            "user_expressions": {}, "allow_stdin": False, "stop_on_error": True,
        })
        stdout, status = "", None
        while status is None:
            message = _next_message(ws, deadline, trace)
            if message is None:
                state = "unknown"
                try:
                    state = json.loads(opener.open(f"{base}/api/kernels/{kernel['id']}", timeout=10).read()).get("execution_state")
                except Exception as error:  # the timeout is the finding; the state only explains it
                    state = f"unreadable:{error}"
                raise RuntimeError(f"kernel_execute_timeout:kernel_state={state}:trace={trace[-20:]}")
            if message.get("parent_header", {}).get("msg_id") != msg_id:
                continue
            kind = message.get("msg_type")
            if kind == "stream" and message["content"].get("name") == "stdout":
                stdout += message["content"]["text"]
            elif kind == "error":
                stdout += "ERROR " + message["content"].get("ename", "")
            elif kind == "execute_reply":
                status = message["content"].get("status")
    finally:
        ws.close()
    _delete_kernel(base, opener, headers, kernel["id"])
    if status != "ok":
        raise RuntimeError(f"kernel_execute_status:{status}:{stdout.strip()[:300]}")
    return stdout.strip()


def leftovers() -> dict[str, list[str]]:
    def names(*args: str) -> list[str]:
        return [line for line in docker(*args).stdout.split() if line]
    return {
        "containers": [n for n in names("ps", "-a", "--format", "{{.Names}}") if n.startswith((CONTAINER_PREFIX, PROXY_PREFIX))],
        "volumes": [n for n in names("volume", "ls", "--format", "{{.Name}}") if n.startswith(VOLUME_PREFIX)],
        "networks": [n for n in names("network", "ls", "--format", "{{.Name}}") if n.startswith(INTERNAL_NETWORK_PREFIX)],
    }


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in PROBES:
        print(f"usage: workspace_runtime_e2e.py {{{','.join(PROBES)}}} EVIDENCE.json", file=sys.stderr)
        return 2
    slug, evidence_path = sys.argv[1], Path(sys.argv[2])
    config: dict = {}
    supervisor = GatewaySupervisor(api=None, key=None, machine_id="e2e", config=config, mining_guard=no_miner)
    image = supervisor._workspace_image(slug)
    proxy_image = supervisor._developer_image()
    evidence: dict = {"workspace": slug, "image": image, "proxyImage": proxy_image, "steps": []}
    runtime, session, stop_pending = None, "", False

    def step(name: str, **data: object) -> None:
        evidence["steps"].append({"step": name, "at": datetime.now(timezone.utc).isoformat(), **data})
        print(f"{slug}: {name} {json.dumps(data)[:300]}", flush=True)

    try:
        before = leftovers()
        if any(before.values()):
            raise RuntimeError(f"host_not_clean_before_start:{before}")
        # WORKSPACE_PREPARE: the agent refuses an image that is not the admitted one.
        assert_admitted_image(image, image_digest(image))
        try:
            assert_admitted_image(image, "sha256:" + "0" * 64)
            raise RuntimeError("admission_gate_accepted_another_digest")
        except RuntimeError as refused:
            if str(refused) != "workspace_image_not_admitted":
                raise
        step("admission_gate", admitted=image_digest(image), other_digest="refused")
        for reference in dict.fromkeys((image, proxy_image)):
            started = time.time()
            docker("pull", "--quiet", reference)
            repo_digests = json.loads(docker("image", "inspect", "--format", "{{json .RepoDigests}}", reference).stdout)
            if not any(d.endswith("@" + image_digest(reference)) for d in repo_digests):
                raise RuntimeError(f"pulled_digest_mismatch:{reference}:{repo_digests}")
            step("pulled", reference=reference, seconds=round(time.time() - started, 1))

        session = f"e2e{uuid.uuid4().hex}"
        started = time.time()
        runtime = supervisor._start_runtime(session, slug)
        stop_pending = True
        step("started_and_healthy", seconds=round(time.time() - started, 1), port=runtime.port,
             container=runtime.container_name, network=runtime.network_name)

        inspect = json.loads(docker("inspect", runtime.container_name).stdout)[0]
        host = inspect["HostConfig"]
        hardening = {
            "readOnlyRootfs": host["ReadonlyRootfs"], "capDrop": host["CapDrop"],
            "securityOpt": host["SecurityOpt"], "pidsLimit": host["PidsLimit"],
            "memoryBytes": host["Memory"], "nanoCpus": host["NanoCpus"],
            "networks": sorted(inspect["NetworkSettings"]["Networks"]),
            "publishedPorts": host.get("PortBindings") or {},
            "deviceRequests": host.get("DeviceRequests"),
        }
        internal = json.loads(docker("network", "inspect", runtime.network_name).stdout)[0]["Internal"]
        if not (hardening["readOnlyRootfs"] and hardening["capDrop"] == ["ALL"]
                and "no-new-privileges" in hardening["securityOpt"] and hardening["pidsLimit"] == 512
                and hardening["networks"] == [runtime.network_name] and internal
                and not hardening["publishedPorts"] and not hardening["deviceRequests"]):
            raise RuntimeError(f"workspace_container_not_hardened:{hardening}:internal={internal}")
        step("hardening_verified", internalNetwork=internal, **hardening)

        egress = docker("exec", runtime.container_name, "python3", "-c",
                        "import socket; socket.create_connection(('1.1.1.1', 443), timeout=5)", check=False)
        if egress.returncode == 0:
            raise RuntimeError("workspace_reached_the_internet_from_internal_network")
        step("no_direct_egress", exitCode=egress.returncode)

        code, expected = PROBES[slug]
        started = time.time()
        kernel_attempts: list[dict] = []
        evidence["kernelAttempts"] = kernel_attempts
        output = execute(runtime.port, code, slug, kernel_attempts)
        if output.splitlines()[-1:] != [expected]:
            raise RuntimeError(f"workload_output_unexpected:{output[:300]}")
        step("workload_executed_through_proxy", output=output, seconds=round(time.time() - started, 1))

        stop_pending = False
        if not supervisor._stop_runtime(session):
            raise RuntimeError("stop_reported_incomplete_cleanup")
        after = leftovers()
        if any(after.values()):
            raise RuntimeError(f"leftovers_after_stop:{after}")
        step("stopped_and_cleaned", leftovers=after)
        evidence["result"] = "passed"
        return 0
    except Exception as error:  # evidence is written for failures too
        evidence["result"] = "failed"
        evidence["error"] = str(error)[:1000]
        print(f"{slug}: FAILED {error}", file=sys.stderr, flush=True)
        if runtime is not None:
            try:
                logs = docker("logs", "--tail", "80", runtime.container_name, check=False, timeout=60)
                evidence["containerLogs"] = (logs.stdout + logs.stderr)[-8000:]
                print(evidence["containerLogs"], file=sys.stderr, flush=True)
                ps = docker("exec", runtime.container_name, "ps", "-eo", "pid,ppid,stat,etime,args",
                            check=False, timeout=30)
                evidence["containerProcesses"] = (ps.stdout + ps.stderr)[-4000:]
                print(evidence["containerProcesses"], file=sys.stderr, flush=True)
                if stop_pending:
                    evidence["stoppedAfterFailure"] = supervisor._stop_runtime(session)
            except Exception as cleanup_error:
                evidence["cleanupError"] = str(cleanup_error)[:500]
        return 1
    finally:
        evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
