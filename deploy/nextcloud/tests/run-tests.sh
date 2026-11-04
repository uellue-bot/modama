#!/bin/bash
# Run the Nextcloud patch tests; see README.md. Creates the virtual environment on
# first use. All arguments go to pytest, for example:
#
#   ./run-tests.sh --variant stock --slot 3 test_p0_smoke.py
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/pytest ]; then
    python3 -m venv .venv
    .venv/bin/pip install --quiet -r requirements.txt
fi
exec .venv/bin/pytest "$@"
