#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export TZ=UTC PYTHONUTF8=1 UV_PYTHON_DOWNLOADS=never
uv_bin="${UV_BIN:-uv}"
if [[ "${1:-}" == --offline ]]; then
    "$uv_bin" sync --offline --locked --extra dev
else
    "$uv_bin" sync --locked --extra dev
fi
"$uv_bin" pip check
