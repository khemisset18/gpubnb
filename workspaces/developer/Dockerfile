FROM node:24.15.0-bookworm-slim@sha256:4e6b70dd6cbfc88c8157ba19aa3d9f9cce6ba4703576d55459e45efcbc9c5f5d AS node-runtime

FROM codercom/code-server:4.130.0-ubuntu@sha256:d39c88f837f78465b4cf99f54b76eadf52440dc9ffb589e2ddc5d2fd9d0592d2 AS build

USER root
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node-runtime /usr/local/lib/node_modules /usr/local/lib/node_modules
COPY patch-modules.js /tmp/patch-modules.js
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates cargo curl default-jdk-headless g++ gcc git golang-go make \
    postgresql-client python3 python3-pip redis-tools rustc sqlite3 unzip \
 && ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && npm cache clean --force \
 && npm install --prefix /tmp/fixes --omit=dev --no-save --ignore-scripts --install-strategy=nested \
    basic-ftp@6.2.8 body-parser@2.4.0 brace-expansion@5.1.6 compression@1.8.2 cross-spawn@7.1.2 \
    follow-redirects@1.16.3 http-cache-semantics@4.3.0 ip-address@10.3.1 js-yaml@4.3.3 \
    pacote@21.5.3 picomatch@4.0.4 proxy-addr@2.0.8 shell-quote@1.12.0 sigstore@4.1.1 \
    tar@8.2.3 undici@7.30.5 ws@8.23.4 \
 && node /tmp/patch-modules.js /tmp/fixes \
 && npm --version \
 && rm -rf /tmp/fixes /tmp/patch-modules.js \
 && rm -rf /var/lib/apt/lists/* /root/.cache /usr/local/bin/fixuid \
 && install -d -o coder -g coder -m 700 /workspace /workspace/imports /workspace/output

COPY --chmod=555 loopback-proxy.js /usr/local/lib/gpubnb/loopback-proxy.js
COPY --chmod=755 healthcheck.sh /usr/local/bin/gpubnb-developer-healthcheck
COPY --chown=coder:coder welcome.md /workspace/WELCOME.md

# code-server bundles GitHub Copilot, which is proprietary. The editor works without it;
# every remaining Node module and extension must carry a free licence.
COPY licence-check.js /usr/local/share/gpubnb/licence-check.js
RUN cd /usr/lib/code-server/lib/vscode \
 && rm -rf extensions/copilot node_modules/@github/copilot* node_modules/@vscode/copilot-api \
 && node /usr/local/share/gpubnb/licence-check.js

# One flat layer: removed files must not stay in a lower layer that would still be
# published and downloaded.
FROM scratch
COPY --from=build / /
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=en_US.UTF-8 ENTRYPOINTD=/entrypoint.d USER=coder

USER coder
WORKDIR /workspace
ENV HOME=/home/coder
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 CMD ["/usr/local/bin/gpubnb-developer-healthcheck"]
ENTRYPOINT ["code-server"]
CMD ["--bind-addr", "0.0.0.0:3000", "--auth", "password", "/workspace"]
