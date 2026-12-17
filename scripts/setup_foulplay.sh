#!/usr/bin/env bash
# Fetch Foul Play (GPL-3.0, github.com/pmariglia/foul-play) at a pinned commit into vendor/ and build
# its own virtualenv with poke-engine compiled for gen9 (terastallization). Nothing is copied into
# PokeJev: the bridge in third_party/foulplay-bridge/ runs it as a separate process.
set -euo pipefail
FP_COMMIT="${FP_COMMIT:-8f541f80f91f960603673796559f796b10ccf0fb}"
FP_REPO="${FP_REPO:-https://github.com/pmariglia/foul-play.git}"
POKE_ENGINE_VERSION="${POKE_ENGINE_VERSION:-0.0.48}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/vendor/foul-play"

command -v cargo >/dev/null || { echo "Rust (cargo) is required to build poke-engine: https://rustup.rs" >&2; exit 1; }
command -v uv >/dev/null || { echo "uv is required: https://docs.astral.sh/uv/" >&2; exit 1; }

if [ ! -d "$DEST/.git" ]; then
  mkdir -p "$ROOT/vendor"
  git clone --quiet "$FP_REPO" "$DEST"
fi
git -C "$DEST" fetch --quiet origin "$FP_COMMIT" 2>/dev/null || true
git -C "$DEST" -c advice.detachedHead=false checkout --quiet "$FP_COMMIT"

uv venv --quiet --allow-existing --python 3.13 "$DEST/.venv"
VIRTUAL_ENV="$DEST/.venv" uv pip install --quiet "requests==2.33.0" "websockets==14.1" "python-dateutil==2.8.0"
VIRTUAL_ENV="$DEST/.venv" uv pip install --quiet --no-cache --reinstall-package poke-engine \
  "poke-engine==$POKE_ENGINE_VERSION" \
  -C "build-args=--features poke-engine/terastallization --no-default-features"
"$DEST/.venv/bin/python" -c "import poke_engine; print('poke-engine', '$POKE_ENGINE_VERSION', 'ok')"
echo "Foul Play $(git -C "$DEST" rev-parse --short HEAD) ready at $DEST"
