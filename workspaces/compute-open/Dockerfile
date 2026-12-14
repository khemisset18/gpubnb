# GPUbnb open compute Workspace (Zero Royalty candidate, replaces the CUDA image).
#
# Debian main only: Mesa (Rusticl OpenCL, RADV/ANV/NVK/lavapipe Vulkan), PoCL, the
# Khronos loaders, clinfo, vulkan-tools, NumPy; IREE compiler and ml-dtypes from PyPI,
# pinned by hash; IREE runtime built from source without CUDA, HIP or Tracy. No CUDA,
# ROCm, NVIDIA or non-free package. Build context: the repository root (the OpenCL
# probe lives in services/compute).
#
# Not published: publication is a production decision of the owner. The licence
# inventory of this image is produced by .github/workflows/workspace-licence-inventory.yml.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS probe
RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ ocl-icd-opencl-dev opencl-clhpp-headers \
 && rm -rf /var/lib/apt/lists/*
COPY services/compute/opencl-probe.cpp /src/opencl-probe.cpp
RUN c++ -std=c++17 -O2 -Wall -Wextra -Wpedantic -Werror /src/opencl-probe.cpp -lOpenCL -o /opencl-probe

# IREE runtime built from the v3.14.0 source with only the local-sync, local-task and
# vulkan HAL drivers. The published iree-base-runtime wheel also carries CUDA and HIP
# drivers compiled against NVIDIA cuda.h; this build contains neither, and no Tracy
# variant. Sources are pinned by commit (tag v3.14.0, submodules, FetchContent tags).
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS iree-runtime
ARG IREE_COMMIT=5332c68297a68fafd596277d7686f91009ebf1cb
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates cmake g++ git ninja-build \
    python3-dev python3-numpy python3-packaging python3-setuptools python3-venv python3-wheel \
 && rm -rf /var/lib/apt/lists/*
COPY workspaces/compute-open/requirements-iree.txt /tmp/requirements-iree.txt
RUN git init -q /src/iree \
 && git -C /src/iree remote add origin https://github.com/iree-org/iree.git \
 && git -C /src/iree fetch -q --depth 1 origin "$IREE_COMMIT" \
 && git -C /src/iree checkout -q FETCH_HEAD \
 && git -C /src/iree submodule update -q --init --depth 1 $(cat /src/iree/build_tools/scripts/git/runtime_submodules.txt) \
 && python3 -m venv --system-site-packages /build \
 && grep -A1 '^ml-dtypes' /tmp/requirements-iree.txt > /tmp/ml-dtypes.txt \
 && /build/bin/pip install --no-cache-dir --require-hashes --no-deps -r /tmp/ml-dtypes.txt
RUN cd /src/iree \
 && IREE_HAL_DRIVER_CUDA=OFF IREE_HAL_DRIVER_HIP=OFF IREE_RUNTIME_BUILD_TRACY=OFF \
    /build/bin/pip wheel --no-build-isolation --no-deps -w /wheels ./runtime \
 && /build/bin/python -c "import zipfile,glob,sys; names=zipfile.ZipFile(glob.glob('/wheels/*.whl')[0]).namelist(); bad=[n for n in names if 'cuda' in n.lower() or '/hip' in n.lower() or '_runtime_libs_tracy' in n]; sys.exit('unexpected files: '+str(bad) if bad else 0)"

FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
    ca-certificates clinfo libvulkan1 mesa-opencl-icd mesa-vulkan-drivers ocl-icd-libopencl1 pocl-opencl-icd \
    python3 python3-numpy python3-sympy python3-venv vulkan-tools \
 && rm -rf /var/lib/apt/lists/* \
 && install -d -m 755 /opt/gpubnb
COPY workspaces/compute-open/requirements-iree.txt /opt/gpubnb/requirements-iree.txt
COPY --from=iree-runtime /wheels/ /tmp/wheels/
RUN python3 -m venv --system-site-packages /opt/gpubnb/venv \
 && /opt/gpubnb/venv/bin/pip install --no-cache-dir --require-hashes --no-deps -r /opt/gpubnb/requirements-iree.txt \
 && /opt/gpubnb/venv/bin/pip install --no-cache-dir --no-deps /tmp/wheels/*.whl \
 && rm -rf /tmp/wheels \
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
