#!/bin/sh
set -eu

DASHBOARD_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "${DASHBOARD_DIR}"

python3 -m unittest discover -s tests -p 'test_*.py' -v
node tests/test_frontend.js
node --check app.js
python3 -m py_compile server.py kiosk.py telemetry.py
dash -n launch-dashboard.sh

if [ "${RUN_VISUAL_TESTS:-0}" = "1" ]; then
  python3 tests/visual_probe.py
fi

echo "All dashboard checks passed."
