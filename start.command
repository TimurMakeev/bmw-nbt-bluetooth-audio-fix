#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
export PYTHONUTF8=1
if [ -n "${PYTHON:-}" ]; then
    exec "$PYTHON" "$here/app/bootstrap.py" "$@"
fi
# Finder can have a shorter PATH than Terminal. Try common macOS installs too.
for py in "$here/.venv/bin/python" python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
          /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
          python3.12 python3.13 python3.14 python3.11 python3.10; do
    if "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        exec "$py" "$here/app/bootstrap.py" "$@"
    fi
done
echo 'Нужен Python 3.10 или новее. Установите Python 3 с python.org и повторите запуск.' >&2
exit 1
