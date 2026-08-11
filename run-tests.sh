#!/bin/sh
set -eu

DASHBOARD_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "${DASHBOARD_DIR}"

python3 -m unittest discover -s tests -p 'test_*.py' -v
node tests/test_frontend.js
node --check app.js
python3 -m py_compile server.py kiosk.py telemetry.py tools/build_crt_assets.py tools/verify_crt_composition.py tests/visual_probe.py
python3 tools/verify_crt_composition.py
dash -n launch-dashboard.sh

if [ "${RUN_VISUAL_TESTS:-0}" = "1" ]; then
  visual_status=0
  python3 tests/visual_probe.py || visual_status=$?
  if [ "${visual_status}" = "77" ]; then
    echo "Visual probe skipped: GTK display unavailable."
  elif [ "${visual_status}" != "0" ]; then
    exit "${visual_status}"
  fi
fi

echo "All dashboard checks passed."
