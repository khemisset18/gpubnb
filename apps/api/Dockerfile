FROM node:22.14.0-bookworm-slim AS deps
WORKDIR /app/api

RUN apt-get update \
    && apt-get install -y --no-install-recommends openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install --global npm@10.9.2 \
    && npm config set fetch-retries 5 \
    && npm config set fetch-retry-mintimeout 20000 \
    && npm config set fetch-retry-maxtimeout 120000

COPY apps/api/package.json apps/api/package-lock.json ./
RUN npm ci --include=dev --no-audit --no-fund --foreground-scripts

FROM deps AS build
COPY apps/api/prisma ./prisma
COPY apps/api/tsconfig.json ./
COPY apps/api/src ./src
# Ship only runtime dependencies: the TypeScript toolchain, tsx and the esbuild
# native binary stay in the build stage. prisma is a runtime dependency because the
# container applies migrations on start.
# The native Prisma engines downloaded by @prisma/engines at install time must be the
# artefacts pinned in the License Guard (prisma-engines c2990dca, reviewed crates).
COPY scripts/prisma-engines-verify.mjs /opt/license-guard/scripts/
COPY config/license-guard/components/prisma-engines-c2990dca-downloads.json /opt/license-guard/config/license-guard/components/
RUN npm run build \
    && npm prune --omit=dev --no-audit --no-fund \
    && test -x node_modules/.bin/prisma \
    && test ! -e node_modules/esbuild \
    && test ! -e node_modules/tsx \
    && node /opt/license-guard/scripts/prisma-engines-verify.mjs installed node_modules

FROM node:22.14.0-bookworm-slim AS runtime
ENV NODE_ENV=production
WORKDIR /app/api

RUN apt-get update \
    && apt-get install -y --no-install-recommends openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -r app \
    && useradd -r -g app app

COPY --from=build /app/api/package.json /app/api/package-lock.json ./
COPY --from=build /app/api/node_modules ./node_modules
COPY --from=build /app/api/dist ./dist
COPY --from=build /app/api/prisma ./prisma
COPY apps/api/admission ./admission
COPY apps/api/THIRD-PARTY-NOTICES.txt apps/api/THIRD-PARTY-NOTICES.rust.txt ./
COPY apps/web /app/web
# Shared order book of the exchange: signature checks and rules only, no key and no coin.
COPY asset-exchange/app/board.mjs asset-exchange/app/closed.mjs asset-exchange/app/messages.mjs /asset-exchange/app/
COPY asset-exchange/core/src /asset-exchange/core/src

RUN mkdir -p /app/api/data/artifacts \
    && chown -R app:app /app/api/data

USER app
EXPOSE 10000

CMD ["sh", "-c", "node dist/wait-for-database.js ./node_modules/.bin/prisma migrate deploy && node dist/server.js"]
