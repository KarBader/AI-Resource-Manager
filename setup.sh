#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
set -eu
cd -P -- "$(dirname -- "$0")"
if [ "$#" -ne 1 ] || [ "$1" != "--install-qt" ]; then
    echo "Optional online setup. Read README.md before running ./setup.sh --install-qt"
    exit 2
fi
if [ "$(id -u)" -eq 0 ] || [ -e .venv ] || [ -L .venv ]; then
    echo "Use a fresh extraction as a regular user. Existing environments are preserved." >&2
    exit 1
fi
umask 077
python3 -I -B -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else "Python 3.11+ required")'
python3 -I -B -m venv .venv
.venv/bin/python -I -B -m pip --isolated install --disable-pip-version-check --only-binary=:all: -r requirements.txt
./run.sh --portable-smoke
