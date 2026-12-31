#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
set -eu
cd -P -- "$(dirname -- "$0")"
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != "--portable-smoke" ]; }; then
    echo "Usage: ./run.sh [--portable-smoke]" >&2
    exit 2
fi
if [ -x .venv/bin/python ]; then
    python=.venv/bin/python
else
    python=python3
fi
if ! "$python" -I -B -c 'import sys, PySide6.QtWidgets; sys.exit(sys.version_info < (3,11))'; then
    echo "Python 3.11+ and PySide6 are required. See README.md." >&2
    exit 1
fi
exec "$python" -I -B desktop.py "$@"
