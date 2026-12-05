#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
py="${PYTHON:-python3}"
"$py" -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ required; set PYTHON to its executable"'
"$py" -m venv "$here/.venv"
"$here/.venv/bin/python" -m pip install -r "$here/requirements.txt"
"$here/.venv/bin/python" "$here/verify_bundle.py"
echo 'Ready. Read README.md (Russian) or README.en.md (English) before connecting to NBT.'
