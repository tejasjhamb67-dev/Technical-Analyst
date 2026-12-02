#!/usr/bin/env bash
# Installs project dependencies at the start of a Claude Code cloud session.
# Idempotent: skips work already done. Runs only in cloud sessions.
set -uo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

ROOT="${CLAUDE_PROJECT_DIR:-$(pwd)}"
cd "$ROOT" || exit 0
STAMP_DIR="$ROOT/.cache/session_start"
mkdir -p "$STAMP_DIR"

hash_of() { cat "$@" 2>/dev/null | sha256sum | cut -d' ' -f1; }

# Python backend (requirements*.txt or pyproject.toml at repo root or backend/)
PY_FILES=$(ls requirements*.txt pyproject.toml backend/requirements*.txt backend/pyproject.toml 2>/dev/null || true)
if [ -n "$PY_FILES" ]; then
  H=$(hash_of $PY_FILES)
  if [ "$(cat "$STAMP_DIR/py" 2>/dev/null)" != "$H" ]; then
    if [ ! -d .venv ]; then uv venv .venv >/dev/null 2>&1 || python3 -m venv .venv; fi
    # shellcheck disable=SC1091
    source .venv/bin/activate
    for f in requirements.txt requirements-dev.txt backend/requirements.txt backend/requirements-dev.txt; do
      [ -f "$f" ] && (uv pip install -r "$f" >/dev/null 2>&1 || pip install -q -r "$f")
    done
    for d in . backend; do
      [ -f "$d/pyproject.toml" ] && (uv pip install -e "$d[dev,full]" >/dev/null 2>&1 || uv pip install -e "$d" >/dev/null 2>&1 || pip install -q -e "$d")
    done
    echo "$H" > "$STAMP_DIR/py"
  fi
fi

# Frontend
if [ -f frontend/package.json ]; then
  H=$(hash_of frontend/package.json frontend/package-lock.json frontend/pnpm-lock.yaml)
  if [ "$(cat "$STAMP_DIR/node" 2>/dev/null)" != "$H" ] || [ ! -d frontend/node_modules ]; then
    (cd frontend && if [ -f pnpm-lock.yaml ]; then pnpm install --frozen-lockfile; else npm install --no-audit --no-fund; fi) >/dev/null 2>&1
    echo "$H" > "$STAMP_DIR/node"
  fi
fi

if [ -n "${CLAUDE_ENV_FILE:-}" ] && [ -d "$ROOT/.venv" ]; then
  echo "export PATH=\"$ROOT/.venv/bin:\$PATH\"" >> "$CLAUDE_ENV_FILE"
fi
exit 0
