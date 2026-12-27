#!/usr/bin/env bash
# The exchange inside the Windows Host installer: same package as the folder to download, Node included.
#   tools/stage-host.sh            writes apps/host-desktop/src-tauri/exchange (Linux, WSL or CI)
set -euo pipefail
NODE=node-v24.22.3-linux-x64
SHA=4f2b175a6d53a5c617a80dba2676238a0688cef28c6da4eba35c7d844e66fcfb # nodejs.org/dist/v24.22.3/SHASUMS256.txt
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
OUT=$ROOT/apps/host-desktop/src-tauri/exchange
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
curl -fsSL --retry 3 -o "$WORK/node.tar.xz" "https://nodejs.org/dist/v24.22.3/$NODE.tar.xz"
echo "$SHA  $WORK/node.tar.xz" | sha256sum --check --quiet
tar xJf "$WORK/node.tar.xz" -C "$WORK" "$NODE/bin/node" "$NODE/LICENSE"
python3 "$ROOT/asset-exchange/tools/package.py" "$WORK/$NODE" "$WORK/exchange.zip"
python3 -m zipfile -e "$WORK/exchange.zip" "$WORK/out"
rm -rf "$OUT"; mv "$WORK/out/GPUbnb-Echange" "$OUT"
for f in PC1.cmd PC2.cmd programme/node programme/node-LICENSE programme/asset-exchange/app/run.sh; do test -s "$OUT/$f"; done
echo "ready $OUT"
