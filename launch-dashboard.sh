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

# A manual relaunch should replace the visible kiosk, not open behind it.
if pgrep -f "[p]ython3 ${DASHBOARD_DIR}/kiosk.py" >/dev/null 2>&1; then
  /usr/bin/wmctrl -c "KruitbosRos · Robot Overview" >/dev/null 2>&1 || \
    /usr/bin/wmctrl -c "M3 Pro · Robot Overview" >/dev/null 2>&1 || true
  sleep 1
  # WebKit can intercept the polite close with its in-page exit dialog. Ensure
  # a manual relaunch never leaves the previous fullscreen kiosk in front.
  if pgrep -f "[p]ython3 ${DASHBOARD_DIR}/kiosk.py" >/dev/null 2>&1; then
    pkill -f "[p]ython3 ${DASHBOARD_DIR}/kiosk.py" >/dev/null 2>&1 || true
    sleep 1
  fi
fi

if pgrep -f "[p]ython3 ${DASHBOARD_DIR}/telemetry.py" >/dev/null 2>&1 && \
   ! grep -q '"collector_version":5' /tmp/m3-dashboard-telemetry.json 2>/dev/null; then
  pkill -f "[p]ython3 ${DASHBOARD_DIR}/telemetry.py" >/dev/null 2>&1 || true
  sleep 1
fi

if ! pgrep -f "[p]ython3 ${DASHBOARD_DIR}/telemetry.py" >/dev/null 2>&1; then
  /usr/bin/python3 "${DASHBOARD_DIR}/telemetry.py" >>"${DASHBOARD_LOG}" 2>&1 &
fi

# Restart the local server whenever its loaded code predates this UI build.
if curl --silent --fail "${DASHBOARD_URL}/api/status" >/dev/null 2>&1; then
  loaded_version=$(curl --silent --fail "${DASHBOARD_URL}/api/version" 2>/dev/null || true)
  if [ "${loaded_version}" != "dashboard-1.4.54" ]; then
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

if /usr/bin/python3 -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0'); gi.require_version('WebKit2', '4.0'); from gi.repository import Gdk, Gtk, WebKit2" >/dev/null 2>&1; then
  exec /usr/bin/python3 "${DASHBOARD_DIR}/kiosk.py"
fi

echo "Dashboard could not start: GTK WebKit2 is unavailable." >&2
echo "Install gir1.2-webkit2-4.0, then try again." >&2
exit 1
