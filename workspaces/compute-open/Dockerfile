# GPUbnb open compute Workspace (Zero Royalty candidate, replaces the CUDA image).
#
# Debian main only: Mesa (Rusticl OpenCL, RADV/ANV/NVK/lavapipe Vulkan), PoCL, the
# Khronos loaders, clinfo, vulkan-tools, NumPy; IREE from PyPI, pinned
# by hash. No CUDA, ROCm, NVIDIA or non-free package. Build context: the repository
# root (the OpenCL probe lives in services/compute).
#
# Not published: publication is a production decision of the owner. The licence
# inventory of this image is produced by .github/workflows/workspace-licence-inventory.yml.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS probe
RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ ocl-icd-opencl-dev opencl-clhpp-headers \
 && rm -rf /var/lib/apt/lists/*
COPY services/compute/opencl-probe.cpp /src/opencl-probe.cpp
RUN c++ -std=c++17 -O2 -Wall -Wextra -Wpedantic -Werror /src/opencl-probe.cpp -lOpenCL -o /opencl-probe

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
    ca-certificates clinfo libvulkan1 mesa-opencl-icd mesa-vulkan-drivers ocl-icd-libopencl1 pocl-opencl-icd \
    python3 python3-numpy python3-sympy python3-venv vulkan-tools \
 && rm -rf /var/lib/apt/lists/* \
 && install -d -m 755 /opt/gpubnb
COPY workspaces/compute-open/requirements-iree.txt /opt/gpubnb/requirements-iree.txt
RUN python3 -m venv --system-site-packages /opt/gpubnb/venv \
 && /opt/gpubnb/venv/bin/pip install --no-cache-dir --require-hashes --no-deps -r /opt/gpubnb/requirements-iree.txt \
 && /opt/gpubnb/venv/bin/pip uninstall -y pip
COPY --from=probe /opencl-probe /opt/gpubnb/opencl-probe
COPY workspaces/compute-open/iree_smoke.py workspaces/compute-open/smoke.sh /opt/gpubnb/
COPY workspaces/compute-open/THIRD-PARTY-NOTICES.txt /usr/share/doc/gpubnb/compute-open/THIRD-PARTY-NOTICES.txt
RUN chmod 555 /opt/gpubnb/opencl-probe /opt/gpubnb/smoke.sh
ENV PATH=/opt/gpubnb/venv/bin:$PATH \
    HOME=/tmp \
    RUSTICL_ENABLE=radeonsi,iris,llvmpipe
USER 65532:65532
WORKDIR /tmp
ENTRYPOINT ["/bin/sh", "/opt/gpubnb/smoke.sh"]
