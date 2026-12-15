#!/usr/bin/env python3
"""OpenCL measurements of the GPUbnb bench (python3-pyopencl from Debian main).

Commands (each prints `key=value` lines, then one `json=` line):
  run [--device-type gpu|cpu|all]   correctness and performance on every matching device
  residue-write MIB                 fills an uninitialised buffer with a marker, then exits
  residue-read MIB                  allocates the same size and counts the marker words found

The platform is chosen by the environment (OCL_ICD_VENDORS, RUSTICL_ENABLE), so the
caller decides between Rusticl on nouveau, Rusticl on Zink/NVK, or PoCL. No CUDA.
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np
import pyopencl as cl

MARKER = np.uint32(0x6B7C8D9E)

VADD = """
__kernel void vadd(__global const float *a, __global const float *b, __global float *c) {
  size_t i = get_global_id(0);
  c[i] = a[i] + b[i];
}
"""

COPY = """
__kernel void copy4(__global const float4 *src, __global float4 *dst) {
  size_t i = get_global_id(0);
  dst[i] = src[i];
}
"""

# 16x16 tiled SGEMM: portable, not tuned. Gives a lower bound of the compute rate.
SGEMM = """
#define T 16
__kernel void sgemm(const int n, __global const float *A, __global const float *B, __global float *C) {
  const int r = get_local_id(0), c = get_local_id(1);
  const int row = get_group_id(0) * T + r, col = get_group_id(1) * T + c;
  __local float As[T][T];
  __local float Bs[T][T];
  float acc = 0.0f;
  for (int t = 0; t < n / T; t++) {
    As[r][c] = A[row * n + t * T + c];
    Bs[r][c] = B[(t * T + r) * n + col];
    barrier(CLK_LOCAL_MEM_FENCE);
    for (int k = 0; k < T; k++) acc = fma(As[r][k], Bs[k][c], acc);
    barrier(CLK_LOCAL_MEM_FENCE);
  }
  C[row * n + col] = acc;
}
"""

FILL = """
__kernel void fill(__global uint *dst, const uint marker) { dst[get_global_id(0)] = marker; }
"""

COUNT = """
__kernel void count(__global const uint *src, const uint marker, volatile __global uint *hits) {
  if (src[get_global_id(0)] == marker) atomic_inc(hits);
}
"""


def devices(kind: str):
    wanted = {"gpu": cl.device_type.GPU, "cpu": cl.device_type.CPU}.get(kind)
    for platform in cl.get_platforms():
        for device in platform.get_devices():
            if wanted is None or device.type & wanted:
                yield platform, device


def timed(queue, fn, runs: int) -> float:
    fn().wait()
    start = time.perf_counter()
    for _ in range(runs):
        event = fn()
    event.wait()
    queue.finish()
    return (time.perf_counter() - start) / runs


def measure(platform, device) -> dict:
    ctx = cl.Context([device])
    queue = cl.CommandQueue(ctx)
    mf = cl.mem_flags
    out: dict = {
        "platform": platform.name.strip(),
        "device": device.name.strip(),
        "driverVersion": device.driver_version.strip(),
        "version": device.version.strip(),
        "globalMemMiB": device.global_mem_size // (1024 * 1024),
        "maxAllocMiB": device.max_mem_alloc_size // (1024 * 1024),
        "computeUnits": device.max_compute_units,
        "clockMHz": device.max_clock_frequency,
    }

    n = 1 << 24
    a = np.random.default_rng(1).random(n, dtype=np.float32)
    b = np.random.default_rng(2).random(n, dtype=np.float32)
    da = cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=a)
    db = cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=b)
    dc = cl.Buffer(ctx, mf.WRITE_ONLY, a.nbytes)
    vadd = cl.Program(ctx, VADD).build().vadd
    vadd(queue, (n,), None, da, db, dc).wait()
    c = np.empty_like(a)
    cl.enqueue_copy(queue, c, dc).wait()
    out["vaddElements"] = n
    out["vaddOk"] = bool(np.array_equal(c, a + b))

    copy4 = cl.Program(ctx, COPY).build().copy4
    seconds = timed(queue, lambda: copy4(queue, (n // 4,), None, da, dc), 20)
    out["copyGBps"] = round(2 * a.nbytes / seconds / 1e9, 2)

    size = 1024
    A = np.random.default_rng(3).random((size, size), dtype=np.float32)
    B = np.random.default_rng(4).random((size, size), dtype=np.float32)
    dA = cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=A)
    dB = cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=B)
    dC = cl.Buffer(ctx, mf.WRITE_ONLY, A.nbytes)
    sgemm = cl.Program(ctx, SGEMM).build().sgemm
    run = lambda: sgemm(queue, (size, size), (16, 16), np.int32(size), dA, dB, dC)
    seconds = timed(queue, run, 5)
    C = np.empty_like(A)
    cl.enqueue_copy(queue, C, dC).wait()
    rows = np.arange(0, size, 61)
    want = A[rows] @ B
    out["sgemmOk"] = bool(np.allclose(C[rows], want, rtol=1e-3, atol=1e-2))
    out["sgemmN"] = size
    out["sgemmGflops"] = round(2 * size**3 / seconds / 1e9, 2)
    return out


def residue(mode: str, mib: int) -> dict:
    platform, device = next(devices("gpu"), (None, None))
    if device is None:
        return {"residue": "no-gpu-device"}
    ctx = cl.Context([device])
    queue = cl.CommandQueue(ctx)
    words = mib * 1024 * 1024 // 4
    buf = cl.Buffer(ctx, cl.mem_flags.READ_WRITE, words * 4)
    if mode == "write":
        cl.Program(ctx, FILL).build().fill(queue, (words,), None, buf, MARKER).wait()
        queue.finish()
        return {"residueWritten": words, "device": device.name.strip()}
    hits = np.zeros(1, dtype=np.uint32)
    dh = cl.Buffer(ctx, cl.mem_flags.READ_WRITE | cl.mem_flags.COPY_HOST_PTR, hostbuf=hits)
    cl.Program(ctx, COUNT).build().count(queue, (words,), None, buf, MARKER, dh).wait()
    cl.enqueue_copy(queue, hits, dh).wait()
    return {"residueWords": words, "residueHits": int(hits[0]), "device": device.name.strip()}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "run":
        kind = argv[2] if len(argv) > 2 and argv[1] == "--device-type" else "gpu"
        results = []
        for platform, device in devices(kind):
            try:
                results.append(measure(platform, device))
            except Exception as error:  # one failing device must not hide the others
                results.append({"platform": platform.name.strip(), "device": device.name.strip(), "error": f"{type(error).__name__}: {error}"})
        for item in results:
            for key, value in item.items():
                print(f"{key}={value}")
        print("json=" + json.dumps(results))
        ok = bool(results) and all(r.get("vaddOk") and r.get("sgemmOk") for r in results)
        return 0 if ok else 1
    if argv[0] in ("residue-write", "residue-read") and len(argv) == 2:
        result = residue(argv[0].split("-")[1], int(argv[1]))
        print("json=" + json.dumps(result))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
