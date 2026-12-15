FROM node:22-bookworm-slim AS code
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 \
 && rm -rf /var/lib/apt/lists/*
USER 65532:65532

FROM mcr.microsoft.com/playwright:v1.64.1-noble AS browser
RUN npm install --prefix /opt/agentos/dependencies --ignore-scripts --no-audit --no-fund playwright-core@1.64.1
COPY browser.mjs /opt/agentos/browser.mjs
USER 65532:65532
