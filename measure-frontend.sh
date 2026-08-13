#!/bin/sh
# Measure the currently selected, manager-owned kiosk without changing it.
set -eu

duration="${1:-30}"
case "$duration" in
  *[!0-9]*|'') echo "Usage: $0 [seconds]" >&2; exit 64 ;;
esac

state_dir="${M3_SERVICE_STATE:-$HOME/.local/state/m3pro/services}"
token=$(tr -d '\n' <"$state_dir/service-token")
frontend=$(curl -fsS -H "X-M3-Service-Token: $token" http://127.0.0.1:8766/v1/frontend | sed -n 's/.*"selected": "\([^"]*\)".*/\1/p')
kiosk=$(curl -fsS -H "X-M3-Service-Token: $token" http://127.0.0.1:8766/v1/services/kiosk)
pid=$(printf '%s' "$kiosk" | sed -n 's/.*"pid": \([0-9][0-9]*\).*/\1/p')
test -n "$pid" || { echo "Kiosk is not running" >&2; exit 1; }

start_ticks=$(awk '{print $14+$15}' "/proc/$pid/stat")
start_status=$(curl -fsS http://127.0.0.1:8765/api/status)
sleep "$duration"
end_ticks=$(awk '{print $14+$15}' "/proc/$pid/stat")
end_status=$(curl -fsS http://127.0.0.1:8765/api/status)
hz=$(getconf CLK_TCK)
cpu=$(awk -v a="$start_ticks" -v b="$end_ticks" -v h="$hz" -v d="$duration" 'BEGIN { printf "%.1f", (b-a)*100/(d*h) }')
system_cpu=$(printf '%s' "$end_status" | sed -n 's/.*"cpu_percent": \([0-9.][0-9.]*\).*/\1/p' | head -n 1)
printf 'Frontend: %s\nKiosk PID: %s\nKiosk CPU: %s%% of one core over %ss\nSystem CPU at end: %s%%\n' "$frontend" "$pid" "$cpu" "$duration" "${system_cpu:---}"
