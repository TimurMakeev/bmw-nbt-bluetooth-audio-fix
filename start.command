#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
export PYTHONUTF8=1
py="${PYTHON:-$here/.venv/bin/python}"
if [ ! -x "$py" ] && [ -z "${PYTHON:-}" ]; then
    py=python3
fi
exec "$py" "$here/bootstrap.py" "$@"
