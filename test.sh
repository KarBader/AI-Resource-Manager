#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
set -eu
cd -P -- "$(dirname -- "$0")"
python=python3
if [ -x .venv/bin/python ]; then
    python=.venv/bin/python
fi
"$python" -I -B -S test_transfer_offline.py
exec "$python" -I -B test_desktop_offline.py
