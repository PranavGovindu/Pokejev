#!/usr/bin/env bash
# Clone and build the Pokemon Showdown simulator at a pinned commit into vendor/, then install the
# exporter's pinned Node packages (narration) into sim/node_modules.
set -euo pipefail
PS_COMMIT="${PS_COMMIT:-24c80eefdadc02bbcac1d3a3e69c9f89dad244f7}"
PS_REPO="${PS_REPO:-https://github.com/smogon/pokemon-showdown.git}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/vendor/pokemon-showdown"

node_major="$(node -p 'process.versions.node.split(".")[0]')"
if [ "$node_major" -lt 22 ]; then
  echo "Node >= 22.18 is required (found $(node --version)). Try: nvm use" >&2
  exit 1
fi

if [ ! -d "$DEST/.git" ]; then
  mkdir -p "$ROOT/vendor"
  git clone --quiet "$PS_REPO" "$DEST"
fi
git -C "$DEST" fetch --quiet origin "$PS_COMMIT" 2>/dev/null || true
git -C "$DEST" -c advice.detachedHead=false checkout --quiet "$PS_COMMIT"
(cd "$DEST" && npm install --no-audit --no-fund --omit=optional >/dev/null && node build >/dev/null)
echo "Pokemon Showdown $(git -C "$DEST" rev-parse --short HEAD) built at $DEST"
(cd "$ROOT/sim" && npm ci --no-audit --no-fund >/dev/null)
echo "Exporter packages (sim/package-lock.json) installed in $ROOT/sim/node_modules"
