#!/usr/bin/env bash
set -uo pipefail

readonly DASHBOARD_DIR=/home/jetson/robot-dashboard
telemetry_pid=""
server_pid=""
agent_pid=""

cleanup() {
  trap - EXIT INT TERM
  if [[ -n "$server_pid" ]]; then
    kill "$server_pid" 2>/dev/null || true
  fi
  if [[ -n "$telemetry_pid" ]]; then
    kill "$telemetry_pid" 2>/dev/null || true
  fi
  if [[ -n "$agent_pid" ]]; then
    kill "$agent_pid" 2>/dev/null || true
  fi
  [[ -z "$server_pid" ]] || wait "$server_pid" 2>/dev/null || true
  [[ -z "$telemetry_pid" ]] || wait "$telemetry_pid" 2>/dev/null || true
  [[ -z "$agent_pid" ]] || wait "$agent_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

if [[ -f /home/jetson/M3Pro_ws/startup/ros-env.sh ]]; then
  # shellcheck disable=SC1091
  source /home/jetson/M3Pro_ws/startup/ros-env.sh
else
  # shellcheck disable=SC1091
  source /opt/ros/humble/setup.bash
fi
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-30}"
export PYTHONUNBUFFERED=1

if [[ -f /home/jetson/mircoROS_agent/install/setup.bash ]]; then
  # shellcheck disable=SC1091
  set +u
  source /home/jetson/mircoROS_agent/install/setup.bash
  set -u
fi

if ! pgrep -x micro_ros_agent >/dev/null 2>&1; then
  (
    until [[ -r /dev/myserial && -w /dev/myserial ]]; do
      sleep 2
    done
    exec ros2 run micro_ros_agent micro_ros_agent serial --dev /dev/myserial -b 2000000 -v4
  ) &
  agent_pid=$!
fi

/usr/bin/python3 "$DASHBOARD_DIR/telemetry.py" &
telemetry_pid=$!
/usr/bin/python3 "$DASHBOARD_DIR/server.py" &
server_pid=$!

# A failure in any process owned here restarts the collector group through systemd.
children=("$telemetry_pid" "$server_pid")
[[ -z "$agent_pid" ]] || children+=("$agent_pid")
wait -n "${children[@]}"
