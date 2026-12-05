#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
export PYTHONUTF8=1
exec "${PYTHON:-python3}" "$here/bootstrap.py" "$@"
