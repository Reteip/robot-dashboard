#!/usr/bin/env bash
# Read-only installation audit; safe to run on a working robot.
set -euo pipefail

dashboard_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
robot_ws="${M3_ROBOT_WS:-${HOME}/M3Pro_ws}"
ros_env="${M3_ROS_ENV:-${robot_ws}/startup/ros-env.sh}"
microros_ws="${M3_MICROROS_WS:-${HOME}/mircoROS_agent}"
joy_control="${M3_JOY_CONTROL:-${HOME}/joy_control/start_joy_controller.py}"
failures=0

check_file() {
    if [[ -e "$1" ]]; then printf 'OK   %s\n' "$1"; else printf 'MISS %s\n' "$1"; failures=$((failures + 1)); fi
}

check_file "${ros_env}"
check_file "${microros_ws}/install/setup.bash"
check_file "${joy_control}"
check_file "${HOME}/.config/systemd/user/robot-service-manager.service"
check_file "${HOME}/.local/share/applications/kruitbosros-dashboard.desktop"
check_file "/dev/myserial"
if [[ -e "${HOME}/.config/systemd/user/robot-dashboard-collector.service" ]]; then
    echo "LEGACY robot-dashboard-collector.service is still installed"
    failures=$((failures + 1))
fi

if [[ -r "${ros_env}" ]]; then
    set +u
    source "${ros_env}"
    set -u
    for package in m3pro_bringup M3Pro_navigation nav2_map_server nav2_msgs slam_mapping yahboomcar_ctrl; do
        if ros2 pkg prefix "${package}" >/dev/null 2>&1; then
            printf 'OK   ROS package %s\n' "${package}"
        else
            printf 'MISS ROS package %s\n' "${package}"
            failures=$((failures + 1))
        fi
    done
fi

python3 -m py_compile "${dashboard_dir}/server.py" "${dashboard_dir}/service_manager.py" "${dashboard_dir}/telemetry.py"
if command -v qmllint >/dev/null 2>&1; then
    qmllint "${dashboard_dir}"/qml/*.qml
fi
if systemctl --user is-active --quiet robot-service-manager.service; then
    echo "OK   robot-service-manager.service active"
else
    echo "MISS robot-service-manager.service inactive"
    failures=$((failures + 1))
fi

if ((failures)); then
    echo "Installation audit failed with ${failures} missing requirement(s)." >&2
    exit 1
fi
echo "Installation audit passed."
