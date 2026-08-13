#!/usr/bin/env bash
set -eu

DASHBOARD_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "${DASHBOARD_DIR}"

# Match the environment used by the boot-managed robot processes. A fresh
# login after reboot does not necessarily inherit ROS 2 or workspace paths.
source /home/jetson/M3Pro_ws/startup/ros-env.sh

python3 -m unittest discover -s tests -p 'test_*.py' -v
node tests/test_frontend.js
node --check app.js
python3 -m py_compile server.py kiosk.py telemetry.py service_manager.py tools/build_crt_assets.py tools/verify_crt_composition.py tests/visual_probe.py \
  /home/jetson/M3Pro_ws/src/m3pro_bringup/launch/car_base.launch.py \
  /home/jetson/M3Pro_ws/src/m3pro_bringup/launch/arm_util.launch.py \
  /home/jetson/M3Pro_ws/src/m3pro_bringup/launch/mcp_service.launch.py
python3 tools/verify_crt_composition.py
dash -n launch-dashboard.sh
bash -n /home/jetson/M3Pro_ws/startup/start-robot.sh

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
