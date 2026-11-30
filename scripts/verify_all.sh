#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
VENV_DIR="$BACKEND_DIR/.venv"
PYTHON_BIN="$VENV_DIR/bin/python"
FAILURES=0

check() {
  local label="$1"
  shift
  printf '\n==> %s\n' "$label"
  if "$@"; then
    printf 'PASS: %s\n' "$label"
  else
    printf 'FAIL: %s\n' "$label"
    FAILURES=$((FAILURES + 1))
  fi
}

cd "$ROOT_DIR"
check "Create/use backend virtual environment" bash -c '[[ -x "$1" ]] || python3 -m venv "$2"' _ "$PYTHON_BIN" "$VENV_DIR"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "FAIL: backend Python environment is unavailable; cannot continue."
  exit 1
fi
check "Install backend requirements" "$PYTHON_BIN" -m pip install -r "$BACKEND_DIR/requirements.txt"
check "Run backend pytest suite" bash -c 'cd "$1" && "$2" -m pytest -q' _ "$BACKEND_DIR" "$PYTHON_BIN"
check "Install frontend dependencies" bash -c 'cd "$1" && npm ci' _ "$FRONTEND_DIR"
check "Build frontend" bash -c 'cd "$1" && npm run build' _ "$FRONTEND_DIR"
check "In-process API acceptance flow" "$PYTHON_BIN" "$BACKEND_DIR/scripts/verify_e2e.py"
check "Regenerate Postman collection" bash -c 'cd "$1" && "$2" scripts/export_postman.py' _ "$BACKEND_DIR" "$PYTHON_BIN"
check "Postman collection matches committed file" git -C "$ROOT_DIR" diff --exit-code HEAD -- docs/postman_collection.json

if (( FAILURES > 0 )); then
  printf '\nRelease verification finished with %s failed check(s).\n' "$FAILURES"
  exit 1
fi
printf '\nPASS: all release verification checks passed.\n'
