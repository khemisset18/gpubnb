# syntax=docker/dockerfile:1.7
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS build
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends gcc libc6-dev
WORKDIR /src
COPY compute_batch.c .
RUN gcc -std=c11 -O2 -Wall -Wextra -Werror -fPIE -pie -Wl,-z,relro,-z,now,-z,noexecstack \
    -o /compute-batch compute_batch.c -ldl -lm

# No NVIDIA software in this image: the host's own driver is injected by the container runtime.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility
COPY --from=build --chown=65532:65532 /compute-batch /usr/local/bin/compute-batch
USER 65532:65532
WORKDIR /tmp
# Keep a hard in-container bound if the controlling agent is interrupted.
ENTRYPOINT ["/usr/bin/timeout", "--signal=KILL", "30s", "/usr/local/bin/compute-batch"]
