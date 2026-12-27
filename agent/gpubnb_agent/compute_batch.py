"""Isolated Compute workload and bounded process controls."""
from __future__ import annotations

import json
import re
import subprocess
import time
import uuid
from typing import Any, Callable

from .compute_rental_lifecycle import compute_session_label
from .runner import _pull_image, cleanup_workspace

_IMAGE = re.compile(r"ghcr\.io/(?:khemisset18|gpubnb)/compute-batch@sha256:([a-f0-9]{64})")
_GPU = re.compile(r"GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_OPERATION = "vector-add-i32"
MAX_ELEMENTS = 4096
MAX_ABS_VALUE = 1_000_000
MAX_JOB_SECONDS = 30


def validate_vector_add(payload: object) -> tuple[list[int], list[int]]:
    if not isinstance(payload, dict) or set(payload) != {"operation", "a", "b"} or payload["operation"] != _OPERATION:
        raise ValueError("compute_batch_invalid_operation")
    a, b = payload["a"], payload["b"]
    if not isinstance(a, list) or not isinstance(b, list) or len(a) != len(b) or not 1 <= len(a) <= MAX_ELEMENTS:
        raise ValueError("compute_batch_invalid_vector_length")
    if any(type(n) is not int or abs(n) > MAX_ABS_VALUE for x in (a, b) for n in x):
        raise ValueError("compute_batch_invalid_value")
    return list(a), list(b)


def _run_controlled(cmd: list[str], encoded: str, checkpoint: Callable[[], None]) -> subprocess.CompletedProcess[str]:
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, shell=False) as process:
        deadline = time.monotonic() + MAX_JOB_SECONDS
        next_input = encoded
        try:
            while True:
                checkpoint()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(cmd, MAX_JOB_SECONDS)
                try:
                    stdout, stderr = process.communicate(input=next_input, timeout=min(remaining, 0.5))
                    checkpoint()
                    return subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)
                except subprocess.TimeoutExpired:
                    # communicate retains the input after a timeout; resending
                    # would duplicate it or trigger "Cannot send input".
                    next_input = None
        finally:
            if process.poll() is None:
                process.kill()


def validate_compute_image_binding(image: str, admitted_image_digest: str) -> None:
    match = _IMAGE.fullmatch(image)
    if not match or admitted_image_digest != "sha256:" + match[1]:
        raise ValueError("compute_batch_image_not_admitted")


def run_compute_batch(
    payload: object, *, image: str, admitted_image_digest: str, leased_gpu_uuid: str,
    before_run: Callable[[], None] | None = None,
    checkpoint: Callable[[], None] | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Run one approved operation; caller owns admission, lease and deadlines."""
    a, b = validate_vector_add(payload)
    validate_compute_image_binding(image, admitted_image_digest)
    if not _GPU.fullmatch(leased_gpu_uuid):
        raise ValueError("compute_batch_invalid_gpu")
    labels = ["--label", compute_session_label(session_id)] if session_id is not None else []
    name = "gpubnb-compute-" + uuid.uuid4().hex
    _pull_image(image, 120)
    if before_run is not None:
        before_run()
    if checkpoint is not None:
        checkpoint()
    cmd = ["docker", "run", "--rm", "-i", "--name", name, *labels,
           "--network=none", "--read-only", "--cap-drop=ALL",
           "--security-opt=no-new-privileges", "--pids-limit=64", "--memory=512m",
           "--cpus=1", "--user=65532:65532", "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
           f"--gpus=device={leased_gpu_uuid}", "--env=NVIDIA_DRIVER_CAPABILITIES=compute,utility",
           image, _OPERATION]
    encoded = " ".join(str(n) for n in [len(a), *a, *b]) + "\n"
    try:
        try:
            result = (_run_controlled(cmd, encoded, checkpoint) if checkpoint is not None
                      else subprocess.run(cmd, input=encoded, capture_output=True, text=True,
                                          shell=False, timeout=MAX_JOB_SECONDS, check=False))
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("compute_batch_execution_failed") from exc
    finally:
        if not cleanup_workspace(name)["cleaned"]:
            # The eventual agent integration must quarantine on this outcome.
            raise RuntimeError("compute_batch_cleanup_unverified") from None
    if result.returncode or len(result.stdout) > 65536:
        raise RuntimeError("compute_batch_execution_failed")
    try:
        value = json.loads(result.stdout)
    except ValueError as exc:
        raise RuntimeError("compute_batch_invalid_result") from exc
    if (
        not isinstance(value, dict) or set(value) != {"schemaVersion", "operation", "elements", "gpuMemoryBytes", "values"}
        or type(value["schemaVersion"]) is not int or value["schemaVersion"] != 1
        or value["operation"] != _OPERATION
        or type(value["elements"]) is not int or value["elements"] != len(a)
        or type(value["gpuMemoryBytes"]) is not int or value["gpuMemoryBytes"] != 12 * len(a)
        or not isinstance(value["values"], list) or any(type(n) is not int for n in value["values"])
        or value["values"] != [x + y for x, y in zip(a, b)]
    ):
        raise RuntimeError("compute_batch_invalid_result")
    return {**value, "containerCleaned": True}
