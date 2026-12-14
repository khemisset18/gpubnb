"""IREE smoke test of the open compute Workspace.

Compiles one MLIR function (y = a * b + a over 4096 float32 values) for the CPU
(llvm-cpu) and for Vulkan (vulkan-spirv), runs each on its IREE driver and checks
every element against NumPy. Prints one `iree_<driver>=ok elements=<n>` line per
driver that ran. No CUDA or HIP back end is used.

Usage: python3 iree_smoke.py [local-task] [vulkan]
"""
import sys

import numpy as np
import iree.compiler as compiler
import iree.runtime as runtime

N = 4096
MLIR = f"""
func.func @fma(%a: tensor<{N}xf32>, %b: tensor<{N}xf32>) -> tensor<{N}xf32> {{
  %p = arith.mulf %a, %b : tensor<{N}xf32>
  %s = arith.addf %p, %a : tensor<{N}xf32>
  return %s : tensor<{N}xf32>
}}
"""
TARGETS = {"local-task": "llvm-cpu", "vulkan": "vulkan-spirv"}


def aligned(values: np.ndarray, alignment: int = 4096) -> np.ndarray:
    """Copy into page-aligned memory: Vulkan imports host buffers only at its
    minImportedHostPointerAlignment (4096 on llvmpipe)."""
    raw = np.empty(values.nbytes + alignment, dtype=np.uint8)
    offset = (-raw.ctypes.data) % alignment
    out = raw[offset:offset + values.nbytes].view(values.dtype).reshape(values.shape)
    out[...] = values
    return out


def to_host(device, array) -> np.ndarray:
    """Read a Vulkan result back through a staging buffer.

    iree-base-runtime 3.14 imports an unaligned NumPy buffer when the driver
    advertises host-pointer import (llvmpipe does), which Vulkan rejects; the
    staging copy below is the runtime's own fallback path, taken explicitly."""
    view = array._buffer_view
    source = view.get_buffer()
    usage = int(runtime.BufferUsage.TRANSFER_TARGET | runtime.BufferUsage.MAPPING_SCOPED)
    staging = device.allocator.allocate_buffer(
        memory_type=int(runtime.MemoryType.HOST_LOCAL | runtime.MemoryType.DEVICE_VISIBLE),
        allowed_usage=usage,
        allocation_size=source.byte_length(),
    )
    semaphore = device.create_semaphore(0)
    device.queue_copy(
        source,
        staging,
        wait_semaphores=runtime.HalFence.create_at(semaphore, 0),
        signal_semaphores=runtime.HalFence.create_at(semaphore, 1),
    )
    runtime.HalFence.create_at(semaphore, 1).wait()
    return np.array(staging.map().asarray(view.shape, np.dtype(np.float32)))


def run(driver: str) -> None:
    flags = ["--iree-llvmcpu-target-cpu=generic"] if driver == "local-task" else []
    vmfb = compiler.compile_str(MLIR, target_backends=[TARGETS[driver]], extra_args=flags)
    config = runtime.Config(driver)
    device = config.device
    if driver == "vulkan":
        print(f"vulkan_device={device}")
    ctx = runtime.SystemContext(config=config)
    ctx.add_vm_module(runtime.VmModule.copy_buffer(ctx.instance, vmfb))
    a = np.arange(N, dtype=np.float32) / 7.0
    b = np.flip(np.arange(N, dtype=np.float32)) / 13.0
    result = ctx.modules.module["fma"](aligned(a), aligned(b))
    got = to_host(config.device, result) if driver == "vulkan" else np.asarray(result)
    want = a * b + a
    if got.shape != want.shape or not np.allclose(got, want, rtol=1e-6, atol=1e-6):
        raise SystemExit(f"iree_{driver}: result mismatch")
    print(f"iree_{driver}=ok elements={N}")


if __name__ == "__main__":
    drivers = sys.argv[1:] or ["local-task", "vulkan"]
    available = runtime.query_available_drivers()
    for name in drivers:
        if name not in TARGETS:
            raise SystemExit(f"unsupported driver {name}; only {sorted(TARGETS)} are part of the open profile")
        if name not in available:
            raise SystemExit(f"IREE driver {name} not available: {available}")
        run(name)
