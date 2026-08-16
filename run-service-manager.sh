#!/usr/bin/env bash
set -euo pipefail

dashboard_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
robot_ws="${M3_ROBOT_WS:-${HOME}/M3Pro_ws}"
ros_env="${M3_ROS_ENV:-${robot_ws}/startup/ros-env.sh}"

if [[ ! -r "${ros_env}" ]]; then
    echo "Missing robot ROS environment: ${ros_env}" >&2
    exit 1
fi

# The robot's environment script owns the ROS distribution and workspace
# overlays. Keep the dashboard unit independent of a login-shell profile.
set +u
source "${ros_env}"
set -u
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-30}"
exec /usr/bin/python3 "${dashboard_dir}/service_manager.py"
