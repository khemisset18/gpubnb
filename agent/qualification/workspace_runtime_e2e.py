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


def execute(port: int, code: str, slug: str) -> str:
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
    request = urllib.request.Request(f"{base}/api/kernels", data=b"{}", headers=headers, method="POST")
    kernel = json.loads(opener.open(request, timeout=60).read())
    cookie = "; ".join(f"{c.name}={c.value}" for c in jar)
    ws = websocket.create_connection(
        f"ws://127.0.0.1:{port}/api/kernels/{kernel['id']}/channels",
        timeout=180, header=[f"Cookie: {cookie}"] if cookie else None,
    )
    msg_id = uuid.uuid4().hex
    ws.send(json.dumps({
        "header": {"msg_id": msg_id, "username": "gpubnb-e2e", "session": uuid.uuid4().hex,
                   "msg_type": "execute_request", "version": "5.3",
                   "date": datetime.now(timezone.utc).isoformat()},
        "parent_header": {}, "metadata": {}, "channel": "shell", "buffers": [],
        "content": {"code": code, "silent": False, "store_history": False,
                    "user_expressions": {}, "allow_stdin": False, "stop_on_error": True},
    }))
    stdout, status, states = "", None, []
    deadline = time.time() + KERNEL_EXECUTE_TIMEOUT_SECONDS
    while status is None:
        # ws.recv() answers the server's pings itself and would wait forever on a
        # silent kernel: read frame by frame so the deadline is always checked.
        remaining = deadline - time.time()
        if remaining <= 0:
            raise RuntimeError(f"kernel_execute_timeout:states={states[-10:]}")
        ws.settimeout(remaining)
        try:
            opcode, frame = ws.recv_data_frame(True)
        except websocket.WebSocketTimeoutException:
            raise RuntimeError(f"kernel_execute_timeout:states={states[-10:]}") from None
        if opcode == websocket.ABNF.OPCODE_CLOSE:
            raise RuntimeError("kernel_channel_closed")
        if opcode != websocket.ABNF.OPCODE_TEXT:
            continue
        message = json.loads(frame.data)
        if message.get("parent_header", {}).get("msg_id") != msg_id:
            if message.get("msg_type") == "status":
                state = message["content"].get("execution_state")
                states.append(state)
                if state in {"dead", "restarting"}:
                    raise RuntimeError(f"kernel_{state}")
            continue
        kind = message.get("msg_type")
        if kind == "stream" and message["content"].get("name") == "stdout":
            stdout += message["content"]["text"]
        elif kind == "error":
            stdout += "ERROR " + message["content"].get("ename", "")
        elif kind == "execute_reply":
            status = message["content"].get("status")
    ws.close()
    delete = urllib.request.Request(f"{base}/api/kernels/{kernel['id']}", headers=headers, method="DELETE")
    opener.open(delete, timeout=30).read()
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
        output = execute(runtime.port, code, slug)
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
                if stop_pending:
                    evidence["stoppedAfterFailure"] = supervisor._stop_runtime(session)
            except Exception as cleanup_error:
                evidence["cleanupError"] = str(cleanup_error)[:500]
        return 1
    finally:
        evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
