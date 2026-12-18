#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
py="$here/../.venv/bin/python"
if [ ! -x "$py" ]; then
    echo 'Run ./app/setup.sh first (Python 3.10+ required).' >&2
    exit 1
fi
exec "$py" "$here/autostart/manage.py" install "$@"
