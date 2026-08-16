#!/bin/sh

DASHBOARD_URL="http://127.0.0.1:8765"

# The service manager is a separate user service. Starting it here makes the
# controls available for manual launches, while closing the kiosk leaves robot
# services and their logs running independently.
systemctl --user start robot-service-manager.service >/dev/null 2>&1 || true

attempt=1
while [ "${attempt}" -le 30 ]; do
  if curl --silent --fail "${DASHBOARD_URL}/api/status" >/dev/null 2>&1; then
    break
  fi
  sleep 1
  attempt=$((attempt + 1))
done

# The desktop shortcut starts only the manager-owned native QML kiosk.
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
