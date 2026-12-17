#!/usr/bin/env python3
"""IREE matmul measurement on one IREE driver (vulkan or local-task), no CUDA.

Compiles a 1024x1024 float32 matmul, checks sampled rows against NumPy, then times
10 runs. Prints `iree_matmul_<driver>=ok gflops=<x>`, then one `json=` line.
Reuses the staging-copy helpers of workspaces/compute-open/iree_smoke.py, copied
next to this file in the bench image.

Usage: python3 iree_bench.py vulkan|local-task
"""
import json
import sys
import time

import numpy as np
import iree.compiler as compiler
import iree.runtime as runtime

from iree_smoke import aligned, to_host

N = 1024
MLIR = f"""
func.func @mm(%a: tensor<{N}x{N}xf32>, %b: tensor<{N}x{N}xf32>) -> tensor<{N}x{N}xf32> {{
  %zero = arith.constant 0.0 : f32
  %init = tensor.empty() : tensor<{N}x{N}xf32>
  %acc = linalg.fill ins(%zero : f32) outs(%init : tensor<{N}x{N}xf32>) -> tensor<{N}x{N}xf32>
  %r = linalg.matmul ins(%a, %b : tensor<{N}x{N}xf32>, tensor<{N}x{N}xf32>) outs(%acc : tensor<{N}x{N}xf32>) -> tensor<{N}x{N}xf32>
  return %r : tensor<{N}x{N}xf32>
}}
"""
TARGETS = {"local-task": "llvm-cpu", "vulkan": "vulkan-spirv"}


def main(driver: str) -> int:
    if driver not in TARGETS:
        print(__doc__)
        return 2
    flags = ["--iree-llvmcpu-target-cpu=generic"] if driver == "local-task" else []
    vmfb = compiler.compile_str(MLIR, target_backends=[TARGETS[driver]], extra_args=flags)
    config = runtime.Config(driver)
    ctx = runtime.SystemContext(config=config)
    ctx.add_vm_module(runtime.VmModule.copy_buffer(ctx.instance, vmfb))
    a = np.random.default_rng(5).random((N, N), dtype=np.float32)
    b = np.random.default_rng(6).random((N, N), dtype=np.float32)
    da, db = aligned(a), aligned(b)
    fn = ctx.modules.module["mm"]
    result = fn(da, db)
    got = to_host(config.device, result) if driver == "vulkan" else np.asarray(result)
    rows = np.arange(0, N, 61)
    ok = bool(np.allclose(got.reshape(N, N)[rows], a[rows] @ b, rtol=1e-3, atol=1e-2))
    runs = 10
    start = time.perf_counter()
    for _ in range(runs):
        result = fn(da, db)
    # Reading back waits for the last dispatch.
    to_host(config.device, result) if driver == "vulkan" else np.asarray(result)
    seconds = (time.perf_counter() - start) / runs
    gflops = round(2 * N**3 / seconds / 1e9, 2)
    out = {"driver": driver, "device": str(config.device), "n": N, "ok": ok, "gflops": gflops}
    print(f"iree_matmul_{driver}={'ok' if ok else 'mismatch'} gflops={gflops}")
    print("json=" + json.dumps(out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "vulkan"))
