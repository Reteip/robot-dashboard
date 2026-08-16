#!/usr/bin/env bash
set -eu

DASHBOARD_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "${DASHBOARD_DIR}"

# Match the environment used by the boot-managed robot processes.
ROBOT_WS="${M3_ROBOT_WS:-${HOME}/M3Pro_ws}"
source "${M3_ROS_ENV:-${ROBOT_WS}/startup/ros-env.sh}"

python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m py_compile server.py telemetry.py service_manager.py tools/build_crt_assets.py \
  "${ROBOT_WS}/src/m3pro_bringup/launch/car_base.launch.py" \
  "${ROBOT_WS}/src/m3pro_bringup/launch/arm_util.launch.py" \
  "${ROBOT_WS}/src/m3pro_bringup/launch/mcp_service.launch.py"
qmllint qml/*.qml
sh -n launch-dashboard.sh qml-kiosk.sh qml-eyes.sh
bash -n install-dashboard.sh verify-installation.sh run-service-manager.sh manual-control-terminal.sh measure-frontend.sh
bash -n "${ROBOT_WS}/startup/start-robot.sh"

echo "All dashboard checks passed."
