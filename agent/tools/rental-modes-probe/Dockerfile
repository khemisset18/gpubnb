# Probe image of the container-cpu rental mode: OpenCL on CPU with PoCL (MIT).
# Debian main, same pinned base as the registry; the rental image itself is
# workspaces/compute-open, which ships the same PoCL.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
RUN apt-get update \
 && apt-get install -y --no-install-recommends pocl-opencl-icd python3-pyopencl python3-numpy \
 && rm -rf /var/lib/apt/lists/*
