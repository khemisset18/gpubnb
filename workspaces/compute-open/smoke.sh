#!/bin/sh
# Smoke test of the open compute Workspace. Without a GPU it runs on the CPU paths
# (PoCL, Rusticl on llvmpipe, Vulkan on lavapipe); with a GPU passed through it
# also exercises the hardware drivers. Exit status 0 only when every step passed.
# PoCL compiles kernels to shared objects in $HOME/.cache and loads them: a tmpfs
# /tmp must allow exec (docker run --tmpfs /tmp:exec).
set -eu
echo "== OpenCL platforms"
clinfo -l
echo "== OpenCL vector add on PoCL (CPU)"
OCL_ICD_VENDORS=/etc/OpenCL/vendors/pocl.icd /opt/gpubnb/opencl-probe cpu
echo "== OpenCL vector add on Mesa Rusticl"
OCL_ICD_VENDORS=/etc/OpenCL/vendors/rusticl.icd /opt/gpubnb/opencl-probe auto
echo "== Vulkan devices"
vulkaninfo --summary 2>/dev/null | grep -E 'deviceName|driverName|apiVersion'
echo "== IREE on CPU and Vulkan"
python3 /opt/gpubnb/iree_smoke.py local-task vulkan
echo "compute_open_smoke=ok"
