#!/bin/sh

DASHBOARD_DIR="/home/jetson/robot-dashboard"
DASHBOARD_LOG="${DASHBOARD_DIR}/dashboard.log"
DASHBOARD_URL="http://127.0.0.1:8765"

# Load ROS 2 into the environment used by the telemetry collector.
if [ -f /opt/ros/humble/setup.sh ]; then
  . /opt/ros/humble/setup.sh
fi
if [ -f /home/jetson/M3Pro_ws/install/setup.sh ]; then
  . /home/jetson/M3Pro_ws/install/setup.sh
fi
if [ -f /home/jetson/yahboomcar_ws/install/setup.sh ]; then
  . /home/jetson/yahboomcar_ws/install/setup.sh
fi
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-30}"

# The service manager is a separate user service. Starting it here makes the
# controls available for manual launches, while closing the kiosk leaves robot
# services and their logs running independently.
systemctl --user start robot-service-manager.service >/dev/null 2>&1 || true

if pgrep -f "[p]ython3 ${DASHBOARD_DIR}/telemetry.py" >/dev/null 2>&1 && \
   ! grep -q '"collector_version":8' /tmp/m3-dashboard-telemetry.json 2>/dev/null; then
  pkill -f "[p]ython3 ${DASHBOARD_DIR}/telemetry.py" >/dev/null 2>&1 || true
  sleep 1
fi

if ! pgrep -f "[p]ython3 ${DASHBOARD_DIR}/telemetry.py" >/dev/null 2>&1; then
  /usr/bin/python3 "${DASHBOARD_DIR}/telemetry.py" >>"${DASHBOARD_LOG}" 2>&1 &
fi

# Restart the local server whenever its loaded code predates this UI build.
if curl --silent --fail "${DASHBOARD_URL}/api/status" >/dev/null 2>&1; then
  loaded_version=$(curl --silent --fail "${DASHBOARD_URL}/api/version" 2>/dev/null || true)
  if [ "${loaded_version}" != "dashboard-1.5.7" ]; then
    pkill -f "[p]ython3 ${DASHBOARD_DIR}/server.py" >/dev/null 2>&1 || true
    sleep 1
  fi
fi

if ! curl --silent --fail "${DASHBOARD_URL}/api/status" >/dev/null 2>&1; then
  /usr/bin/python3 "${DASHBOARD_DIR}/server.py" >>"${DASHBOARD_LOG}" 2>&1 &
fi

attempt=1
while [ "${attempt}" -le 30 ]; do
  if curl --silent --fail "${DASHBOARD_URL}" >/dev/null 2>&1; then
    break
  fi
  sleep 1
  attempt=$((attempt + 1))
done

# The desktop shortcut must start the manager-owned kiosk.  Starting kiosk.py
# directly would leave the Services screen unable to report or stop it.
SERVICE_TOKEN_FILE="${HOME}/.local/state/m3pro/services/service-token"
if [ -r "${SERVICE_TOKEN_FILE}" ]; then
  service_token=$(tr -d '\r\n' < "${SERVICE_TOKEN_FILE}")
  if curl --silent --show-error --fail --max-time 10 \
    -X POST "http://127.0.0.1:8766/v1/services/kiosk/start" \
    -H "Content-Type: application/json" \
    -H "X-M3-Service-Token: ${service_token}" \
    --data '{}' >/dev/null; then
    exit 0
  fi
fi

echo "Dashboard could not start through the robot service manager." >&2
exit 1
